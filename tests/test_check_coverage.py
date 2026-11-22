"""Tests for check_coverage.py."""
import os
import tempfile
import unittest

from helpers import RepoCase, run_script, write


def cover(folder, *args):
    """Run check_coverage.py from the spec folder, which is not a repository, so no file is looked up."""
    return run_script("check_coverage.py", folder, *args, cwd=folder)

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
| R1 | When a user clicks Export, the system returns a CSV within 2 s | tests/test_export.py | 1 passed | src/export.py | pass | |
| R2 | When the report is empty, the system returns a header row only | tests/test_export.py | 1 passed | src/export.py | pass | |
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
        code, out, _ = cover(self.folder())
        self.assertEqual(code, 0, out)
        self.assertIn("2 requirement(s)", out)

    def test_padding_inside_a_cell_is_not_a_wording_change(self):
        self.assertEqual(cover(self.folder())[0], 0)

    def test_a_file_the_spec_size_line_names_and_the_plan_does_not_is_a_warning(self):
        spec = SPEC + "\n## Size\nnormal · tests go in `tests/test_export.py` and src/export.py\n"
        plan = PLAN + "\n## Tasks\n### T01\nFiles: src/export.py, tests/test_csv.py\n"
        code, out, _ = cover(self.folder(spec=spec, plan=plan, verify=None), "--stage", "plan")
        self.assertEqual(code, 0, out)
        self.assertIn("warning: spec.md Size names tests/test_export.py, which plan.md does not mention", out)
        self.assertNotIn("src/export.py, which", out)
        self.assertIn("coverage: ok", out)

    def test_a_size_line_whose_files_the_plan_mentions_prints_no_warning(self):
        spec = SPEC + "\n## Size\nnormal · tests/test_export.py\n"
        plan = PLAN + "\nTests: tests/test_export.py\n"
        out = cover(self.folder(spec=spec, plan=plan, verify=None), "--stage", "plan")[1]
        self.assertNotIn("warning", out)

    def test_a_size_line_naming_no_file_prints_no_warning(self):
        spec = SPEC + "\n## Size\nquick · one small change\n"
        out = cover(self.folder(spec=spec, verify=None), "--stage", "plan")[1]
        self.assertNotIn("warning", out)

    def test_plan_stage_does_not_need_verify(self):
        code, out, _ = cover(self.folder(verify=None), "--stage", "plan")
        self.assertEqual(code, 0, out)

    def test_missing_from_plan_fails(self):
        plan = PLAN.replace("| R2 | When the report is empty, the system   returns a header row only | export.py | unit: empty |\n", "")
        code, out, _ = cover(self.folder(plan=plan))
        self.assertEqual(code, 1)
        self.assertIn("plan.md: R2 is missing", out)

    def test_changed_wording_in_plan_fails(self):
        code, out, _ = cover(self.folder(plan=PLAN.replace("within 2 s", "within 5 s")))
        self.assertEqual(code, 1)
        self.assertIn("plan.md: R1 wording differs", out)

    def test_missing_from_verify_fails(self):
        verify = "\n".join(line for line in VERIFY.splitlines() if not line.startswith("| R1"))
        code, out, _ = cover(self.folder(verify=verify))
        self.assertEqual(code, 1)
        self.assertIn("verify.md: R1 has no row", out)

    def test_verify_is_held_to_the_same_schema_as_the_gate(self):
        cases = (
            (VERIFY.replace("| tests/test_export.py | 1 passed | src/export.py | pass | |", "| tests/test_export.py | 1 passed | src/export.py | done | |", 1), "must be exactly pass, fail or cannot tell"),
            (VERIFY.replace("Tests lock: sha256 none · ", ""), "'Tests lock: sha256'"),
            (VERIFY + "| R9 | Extra | tests/test_export.py | 1 passed | src/export.py | pass | |\n", "R9 is not a requirement in the spec"),
        )
        for verify, says in cases:
            code, out, _ = cover(self.folder(verify=verify))
            self.assertEqual(code, 1, out)
            self.assertIn(says, out)

    def test_requirement_not_in_spec_fails(self):
        plan = PLAN + "| R3 | Something nobody asked for | x | unit |\n"
        code, out, _ = cover(self.folder(plan=plan))
        self.assertEqual(code, 1)
        self.assertIn("plan.md: R3 is not a requirement in the spec", out)

    def test_duplicate_id_fails(self):
        plan = PLAN + "| R1 | When a user clicks Export, the system returns a CSV within 2 s | y | unit |\n"
        code, out, _ = cover(self.folder(plan=plan))
        self.assertEqual(code, 1)
        self.assertIn("plan.md: R1 appears more than once", out)

    def test_missing_file_is_an_input_error(self):
        code, _, err = cover(self.folder(verify=None))
        self.assertEqual(code, 2)
        self.assertIn("verify.md", err)

    def test_spec_without_requirements_is_an_input_error(self):
        code, _, err = cover(self.folder(spec="# Spec 001: x\n"))
        self.assertEqual(code, 2)
        self.assertIn("no requirement rows", err)

    def test_an_id_that_is_not_r_and_digits_is_refused_at_the_plan_stage_naming_the_token(self):
        for token in ("R7a", "R-7", "R7.1", "REQ-7", "r7", "R 7"):
            spec = SPEC.replace("| R2 |", f"| {token} |")
            code, out, _ = cover(self.folder(spec=spec, plan=None, verify=None), "--stage", "plan")
            self.assertEqual(code, 1, token + out)
            self.assertIn(f"'{token}' is not a requirement ID", out)
            self.assertIn("renumber", out)
            self.assertEqual(cover(self.folder(spec=spec))[0], 1, token)

    def test_ids_in_other_sections_and_ordinary_words_are_not_read_as_ids(self):
        spec = SPEC.replace("- R9 is not a row", "| R7a | not a requirement table |\n- R7a is mentioned here")
        spec += "\n## Constraints\n| What | Why |\n| --- | --- |\n| Rate limit | R7a |\n"
        self.assertEqual(cover(self.folder(spec=spec))[0], 0)


