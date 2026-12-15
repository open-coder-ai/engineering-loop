"""Tests for check_coverage.py."""
import json
import os
import subprocess
import tempfile
import time
import unittest

from helpers import RepoCase, can_symlink, review_plan, run_script, seal, write


_REPO = []


def fixture_repo():
    """Return a throwaway git repo, with one commit, that tracks the files VERIFY names."""
    if not _REPO:
        folder = tempfile.TemporaryDirectory()
        _REPO.append(folder)
        for name in ("tests/test_export.py", "src/export.py"):
            write(folder.name, name, "assert export() == 1\n")
        for command in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.com",
                                                      "commit", "-q", "-m", "files"]):
            subprocess.run(["git", "-C", folder.name, *command], check=True, capture_output=True)
    return _REPO[0].name


def cover(folder, *args, env=None, review=True):
    """Run check_coverage.py from the spec folder; a verify-stage run is given a repo, which it now requires."""
    repo = [] if "plan" in args or "--repo" in args else ["--repo", fixture_repo()]
    if "plan" in args and review is not False and os.path.exists(os.path.join(folder, "plan.md")):
        review_plan(folder)
    return run_script("check_coverage.py", folder, *args, *repo, cwd=folder, env=env)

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
| ID | Where | Tests to write |
| --- | --- | --- |
| R1 | export.py | unit: normal |
| R2 | export.py | unit: empty |
"""
VERIFY = """# Verify 001: Export

- Commit verified: """ + "a" * 40 + " · Spec: sha256 " + "b" * 64 + """ · Tests lock: sha256 none · Verified by a fresh agent

## Every requirement
| ID | Wording (from the spec) | Tests | Ran and passed | Code | Result | Reason |
| --- | --- | --- | --- | --- | --- | --- |
| R1 | - | tests/test_export.py | 1 passed | src/export.py | pass | |
| R2 | - | tests/test_export.py | 1 passed | src/export.py | pass | |
"""
TASKS = """
## Tasks
### T01: export
- Requirements: R1, R2 · Approach sections: none · After: none
- Do: export the report
- Done when: python -m unittest tests.test_export
- Test files: tests/test_csv.py · Interfaces: none
- Sizing: files [2: src/export.py, tests/test_csv.py] · module [src] · public interface [no] · data or migration [no] · config or CI [no] → [small]
- Risk: normal · Checks: none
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

    def test_a_row_github_shows_without_a_leading_pipe_is_a_requirement(self):
        spec = SPEC.replace("| R2 | When the report", "R3 | When a user without the admin role exports, the system "
                            "refuses it | unit\n| R2 | When the report")
        code, out, _ = cover(self.folder(spec=spec, verify=None), "--stage", "plan")
        self.assertEqual(code, 1, out)
        self.assertIn("plan.md: R3 is missing", out)
        ended = SPEC.replace("| R2 | When the report", "- a list item ends the table\n| R2 | When the report")
        self.assertIn("1 requirement(s)", cover(self.folder(spec=ended, plan=PLAN.replace(
            "| R2 | export.py | unit: empty |\n", ""),
            verify=None), "--stage", "plan")[1])

    def test_a_plan_that_names_requirements_by_id_only_passes(self):
        self.assertEqual(cover(self.folder())[0], 0)

    def test_plan_stage_does_not_need_verify(self):
        code, out, _ = cover(self.folder(plan=PLAN + TASKS, verify=None), "--stage", "plan")
        self.assertEqual(code, 0, out)

    def test_missing_from_plan_fails(self):
        plan = PLAN.replace("| R2 | export.py | unit: empty |\n", "")
        code, out, _ = cover(self.folder(plan=plan))
        self.assertEqual(code, 1)
        self.assertIn("plan.md: R2 is missing", out)

    def test_a_plan_row_that_copies_the_spec_wording_is_refused(self):
        wording = "When a user clicks Export, the system returns a CSV within 2 s"
        for row in (f"| R1 | {wording} | export.py | unit: normal |",
                    "| R1 | export.py | unit: normal: When a user clicks Export,   the system returns a CSV within 2 s |",
                    "| R1 | export.py | unit: normal | When a user clicks Export, the system returns a CSV within 5 s"):
            plan = PLAN.replace("| R1 | export.py | unit: normal |", row)
            code, out, _ = cover(self.folder(plan=plan))
            self.assertEqual(code, 1, row)
            self.assertIn("plan.md: R1 copies the spec's wording; name a requirement by its ID only", out)

    def test_a_short_citation_of_a_requirement_is_not_a_copy(self):
        plan = PLAN.replace("| R1 | export.py | unit: normal |", "| R1 | export.py | unit: the 2 s limit, at 1.9 s and 2.1 s |")
        self.assertEqual(cover(self.folder(plan=plan))[0], 0)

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


