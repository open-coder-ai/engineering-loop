"""Tests for check_coverage.py."""
import tempfile
import unittest

from helpers import run_script, write

SPEC = """# Spec 001: Export

## Requirements
| ID | Requirement | How it is tested |
| --- | --- | --- |
| R1 | When a user clicks Export, the system returns a CSV within 2 s | unit |
| R2 | When the report is empty, the system returns a header row only | unit |

## Not doing
- R9 is not a row
"""
PLAN = """# Plan 001: Export

## Decisions
| # | Decision | Options rejected | Why | Confidence | Architectural impact |
| --- | --- | --- | --- | --- | --- |
| D1 | stream rows | buffer | memory | high | no |

## Requirement coverage
| ID | Requirement (exact wording from the spec) | Where | Tests to write |
| --- | --- | --- | --- |
| R1 | When a user clicks Export, the system returns a CSV within 2 s | export.py | unit: normal |
| R2 | When the report is empty, the system   returns a header row only | export.py | unit: empty |
"""
VERIFY = """# Verify 001: Export

- Commit verified: """ + "a" * 40 + " · Spec: sha256 " + "b" * 64 + """ · Tests lock: sha256 none · Verified by a fresh agent

## Every requirement
| ID | Wording (from the spec) | Tests | Ran and passed | Code | Result | Reason |
| --- | --- | --- | --- | --- | --- | --- |
| R1 | When a user clicks Export, the system returns a CSV within 2 s | tests/test_export.py | yes | src/export.py | pass | |
| R2 | When the report is empty, the system returns a header row only | tests/test_export.py | yes | src/export.py | pass | |
"""


class CheckCoverage(unittest.TestCase):
    """check_coverage.py against a spec folder."""

    def folder(self, spec=SPEC, plan=PLAN, verify=VERIFY):
        """Return a spec folder holding the given files."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name, text in (("spec.md", spec), ("plan.md", plan), ("verify.md", verify)):
            if text is not None:
                write(folder.name, name, text)
        return folder.name

    def test_all_covered_passes(self):
        code, out, _ = run_script("check_coverage.py", self.folder())
        self.assertEqual(code, 0, out)
        self.assertIn("2 requirement(s)", out)

    def test_padding_inside_a_cell_is_not_a_wording_change(self):
        self.assertEqual(run_script("check_coverage.py", self.folder())[0], 0)

    def test_plan_stage_does_not_need_verify(self):
        code, out, _ = run_script("check_coverage.py", self.folder(verify=None), "--stage", "plan")
        self.assertEqual(code, 0, out)

    def test_missing_from_plan_fails(self):
        plan = PLAN.replace("| R2 | When the report is empty, the system   returns a header row only | export.py | unit: empty |\n", "")
        code, out, _ = run_script("check_coverage.py", self.folder(plan=plan))
        self.assertEqual(code, 1)
        self.assertIn("plan.md: R2 is missing", out)

    def test_changed_wording_in_plan_fails(self):
        code, out, _ = run_script("check_coverage.py", self.folder(plan=PLAN.replace("within 2 s", "within 5 s")))
        self.assertEqual(code, 1)
        self.assertIn("plan.md: R1 wording differs", out)

    def test_missing_from_verify_fails(self):
        verify = "\n".join(line for line in VERIFY.splitlines() if not line.startswith("| R1"))
        code, out, _ = run_script("check_coverage.py", self.folder(verify=verify))
        self.assertEqual(code, 1)
        self.assertIn("verify.md: R1 has no row", out)

    def test_verify_is_held_to_the_same_schema_as_the_gate(self):
        cases = (
            (VERIFY.replace("| tests/test_export.py | yes | src/export.py | pass | |", "| tests/test_export.py | yes | src/export.py | done | |", 1), "must be exactly pass, fail or cannot tell"),
            (VERIFY.replace("Tests lock: sha256 none · ", ""), "'Tests lock: sha256'"),
            (VERIFY + "| R9 | Extra | tests/test_export.py | yes | src/export.py | pass | |\n", "R9 is not a requirement in the spec"),
        )
        for verify, says in cases:
            code, out, _ = run_script("check_coverage.py", self.folder(verify=verify))
            self.assertEqual(code, 1, out)
            self.assertIn(says, out)

    def test_requirement_not_in_spec_fails(self):
        plan = PLAN + "| R3 | Something nobody asked for | x | unit |\n"
        code, out, _ = run_script("check_coverage.py", self.folder(plan=plan))
        self.assertEqual(code, 1)
        self.assertIn("plan.md: R3 is not a requirement in the spec", out)

    def test_duplicate_id_fails(self):
        plan = PLAN + "| R1 | When a user clicks Export, the system returns a CSV within 2 s | y | unit |\n"
        code, out, _ = run_script("check_coverage.py", self.folder(plan=plan))
        self.assertEqual(code, 1)
        self.assertIn("plan.md: R1 appears more than once", out)

    def test_missing_file_is_an_input_error(self):
        code, _, err = run_script("check_coverage.py", self.folder(verify=None))
        self.assertEqual(code, 2)
        self.assertIn("verify.md", err)

    def test_spec_without_requirements_is_an_input_error(self):
        code, _, err = run_script("check_coverage.py", self.folder(spec="# Spec 001: x\n"))
        self.assertEqual(code, 2)
        self.assertIn("no requirement rows", err)


if __name__ == "__main__":
    unittest.main()