TABLE = """## Every requirement
| ID | Wording (from the spec) | Tests | Ran and passed | Code | Result | Reason |
| --- | --- | --- | --- | --- | --- | --- |
"""


class SameDecisionAsTheGate(RepoCase):
    """check_coverage.py at the verify stage and verify_record.py, fed the same records."""

    def setUp(self):
        """Put a spec, a plan and one real test file in place."""
        super().setUp()
        _, project = self.specs_repo()
        self.spec = os.path.join(project, "001-export")
        write(self.spec, "spec.md", SPEC)
        write(self.spec, "plan.md", PLAN)
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        self.commit("tests")

    def decisions(self, tests, ran, result="pass", reason=""):
        """Write a record whose R2 row holds the given cells and return (coverage exit, gate exit)."""
        stamp = run_script("verify_record.py", "stamp", self.spec, "--repo", self.repo)[1].strip()
        rows = ("| R1 | w | tests/test_export.py | 1 passed | e | pass | |",
                f"| R2 | w | {tests} | {ran} | e | {result} | {reason} |")
        write(self.spec, "verify.md", "# Verify 001: Export\n\n" + stamp + "\n" + TABLE + "\n".join(rows) + "\n")
        coverage = run_script("check_coverage.py", self.spec, "--repo", self.repo)[0]
        return coverage, run_script("verify_record.py", "check", self.spec, "--repo", self.repo)[0]

    def test_both_refuse_and_both_accept_the_same_records(self):
        records = (
            ("tests/test_export.py", "3 passed"),
            ("tests/test_export.py", "yes"),
            ("tests/test_export.py", "not passed"),
            ("tests/test_export.py", "tests run: 4, skipped: 4"),
            ("tests/test_export.py::test_empty", "Tests run: 5, Failures: 0, Errors: 0, Skipped: 0"),
            ("x.y", "3 passed"),
            ("tests/test_missing.py", "3 passed"),
            ("tests/test_export.py", "0 passed, 3 failed"),
            ("tests/test_export.py", "."),
            ("tests/test_export.py", "3 passed", "maybe"),
            ("tests/test_export.py", "3 passed", "cannot tell"),
            ("tests/test_export.py", "3 passed", "cannot tell", "needs production"),
        )
        for record in records:
            coverage, gate = self.decisions(*record)
            self.assertEqual(coverage, gate, record)
        self.assertEqual(self.decisions("tests/test_export.py", "3 passed"), (0, 0))
        self.assertEqual(self.decisions("x.y", "3 passed"), (1, 1))
        self.assertEqual(self.decisions("tests/test_export.py", "yes"), (1, 1))
        self.assertEqual(self.decisions("tests/test_export.py", "tests run: 4, skipped: 4"), (1, 1))

if __name__ == "__main__":
    unittest.main()
