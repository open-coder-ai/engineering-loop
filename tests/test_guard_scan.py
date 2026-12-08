"""Tests that guard_scan.py reads git, prints the loop's findings format and SARIF-worded JSON, and exits as specified."""
import json
import os
import tempfile
import unittest
import unittest.mock

from guard_fixtures import AWS, BIDI, INDEX, TEST_URL, GitCase, guard_scan
from helpers import run_script

import collect_run_summary  # noqa: E402


class Git(GitCase):
    """The command line over real commits: what git gives it, what it prints and how it exits."""

    def test_a_commit_that_adds_a_violation_of_each_check_is_reported_by_each(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({
            "a.py": f'aws = "{AWS}"\n', ".env": "A=1\n", ".github/workflows/ci.yml": "steps:\n  - uses: actions/checkout@v4\n  - run: npx foo@latest\n",
            "package.json": '{"scripts": {"postinstall": "node x.js"}}\n', "web/package-lock.json": "{}\n",
            "b.py": f"x = '{BIDI}'\n", "tests/test_a.py": "@unittest.skip('x')\ndef test_a(): pass\n",
            "tests/test_m.py": f"URL = {TEST_URL}  # guard-scan: fixture\n"})
        code, out, _ = self.scan(base, head, "--format", "json")
        self.assertEqual(code, 0, "every pack ships in report mode")
        found = json.loads(out)
        self.assertEqual(sorted({item["ruleId"] for item in found["results"]}), sorted(guard_scan.REGISTRY))
        self.assertEqual({item["level"] for item in found["results"]}, {"error", "warning"})
        self.assertEqual(found["blockers"], len(found["results"]) - 2, "the marker use and the run-once row warn")

    def test_the_findings_format_is_the_loops_rows_then_the_count_line_and_a_clean_run_says_none(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.py": f'aws = "{AWS}"\n'})
        code, out, err = self.scan(base, head, "--no-header")
        self.assertEqual(code, 0)
        counts, message = collect_run_summary.check_findings(out, "scan")
        self.assertEqual(counts, (0, 1), "report mode: nothing is refused, so the row is non-blocking")
        self.assertTrue(out.startswith("non-blocking: [secrets/credential-pattern] a.py:1: would block in enforce mode"), out)
        self.assertEqual(out.splitlines()[-1], "findings: 0 blocking, 1 non-blocking")
        self.assertIn("=report/fail", err)
        quiet = self.commit({"README.txt": "hello again\n"})
        code, out, _ = self.scan(head, quiet, "--no-header")
        self.assertEqual((code, collect_run_summary.check_findings(out, "scan")[0]), (0, (0, 0)))
        self.assertTrue(out.startswith("none: "), out)

    def test_the_first_line_names_the_index_and_its_sha256_in_text_and_json(self):
        import hashlib
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.py": "x = 1\n"})
        with open(guard_scan.INDEX, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        first = self.scan(base, head)[1].splitlines()[0]
        self.assertTrue(first.startswith("index: ") and first.endswith("sha256:" + digest), first)
        self.assertEqual(json.loads(self.scan(base, head, "--format", "json")[1])["index"]["sha256"], digest)
        self.assertNotIn("index:", self.scan(base, head, "--no-header")[1])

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
        self.assertEqual((code, [item["ruleId"] for item in json.loads(out)["results"]]),
                         (0, ["secrets/fixture-marker-used"]), "the marker is honoured and shown as a note")
        bump = self.commit({".claude-plugin/plugin.json": '{"name": "p", "version": "0.12.8"}\n',
                            ".github/workflows/ci.yml": "on: push\njobs:\n  a:\n    steps:\n      - run: make test lint\n"})
        self.assertEqual(json.loads(self.scan(head, bump, "--format", "json")[1])["results"], [])

    def test_a_violation_in_an_untouched_file_and_in_an_unchanged_line_is_not_reported(self):
        base = self.commit({"old.py": f'aws = "{AWS}"\n', "other.py": f'k = "{AWS}"\nx = 1\n'})
        head = self.commit({"other.py": f'k = "{AWS}"\nx = 1\ny = 2\n'})
        self.assertEqual(json.loads(self.scan(base, head, "--format", "json")[1])["results"], [])

    def test_a_rename_with_an_added_violation_is_reported_at_the_new_path(self):
        base = self.commit({"a.py": "x = 1\n" * 20})
        head = self.commit({"b.py": "x = 1\n" * 20 + f'k = "{AWS}"\n'}, rename=(("a.py", "b.py"),), remove=())
        found = json.loads(self.scan(base, head, "--format", "json")[1])
        self.assertEqual([(item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"],
                          item["locations"][0]["physicalLocation"]["region"]["startLine"]) for item in found["results"]],
                         [("b.py", 21)])

    def test_a_file_moved_into_a_scanned_place_is_new_there_and_a_move_that_stays_put_is_not(self):
        flow = "steps:\n  - uses: actions/checkout@v4\n"
        skip = "@unittest.skip('x')\ndef test_a(): pass\n"
        base = self.commit({"ci.yml": flow, "old_skip.py": skip, "keep/a.yml": flow})
        head = self.commit({}, rename=((("ci.yml"), ".github/workflows/ci.yml"), ("old_skip.py", "tests/test_skip.py"),
                                       ("keep/a.yml", "keep/b.yml")))
        found = json.loads(self.scan(base, head, "--format", "json")[1])["results"]
        self.assertEqual(sorted((item["ruleId"], item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"])
                                for item in found),
                         [("supply-chain/unpinned-action", ".github/workflows/ci.yml"),
                          ("tests/unconditional-skip", "tests/test_skip.py")])
        again = self.commit({}, rename=((".github/workflows/ci.yml", ".github/workflows/build.yml"),))
        self.assertEqual(json.loads(self.scan(head, again, "--format", "json")[1])["results"], [])

    def test_report_mode_rows_never_say_blocking_and_enforce_mode_rows_do(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.py": f'aws = "{AWS}"\n'})
        code, out, _ = self.scan(base, head, "--no-header")
        self.assertEqual(code, 0)
        self.assertFalse([line for line in out.splitlines() if line.startswith("blocking:")])
        with tempfile.TemporaryDirectory() as folder:
            with open(guard_scan.INDEX, encoding="utf-8") as handle:
                data = json.load(handle)
            data["packs"][0]["mode"] = "enforce"
            path = os.path.join(folder, "packs.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(data, handle)
            code, out, _ = self.scan(base, head, "--index", path, "--no-header")
        self.assertEqual((code, collect_run_summary.check_findings(out, "scan")[0]), (1, (1, 0)))
        self.assertNotIn("would block", out)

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
        self.assertEqual(set(result) - {"cwe"}, {"pack", "ruleId", "level", "message", "locations", "partialFingerprints"})
        self.assertEqual((result["ruleId"], result["level"], result["cwe"]), ("secrets/credential-pattern", "error", "CWE-798"))
        self.assertEqual((result["locations"][0]["physicalLocation"], list(result["message"])),
                         ({"artifactLocation": {"uri": "a.py"}, "region": {"startLine": 1}}, ["text"]))
        self.assertEqual([(pack["id"], pack["mode"], pack["outcome"]) for pack in found["packs"]],
                         [(name, INDEX[name]["mode"], "fail") for name in INDEX])
        clean = self.commit({"b.py": "x = 1\n"})
        self.assertEqual([pack["outcome"] for pack in json.loads(self.scan(head, clean, "--format", "json")[1])["packs"]],
                         ["pass"] * len(INDEX))
        empty = json.loads(self.scan(head, head, "--format", "json")[1])
        self.assertEqual(([pack["outcome"] for pack in empty["packs"]], empty["files"]), (["skipped"] * len(INDEX), 0))
        whole_file = self.commit({"c.pem": "key\n"})
        named = json.loads(self.scan(clean, whole_file, "--format", "json")[1])["results"][0]
        self.assertEqual(named["locations"][0]["physicalLocation"],
                         {"artifactLocation": {"uri": "c.pem"}, "region": {"startLine": 1}})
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

    def test_usage_and_git_errors_exit_2_and_stdout_says_guardrails_not_run_with_no_count_line(self):
        head = self.git("rev-parse", "HEAD")
        first = next(iter(INDEX))
        for args in (("--repo", self.repo, "--base", head, "--head", head, "--packs", "no-such-pack"),
                     ("--repo", self.repo, "--base", "0" * 40, "--head", head, "--packs", first),
                     ("--repo", self.repo, "--base", "--output=x", "--head", head, "--packs", first),
                     ("--repo", os.path.join(self.repo, "missing"), "--base", head, "--head", head, "--packs", first),
                     ("--repo", self.repo, "--base", head, "--head", head, "--packs", ""),
                     ("--repo", self.repo, "--base", head, "--head", head)):
            code, out, err = run_script("guard_scan.py", "scan", *args)
            self.assertEqual((code, out), (2, "guardrails: not run\n"), args)
            self.assertTrue(err, args)
        self.assertEqual(run_script("guard_scan.py")[:2], (2, "guardrails: not run\n"))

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
            self.assertEqual([line.split("]")[0] for line in out.splitlines()[2:-1]], ["blocking: [tests/unconditional-skip"])
            self.assertIn("extra-demo-pack", run_script("guard_scan.py", "packs", "--index", path)[1])


class HeadFiles(GitCase):
    """The run-once check reads lockfiles and manifests from the tree at head; no other check sees them."""

    LOCK = '{"packages": {"node_modules/eslint": {"version": "9.0.0"}}}\n'

    def enforce_index(self, folder):
        """Return the path of a copy of the shipped index with every pack in enforce mode."""
        with open(guard_scan.INDEX, encoding="utf-8") as handle:
            data = json.load(handle)
        for pack in data["packs"]:
            pack["mode"] = "enforce"
        path = os.path.join(folder, "enforce.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        return path

    def test_a_name_in_a_lockfile_outside_the_change_passes_and_an_unpinned_one_warns_even_under_enforce(self):
        base = self.commit({"package-lock.json": self.LOCK})
        head = self.commit({".github/workflows/ci.yml": "steps:\n  - run: npx eslint .\n  - run: npx foo\n"})
        with tempfile.TemporaryDirectory() as folder:
            code, out, _ = self.scan(base, head, "--no-header", "--index", self.enforce_index(folder))
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines(), ["non-blocking: [supply-chain/unpinned-run-once] .github/workflows/ci.yml:3: "
                                            "npx runs foo with no version", "findings: 0 blocking, 1 non-blocking"])

    def test_the_tree_is_read_only_when_a_pack_runs_the_check_and_the_change_has_a_file_it_reads(self):
        base = self.commit({"package-lock.json": self.LOCK})
        script = self.commit({"ci.sh": "npx eslint .\n"})
        plain = self.commit({"a.py": "x = 1\n"})
        calls = []
        with unittest.mock.patch.object(guard_scan, "head_files", lambda *a: calls.append(a[1]) or ([], [])), \
                unittest.mock.patch("sys.stdout", new_callable=__import__("io").StringIO):
            for start, end in ((base, script), (script, plain)):
                guard_scan.command_scan(guard_scan.build_parser().parse_args(
                    ["scan", "--repo", self.repo, "--base", start, "--head", end, "--packs", ",".join(INDEX)]))
        self.assertEqual(calls, [script])
        self.assertEqual(guard_scan.installed_files(self.repo, script, [{"checks": ["text/invisible-character"]}],
                                                    [guard_scan.ChangedFile("ci.sh", None, "npx x\n", "added")]), [])

    def test_a_script_with_thousands_of_unended_heredocs_does_not_stop_the_pack_or_hide_a_secret_elsewhere(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"ci.sh": "cat <<E\n" * 3000 + "npx eslint .\n", "a.py": f'aws = "{AWS}"\n',
                            "package.json": '{"scripts": {"x": "npx foo"}, "n": ' + "[" * 100000 + "]" * 100000 + "}\n",
                            "Dockerfile": "FROM n\nRUN " + "[" * 100000 + "\n"})
        code, out, err = self.scan(base, head, "--no-header")
        self.assertEqual(code, 0, err)
        self.assertNotIn("could not run", out + err)
        self.assertIn("[secrets/credential-pattern] a.py:1", out)
        self.assertIn("[supply-chain/unpinned-run-once] ci.sh:3001: npx runs eslint with no version", out)

    def test_a_file_over_the_cap_or_past_the_total_is_left_out(self):
        from guard_checks.gitchange import head_files
        head = self.commit({"package-lock.json": self.LOCK, "web/package.json": '{"a": "1"}\n', "a.py": "x\n"})
        names = {"package-lock.json", "package.json"}
        self.assertEqual(sorted(path for path, _ in head_files(self.repo, head, names, 1000, 1000)[0]),
                         ["package-lock.json", "web/package.json"])
        self.assertEqual([path for path, _ in head_files(self.repo, head, names, 20, 1000)[0]], ["web/package.json"])
        self.assertEqual(head_files(self.repo, head, names, 20, 1000)[1], [("package-lock.json", "too-large")])
        self.assertEqual(len(head_files(self.repo, head, names, 1000, len(self.LOCK))[0]), 1)
        self.assertEqual(head_files(self.repo, head, names, 1000, len(self.LOCK))[1],
                         [("web/package.json", "past-the-total")])

    def test_a_head_read_that_fails_costs_only_the_lockfile_pass_and_says_so(self):
        base = self.commit({"sub/deep/a.txt": "x\n", "package-lock.json": self.LOCK})
        head = self.commit({"ci.sh": "npx eslint .\n", "a.py": f'aws = "{AWS}"\n'})
        tree = self.git("rev-parse", f"{head}:sub/deep")
        os.remove(os.path.join(self.repo, ".git", "objects", tree[:2], tree[2:]))  # an unchanged subtree is lost
        code, out, err = self.scan(base, head, "--no-header")
        self.assertEqual(code, 0, err)
        self.assertIn("[secrets/credential-pattern] a.py:1", out)
        self.assertIn("[supply-chain/unpinned-run-once] ci.sh:1: npx runs eslint with no version", out)
        self.assertEqual([line for line in err.splitlines() if line.startswith("note:")][0][:80],
                         "note: [supply-chain/unpinned-run-once] lockfiles at head not read (git ls-tree: ")

    def test_a_head_file_not_read_is_named_on_stderr(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"ci.sh": "npx eslint .\n"})
        with unittest.mock.patch.object(guard_scan, "head_files", lambda *a: ([], [("package-lock.json", "too-large")])), \
                unittest.mock.patch("sys.stdout", new_callable=__import__("io").StringIO), \
                unittest.mock.patch("sys.stderr", new_callable=__import__("io").StringIO) as err:
            code = guard_scan.command_scan(guard_scan.build_parser().parse_args(
                ["scan", "--repo", self.repo, "--base", base, "--head", head, "--packs", ",".join(INDEX)]))
        self.assertEqual(code, 0)
        self.assertIn("note: [supply-chain/unpinned-run-once] package-lock.json at head not read (too-large)",
                      err.getvalue())
