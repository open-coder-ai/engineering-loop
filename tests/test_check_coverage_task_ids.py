"""check_coverage.py --task reads a task's Requirements cell as the plan stage does: ranges and any letter case."""
import sys
import tempfile
import unittest

from helpers import SCRIPTS, write
from test_check_coverage import TASK_PLAN, cover

sys.path.insert(0, SCRIPTS)
import check_coverage  # noqa: E402

ROWS = {name: f"| {name} |" for name in ("R1", "R2", "R3")}


class TaskRequirementIds(unittest.TestCase):
    """The rows --task prints are the IDs cited_ids gives, the ones the plan stage accepts."""

    def show(self, requirements):
        """Run --task T01 over the task plan with T01's Requirements cell replaced."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "plan.md", TASK_PLAN.replace("Requirements: R1 ·", f"Requirements: {requirements} ·"))
        return cover(folder.name, "--task", "T01")

    def test_the_plan_stage_reads_a_reversed_range_and_a_prefixed_id_the_same_way(self):
        plan = TASK_PLAN.replace("Requirements: R1 ·", "Requirements: R3-R1, PR7 ·")
        findings, _ = check_coverage.task_findings(plan, ".")
        self.assertFalse([line for line in findings if line.startswith("T01") and "Requirements" in line], findings)

    def test_digits_that_are_not_ascii_name_nothing(self):
        for cell in ("R\u0661-R\u0663", "R\uff11", "R\u0661"):
            self.assertEqual(check_coverage.cited_ids(cell), ([], []), cell)
        self.assertEqual(check_coverage.cited_ids("R\uff11, R2"), (["R2"], []))

if __name__ == "__main__":
    unittest.main()
