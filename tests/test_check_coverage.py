"""Tests for check_coverage.py."""
import os
import subprocess
import tempfile
import time
import unittest

from helpers import RepoCase, can_symlink, run_script, write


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


def cover(folder, *args, env=None):
    """Run check_coverage.py from the spec folder; a verify-stage run is given a repo, which it now requires."""
    repo = [] if "plan" in args or "--repo" in args else ["--repo", fixture_repo()]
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
            "| R2 | When the report is empty, the system   returns a header row only | export.py | unit: empty |\n", ""),
            verify=None), "--stage", "plan")[1])

    def test_padding_inside_a_cell_is_not_a_wording_change(self):
        self.assertEqual(cover(self.folder())[0], 0)

    def test_a_file_the_spec_size_line_names_and_the_plan_does_not_is_a_warning(self):
        spec = SPEC + "\n## Size\nnormal · tests go in `tests/test_export.py` and src/export.py\n"
        plan = PLAN + TASKS
        code, out, _ = cover(self.folder(spec=spec, plan=plan, verify=None), "--stage", "plan")
        self.assertEqual(code, 0, out)
        self.assertIn("warning: spec.md Size names tests/test_export.py, which plan.md does not mention", out)
        self.assertNotIn("src/export.py, which", out)
        self.assertIn("coverage: ok", out)

    def test_a_size_line_whose_files_the_plan_mentions_prints_no_warning(self):
        spec = SPEC + "\n## Size\nnormal · tests/test_export.py\n"
        plan = PLAN + TASKS + "\nTests: tests/test_export.py\n"
        out = cover(self.folder(spec=spec, plan=plan, verify=None), "--stage", "plan")[1]
        self.assertNotIn("warning", out)

    def test_a_size_line_naming_no_file_prints_no_warning(self):
        spec = SPEC + "\n## Size\nquick · one small change\n"
        out = cover(self.folder(spec=spec, plan=PLAN + TASKS, verify=None), "--stage", "plan")[1]
        self.assertNotIn("warning", out)

    def test_a_read_line_under_the_spec_title_prints_no_size_warning(self):
        title, rest = SPEC.split("\n", 1)
        spec = f"{title}\nRead: src/other.py, tests/test_other.py\n{rest}\n## Size\nquick · one small change\n"
        out = cover(self.folder(spec=spec, verify=None), "--stage", "plan")[1]
        self.assertNotIn("warning", out)

    def test_plan_stage_does_not_need_verify(self):
        code, out, _ = cover(self.folder(plan=PLAN + TASKS, verify=None), "--stage", "plan")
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
| ID | Requirement (exact wording from the spec) | Where | Tests to write |
| --- | --- | --- | --- |
| R1 | When a user clicks Export, the system returns a CSV within 2 s | export.py | unit: normal |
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


