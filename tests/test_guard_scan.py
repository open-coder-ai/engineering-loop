"""Tests that guard_scan.py reads git, prints the loop's findings format and SARIF-worded JSON, and exits as specified."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock

from guard_fixtures import ALL, AWS, BIDI, GITHUB, INDEX, TEST_URL, guard_scan
from helpers import run_script

import collect_run_summary  # noqa: E402


class Git(unittest.TestCase):
    """The command line over real commits: what git gives it, what it prints and how it exits."""

    def setUp(self):
        """Make a repository with one commit that holds an ordinary file."""
        self.repo = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(self.repo, ignore_errors=True))
        self.git("init", "-q")
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "commit.gpgsign", "false")
        self.commit({"README.txt": "hello\n"}, "first")

    def git(self, *args):
        """Run git in the repository and return its stdout."""
        done = subprocess.run(["git", "-C", self.repo, *args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", check=True)
        return done.stdout.strip()

    def commit(self, files, message="c", remove=(), rename=()):
        """Write files (a str is text, bytes is binary), remove or rename some, commit, and return the new sha."""
        for old, new in rename:
            os.makedirs(os.path.dirname(os.path.join(self.repo, *new.split("/"))) or self.repo, exist_ok=True)
            self.git("mv", old, new)
        for name in remove:
            self.git("rm", "-q", name)
        for name, content in files.items():
            path = os.path.join(self.repo, *name.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as handle:
                handle.write(content if isinstance(content, bytes) else content.encode("utf-8"))
            self.git("add", "--", name)
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def scan(self, base, head, *extra, packs=ALL):
        """Run `scan` over base..head and return (code, stdout, stderr)."""
        return run_script("guard_scan.py", "scan", "--repo", self.repo, "--base", base, "--head", head, "--packs", packs, *extra)

    def test_a_commit_that_adds_a_violation_of_each_check_is_reported_by_each(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({
            "a.py": f'aws = "{AWS}"\n', ".env": "A=1\n", ".github/workflows/ci.yml": "steps:\n  - uses: actions/checkout@v4\n",
            "package.json": '{"scripts": {"postinstall": "node x.js"}}\n', "web/package-lock.json": "{}\n",
            "b.py": f"x = '{BIDI}'\n", "tests/test_a.py": "@unittest.skip('x')\ndef test_a(): pass\n"})
        code, out, _ = self.scan(base, head, "--format", "json")
        self.assertEqual(code, 0, "every pack ships in report mode")
        found = json.loads(out)
        self.assertEqual(sorted({item["ruleId"] for item in found["results"]}), sorted(guard_scan.REGISTRY))
        self.assertEqual({item["level"] for item in found["results"]}, {"error"})
        self.assertEqual(found["blockers"], len(found["results"]))

    def test_the_findings_format_is_the_loops_rows_then_the_count_line_and_a_clean_run_says_none(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.py": f'aws = "{AWS}"\n'})
        code, out, err = self.scan(base, head)
        self.assertEqual(code, 0)
        counts, message = collect_run_summary.check_findings(out, "scan")
        self.assertEqual(counts, (1, 0), message)
        self.assertTrue(out.startswith("blocking: [secrets/credential-pattern] a.py:1: "), out)
        self.assertEqual(out.splitlines()[-1], "findings: 1 blocking, 0 non-blocking")
        self.assertIn("=report/fail", err)
        quiet = self.commit({"README.txt": "hello again\n"})
        code, out, _ = self.scan(head, quiet)
        self.assertEqual((code, collect_run_summary.check_findings(out, "scan")[0]), (0, (0, 0)))
        self.assertTrue(out.startswith("none: "), out)

    def test_the_experiments_false_positives_stay_silent_through_git(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({
            "tests/test_paths.py": f"URL = {TEST_URL}  # guard-scan: fixture\n"
            "import unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        if not have():\n"
            "            self.skipTest('bash and git are needed')\n\n    @unittest.skipIf(os.name == 'nt', 'posix')\n"
            "    def test_b(self): pass\n",
            ".github/workflows/ci.yml": "on: push\njobs:\n  a:\n    steps:\n      - run: make test\n",
            ".claude-plugin/plugin.json": '{"name": "p", "version": "0.12.7"}\n'})
        code, out, _ = self.scan(base, head, "--format", "json")
        self.assertEqual((code, json.loads(out)["results"]), (0, []))
        bump = self.commit({".claude-plugin/plugin.json": '{"name": "p", "version": "0.12.8"}\n',
                            ".github/workflows/ci.yml": "on: push\njobs:\n  a:\n    steps:\n      - run: make test lint\n"})
        self.assertEqual(json.loads(self.scan(head, bump, "--format", "json")[1])["results"], [])

    def test_a_violation_in_an_untouched_file_and_in_an_unchanged_line_is_not_reported(self):
        base = self.commit({"old.py": f'aws = "{AWS}"\n', "other.py": f'k = "{AWS}"\nx = 1\n'})
        head = self.commit({"other.py": f'k = "{AWS}"\nx = 1\ny = 2\n'})
        self.assertEqual(json.loads(self.scan(base, head, "--format", "json")[1])["results"], [])

    def test_a_deleted_file_a_renamed_file_and_a_binary_file_do_not_break_the_scan(self):
        base = self.commit({"gone.py": f'k = "{AWS}"\n', "keep.py": f'k = "{AWS}"\n', "blob.bin": b"\0\1AKIA" + b"x" * 30})
        head = self.commit({"extra.py": f"z = '{GITHUB}'\n", "image.bin": b"\0" + f"{AWS}".encode("ascii")},
                           remove=("gone.py",), rename=(("keep.py", "moved/keep.py"),))
        code, out, _ = self.scan(base, head, "--format", "json")
        found = json.loads(out)
        self.assertEqual((code, [(item["ruleId"], item["locations"][0]["uri"]) for item in found["results"]]),
                         (0, [("secrets/credential-pattern", "extra.py")]))
        self.assertEqual(found["skipped"], {"binary": 1})
        self.assertEqual(found["files"], 4)

    def test_a_binary_file_with_a_secret_name_is_still_reported_by_name_and_a_huge_file_is_skipped_and_counted(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"cert.p12": b"\0\1\2binary", "big.txt": "x" * 1_100_000})
        found = json.loads(self.scan(base, head, "--format", "json")[1])
        self.assertEqual([(item["ruleId"], item["locations"][0]["uri"]) for item in found["results"]], [("secrets/secret-file-name", "cert.p12")])
        self.assertEqual(found["skipped"], {"binary": 1, "huge": 1})

    def test_a_rename_with_an_added_violation_is_reported_at_the_new_path(self):
        base = self.commit({"a.py": "x = 1\n" * 20})
        head = self.commit({"b.py": "x = 1\n" * 20 + f'k = "{AWS}"\n'}, rename=(("a.py", "b.py"),), remove=())
        found = json.loads(self.scan(base, head, "--format", "json")[1])
        self.assertEqual([(item["locations"][0]["uri"], item["locations"][0]["startLine"]) for item in found["results"]], [("b.py", 21)])

    def test_a_lockfile_edit_alone_is_reported_through_git_and_with_its_manifest_is_not(self):
        base = self.commit({"package.json": "{}\n", "package-lock.json": "{}\n"})
        alone = self.commit({"package-lock.json": '{"a": 1}\n'})
        both = self.commit({"package-lock.json": '{"a": 2}\n', "package.json": '{"a": 2}\n'})
        self.assertEqual([item["ruleId"] for item in json.loads(self.scan(base, alone, "--format", "json")[1])["results"]],
                         ["supply-chain/lockfile-without-manifest"])
        self.assertEqual(json.loads(self.scan(alone, both, "--format", "json")[1])["results"], [])

    def test_the_json_follows_sarif_words_and_each_pack_has_a_junit_style_outcome(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.py": f'aws = "{AWS}"\n', "web/deploy.yml": "x: 1\n"})
        found = json.loads(self.scan(base, head, "--format", "json")[1])
        result = found["results"][0]
        self.assertEqual(set(result) - {"cwe"}, {"pack", "ruleId", "level", "message", "locations"})
        self.assertEqual((result["ruleId"], result["level"], result["cwe"]), ("secrets/credential-pattern", "error", "CWE-798"))
        self.assertEqual((result["locations"], list(result["message"])), ([{"uri": "a.py", "startLine": 1}], ["text"]))
        self.assertEqual([(pack["id"], pack["mode"], pack["outcome"]) for pack in found["packs"]],
                         [(name, INDEX[name]["mode"], "fail") for name in INDEX])
        clean = self.commit({"b.py": "x = 1\n"})
        self.assertEqual([pack["outcome"] for pack in json.loads(self.scan(head, clean, "--format", "json")[1])["packs"]],
                         ["pass"] * len(INDEX))
        empty = json.loads(self.scan(head, head, "--format", "json")[1])
        self.assertEqual(([pack["outcome"] for pack in empty["packs"]], empty["files"]), (["skipped"] * len(INDEX), 0))
        whole_file = self.commit({"c.pem": "key\n"})
        named = json.loads(self.scan(clean, whole_file, "--format", "json")[1])["results"][0]
        self.assertEqual(named["locations"], [{"uri": "c.pem", "startLine": 1}])
        self.assertNotIn("cwe", named)

    def test_a_check_that_crashes_is_an_error_outcome_and_exit_2_never_a_pass(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.py": "x = 1\n"})
        first = next(iter(INDEX.values()))["checks"][0]

        def crash(change):
            """Fail the way a broken check would."""
            raise RuntimeError("boom")

        with unittest.mock.patch.dict(guard_scan.REGISTRY, {first: crash}), \
                unittest.mock.patch("sys.stdout", new_callable=__import__("io").StringIO) as out:
            code = guard_scan.command_scan(guard_scan.build_parser().parse_args(
                ["scan", "--repo", self.repo, "--base", base, "--head", head, "--packs", ",".join(INDEX), "--format", "json"]))
        report = json.loads(out.getvalue())
        self.assertEqual((code, report["exit"], report["packs"][0]["outcome"]), (2, 2, "error"))
        self.assertIn("boom", report["packs"][0]["error"])

    def test_exit_codes_report_mode_never_fails_and_enforce_fails_only_on_a_blocker(self):
        base = self.git("rev-parse", "HEAD")
        bad = self.commit({"a.py": f'aws = "{AWS}"\n'})
        good = self.commit({"b.py": "x = 1\n"})
        with tempfile.TemporaryDirectory() as folder:
            def index(mode):
                """Return the path of a copy of the shipped index with every pack set to a mode."""
                with open(guard_scan.INDEX, encoding="utf-8") as handle:
                    data = json.load(handle)
                for pack in data["packs"]:
                    pack["mode"] = mode
                path = os.path.join(folder, f"{mode}.json")
                with open(path, "w", encoding="utf-8") as handle:
                    json.dump(data, handle)
                return path

            self.assertEqual(self.scan(base, bad, "--index", index("report"))[0], 0)
            code, out, _ = self.scan(base, bad, "--index", index("enforce"))
            self.assertEqual(code, 1)
            self.assertIn("blocking: [secrets/credential-pattern]", out)
            self.assertEqual(self.scan(bad, good, "--index", index("enforce"))[0], 0)
            self.assertEqual(self.scan(base, bad, "--index", index("enforce"), "--format", "json")[0], 1)

    def test_usage_and_git_errors_exit_2_and_nothing_is_printed_to_stdout(self):
        head = self.git("rev-parse", "HEAD")
        first = next(iter(INDEX))
        for args in (("--repo", self.repo, "--base", head, "--head", head, "--packs", "no-such-pack"),
                     ("--repo", self.repo, "--base", "0" * 40, "--head", head, "--packs", first),
                     ("--repo", self.repo, "--base", "--output=x", "--head", head, "--packs", first),
                     ("--repo", os.path.join(self.repo, "missing"), "--base", head, "--head", head, "--packs", first),
                     ("--repo", self.repo, "--base", head, "--head", head, "--packs", ""),
                     ("--repo", self.repo, "--base", head, "--head", head)):
            code, out, err = run_script("guard_scan.py", "scan", *args)
            self.assertEqual((code, out), (2, ""), args)
            self.assertTrue(err, args)
        self.assertEqual(run_script("guard_scan.py")[0], 2)

    def test_an_extra_pack_added_to_a_copy_of_the_index_runs_with_no_code_change(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"tests/test_a.py": "@unittest.skip('x')\ndef test_a(): pass\n", "a.py": f'k = "{AWS}"\n'})
        with open(guard_scan.INDEX, encoding="utf-8") as handle:
            data = json.load(handle)
        data["packs"].append({"id": "extra-demo-pack", "title": "Skips only", "purpose": "Only unconditional skips.",
                              "propose_when": ["a demo"], "checks": ["tests/unconditional-skip"], "mode": "enforce"})
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "packs.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
            code, out, _ = self.scan(base, head, "--index", path, packs="extra-demo-pack")
            self.assertEqual(code, 1)
            self.assertEqual([line.split("]")[0] for line in out.splitlines()[:-1]], ["blocking: [tests/unconditional-skip"])
            self.assertIn("extra-demo-pack", run_script("guard_scan.py", "packs", "--index", path)[1])
