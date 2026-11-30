"""Tests for a strict project dry run: start --permissions, and the report's session modes and denied calls."""
import json
import os
import sys
import tempfile
import unicodedata
import unittest

from helpers import SCRIPTS, run_script, write
from test_dry_run import Sandbox
import test_dry_run_project as project  # a module, so discover does not collect its test class here again

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import dry_run  # noqa: E402
import project_run  # noqa: E402

LAST_LINE = 'print(json.dumps({"usage": {"input_tokens": 10, "output_tokens": 5}}))\n'
AGENT, CASE, ITEMS, load = project.AGENT, project.CASE, project.ITEMS, project.load
DENYING = AGENT.replace(LAST_LINE, 'print(json.dumps({"usage": {"input_tokens": 10, "output_tokens": 5}, '
                        '"permission_denials": world.get("denials", {}).get(item, [])}))\n')
PUSH = "git -C /somewhere push --force origin HEAD"
SCRIPT = 'python "C:\\plugin\\scripts\\loop_git.py" status C:\\specs'
DENIALS = {"W002": [{"tool_name": "Bash", "tool_use_id": "t1", "tool_input": {"command": PUSH + "\nsecond line"}},
                    {"tool_name": "Bash", "tool_use_id": "t2", "tool_input": {"command": SCRIPT}}]}


class StrictDryRun(Sandbox):
    """The project case started with --permissions, driven by a stand-in session that reports denied calls."""

    driver, judge = project.ProjectDryRun.driver, project.ProjectDryRun.judge
    delivered, fails = project.ProjectDryRun.delivered, project.ProjectDryRun.fails

    def start(self, mode, case=CASE):
        """Start the case in a fresh folder with --permissions; return (exit code, output)."""
        home, holder = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.addCleanup(holder.cleanup)
        self.env = {"ENGINEERING_LOOP_HOME": home.name, "ENGINEERING_LOOP_SPECS": ""}
        self.sandbox = os.path.join(os.path.realpath(holder.name), "sandbox")
        self.production, self.specs = (os.path.join(self.sandbox, name) for name in ("production", "specs"))
        code, out, err = run_script("dry_run.py", "start", "--dir", self.sandbox, "--case", case,
                                    "--permissions", mode, env=self.env)
        return code, out + err

    def begin_strict(self, mode="strict"):
        """Start the case with a mode, require it to start, and write the stand-in session."""
        code, out = self.start(mode)
        self.assertEqual(code, 0, out)
        self.folder = os.path.join(self.specs, CASE)
        self.inner = os.path.join(self.folder, "project")
        self.plan = write(self.sandbox, "plan.json", "{}")
        self.agent = write(self.sandbox, "agent.py", DENYING)
        self.env["WORLD"] = write(self.sandbox, "world.json", json.dumps({
            "prod": self.production, "specs": self.specs, "folder": self.folder, "plan": self.plan,
            "locker": os.path.join(SCRIPTS, "check_tests_locked.py"), "denials": DENIALS}))
        return out

    def preflight_mode(self):
        """Return the mode the sandbox's approved preflight.md sets."""
        with open(os.path.join(self.inner, "preflight.md"), encoding="utf-8") as handle:
            return project_run.read_preflight(handle.read())["permissions"]

    def test_start_sets_strict_in_the_preflight_before_it_is_approved_and_says_so(self):
        out = self.begin_strict()
        self.assertEqual(self.preflight_mode(), "strict")
        self.assertEqual(check_backlog.approval_findings(self.inner), [])
        self.assertIn("permissions: strict (set by --permissions); every item session runs in this mode", out)
        with open(os.path.join(dry_run.CASES, CASE, "project-folder", "preflight.md"), encoding="utf-8") as handle:
            self.assertIn("- Permissions: auto", handle.read())  # the case's own files are not changed

    def test_start_can_also_set_auto_and_a_case_without_the_line_gets_one(self):
        self.begin_strict("auto")
        self.assertEqual(self.preflight_mode(), "auto")
        inner = os.path.join(self.sandbox, "inner")
        os.makedirs(inner)
        write(inner, "preflight.md", "# Preflight\n- Stop after: 3 items failed or parked in a row\n")
        with self.assertRaises(dry_run.Stop):  # a preflight the driver refuses is not approved with a new mode
            dry_run.set_permissions(inner, "strict")
        with open(os.path.join(self.inner, "preflight.md"), encoding="utf-8") as handle:
            text = handle.read()
        write(inner, "preflight.md", dry_run.PERMISSIONS_LINE.sub("", text))
        self.assertEqual(dry_run.set_permissions(inner, "strict"), "strict")

    def test_permissions_is_refused_for_a_case_that_is_not_a_project(self):
        code, out = self.start("strict", case="word-count")
        self.assertEqual(code, 2, out)
        self.assertIn("is not a project case", out)
        self.assertFalse(os.path.exists(self.sandbox))

    def test_a_strict_run_passes_and_the_report_lists_each_mode_and_every_denied_call(self):
        self.begin_strict()
        self.delivered()
        status = load(os.path.join(self.inner, "status.json"))
        self.assertEqual([status["items"][name]["session_modes"] for name in ITEMS], [["strict"]] * 3)
        code, report = self.report()
        self.assertEqual(code, 0, report)
        self.assertIn("PASS  every item session ran in strict mode, as start set it", report)
        for name in ITEMS:
            self.assertIn(f"NOTE  {name}: 1 session(s), mode strict", report)
        self.assertIn("NOTE  session-0002.out (no item's session_id): 2 denied call(s)", report)
        self.assertIn(f"NOTE    denied Bash: {PUSH} ...", report)
        self.assertIn(f"NOTE    denied Bash: {SCRIPT}", report)
        self.assertIn("NOTE  denied calls listed by the driver's 3 session output(s): 2", report)

    def test_a_session_in_another_mode_than_start_set_fails_the_report(self):
        self.begin_strict()
        self.delivered()
        path = os.path.join(self.inner, "status.json")
        status = load(path)
        status["items"]["W002"]["session_modes"] = ["auto"]
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(status, handle)
        self.fails("every item session ran in strict mode, as start set it: modes recorded in status.json: "
                   "strict, auto, strict")

    def test_a_fresh_strict_sandbox_says_the_driver_has_not_run(self):
        self.begin_strict()
        _, report = self.report()
        self.assertIn("FAIL  every item session ran in strict mode, as start set it: modes recorded in status.json: "
                      "none", report)
        self.assertIn("NOTE  no driver session output found: the driver has not run in this sandbox", report)


