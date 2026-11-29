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

    def test_a_range_prints_every_row_it_covers(self):
        for cell in ("R1-R3", "R1–R3", "R1 - 3", "r1-r3", "R1, r2-R3"):
            code, out, err = self.show(cell)
            self.assertEqual((code, err), (0, ""), (cell, out))
            self.assertEqual([row in out for row in ROWS.values()], [True] * 3, (cell, out))
            self.assertNotIn("- missing:", out, cell)
            self.assertEqual(check_coverage.cited_ids(cell), (["R1", "R2", "R3"], []), cell)

    def test_a_range_past_the_table_names_each_missing_row(self):
        code, out, _ = self.show("R2-R4")
        self.assertEqual(code, 1, out)
        self.assertIn("- missing: R4 has no coverage row", out)
        self.assertNotIn("| R1 |", out)
        self.assertEqual([row in out for row in (ROWS["R2"], ROWS["R3"])], [True, True], out)

    def test_a_range_too_wide_to_expand_is_a_finding_not_a_silent_pass(self):
        span = f"R1-R{check_coverage.MAX_RANGE + 1}"
        code, out, _ = self.show(span)
        self.assertEqual(code, 1, out)
        self.assertIn(f"- missing: Requirements names {span}, a range of more than", out)

    def test_a_reversed_range_gives_the_ids_of_the_forward_one(self):
        for cell, ids in (("R3-R1", ["R1", "R2", "R3"]), ("R1, R3-R2", ["R1", "R2", "R3"])):
            self.assertEqual(sorted(check_coverage.cited_ids(cell)[0]), ids, cell)
            code, out, _ = self.show(cell)
            self.assertEqual(code, 0, (cell, out))
            self.assertEqual([row in out for row in ROWS.values()], [True] * 3, (cell, out))
        span = f"R{check_coverage.MAX_RANGE + 1}-R1"
        self.assertEqual(check_coverage.cited_ids(span), ([], [span]))

    def test_an_id_inside_another_word_is_not_a_requirement(self):
        self.assertEqual(check_coverage.cited_ids("PR5, HR2, R1, xr3"), (["R1"], []))
        code, out, _ = self.show("PR2, R1")
        self.assertEqual(code, 0, out)
        self.assertEqual([row in out for row in ROWS.values()], [True, False, False], out)

    def test_the_plan_stage_reads_a_reversed_range_and_a_prefixed_id_the_same_way(self):
        plan = TASK_PLAN.replace("Requirements: R1 ·", "Requirements: R3-R1, PR7 ·")
        findings, _ = check_coverage.task_findings(plan, ".")
        self.assertFalse([line for line in findings if line.startswith("T01") and "Requirements" in line], findings)

    def test_a_range_whose_end_is_not_a_whole_id_is_a_finding(self):
        for span in ("R1-R3a", "R1-Rx", "R1-R\u0663"):
            self.assertEqual(check_coverage.cited_ids(span), ([], [span]), span)
            code, out, _ = self.show(span)
            self.assertEqual(code, 1, (span, out))
            self.assertIn(f"- missing: Requirements names {span}, a range whose end is not a requirement ID", out)
        findings, _ = check_coverage.task_findings(TASK_PLAN.replace("Requirements: R1 ·", "Requirements: R1-R3a ·"), ".")
        self.assertIn("T01: Requirements names R1-R3a, a range whose end is not a requirement ID (write R1-R3)", findings)

    def test_digits_that_are_not_ascii_name_nothing(self):
        for cell in ("R\u0661-R\u0663", "R\uff11", "R\u0661"):
            self.assertEqual(check_coverage.cited_ids(cell), ([], []), cell)
        self.assertEqual(check_coverage.cited_ids("R\uff11, R2"), (["R2"], []))

    def test_a_single_id_still_prints_only_its_row(self):
        code, out, _ = self.show("R1")
        self.assertEqual(code, 0, out)
        self.assertIn(ROWS["R1"], out)
        self.assertEqual([row in out for row in (ROWS["R2"], ROWS["R3"])], [False, False], out)


if __name__ == "__main__":
    unittest.main()
