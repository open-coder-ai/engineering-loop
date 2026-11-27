"""Tests for project_guard.py: the preflight lines, how the scan is called, each way it fails to run, and the records."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from guard_fixtures import AWS, INDEX, TEST_URL, GitCase
from helpers import SCRIPTS
from test_project_run import preflight

sys.path.insert(0, SCRIPTS)
import project_guard  # noqa: E402
import project_guard_run  # noqa: E402
import project_run  # noqa: E402

TEMPLATE = os.path.join(os.path.dirname(SCRIPTS), "skills", "rules", "templates", "project-preflight.md")


class Settings(unittest.TestCase):
    """`Guard scan: report | enforce | off` and `Guard scan required: yes | no`, read from the approved preflight."""

    def test_the_defaults_are_report_and_not_required(self):
        self.assertEqual(project_guard.read_settings(preflight()), ("report", False))
        found = project_run.read_preflight(preflight())
        self.assertEqual((found["guard_scan"], found["guard_scan_required"]), ("report", False))

    def test_each_mode_and_required_parse(self):
        for value in ("report", "[enforce]", "Enforce", "`off`"):
            self.assertEqual(project_guard.read_settings(preflight(**{"Guard scan": value}))[0],
                             value.strip("[]`").lower())
        self.assertEqual(project_guard.read_settings(preflight(**{"Guard scan required": "[yes]"})), ("report", True))
        self.assertEqual(project_guard.read_settings(preflight(**{"Guard scan": "enforce", "Guard scan required": "no"})),
                         ("enforce", False))

    def test_an_unknown_value_is_a_preflight_error_naming_it(self):
        for bad in ("on", "enforced", "", "strict", "report enforce", "[n]"):
            with self.assertRaises(project_run.Refused, msg=bad) as caught:
                project_run.read_preflight(preflight(**{"Guard scan": bad}))
            self.assertIn("Guard scan:", str(caught.exception))
        for bad in ("maybe", "", "yes no"):
            with self.assertRaises(project_run.Refused, msg=bad) as caught:
                project_run.read_preflight(preflight(**{"Guard scan required": bad}))
            self.assertIn("Guard scan required:", str(caught.exception))

    def test_off_and_required_contradict_and_two_scan_lines_are_refused(self):
        with self.assertRaises(project_run.Refused):
            project_run.read_preflight(preflight(**{"Guard scan": "off", "Guard scan required": "yes"}))
        with self.assertRaises(project_run.Refused):
            project_run.read_preflight(preflight() + "- Guard scan: report\n- Guard scan: enforce\n")

    def test_no_key_is_a_prefix_of_another_and_the_older_guardrails_line_is_a_different_key(self):
        only_required = preflight(**{"Guard scan required": "yes"})
        self.assertEqual(project_guard.values(only_required, "Guard scan"), [], "required is not the mode line")
        both = preflight(**{"Guard scan": "enforce", "Guard scan required": "yes"})
        self.assertEqual((project_guard.values(both, "Guard scan"), project_guard.values(both, "Guard scan required")),
                         (["enforce"], ["yes"]))
        for old in ("report", "enforce", "off", "repo · Policies: scan-secrets", "none · Policies: none", "wild"):
            text = preflight(Guardrails=old)
            self.assertEqual(project_guard.read_settings(text), ("report", False), old)
            self.assertEqual(project_guard.values(text, "Guardrails")[0].split(" ")[0], old.split(" ")[0])
        mixed = preflight(Guardrails="repo · Policies: x") + "- Guard scan: enforce\n"
        self.assertEqual(project_guard.read_settings(mixed)[0], "enforce")
        self.assertNotIn("enforce", project_guard.values(mixed, "Guardrails"))

    def test_the_preflight_check_reads_guardrails_as_before_whatever_the_scan_line_says(self):
        import preflight as checks
        where = tempfile.gettempdir()
        for scan in ("report", "enforce", "off"):
            ctx = {"pre": preflight(Guardrails="none · Policies: none") + f"- Guard scan: {scan}\n", "root": where,
                   "folder": where}
            self.assertEqual(checks.check_guardrails(ctx)[0], "SKIP", scan)
        ctx = {"pre": preflight(Guardrails="repo · Policies: scan-secrets") + "- Guard scan: report\n", "root": where,
               "folder": where}
        self.assertEqual(checks.check_guardrails(ctx)[0], "FAIL", "repo still asks for a chock.lock")

    def test_the_template_documents_both_lines_once_and_they_parse(self):
        with open(TEMPLATE, encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual((text.count("- Guard scan: [report]"), text.count("- Guard scan required:")), (1, 1))
        self.assertEqual(project_guard.read_settings(text), ("report", False))


class Called(GitCase):
    """How the scan is started, and what the driver reads from it."""

    def put(self, files):
        """Return (base, head) around a commit of files."""
        base = self.git("rev-parse", "HEAD")
        return base, self.commit(files, "change")

    def test_the_scan_is_the_plugins_own_pinned_and_run_in_a_scrubbed_environment(self):
        base, head = self.put({"a.py": "x = 1\n"})
        real = project_guard_run.subprocess.run
        with mock.patch.dict(os.environ, {"GIT_DIR": "/nowhere", "PYTHONPATH": "/nowhere", "KEEP": "1"}), \
                mock.patch.object(project_guard_run.subprocess, "run", wraps=real) as run:
            record = project_guard.scan(self.repo, base, head)
        argv, options = run.call_args.args[0], run.call_args.kwargs
        self.assertEqual(record["outcome"], "pass", record)
        self.assertEqual(argv[argv.index("-E") + 1:argv.index("-E") + 3], ["-s", os.path.join(SCRIPTS, "guard_scan.py")])
        self.assertNotIn("--index", argv)
        self.assertIn("--no-header", argv)
        with open(project_guard_run.INDEX, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        self.assertEqual(argv[argv.index("--expect-index-sha256") + 1], digest)
        self.assertEqual(record["index_sha256"], digest)
        self.assertLessEqual(options["timeout"], project_guard_run.SCAN_SECONDS)
        self.assertEqual((options["cwd"], options["stdin"]), (SCRIPTS, project_guard_run.subprocess.DEVNULL))
        self.assertEqual(options["env"].get("KEEP"), "1")
        self.assertFalse([name for name in options["env"] if name.startswith(("GIT_", "PYTHON"))])
        with open(project_guard_run.MANIFEST, encoding="utf-8") as handle:
            self.assertEqual(record["plugin_version"], json.load(handle)["version"])

    def test_a_secret_is_listed_with_its_place_and_counted(self):
        base, head = self.put({"app.py": f'aws = "{AWS}"\n'})
        record = project_guard.scan(self.repo, base, head)
        self.assertEqual((record["outcome"], record["counts"]["error"]), ("fail", 1))
        self.assertEqual([(item["rule_id"], item["file"], item["line"]) for item in record["findings"]],
                         [("secrets/credential-pattern", "app.py", 1)])
        self.assertEqual(record["packs"], [{"id": name, "outcome": "fail"} for name in INDEX])
        shown = project_guard.lines({**record, "mode": "report", "required": False})
        self.assertIn("- would block in enforce mode: [secrets/credential-pattern] app.py:1 (commit ", shown[1])
        self.assertTrue(shown[0].startswith(f"guard scan: report, fail; packs {next(iter(INDEX))} fail; commits scanned 1; plugin "), shown[0])
        self.assertIn(f"index sha256 {record['index_sha256'][:12]};", shown[0])

    def test_every_fixture_marker_used_is_listed_for_the_person_who_merges(self):
        base, head = self.put({"tests/test_a.py": f"URL = {TEST_URL}  # guard-scan: fixture\n"})
        record = project_guard.scan(self.repo, base, head)
        self.assertEqual([(m["file"], m["line"]) for m in record["fixture_markers"]], [("tests/test_a.py", 1)])
        self.assertEqual(record["outcome"], "pass")
        shown = project_guard.lines({**record, "mode": "report", "required": False})
        self.assertTrue(any(line.startswith("- fixture marker used: tests/test_a.py:1 (commit ") for line in shown), shown)
        self.assertTrue(shown[-1].endswith("(the merge is its approval)"), shown)
        self.assertIn("approval for every fixture marker", project_guard.INTRO)

    def test_a_file_the_scan_could_not_read_is_listed(self):
        base, head = self.put({"big.bin": b"x" * 10})
        found = {"guardrails": "ran", "packs": [{"id": "p", "mode": "report", "outcome": "pass"}], "results": [],
                 "unscanned": ["big.bin"]}
        with mock.patch.object(project_guard_run, "call", return_value=(found, None)):
            record = project_guard.scan(self.repo, base, head)
        self.assertEqual(record["not_scanned"], ["big.bin"])
        self.assertIn("files not scanned 1", project_guard.lines({**record, "mode": "report", "required": False})[0])

    def test_a_secret_added_in_one_commit_and_removed_in_the_next_is_still_found_with_its_commit(self):
        base = self.git("rev-parse", "HEAD")
        added = self.commit({"app.py": f'aws = "{AWS}"\n'}, "add")
        self.commit({"app.py": "aws = None\n"}, "remove")
        head = self.commit({"README.txt": "later\n"}, "unrelated")
        record = project_guard.scan(self.repo, base, head)
        self.assertEqual((record["outcome"], record["commits"], record["counts"]["error"]), ("fail", 3, 1))
        self.assertEqual([(item["file"], item["commit"]) for item in record["findings"]], [("app.py", added[:12])])
        self.assertIn(f"(commit {added[:12]})", project_guard.lines({**record, "mode": "enforce", "required": False})[1])
        clean = project_guard.scan(self.repo, base, base)
        self.assertEqual((clean["outcome"], clean["findings"]), ("skipped", []))

    def test_the_same_finding_in_two_commits_is_listed_once_under_the_first(self):
        base = self.git("rev-parse", "HEAD")
        first = self.commit({"app.py": f'aws = "{AWS}"\n'}, "add")
        head = self.commit({"app.py": f'aws = "{AWS}"\n\n'}, "touch")
        record = project_guard.scan(self.repo, base, head)
        self.assertEqual([item["commit"] for item in record["findings"]], [first[:12]])

    def test_a_lockfile_edited_after_its_manifest_in_another_commit_is_not_a_finding(self):
        base = self.git("rev-parse", "HEAD")
        self.commit({"package.json": '{"name": "a", "dependencies": {"b": "1.0.0"}}\n'}, "manifest")
        head = self.commit({"package-lock.json": "{}\n"}, "lock")
        record = project_guard.scan(self.repo, base, head)
        self.assertEqual(record["counts"]["error"], 0, record)

    def test_more_commits_than_the_limit_is_not_run_and_the_reason_says_why(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.py": "x = 1\n"}, "one")
        head = self.commit({"a.py": "x = 2\n"}, "two")
        with mock.patch.object(project_guard_run, "MAX_COMMITS", 1):
            record = project_guard.scan(self.repo, base, head)
        self.assertEqual(record["outcome"], "not_run")
        self.assertIn("2 commits, more than the 1 the driver scans", record["reason"])


class DidNotRun(GitCase):
    """Every way the scan cannot run ends as a not_run record that says why, and parks only when required."""

    def fake(self, source):
        """Make a stand-in scan script and point the driver at it; return its path."""
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        path = os.path.join(folder, "guard_scan.py")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(source)
        patch = mock.patch.object(project_guard_run, "SCAN", path)
        patch.start()
        self.addCleanup(patch.stop)
        return path

    def cases(self):
        """Return (name, source or None for a missing script, text the reason holds)."""
        return [("timeout", "import time\ntime.sleep(60)\n", "did not finish in 1 seconds"),
                ("exit 2", "import sys\nprint('{\"guardrails\": \"not run\", \"exit\": 2, \"error\": \"stopped\"}')\n"
                 "sys.exit(2)\n", "the scan exited 2: stopped"),
                ("bad json", "print('not json at all')\n", "output the driver cannot read"),
                ("wrong shape", "print('[1, 2]')\n", "output the driver cannot read"),
                ("crash", "raise SystemExit(1)\n", "the scan exited 1"),
                ("missing", None, "guard_scan.py is missing from the plugin")]

    def test_each_failure_is_a_not_run_record_with_its_reason(self):
        base = self.git("rev-parse", "HEAD")
        for name, source, reason in self.cases():
            with self.subTest(name), mock.patch.object(project_guard_run, "SCAN_SECONDS", 1):
                if source is None:
                    self.fake("")
                    os.remove(project_guard_run.SCAN)
                else:
                    self.fake(source)
                record = project_guard.scan(self.repo, base, base)
                self.assertEqual(record["outcome"], "not_run", record)
                self.assertIn(reason, record["reason"])
                for required, went in ((False, "went on without the scan"), (True, "parked")):
                    shown = project_guard.lines({**record, "mode": "report", "required": required})
                    self.assertTrue(shown[0].startswith("guard scan: not run ("), shown)
                    self.assertIn(went, shown[0])
                    self.assertEqual(bool(project_guard.refusal({**record, "mode": "report", "required": required})),
                                     required)

    def test_an_unreadable_pack_index_is_not_run_too(self):
        with mock.patch.object(project_guard_run, "INDEX", os.path.join(self.repo, "no-index.json")):
            record = project_guard.scan(self.repo, "a", "b")
        self.assertEqual(record["outcome"], "not_run")
        self.assertIn("pack index cannot be read", record["reason"])


if __name__ == "__main__":
    unittest.main()