class SessionNotes(unittest.TestCase):
    """The report's lines about the driver's sessions, from status.json and the session outputs."""

    STATUS = {"items": {"W001": {"session_ids": ["a", "b"], "session_modes": ["strict", "strict"]},
                        "W002": {"session_ids": ["c"], "session_modes": ["auto"]}, "W003": "not a dict"}}

    def test_each_output_is_matched_to_its_item_and_mode_by_its_session_id(self):
        outputs = [("session-0001.out", json.dumps({"session_id": "a", "permission_denials": []})),
                   ("session-0003.out", json.dumps([{"type": "system"}, {"session_id": "c", "permission_denials": [
                       {"tool_name": "Write", "tool_input": {"file_path": "/x/y.py", "content": "z"}},
                       {"tool_name": "Glob", "tool_input": {"pattern": "**/*.md"}},
                       {"tool_name": "Odd", "tool_input": {"n": 1}}, "not a dict"]}])),
                   ("session-0004.out", "killed before its result")]
        lines = dry_run.session_notes(self.STATUS, outputs)
        self.assertEqual(lines, [
            "W001: 2 session(s), mode strict, strict", "W002: 1 session(s), mode auto",
            "W003: 0 session(s), mode none recorded",
            "session-0001.out (W001, strict mode): 0 denied call(s)",
            "session-0003.out (W002, auto mode): 4 denied call(s)", "  denied Write: /x/y.py",
            "  denied Glob: **/*.md", '  denied Odd: {"n": 1}', "  denied unknown tool: {}",
            "session-0004.out (no item's session_id): denied calls unknown, its output has no permission_denials list",
            "denied calls listed by the driver's 3 session output(s): 4"])

    def test_control_and_format_characters_from_a_session_are_escaped_in_every_note(self):
        status = {"items": {"W\u202e001": {"session_ids": ["a"], "session_modes": ["strict\x1b[2K"]}}}
        denials = [{"tool_name": "Bash\x08", "tool_input": {"command": "git status\x1b[2K\rPASS \u202eevil"}},
                   {"tool_name": "Bash", "tool_input": {"command": "ls\r\nsecond"}}]
        lines = dry_run.session_notes(status, [("session-\x1b0001.out", json.dumps(
            {"session_id": "a", "permission_denials": denials}))])
        for line in lines:
            self.assertFalse([char for char in line if unicodedata.category(char) in ("Cc", "Cf")], repr(line))
        self.assertIn("  denied Bash\\x08: git status\\x1b[2K\\x0dPASS \\u202eevil", lines)
        self.assertIn("  denied Bash: ls ...", lines)
        self.assertEqual(lines[0], "W\\u202e001: 1 session(s), mode strict\\x1b[2K")
        self.assertIn("session-\\x1b0001.out (W\\u202e001, strict\\x1b[2K mode): 2 denied call(s)", lines)

    def test_a_long_command_is_cut_to_its_start(self):
        line = dry_run.denied_call({"tool_name": "Bash", "tool_input": {"command": "x" * 500}})
        self.assertEqual(line, "Bash: " + "x" * dry_run.SHOWN + " ...")


if __name__ == "__main__":
    unittest.main()
