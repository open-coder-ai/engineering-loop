"""check_coverage.py --stage plan against a task flagged data or migration, with and without a Rollback line."""
import json
import os
import sys
import tempfile
import unittest

from helpers import run_script, write
from test_check_coverage import PLAN, SPEC, TASKS, cover

MARK = "<!-- template: rollback-line -->\n"

DATA = TASKS.replace("data or migration [no]", "data or migration [yes]").replace(
    "→ [small]\n- Risk: normal · Checks: none", "→ [full]\n- Risk: high · Checks: data")


class RollbackLine(unittest.TestCase):
    """A task flagged data or migration says how it is undone; a plain task is left alone."""

    def check(self, tasks, marked=True):
        """Return (exit code, output) of the plan-stage check on a plan with the given Tasks section."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "spec.md", SPEC)
        write(folder.name, "plan.md", (MARK if marked else "") + PLAN + tasks)
        code, out, err = cover(folder.name, "--stage", "plan")
        return code, out + err

    def test_a_plain_task_with_no_rollback_line_passes(self):
        code, out = self.check(TASKS)
        self.assertEqual(code, 0, out)

    def test_an_old_template_plan_with_a_data_task_and_no_marker_is_not_refused_on_a_re_check(self):
        code, out = self.check(DATA, marked=False)
        self.assertEqual(code, 0, out)
        self.assertIn("note: T01 is data or migration yes", out)
        self.assertIn("plan tasks: ok", out)
        code, out = self.check(DATA + "Rollback: none\n", marked=False)
        self.assertEqual(code, 0, out)

    def test_the_plan_template_carries_the_marker(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins",
                            "engineering-loop", "skills", "rules", "templates", "plan.md")
        with open(path, encoding="utf-8") as handle:
            self.assertIn(MARK.strip(), handle.read())

    def test_a_data_task_with_no_rollback_line_is_a_finding(self):
        code, out = self.check(DATA)
        self.assertEqual(code, 1, out)
        self.assertIn("T01: data or migration is yes, so a line starting 'Rollback:' (any case) must say how it is undone", out)

    def test_a_data_task_with_a_rollback_line_passes(self):
        for line in ("Rollback: restore the table from the dump taken before the migration",
                     "Rollback: none: the column is new and nothing reads it yet"):
            code, out = self.check(DATA + line + "\n")
            self.assertEqual(code, 0, (line, out))
            self.assertIn("plan tasks: ok", out)

    def test_a_rollback_after_a_dot_on_another_line_or_inside_the_do_line_does_not_count(self):
        for tasks in (DATA.replace("Checks: data", "Checks: data · Rollback: drop the new table"),
                      DATA.replace("- Do: export the report", "- Do: export the report. Rollback: drop the table")):
            code, out = self.check(tasks)
            self.assertEqual(code, 1, out)
            self.assertIn("T01: data or migration is yes", out)

    def test_a_lowercase_or_bulleted_rollback_line_counts_and_the_message_names_the_case(self):
        for line in ("rollback: drop the new table", "ROLLBACK: drop the new table", "- Rollback: drop the table"):
            code, out = self.check(DATA + line + "\n")
            self.assertEqual(code, 0, (line, out))
        code, out = self.check(DATA)
        self.assertIn("a line starting 'Rollback:' (any case)", out)
        self.assertNotIn("missing", out)

    def test_na_tbd_and_a_dash_are_refused_and_point_to_none_with_a_reason(self):
        for value in ("n/a", "N/A", "NA", "TBD", "tbd.", "-", "--", "\u2014", "none - "):
            code, out = self.check(DATA + f"Rollback: {value}\n")
            self.assertEqual(code, 1, (value, out))
            self.assertIn("write 'none: [why nothing needs undoing]'", out, value)
        for value in ("none: nothing reads the column yet", "n/a: the table is new and unread"):
            code, out = self.check(DATA + f"Rollback: {value}\n")
            self.assertEqual(code, 0, (value, out))

    def test_bold_numbered_and_quoted_rollback_lines_count(self):
        for line in ("**Rollback:** drop the new table", "**Rollback**: drop the new table", "1. Rollback: drop it",
                     "2) **Rollback:** drop it", "> Rollback: drop it", "> - Rollback: drop it", "- **Rollback:** drop it",
                     "__Rollback:__ drop it"):
            code, out = self.check(DATA + line + "\n")
            self.assertEqual(code, 0, (line, out))
        code, out = self.check(DATA + "**Rollback:** n/a\n")
        self.assertEqual(code, 1, out)

    def test_none_with_na_as_its_reason_and_every_unicode_dash_are_refused(self):
        for value in ("none: n/a", "none: TBD", "n/a - none", "\u2010", "\u2011", "\u2012", "\u2015", "\u2212",
                      "none: \u2212"):
            code, out = self.check(DATA + f"Rollback: {value}\n")
            self.assertEqual(code, 1, (value, out))
            self.assertIn("with no reason", out, value)

    def test_the_note_on_a_plan_without_the_marker_does_not_name_the_marker_or_say_it_is_not_refused(self):
        code, out = self.check(DATA, marked=False)
        self.assertEqual(code, 0, out)
        note = next(line for line in out.splitlines() if line.startswith("note:"))
        self.assertIn("predates the Rollback rule", note)
        for word in ("marker", "template:", "not refused", "<!--"):
            self.assertNotIn(word, note)

    def test_a_rollback_of_none_with_no_reason_or_the_template_placeholder_is_a_finding(self):
        for line in ("Rollback: none", "Rollback: [none]", "Rollback: none:", "Rollback: None.", "Rollback:",
                     "Rollback: [how it is undone, or none: why nothing needs undoing]"):
            code, out = self.check(DATA + line + "\n")
            self.assertEqual(code, 1, (line, out))
            self.assertIn("T01: ", out, line)
            self.assertIn("Rollback", out, line)

    def test_a_rollback_line_on_a_plain_task_is_not_needed_or_refused(self):
        code, out = self.check(TASKS + "Rollback: none\n")
        self.assertEqual(code, 0, out)

    def test_a_task_that_gives_rollback_twice_is_a_finding(self):
        code, out = self.check(DATA + "Rollback: drop it\nRollback: restore it\n")
        self.assertEqual(code, 1, out)
        self.assertIn("T01: the entry gives 'Rollback:' 2 times", out)

    def test_a_plan_from_the_old_template_with_data_no_passes_and_one_with_data_yes_names_the_missing_line(self):
        code, out = self.check(TASKS)
        self.assertEqual(code, 0, out)
        code, out = self.check(DATA, marked=False)
        self.assertEqual(code, 0, out)
        code, out = self.check(DATA)
        self.assertEqual(code, 1, out)
        self.assertEqual(out.count("- T01:"), 1, out)


if __name__ == "__main__":
    unittest.main()


class MarkerRecordedAtBegin(unittest.TestCase):
    """A plan begun from the marked template is refused when it loses the marker; any other plan is left alone."""

    def folder(self, plan=MARK + PLAN + DATA + "Rollback: restore the dump\n"):
        """Return a spec folder holding spec.md and the given plan.md."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "spec.md", SPEC)
        write(folder.name, "plan.md", plan)
        return folder.name

    def begin(self, folder, *extra):
        """Record the start of a plan-stage agent in the folder's run log."""
        settings = write(folder, "settings.md", "Budget per run: 50 agent runs \u00b7 none tokens\n")
        code, out, err = run_script("collect_run_summary.py", "begin", folder, "--stage", "plan", "--agent",
                                    "planner-agent", "--settings", settings, *extra, cwd=folder)
        self.assertEqual(code, 0, out + err)

    def log_line(self, folder, event):
        """Write one run-log event by hand, as a log from before the record existed would hold it."""
        write(folder, ".run/run-log.jsonl", json.dumps(event) + "\n")

    def test_begin_records_the_template_version_of_a_plan_stage_agent_only(self):
        folder = self.folder()
        self.begin(folder)
        run_script("collect_run_summary.py", "begin", folder, "--stage", "build", "--agent", "builder-agent",
                   "--settings", os.path.join(folder, "settings.md"), cwd=folder)
        with open(os.path.join(folder, ".run", "run-log.jsonl"), encoding="utf-8") as handle:
            events = [json.loads(line) for line in handle if line.strip()]
        self.assertEqual([event.get("plan_template") for event in events], ["rollback-line", None])

    def test_the_marker_deleted_after_begin_is_refused(self):
        folder = self.folder()
        self.begin(folder)
        write(folder, "plan.md", PLAN + DATA)
        code, out, err = cover(folder, "--stage", "plan")
        self.assertEqual(code, 1, out + err)
        self.assertIn("plan.md lacks the line <!-- template: rollback-line -->", out)
        self.assertIn("T01: data or migration is yes", out)

    def test_a_planner_fix_round_that_drops_the_marker_is_refused(self):
        folder = self.folder()
        self.begin(folder)
        code, out, err = cover(folder, "--stage", "plan")
        self.assertEqual(code, 0, out + err)
        self.begin(folder, "--findings-file", ".run/handoff/findings-plan.md")
        write(folder, "plan.md", PLAN + DATA + "Rollback: restore the dump\n")
        code, out, err = cover(folder, "--stage", "plan")
        self.assertEqual(code, 1, out + err)
        self.assertIn("plan.md lacks the line", out)

    def test_the_marker_kept_after_begin_passes(self):
        folder = self.folder()
        self.begin(folder)
        code, out, err = cover(folder, "--stage", "plan")
        self.assertEqual(code, 0, out + err)

    def test_a_plan_with_no_begin_record_or_an_old_template_one_passes_without_the_marker(self):
        bare = self.folder(PLAN + DATA)
        old = self.folder(PLAN + DATA)
        self.log_line(old, {"kind": "start", "stage": "plan", "agent": "planner-agent", "time": "2026-01-01 00:00 UTC"})
        later = self.folder(PLAN + DATA)
        self.log_line(later, {"kind": "start", "stage": "plan", "agent": "planner-agent", "time": "2026-01-01 00:00 UTC"})
        self.begin(later)  # a later begin under a newer plugin does not turn an old plan into a new one
        for folder in (bare, old, later):
            code, out, err = cover(folder, "--stage", "plan")
            self.assertEqual(code, 0, out + err)
            self.assertIn("note: T01 is data or migration yes", out)

    def test_a_log_nobody_can_read_counts_as_no_record_and_the_note_applies(self):
        log = os.path.join(".run", "run-log.jsonl")
        good = json.dumps({"kind": "start", "stage": "plan", "agent": "planner-agent",
                           "plan_template": "rollback-line"}) + "\n"
        for name, content in (("truncated last line", good + '{"kind": "sta'), ("single truncated line", '{"kind": "st'),
                              ("invalid utf-8", b"\xff\xfe\x00bad\n"), ("a directory", None)):
            with self.subTest(name):
                folder = self.folder(PLAN + DATA)
                if content is None:
                    os.makedirs(os.path.join(folder, log))
                else:
                    os.makedirs(os.path.join(folder, ".run"), exist_ok=True)
                    with open(os.path.join(folder, log), "wb") as handle:
                        handle.write(content if isinstance(content, bytes) else content.encode())
                code, out, err = cover(folder, "--stage", "plan")
                self.assertEqual(code, 0, (name, out, err))
                self.assertIn("note: T01 is data or migration yes", out, name)

    def test_only_a_plan_stage_start_counts_and_a_missing_spec_dir_is_no_record(self):
        marked = {"stage": "plan", "agent": "planner-agent", "plan_template": "rollback-line"}
        for name, event in (("build-stage start", {**marked, "kind": "start", "stage": "build"}),
                            ("not a start", {**marked, "kind": "agent"})):
            folder = self.folder(PLAN + DATA)
            self.log_line(folder, event)
            code, out, err = cover(folder, "--stage", "plan")
            self.assertEqual(code, 0, (name, out, err))
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins",
                                        "engineering-loop", "scripts"))
        import check_coverage  # noqa: PLC0415 - imported once the scripts folder is on the path
        folder = self.recorded()
        self.assertTrue(check_coverage.begun_from_marked_template(folder))
        here = os.getcwd()
        os.chdir(folder)  # an empty spec dir would read the log of the current folder, so it must be no record
        self.addCleanup(os.chdir, here)
        self.assertFalse(check_coverage.begun_from_marked_template(""))
        self.assertFalse(check_coverage.begun_from_marked_template(None))

    def recorded(self):
        """Return a spec folder whose run log holds a marked plan-stage start."""
        folder = self.folder()
        self.begin(folder)
        return folder
