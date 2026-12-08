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
        self.assertTrue(lines[0].startswith("verify-lock: tests locked: ok"), lines[0])
        self.assertTrue(lines[1].startswith("sizing: sizing T01: ok"), lines[1])
        self.assertTrue(lines[2].startswith("select_checks: areas none"), lines[2])
        self.assertIn("security reviewer agent: no", lines[2])
        self.assertTrue(lines[3].startswith("tool-configs: tool configs T01: ok"), lines[3])
        self.assertEqual(lines[4], "task T01: all four checks passed")

    def test_an_undeclared_lint_config_edit_is_refused_and_a_declared_one_passes(self):
        write(self.repo, "src/reports/export.py", "x = 1\n")
        write(self.repo, "ruff.toml", "line-length = 100\n")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("tool-configs: FAILED (exit 1)", out)
        self.assertIn("  - ruff.toml: added; the sizing block of T01 does not list it; add it to a plan task, or leave it", out)
        plan = PLAN.replace("files [2: src/reports/export.py, tests/test_export.py]",
                            "files [3: src/reports/export.py, tests/test_export.py, ruff.toml]")
        write(self.spec, "plan.md", plan)
        code, out, err = self.check()
        self.assertEqual(code, 0, out + err)
        self.assertIn("tool-configs: tool configs T01: ok", out)

    def fix_round(self, findings):
        """Commit the task's code, start a fix round from there and run the check with a findings file."""
        plan = PLAN.replace("files [2: src/reports/export.py, tests/test_export.py]",
                            "files [3: src/reports/export.py, tests/test_export.py, src/reports/pad.py]")
        write(self.spec, "plan.md", plan.replace("config or CI [no] → [small]", "config or CI [no] → [full]", 1))
        write(self.repo, "src/reports/export.py", "x = 1\n")
        started = self.commit("[001] T01: export")
        write(self.repo, "src/reports/export.py", "x = 2\n")
        write(self.repo, "src/reports/extra.py", "e = 1\n")
        path = os.path.join(self.spec, "findings.md")
        write(self.spec, "findings.md", findings)
        return self.check("--fix-base", started, "--findings", path)

    def test_a_fix_round_with_an_unexplained_file_adds_one_line_and_does_not_change_the_verdict(self):
        code, out, err = self.fix_round("blocking: src/reports/export.py:1 wrong\nfindings: 1 blocking, 0 non-blocking\n")
        self.assertEqual(code, 0, out + err)
        lines = out.strip().splitlines()
        extra = [line for line in lines if line.startswith("fix round")]
        self.assertEqual(len(extra), 1, out)
        self.assertTrue(extra[0].startswith("fix round T01: 1 changed file(s) that no finding names"), extra[0])
        self.assertTrue(extra[0].endswith("src/reports/extra.py"), extra[0])
        self.assertEqual(lines[-2], extra[0])
        self.assertEqual(lines[-1], "task T01: all four checks passed")

    def test_a_fix_round_inside_its_findings_prints_nothing_extra(self):
        code, out, err = self.fix_round("blocking: src/reports/export.py:1 and src/reports/extra.py:1 wrong\n"
                                        "findings: 1 blocking, 0 non-blocking\n")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("fix round", out)
        self.assertEqual(out.strip().splitlines()[-1], "task T01: all four checks passed")

    def test_findings_without_a_fix_base_is_a_usage_error(self):
        code, out, err = self.check("--findings", os.path.join(self.spec, "f.md"))
        self.assertEqual(code, 2, out + err)
        self.assertIn("--findings and --output need --fix-base", err)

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
        self.assertIn("select_checks: FAILED (exit 1)", out)
        self.assertIn("  UNDECLARED by the plan for T01: security", out)

    def test_a_failing_check_prints_its_full_text_and_the_others_stay_one_line(self):
        write(self.repo, "tests/test_export.py", "assert export() == 2\n")
        for name in ("a.py", "b.py", "c.py"):
            write(self.repo, f"src/reports/{name}", "x = 1\n")
        code, out, _ = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("verify-lock: FAILED (exit 1)", out)
        self.assertIn("  tests locked: CHANGED", out)
        self.assertIn("  - tests/test_export.py", out)
        self.assertIn("sizing: FAILED (exit 1)", out)
        self.assertIn("files: 4 changed, 2 declared", out)
        self.assertIn("task T01: not passed", out)

    def test_a_passing_sizing_check_still_shows_its_note_lines(self):
        write(self.repo, "src/reports/export.py", "x = 1\n")
        write(self.repo, "tests/test_other.py", "assert 1\n")
        code, out, err = self.check()
        self.assertEqual(code, 0, out + err)
        self.assertIn("sizing: sizing T01: ok", out)
        self.assertIn("  - note: changed but not in the declared list: tests/test_other.py", out)
        self.assertNotIn("run the script alone", out)

    def test_a_check_that_cannot_run_is_exit_2_never_a_pass(self):
        code, out, _ = run_script("check_task.py", self.spec, "--task", "T09", "--base", self.base, "--repo", self.repo,
                                  env=self.env)
        self.assertEqual(code, 2, out)
        self.assertIn("sizing: COULD NOT CHECK (exit 2)", out)
        self.assertNotIn("all four checks passed", out)

    def test_tail_keeps_only_the_last_lines_of_a_failing_check(self):
        for name in ("a.py", "b.py", "c.py"):
            write(self.repo, f"src/reports/{name}", "x = 1\n")
        code, out, _ = self.check("--tail", "2")
        self.assertEqual(code, 1, out)
        self.assertIn("earlier line(s) left out", out)
        self.assertNotIn("  tests locked: CHANGED", out)
        self.assertIn("task T01: not passed", out)

    def test_a_missing_option_is_an_input_error(self):
        self.assertEqual(run_script("check_task.py", self.spec, "--task", "T01")[0], 2)
