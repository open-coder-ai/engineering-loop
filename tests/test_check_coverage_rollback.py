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

    def test_a_data_task_with_no_rollback_line_passes_today(self):
        code, out = self.check(DATA)
        self.assertEqual(code, 0, out)
        self.assertIn("plan tasks: ok", out)


if __name__ == "__main__":
    unittest.main()