class RefusalsNotCrashes(unittest.TestCase):
    """check_coverage.py refuses, with exit 2 and no traceback, what it cannot check."""

    def test_more_requirement_rows_than_one_judgement_reads_is_a_clean_refusal(self):
        rows = "".join(f"| R{n} | w{n} | t |\n" for n in range(1, 502))
        spec = SPEC.replace("| R1 |", rows + "| R0 |", 1)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name, text in (("spec.md", spec), ("plan.md", PLAN), ("verify.md", VERIFY)):
            write(folder.name, name, text)
        code, out, err = cover(folder.name)
        self.assertEqual(code, 2, out + err)
        self.assertNotIn("Traceback", err)
        self.assertIn("more than", err)

    def test_a_repo_that_is_not_a_git_repository_is_refused_not_checked_without_the_files(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name, text in (("spec.md", SPEC), ("plan.md", PLAN), ("verify.md", VERIFY)):
            write(folder.name, name, text)
        ceiling = {"GIT_CEILING_DIRECTORIES": os.path.dirname(os.path.realpath(folder.name))}
        code, out, err = run_script("check_coverage.py", folder.name, "--repo", folder.name, cwd=folder.name,
                                    env=ceiling)
        self.assertEqual(code, 2, out + err)
        self.assertIn("not a git repository", err)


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
        seal(self.spec)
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


TASK_PLAN = """# Plan 001: Export

## Approach
### 2.1 Export rows
Stream the rows, never buffer them.

### 2.2 Empty report
Return the header row only.

### 2.2.1 Header
The header is fixed.

### 3 Other
Unrelated text that a task must not receive.

## Requirement coverage
| ID | Where | Tests to write |
| --- | --- | --- |
| R1 | export.py | unit: normal |
| R2 | When the report is empty, the system returns a header row only | export.py | unit: empty |
| R3 | Never shown to T01 | other.py | unit: x |

## Tasks
### T01: export
- Requirements: R1 · Approach sections: [2.1] · After: none
- Do: stream

### T02: empty
- Requirements: R2 · Approach sections: 2.2 · After: T01
- Do: header
"""


class PlanTasks(unittest.TestCase):
    """check_coverage.py --stage plan checks the tasks the orchestrator agent used to check by hand."""

    def plan_check(self, tasks):
        """Run the plan stage over a spec folder whose plan.md carries the given Tasks section."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "spec.md", SPEC)
        write(folder.name, "plan.md", PLAN + tasks)
        return cover(folder.name, "--stage", "plan")

    def two(self, second=""):
        """Return a Tasks section: the valid T01 and a T02 with the given line changes."""
        text = TASKS + """
### T02: header
- Requirements: R2 · Approach sections: none · After: T01
- Do: header row
- Done when: python -m unittest tests.test_header
- Test files: tests/test_header.py · Interfaces: none
- Sizing: files [2: src/header.py, tests/test_header.py] · module [src] · public interface [no] · data or migration [no] · config or CI [no] → [small]
- Risk: normal · Checks: none
"""
        for old, new in second:
            text = text.replace(old, new)
        return text

    def test_every_requirement_needs_a_task_and_every_task_a_known_requirement(self):
        code, out, _ = self.plan_check(self.two([("Requirements: R2", "Requirements: R1")]))
        self.assertEqual(code, 0, out)
        code, out, _ = self.plan_check(TASKS.replace("R1, R2", "R1"))
        self.assertEqual(code, 1)
        self.assertIn("R2: no task names it", out)
        code, out, _ = self.plan_check(self.two([("Requirements: R2", "Requirements: none")]))
        self.assertEqual(code, 1)
        self.assertIn("T02: no requirement named", out)
        code, out, _ = self.plan_check(self.two([("Requirements: R2", "Requirements: R2, R9")]))
        self.assertEqual(code, 1)
        self.assertIn("T02: Requirements names R9, which is not in the coverage table", out)

    def test_requirement_cells_in_other_shapes_name_the_same_ids(self):
        for cell in ("R1-R2", "r1, r2", "**R1**, **R2**", "R1 and R2", "R1, R2 (partial)", "R1, R2."):
            code, out, _ = self.plan_check(TASKS.replace("R1, R2", cell))
            self.assertEqual(code, 0, f"{cell}: {out}")
        code, out, _ = self.plan_check(TASKS.replace("R1, R2", "R1-R3"))
        self.assertIn("T01: Requirements names R3, which is not in the coverage table", out)

    def test_a_requirement_range_over_500_ids_is_a_finding_and_is_not_expanded(self):
        code, out, _ = self.plan_check(TASKS.replace("R1, R2", "R1-R2, R3-R2000000"))
        self.assertLess(len(out), 5000, "the range was expanded")
        self.assertEqual(code, 1)
        self.assertIn("T01: Requirements names R3-R2000000, a range of more than 500 IDs", out)
        code, out, _ = self.plan_check(TASKS.replace("R1, R2", "R1-R500"))
        self.assertIn("R500, which is not in the coverage table", out)
        self.assertNotIn("more than 500", out)

    def test_a_shared_test_file_is_a_finding(self):
        code, out, _ = self.plan_check(self.two([("tests/test_header.py ·", "tests/test_csv.py ·")]))
        self.assertIn("T02: test file tests/test_csv.py is also T01's", out)

TODAY = """
## How it works today
{lines}
"""


class PlanReview(unittest.TestCase):
    """check_coverage.py --stage plan reads the plan reviewer agent's file by default; it can add findings only."""

    def run_review(self, review, sealed=True, edit=None):
        """Write a spec folder (and the review text when given, sealed as the stage seals it), run the plan stage."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "spec.md", SPEC)
        write(folder.name, "plan.md", PLAN + TASKS)
        if review is not None:
            write(folder.name, ".run/plan-review.json", review)
            if sealed:
                run_script("check_coverage.py", folder.name, "--seal", cwd=folder.name)
        if edit:
            write(folder.name, "plan.md", PLAN + TASKS + edit)
        code, out, _ = run_script("check_coverage.py", folder.name, "--stage", "plan", cwd=folder.name)
        return code, out

    def test_a_review_that_lists_the_tasks_and_no_finding_changes_nothing(self):
        code, out = self.run_review('{"tasks": [{"id": "T01"}], "findings": [], "verdict": "ok"}')
        self.assertEqual(code, 0, out)
        self.assertNotIn("plan review", out)

    def test_no_review_is_refused_and_so_is_a_review_made_for_other_plan_text(self):
        ok = '{"tasks": [{"id": "T01"}], "findings": [], "verdict": "ok"}'
        for code, out in (self.run_review(None), self.run_review(ok, sealed=False), self.run_review(ok, edit="\nmore\n")):
            self.assertEqual(code, 1, out)
            self.assertIn("the plan reviewer has not reviewed this plan", out)

    def test_a_finding_the_reviewer_adds_refuses_and_ok_with_findings_is_refused_too(self):
        said = '{"tasks": [{"id": "T01"}], "findings": [{"where": "T01", "text": "Do names no file"}], "verdict": "%s"}'
        code, out = self.run_review(said % "gaps")
        self.assertEqual(code, 1, out)
        self.assertIn("- T01: Do names no file", out)
        self.assertIn("says ok but lists findings", self.run_review(said % "ok")[1])

    def test_a_review_that_leaves_a_task_out_or_is_not_a_review_is_refused(self):
        code, out = self.run_review('{"tasks": [], "findings": [], "verdict": "ok"}')
        self.assertEqual(code, 1, out)
        self.assertIn("does not list task T01", out)
        code, out = self.run_review("not json")
        self.assertEqual(code, 1, out)
        self.assertIn("is not a plan review", out)


    def test_a_review_nested_deeper_than_the_parser_allows_is_one_finding_not_a_traceback(self):
        code, out = self.run_review("[" * 100000)
        self.assertEqual(code, 1, out)
        self.assertIn("is not a plan review", out)
        self.assertNotIn("Traceback", out)

    def test_the_reviewers_text_is_printed_with_control_characters_and_markup_neutralised(self):
        said = json.dumps({"tasks": [{"id": "T01"}], "verdict": "gaps", "findings": [
            {"where": "T01\x1b[31m", "text": "bell\x07 <!-- hide --> a | b __T01__ **x**"}]})
        code, out = self.run_review(said)
        self.assertEqual(code, 1, out)
        for raw in ("\x1b", "\x07", "<!--", "__T01__", "**"):
            self.assertNotIn(raw, out)
        self.assertIn("a \\| b", out)

class PlanTaskFindings(unittest.TestCase):
    """check_coverage.py --stage plan: findings that compare a task entry with the plan's own text."""

    def plan_stage(self, plan):
        """Write a spec folder with this plan and run the plan stage; return (code, out)."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "spec.md", SPEC)
        write(folder.name, "plan.md", plan)
        code, out, _ = run_script("check_coverage.py", folder.name, "--stage", "plan", cwd=folder.name)
        return code, out

    def test_a_range_whose_end_is_not_a_whole_id_is_a_finding(self):
        for span in ("R1-R3a", "R1-Rx"):
            code, out = self.plan_stage(PLAN + TASKS.replace("Requirements: R1, R2", f"Requirements: R1, R2, {span}"))
            self.assertEqual(code, 1, out)
            self.assertIn(f"T01: Requirements names {span}, a range whose end is not a requirement ID", out)


if __name__ == "__main__":
    unittest.main()
