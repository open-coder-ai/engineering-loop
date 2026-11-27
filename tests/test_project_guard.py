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
import project_run  # noqa: E402
import project_verify  # noqa: E402

TEMPLATE = os.path.join(os.path.dirname(SCRIPTS), "skills", "rules", "templates", "project-preflight.md")


class Settings(unittest.TestCase):
    """`Guardrails: report | enforce | off` and `Guardrails required: yes | no`, read from the approved preflight."""

    def test_the_defaults_are_report_and_not_required(self):
        self.assertEqual(project_guard.read_settings(preflight()), ("report", False))
        found = project_run.read_preflight(preflight())
        self.assertEqual((found["guardrails"], found["guardrails_required"]), ("report", False))

    def test_each_mode_and_required_parse(self):
        for value in ("report", "[enforce]", "Enforce", "`off`"):
            self.assertEqual(project_guard.read_settings(preflight(Guardrails=value))[0], value.strip("[]`").lower())
        self.assertEqual(project_guard.read_settings(preflight(**{"Guardrails required": "[yes]"})), ("report", True))
        self.assertEqual(project_guard.read_settings(preflight(Guardrails="enforce", **{"Guardrails required": "no"})),
                         ("enforce", False))

    def test_an_unknown_value_is_a_preflight_error_naming_it(self):
        for bad in ("on", "enforced", "", "strict", "report enforce", "[n]"):
            with self.assertRaises(project_run.Refused, msg=bad) as caught:
                project_run.read_preflight(preflight(Guardrails=bad))
            self.assertIn("Guardrails", str(caught.exception))
        for bad in ("maybe", "", "yes no"):
            with self.assertRaises(project_run.Refused, msg=bad) as caught:
                project_run.read_preflight(preflight(**{"Guardrails required": bad}))
            self.assertIn("Guardrails required", str(caught.exception))

    def test_off_and_required_contradict_and_two_scan_lines_are_refused(self):
        with self.assertRaises(project_run.Refused):
            project_run.read_preflight(preflight(Guardrails="off", **{"Guardrails required": "yes"}))
        with self.assertRaises(project_run.Refused):
            project_run.read_preflight(preflight() + "- Guardrails: report\n- Guardrails: enforce\n")

    def test_the_older_chock_line_still_reads_as_before_and_does_not_set_a_mode(self):
        for old in ("none · Policies: none", "repo · Policies: scan-secrets", "[repo | agent | none]"):
            text = preflight(Guardrails=old)
            self.assertEqual(project_guard.read_settings(text), ("report", False), old)
        both = preflight(Guardrails="repo · Policies: scan-secrets") + "- Guardrails: enforce\n"
        self.assertEqual(project_guard.read_settings(both)[0], "enforce")
        self.assertTrue(project_guard.legacy_value(both).startswith("repo"))
        self.assertIsNone(project_guard.legacy_value(preflight(Guardrails="report")))

    def test_report_is_not_read_as_the_older_repo_line_by_the_preflight_check(self):
        import preflight as checks
        ctx = {"pre": preflight(Guardrails="report"), "root": tempfile.gettempdir(), "folder": tempfile.gettempdir()}
        self.assertEqual(checks.check_guardrails(ctx)[0], "SKIP")

    def test_the_template_documents_both_lines_once_and_they_parse(self):
        with open(TEMPLATE, encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual((text.count("- Guardrails: [report]"), text.count("- Guardrails required:")), (1, 1))
        self.assertEqual(project_guard.read_settings(text), ("report", False))


class Called(GitCase):
    """How the scan is started, and what the driver reads from it."""

    def put(self, files):
        """Return (base, head) around a commit of files."""
        base = self.git("rev-parse", "HEAD")
        return base, self.commit(files, "change")

    def test_the_scan_is_the_plugins_own_pinned_and_run_in_a_scrubbed_environment(self):
        base, head = self.put({"a.py": "x = 1\n"})
        real = project_guard.subprocess.run
        with mock.patch.dict(os.environ, {"GIT_DIR": "/nowhere", "PYTHONPATH": "/nowhere", "KEEP": "1"}), \
                mock.patch.object(project_guard.subprocess, "run", wraps=real) as run:
            record = project_guard.scan(self.repo, base, head)
        argv, options = run.call_args.args[0], run.call_args.kwargs
        self.assertEqual(record["outcome"], "pass", record)
        self.assertEqual(argv[argv.index("-E") + 1:argv.index("-E") + 3], ["-s", os.path.join(SCRIPTS, "guard_scan.py")])
        self.assertNotIn("--index", argv)
        self.assertIn("--no-header", argv)
        with open(project_guard.INDEX, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        self.assertEqual(argv[argv.index("--expect-index-sha256") + 1], digest)
        self.assertEqual((record["index_sha256"], options["timeout"]), (digest, 120))
        self.assertEqual((options["cwd"], options["stdin"]), (SCRIPTS, project_guard.subprocess.DEVNULL))
        self.assertEqual(options["env"].get("KEEP"), "1")
        self.assertFalse([name for name in options["env"] if name.startswith(("GIT_", "PYTHON"))])
        with open(project_guard.MANIFEST, encoding="utf-8") as handle:
            self.assertEqual(record["plugin_version"], json.load(handle)["version"])

    def test_a_secret_is_listed_with_its_place_and_counted(self):
        base, head = self.put({"app.py": f'aws = "{AWS}"\n'})
        record = project_guard.scan(self.repo, base, head)
        self.assertEqual((record["outcome"], record["counts"]["error"]), ("fail", 1))
        self.assertEqual([(item["rule_id"], item["file"], item["line"]) for item in record["findings"]],
                         [("secrets/credential-pattern", "app.py", 1)])
        self.assertEqual(record["packs"], [{"id": name, "outcome": "fail"} for name in INDEX])
        shown = project_guard.lines({**record, "mode": "report", "required": False})
        self.assertIn("- would block in enforce mode: [secrets/credential-pattern] app.py:1:", shown[1])
        self.assertTrue(shown[0].startswith(f"guardrails: report, fail; packs {next(iter(INDEX))} fail; plugin "), shown[0])
        self.assertIn(f"index sha256 {record['index_sha256'][:12]};", shown[0])

    def test_every_fixture_marker_used_is_listed_for_the_person_who_merges(self):
        base, head = self.put({"tests/test_a.py": f"URL = {TEST_URL}  # guard-scan: fixture\n"})
        record = project_guard.scan(self.repo, base, head)
        self.assertEqual(record["fixture_markers"], [{"file": "tests/test_a.py", "line": 1}])
        self.assertEqual(record["outcome"], "pass")
        shown = project_guard.lines({**record, "mode": "report", "required": False})
        self.assertIn("- fixture marker used: tests/test_a.py:1 (the merge is its approval)", shown)
        self.assertIn("approval for every fixture marker", project_guard.INTRO)

    def test_a_file_the_scan_could_not_read_is_listed(self):
        base, head = self.put({"big.bin": b"x" * 10})
        with mock.patch.object(project_guard.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout=(
                '{"guardrails": "ran", "packs": [{"id": "p", "mode": "report", "outcome": "pass"}], "results": [], '
                '"unscanned": ["big.bin"]}'))
            record = project_guard.scan(self.repo, base, head)
        self.assertEqual(record["not_scanned"], ["big.bin"])
        self.assertIn("files not scanned 1", project_guard.lines({**record, "mode": "report", "required": False})[0])


class DidNotRun(GitCase):
    """Every way the scan cannot run ends as a not_run record that says why, and parks only when required."""

    def fake(self, source):
        """Make a stand-in scan script and point the driver at it; return its path."""
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        path = os.path.join(folder, "guard_scan.py")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(source)
        patch = mock.patch.object(project_guard, "SCAN", path)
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
            with self.subTest(name), mock.patch.object(project_guard, "SCAN_SECONDS", 1):
                if source is None:
                    self.fake("")
                    os.remove(project_guard.SCAN)
                else:
                    self.fake(source)
                record = project_guard.scan(self.repo, base, base)
                self.assertEqual(record["outcome"], "not_run", record)
                self.assertIn(reason, record["reason"])
                for required, went in ((False, "went on without the scan"), (True, "parked")):
                    shown = project_guard.lines({**record, "mode": "report", "required": required})
                    self.assertTrue(shown[0].startswith("guardrails: not run ("), shown)
                    self.assertIn(went, shown[0])
                    self.assertEqual(bool(project_guard.refusal({**record, "mode": "report", "required": required})),
                                     required)

    def test_an_unreadable_pack_index_is_not_run_too(self):
        with mock.patch.object(project_guard, "INDEX", os.path.join(self.repo, "no-index.json")):
            record = project_guard.scan(self.repo, "a", "b")
        self.assertEqual(record["outcome"], "not_run")
        self.assertIn("pack index cannot be read", record["reason"])


class Rendered(unittest.TestCase):
    """status.md and the project record: nothing for a run that has no guardrail keys, the driver's lines otherwise."""

    RECORD = {"mode": "enforce", "required": False, "outcome": "fail", "reason": None, "plugin_version": "9",
              "index_sha256": "ab" * 32, "packs": [{"id": "p", "outcome": "fail"}], "range": "a..b",
              "counts": {"error": 1, "warning": 0, "note": 0}, "fixture_markers": [], "not_scanned": [],
              "findings": [{"rule_id": "r/x", "file": "a\nb|c.py", "line": 3, "message": "bad\n## Every item"}]}

    def test_an_old_status_without_guardrail_keys_renders_and_checks_as_before(self):
        status = {"items": {"W001": {"state": "merged"}}}
        self.assertEqual(project_guard.section_lines(status), [])
        self.assertEqual(project_guard.record_problems("# record\n", status), [])
        self.assertEqual(project_guard.summary_path("/nowhere", {}), None)

    def test_a_finding_cannot_reshape_the_record_and_the_record_must_carry_it(self):
        status = {"items": {"W001": {"state": "parked", "guardrails": self.RECORD}}}
        text = "\n".join(project_guard.section_lines(status))
        self.assertNotIn("\n## Every item", text)
        self.assertIn("- blocking: [r/x] a\\x0ab|c.py:3: bad\\x0a## Every item", text)
        self.assertTrue(project_guard.record_problems("## Guardrails\nnothing\n", status))
        self.assertEqual(project_guard.record_problems(text, status), [])

    def test_off_says_so_in_every_record(self):
        record = {"mode": "off", "required": False, "outcome": "off", "reason": "preflight"}
        self.assertEqual(project_guard.lines(record), ["guardrails: off (preflight)"])

    def test_the_driver_puts_one_block_in_the_run_summary_and_replaces_it_next_time(self):
        with tempfile.TemporaryDirectory() as spec:
            path = os.path.join(spec, "run-summary.md")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("# Run summary 001: x\n\n- Result: merged\n")
            for _ in range(2):
                project_guard.write_summary(spec, self.RECORD)
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            self.assertEqual(text.count("## " + project_guard.HEADING), 1)
            self.assertIn("- Result: merged", text)
            self.assertIn("guardrails: enforce, fail;", text)
            self.assertEqual(project_guard.summary_path(spec, {"guardrails": {}}), None)
            self.assertEqual(project_guard.summary_path(spec, {"guardrails": self.RECORD}), path)

    def test_status_text_and_the_built_record_carry_the_section(self):
        status = {"project": "demo", "branch": "project/demo", "stopped": None, "totals": {"started_at": "t",
                  "sessions": 0, "tokens": None, "agent_runs": 0}, "items": {"W001": {
                      "state": "parked", "spec": None, "commit": None, "agent_runs": 0, "reason": "r",
                      "guardrails": self.RECORD}}}
        self.assertIn("## Guardrails", project_run.render(status))
        self.assertIn("- W001: guardrails: enforce, fail;", project_run.render(status))
        self.assertIn("guardrails", project_verify.project_guard.section_lines(status)[-2])


if __name__ == "__main__":
    unittest.main()
