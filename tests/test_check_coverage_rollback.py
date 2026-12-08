"""check_coverage.py --stage plan against a task flagged data or migration, with and without a Rollback line."""
import tempfile
import unittest

from helpers import write
from test_check_coverage import PLAN, SPEC, TASKS, cover

DATA = TASKS.replace("data or migration [no]", "data or migration [yes]").replace(
    "→ [small]\n- Risk: normal · Checks: none", "→ [full]\n- Risk: high · Checks: data")


class RollbackLine(unittest.TestCase):
    """A task flagged data or migration says how it is undone; a plain task is left alone."""

    def check(self, tasks):
        """Return (exit code, output) of the plan-stage check on a plan with the given Tasks section."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "spec.md", SPEC)
        write(folder.name, "plan.md", PLAN + tasks)
        code, out, err = cover(folder.name, "--stage", "plan")
        return code, out + err

    def test_a_plain_task_with_no_rollback_line_passes(self):
        code, out = self.check(TASKS)
        self.assertEqual(code, 0, out)

    def test_a_data_task_with_no_rollback_line_is_a_finding(self):
        code, out = self.check(DATA)
        self.assertEqual(code, 1, out)
        self.assertIn("T01: data or migration is yes, so a 'Rollback:' line must say how it is undone", out)

    def test_a_data_task_with_a_rollback_line_passes(self):
        for line in ("Rollback: restore the table from the dump taken before the migration",
                     "Rollback: none: the column is new and nothing reads it yet"):
            code, out = self.check(DATA + line + "\n")
            self.assertEqual(code, 0, (line, out))
            self.assertIn("plan tasks: ok", out)

    def test_a_rollback_line_after_a_dot_on_the_risk_line_counts(self):
        code, out = self.check(DATA.replace("Checks: data", "Checks: data · Rollback: drop the new table"))
        self.assertEqual(code, 0, out)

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
        code, out = self.check(DATA)
        self.assertEqual(code, 1, out)
        self.assertEqual(out.count("- T01:"), 1, out)


if __name__ == "__main__":
    unittest.main()