class ShowOneTask(unittest.TestCase):
    """check_coverage.py --task prints one task's entry, approach sections and coverage rows, and no more of the plan."""

    def show(self, task, plan=TASK_PLAN):
        """Run --task over a spec folder holding only plan.md."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "plan.md", plan)
        return cover(folder.name, "--task", task)

    def test_it_prints_the_entry_its_approach_section_and_its_coverage_row_only(self):
        code, out, _ = self.show("T01")
        self.assertEqual(code, 0, out)
        self.assertIn("### T01: export", out)
        self.assertIn("Stream the rows, never buffer them.", out)
        self.assertIn("| R1 | When a user clicks Export, the system returns a CSV within 2 s | export.py | unit: normal |", out)
        for left_out in ("T02", "Return the header row only", "Unrelated text", "R2 ", "R3"):
            self.assertNotIn(left_out, out)

    def test_a_section_includes_its_sub_sections_but_not_the_next_one(self):
        code, out, _ = self.show("T02")
        self.assertEqual(code, 0, out)
        self.assertIn("Return the header row only.", out)
        self.assertIn("The header is fixed.", out)
        self.assertNotIn("Stream the rows", out)
        self.assertNotIn("Unrelated text", out)

    def test_a_requirement_with_no_coverage_row_and_a_missing_section_are_findings(self):
        plan = TASK_PLAN.replace("Requirements: R2 · Approach sections: 2.2", "Requirements: R2, R7 · Approach sections: 2.2, 8")
        code, out, _ = self.show("T02", plan)
        self.assertEqual(code, 1)
        self.assertIn("- missing: R7 has no coverage row", out)
        self.assertIn("- missing: approach section 8 is not in plan.md", out)

    def test_a_task_the_plan_does_not_have_is_an_input_error_and_a_task_without_requirements_fails(self):
        code, _, err = self.show("T09")
        self.assertEqual(code, 2)
        self.assertIn("no task T09", err)
        code, out, _ = self.show("T01", TASK_PLAN.replace("Requirements: R1", "Requirements: none"))
        self.assertEqual(code, 1)
        self.assertIn("lists no requirements", out)

    def test_a_character_the_console_cannot_encode_is_printed_as_a_question_mark_not_a_crash(self):
        plan = TASK_PLAN.replace("Stream the rows, never buffer them.", "Stream the rows \u2192 never buffer them.")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "plan.md", plan)
        code, out, err = cover(folder.name, "--task", "T01", env={"PYTHONIOENCODING": "cp1252"})
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("Stream the rows ? never buffer them.", out)

    def test_the_task_view_needs_no_spec_md(self):
        code, out, err = self.show("T01")
        self.assertEqual((code, err), (0, ""), out)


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

    def test_a_plan_whose_tasks_agree_prints_the_pack_line_for_the_challenger(self):
        code, out, _ = self.plan_check(self.two())
        self.assertEqual(code, 0, out)
        self.assertIn("check packs for the challenger: none", out)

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

    def test_a_missing_test_files_or_interfaces_line_and_a_shared_test_file_are_findings(self):
        code, out, _ = self.plan_check(self.two([("- Test files: tests/test_header.py · Interfaces: none", "- Do: x")]))
        self.assertEqual(code, 1)
        self.assertIn("T02: no 'Test files:' line", out)
        self.assertIn("T02: no 'Interfaces:' line", out)
        code, out, _ = self.plan_check(self.two([("tests/test_header.py ·", "tests/test_csv.py ·")]))
        self.assertIn("T02: test file tests/test_csv.py is also T01's", out)

    def test_a_cycle_an_unknown_after_and_an_incomplete_sizing_block_are_findings(self):
        text = self.two([("After: none", "After: T02")])
        self.assertIn("task order has a cycle", self.plan_check(text)[1])
        self.assertIn("T02: After names T9", self.plan_check(self.two([("After: T01", "After: T9")]))[1])
        self.assertIn("T02: the sizing block is missing or incomplete",
                      self.plan_check(self.two([("module [src] · public interface [no] · data or migration [no] · "
                                                 "config or CI [no] → [small]\n- Risk: normal · Checks: none\n",
                                                 "module [src] → [small]\n- Risk: normal · Checks: none\n")]))[1])

    def test_a_checks_line_or_risk_that_differs_from_what_the_sizing_block_selects_is_a_finding(self):
        flags = ("public interface [no] · data or migration [no]", "public interface [yes] · data or migration [no]")
        out = self.plan_check(self.two([flags]))[1]
        self.assertIn("T01: Checks lacks api", out)
        self.assertIn("T01: touches security, data, a public interface or infra, so Risk must be high", out)
        self.assertIn("T01: public interface is yes, so Interfaces: must name them", out)
        out = self.plan_check(self.two([("Risk: normal · Checks: none\n\n###", "Risk: high · Checks: none\n\n###")]))[1]
        self.assertIn("T01: Risk is high, so the path must be full, not small", out)

    def test_task_prints_the_packs_the_plan_lists_and_whether_a_security_reviewer_runs(self):
        plan = TASKS.replace("Checks: none", "Checks: api, security")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "plan.md", PLAN + plan)
        code, out, _ = cover(folder.name, "--task", "T01")
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"check packs \(as planned\): .*api\.md, .*security\.md")
        self.assertIn("security reviewer agent: yes", out)


TODAY = """
## How it works today
{lines}
"""


class ListedFilesExist(unittest.TestCase):
    """check_coverage.py --stage plan: each file '## How it works today' lists as existing is in the checkout."""

    def setUp(self):
        """Build a checkout with a few files and folders."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = os.path.join(folder.name, "repo")
        for name in ("src/export.py", "docs/my notes.md", "src/lib/inner.py", "tests/test_export.py", "tests/test_csv.py", "Makefile"):
            write(self.repo, name, "x\n")
        self.specs = os.path.join(folder.name, "specs")

    def plan(self, lines, heading="## How it works today", tasks=TASKS):
        """Write the spec folder with a plan whose section under the heading holds the lines."""
        write(self.specs, "spec.md", SPEC)
        title, rest = PLAN.split("\n", 1)
        write(self.specs, "plan.md", title + "\n\n" + heading + "\n" + lines + "\n" + rest + tasks)

    def run_plan(self, lines, heading="## How it works today", tasks=TASKS):
        """Run the plan stage for a plan with the lines under the heading; return (code, out, err)."""
        self.plan(lines, heading, tasks)
        return run_script("check_coverage.py", self.specs, "--stage", "plan", "--repo", self.repo, cwd=self.specs)

    def test_a_listed_file_that_is_missing_is_refused_with_file_and_line(self):
        code, out, _ = self.run_plan("- `src/export.py` writes rows\n- src/missing.py reads them")
        self.assertEqual(code, 1, out)
        self.assertIn("plan.md line 5: src/missing.py is listed as existing but is not in the checkout", out)
        self.assertNotIn("src/export.py is listed", out)

    def test_the_line_number_is_the_line_even_when_the_same_text_is_earlier(self):
        write(self.specs, "spec.md", SPEC)
        title, rest = PLAN.split("\n", 1)
        text = title + "\n\n- src/missing.py\n\n## How it works today\n- src/missing.py"
        write(self.specs, "plan.md", text + "\n" + rest + TASKS)
        out = run_script("check_coverage.py", self.specs, "--stage", "plan", "--repo", self.repo)[1]
        self.assertIn("plan.md line 6: src/missing.py", out)

    def test_a_file_a_line_says_is_absent_is_printed_not_required(self):
        code, out, _ = self.run_plan("- `src/csv_writer.py` does not exist yet\n- src/old.py was removed\n- `src/ignored.py` "
                                     "is generated")
        self.assertEqual(code, 0, out)
        self.assertIn("not checked: src/csv_writer.py (the line says it is absent)", out)

    def test_the_word_new_does_not_exempt_a_line(self):
        code, out, _ = self.run_plan("- the new parser reads `src/missing.py`")
        self.assertEqual(code, 1, out)
        self.assertIn("src/missing.py is listed as existing", out)

    def test_a_task_line_naming_a_missing_file_not_marked_new_is_refused_with_task_and_path(self):
        tasks = TASKS.replace("src/export.py, tests", "src/brand_new.py, tests")
        code, out, _ = self.run_plan("- `src/export.py`", tasks=tasks)
        self.assertEqual(code, 1, out)
        self.assertIn("T01: src/brand_new.py is named in a task line but is not in the checkout", out)

    def test_a_do_or_test_line_naming_a_missing_file_is_refused(self):
        code, out, _ = self.run_plan("- `src/export.py`", tasks=TASKS.replace("export the report", "edit src/gone.py"))
        self.assertEqual(code, 1, out)
        self.assertIn("T01: src/gone.py is named in a task line", out)
        code, out, _ = self.run_plan("- `src/export.py`", tasks=TASKS.replace("tests/test_csv.py ·", "tests/gone_test.py ·"))
        self.assertEqual(code, 1, out)
        self.assertIn("T01: tests/gone_test.py is named in a task line", out)

    def test_a_task_file_marked_not_yet_passes_and_is_printed(self):
        tasks = TASKS.replace("- Do: export the report", "- Do: create src/brand_new.py (not yet there)").replace(
            "src/export.py, tests", "src/brand_new.py, tests")
        code, out, _ = self.run_plan("- `src/export.py`", tasks=tasks)
        self.assertIn("not checked: src/brand_new.py (the line says it is absent)", out)
        self.assertNotIn("src/brand_new.py is named", out)

    def test_task_lines_naming_existing_files_pass(self):
        tasks = TASKS.replace("tests/test_csv.py", "tests/test_export.py")
        code, out, _ = self.run_plan("- `src/export.py`", tasks=tasks)
        self.assertEqual(code, 0, out)

    def test_dot_prefix_position_suffixes_and_a_directory(self):
        code, out, _ = self.run_plan("- ./src/export.py\n- `src/export.py:12`, `src/export.py:3-9`, `src/export.py#top`\n"
                                     "- `src/lib/`, `src/lib`, `./tests/`")
        self.assertEqual(code, 0, out)
        code, out, _ = self.run_plan("- `src/other.py:12` and `src/nope/`")
        self.assertEqual(code, 1, out)
        self.assertIn("src/other.py is listed", out)
        self.assertIn("src/nope/ is listed", out)

    FORMS = ("tests/helpers.py:12:5", "tests/helpers.py:L12", "tests/helpers.py:run_script", "tests/helpers.py::Class::test_y",
             "tests/helpers.py:12:", "tests/helpers.py@abc123", "tests/helpers.py's", "tests/helpers.py\u2019s",
             "tests/helpers.py\u2014the", "tests/helpers.py\u2026", "tests/helpers.py,", "tests/helpers.py(see)",
             "tests/helpers.py:3-9", "tests/helpers.py#top")

    def test_a_path_ends_at_the_first_colon_hash_at_quote_dash_ellipsis_comma_or_bracket(self):
        write(self.repo, "tests/helpers.py", "x\n")
        for form in self.FORMS:
            for line in (f"- `{form}` is used", f"- see {form} here", f"- see {form}"):
                code, out, _ = self.run_plan(line)
                self.assertEqual(code, 0, f"{line}: {out}")
        code, out, _ = self.run_plan("- `tests/gone.py:12:5` and tests/gone2.py's and tests/gone3.py\u2014the")
        self.assertEqual(code, 1, out)
        for name in ("gone.py", "gone2.py", "gone3.py"):
            self.assertIn(f"tests/{name} is listed", out)

    def test_a_markdown_link_target_is_checked(self):
        write(self.repo, "tools/real.py", "x\n")
        lines = ["- [x](tools/gone.py)", "- see [the tool](./tools/gone2.py#top) now", "| [a](tools/gone3.py) | b |",
                 "- [t](tools/gone4.py \"title\")", "- [e](<tools/gone5.py>)", "1. [d](tools/gone6/)",
                 "- ([p](tools/gone7.py))"]
        code, out, _ = self.run_plan("\n".join(lines))
        self.assertEqual(code, 1, out)
        for name in ("gone.py", "gone2.py", "gone3.py", "gone4.py", "gone5.py", "gone6/", "gone7.py"):
            self.assertIn(f"tools/{name} is listed", out)
        code, out, _ = self.run_plan("- [r](tools/real.py) [u](https://example.com/a/b) [m](mailto:a@b.c) [o](../x/y.md) "
                                     "[h](#anchor) [q](tools/real.py#top)")
        self.assertEqual(code, 0, out)

    def test_a_comma_separates_tokens_and_a_cut_character_before_a_slash_is_part_of_the_name(self):
        write(self.repo, "tests/helpers.py", "x\n")
        for line in ("- `tests/helpers.py,tests/gone.py`", "- tests/helpers.py,tests/gone.py", "- tests/@x/gone.py",
                     "- `tests/#x/gone.py`", "- `src/@scope/pkg/index.ts`"):
            code, out, _ = self.run_plan(line)
            self.assertEqual(code, 1, f"{line}: {out}")
        write(self.repo, "src/Makefile", "x\n")
        write(self.repo, "docs/reference.md", "x\n")
        os.makedirs(os.path.join(self.repo, "tests", "fixtures"), exist_ok=True)
        ordinary = ("`docs/reference.md#/hooks`", "tests/helpers.py@origin/main", "docs/reference.md#usage/install",
                    "tests/helpers.py:12-src/export.py:40", "tests/fixtures@v1.2", "tests/fixtures@1.0.0",
                    "src/Makefile@v1.2", "tests/fixtures\u2014e.g.", "src/Makefile:build.o",
                    "https://example.com/compare/v1,docs/v2.html", "`src/{export,other}.py`",
                    "`tests/fixtures:gone.py` (the known limit)")
        for form in ordinary:
            code, out, _ = self.run_plan("- " + form)
            self.assertEqual(code, 0, f"{form}: {out}")
        code, out, _ = self.run_plan("- `tests/helpers.py,src/export.py` and tests/helpers.py:12,src/export.py:3 and "
                                     "`src/Makefile:12` `src/Makefile:run_script`")
        self.assertEqual(code, 0, out)

    def test_a_link_target_beside_the_plan_file_passes_and_one_in_a_code_span_is_not_a_link(self):
        write(self.specs, "docs/design.md", "x\n")
        self.assertEqual(self.run_plan("- [design](docs/design.md)")[0], 0)
        code, out, _ = self.run_plan("- [other](docs/nowhere.md)")
        self.assertEqual(code, 1, out)
        code, out, _ = self.run_plan("- the syntax `[x](tests/zzz.py)` is shown, and the text [y](tests/zzz.py) too")
        self.assertEqual(code, 1, out)
        self.assertEqual(out.count("zzz.py is listed"), 1)
        self.assertEqual(self.run_plan("- the syntax `[x](tests/zzz.py)` is shown")[0], 0)

    def test_things_that_are_not_paths_are_silently_ignored(self):
        lines = ("- run `pytest tests/ -q` and `git log origin/main..HEAD` or `make test/all`\n"
                 "- `application/json`, `@scope/pkg`, `img/app:1.2`, https://example.com/a/b.html, and/or, Node.js\n"
                 "- `docs/my notes.md` has a space, so it is not one token\n"
                 "```\nsrc/in_a_fence.py\n```\n")
        code, out, _ = self.run_plan(lines)
        self.assertEqual(code, 0, out)
        self.assertNotIn("not checked", out)

    def test_a_link_out_of_the_checkout_is_a_finding_and_is_not_read(self):
        if not can_symlink():
            self.skipTest("no symlinks here")
        os.symlink(os.path.dirname(self.repo), os.path.join(self.repo, "src", "out"))
        os.symlink("loop_b", os.path.join(self.repo, "src", "loop_a"))
        os.symlink("loop_a", os.path.join(self.repo, "src", "loop_b"))
        code, out, _ = self.run_plan("- `src/out/specs/spec.md`\n- `src/loop_a`")
        self.assertEqual(code, 1, out)
        self.assertIn("src/out/specs/spec.md is a link out of the checkout", out)
        self.assertIn("src/loop_a is listed as existing", out)

    def test_the_heading_matches_at_any_level_and_in_other_forms(self):
        for heading in ("# How it works today", "### How it works today", "## 1. How it works today", "## **How it works today**",
                        "## How it works today:", "## HOW IT WORKS TODAY ##", "## How it works today (the code)"):
            code, out, _ = self.run_plan("- src/missing.py", heading)
            self.assertEqual(code, 1, f"{heading}: {out}")

    def test_cut_character_scans_are_linear_in_the_length_of_the_token(self):
        # A growth check, not a wall-clock limit, so a slow shared runner (which slows both sizes) cannot fail it:
        # linear work at 4x the size takes under 4x the time, the quadratic scan took 16x to 35x. Best of 3 each.
        def best(name, line):
            """Return the shortest of 3 timed plan-stage runs on a plan with the line."""
            times = []
            for _ in range(3):
                start = time.monotonic()
                code, out, _ = self.run_plan(line)
                times.append(time.monotonic() - start)
                self.assertIn(code, (0, 1), f"{name}: {out[:200]}")
            return min(times)

        for name, make, count in (("repeated links", lambda n: "- " + "[a](docs/x.md)" * n, 2000000 // 14 // 4),
                                  ("a chain of cut characters", lambda n: "- `tests/x" + ":a/" * n + "`", 166000)):
            small, large = best(name, make(count)), best(name, make(4 * count))
            self.assertLess(large, 8 * small, f"{name}: {large:.2f} s at 4x the size, {small:.2f} s at 1x")

    def test_a_long_line_is_read_in_linear_time(self):
        start = time.monotonic()
        code, out, _ = self.run_plan("- " + "a." * 1000000 + " and `src/export.py`")
        self.assertEqual(code, 0, out)
        self.assertLess(time.monotonic() - start, 1.0)

    def test_the_cap_counts_distinct_paths_not_repeats(self):
        self.assertEqual(self.run_plan("\n".join(["- `src/export.py`"] * 3000))[0], 0)
        many = "\n".join(f"- `src/f{n}.py`" for n in range(2001))
        code, _, err = self.run_plan(many)
        self.assertEqual(code, 2, err)

    def test_a_plan_with_no_such_section_passes_and_an_unclosed_fence_cannot_be_checked(self):
        write(self.specs, "spec.md", SPEC)
        write(self.specs, "plan.md", PLAN + TASKS)
        self.assertEqual(run_script("check_coverage.py", self.specs, "--stage", "plan", "--repo", self.repo)[0], 0)
        write(self.specs, "plan.md", PLAN + TASKS + "\n```\nnever closed\n")
        code, _, err = run_script("check_coverage.py", self.specs, "--stage", "plan", "--repo", self.repo)
        self.assertEqual(code, 2, err)
        self.assertIn("never closed", err)

    def test_a_repo_that_is_not_a_folder_cannot_be_checked(self):
        self.plan("- src/export.py")
        code, _, err = run_script("check_coverage.py", self.specs, "--stage", "plan", "--repo",
                                  os.path.join(self.repo, "no-such"))
        self.assertEqual(code, 2, err)

    def test_the_verify_stage_does_not_read_the_listed_files(self):
        self.plan("- src/missing.py")
        self.assertNotIn("src/missing.py", run_script("check_coverage.py", self.specs, "--repo", self.repo)[1])


if __name__ == "__main__":
    unittest.main()
