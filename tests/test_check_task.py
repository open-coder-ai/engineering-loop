"""Tests for check_task.py: the four checks that follow a build task, in one call."""
import os

from helpers import RepoCase, run_script, write

PLAN = """# Plan 001: Export

## Tasks
### T01: export
- Sizing: files [2: src/reports/export.py, tests/test_export.py] · module [src/reports] · public interface [no] · data or migration [no] · config or CI [no] → [small]

### T02: session
- Sizing: files [1: auth/session.py] · module [auth] · public interface [no] · data or migration [no] · config or CI [no] → [small]
"""


class CheckTask(RepoCase):
    """check_task.py over a locked test, a sized task and a diff."""

    def setUp(self):
        """Lock one test in a specs repo and keep the plan beside it."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-export")
        write(self.spec, "plan.md", PLAN)
        write(self.repo, "src/reports/__init__.py", "")
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        tests = self.commit("[001] T01 tests: export")
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": os.path.join(self.specs, ".none")}
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--repo", self.repo, "--task", "T01",
                                    "--commit", tests)
        self.assertEqual(code, 0, out + err)
        self.base = tests

    def check(self, *extra, task="T01"):
        """Run the one-call check against the working tree."""
        return run_script("check_task.py", self.spec, "--task", task, "--base", self.base, "--repo", self.repo,
                          *extra, env=self.env)

    def test_four_passing_checks_print_one_line_each_and_a_verdict(self):
        write(self.repo, "src/reports/export.py", "x = 1\n")
        code, out, err = self.check()
        self.assertEqual(code, 0, out + err)
        lines = out.strip().splitlines()
        self.assertEqual(len(lines), 5, out)
        self.assertTrue(lines[0].startswith("verify-lock: tests locked: pass"), lines[0])
        self.assertTrue(lines[1].startswith("sizing: sizing T01: files declared 2, actual 1"), lines[1])
        self.assertTrue(lines[2].startswith("select_checks: areas none"), lines[2])
        self.assertIn("security reviewer agent: no", lines[2])
        self.assertTrue(lines[3].startswith("tool-configs: tool configs T01: pass"), lines[3])
        self.assertEqual(lines[4], "task T01: all four checks passed")

    def test_an_added_dependency_is_named_on_the_diff_selection_line(self):
        """Review C-S, S-T2: the reviewer is told of each new package; the one-line check no longer cuts the lines."""
        write(self.repo, "src/reports/export.py", "x = 1\n")
        write(self.repo, "requirements.txt", "flask==3.0.0\n")
        plan = PLAN.replace("files [2: src/reports/export.py, tests/test_export.py]",
                            "files [3: src/reports/export.py, tests/test_export.py, requirements.txt]")
        write(self.spec, "plan.md", plan.replace("→ [small]\n\n### T02", "→ [small]\n- Risk: normal · Checks: dependencies\n\n### T02"))
        code, out, err = self.check()
        self.assertEqual(code, 0, out + err)
        line = next(line for line in out.splitlines() if line.startswith("select_checks:"))
        self.assertIn("added dependency in requirements.txt: flask", line, out + err)
        write(self.repo, "requirements.txt", "")
        code, out, err = self.check()
        self.assertNotIn("added dependency", out)

    def test_an_undeclared_lint_config_edit_is_refused_and_a_declared_one_passes(self):
        write(self.repo, "src/reports/export.py", "x = 1\n")
        write(self.repo, "ruff.toml", "line-length = 100\n")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("tool-configs: fail (exit 1)", out)
        self.assertIn("  - ruff.toml: added; the sizing block of T01 does not list it; add it to a plan task, or leave it", out)
        plan = PLAN.replace("files [2: src/reports/export.py, tests/test_export.py]",
                            "files [3: src/reports/export.py, tests/test_export.py, ruff.toml]")
        write(self.spec, "plan.md", plan)
        code, out, err = self.check()
        self.assertEqual(code, 0, out + err)
        self.assertIn("tool-configs: tool configs T01: pass", out)





    def test_the_diff_line_names_the_packs_and_the_security_answer(self):
        write(self.repo, "auth/session.py", "def guard(user):\n    verify_password(user)\n")
        code, out, _ = self.check(task="T02")
        self.assertEqual(code, 0, out)
        line = next(line for line in out.splitlines() if line.startswith("select_checks:"))
        self.assertIn("security", line)
        self.assertIn(os.path.join("checks", "security.md"), line)
        self.assertIn("security reviewer agent: yes (security)", line)

    def test_an_area_the_plan_did_not_declare_prints_the_full_diff_text(self):
        write(self.repo, "auth/session.py", "x = 1\n")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("select_checks: fail (exit 1)", out)
        self.assertIn("  UNDECLARED by the plan for T01: security", out)

    def test_a_failing_check_prints_its_full_text_and_the_others_stay_one_line(self):
        write(self.repo, "tests/test_export.py", "assert export() == 2\n")
        for name in ("a.py", "b.py", "c.py"):
            write(self.repo, f"src/reports/{name}", "x = 1\n")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("verify-lock: fail (exit 1)", out)
        self.assertIn("  tests locked: CHANGED", out)
        self.assertIn("  - tests/test_export.py", out)
        self.assertIn("sizing: sizing T01: files declared 2, actual 4", out)
        self.assertIn("task T01: not passed", out)

    def test_a_passing_sizing_check_still_shows_its_note_lines(self):
        write(self.repo, "src/reports/export.py", "x = 1\n")
        write(self.repo, "tests/test_other.py", "assert 1\n")
        code, out, err = self.check()
        self.assertEqual(code, 0, out + err)
        self.assertIn("sizing: sizing T01: files declared 2, actual 2", out)
        self.assertIn("  - note: changed but not in the declared list: tests/test_other.py", out)
        self.assertNotIn("run the script alone", out)

    def test_git_mode_checks_the_lock_at_the_head_given(self):
        write(self.repo, "src/reports/export.py", "x = 1\n")
        head = self.commit("[001] T01 code: export")
        code, out, err = self.check("--head", head)
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"verify-lock: tests locked: pass (2 locked file(s) unchanged in {head})", out)
        write(self.repo, "tests/test_export.py", "assert export() == 2\n")
        edited = self.commit("[001] T01 edit the locked test")
        code, out, _ = self.check("--head", edited)
        self.assertEqual(code, 1, out)
        self.assertIn("verify-lock: fail (exit 1)", out)

    def test_a_check_that_cannot_run_is_exit_2_never_a_pass(self):
        code, out, _ = run_script("check_task.py", self.spec, "--task", "T09", "--base", self.base, "--repo", self.repo,
                                  env=self.env)
        self.assertEqual(code, 2, out)
        self.assertIn("sizing: error (exit 2)", out)
        self.assertNotIn("all four checks passed", out)

    def test_tail_keeps_only_the_last_lines_of_a_failing_check(self):
        write(self.repo, "tests/test_export.py", "assert export() == 2\n")
        code, out, _ = self.check("--tail", "1")
        self.assertEqual(code, 1, out)
        self.assertIn("earlier line(s) left out", out)
        self.assertNotIn("  tests locked: CHANGED", out)
        self.assertIn("task T01: not passed", out)

    def test_a_missing_option_is_an_input_error(self):
        self.assertEqual(run_script("check_task.py", self.spec, "--task", "T01")[0], 2)
