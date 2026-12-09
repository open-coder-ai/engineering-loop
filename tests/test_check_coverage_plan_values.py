"""check_coverage.py --stage plan passes a valid plan silently."""
import tempfile
import unittest

from helpers import write
from test_check_coverage import PLAN, SPEC, TASKS, cover


class PlanValues(unittest.TestCase):
    """A valid plan has no finding."""

    def folder(self, tasks):
        """Return a spec folder whose plan.md carries the given Tasks section."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "spec.md", SPEC)
        write(folder.name, "plan.md", PLAN + tasks)
        return folder.name

    def test_the_valid_plan_passes_silently(self):
        code, out, err = cover(self.folder(TASKS), "--stage", "plan")
        self.assertEqual((code, err), (0, ""), out)
        self.assertNotIn("- ", out)

if __name__ == "__main__":
    unittest.main()
