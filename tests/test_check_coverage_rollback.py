"""check_coverage.py --stage plan against a task flagged data or migration, with and without a Rollback line."""
import os
import tempfile
import unittest

from helpers import write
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
