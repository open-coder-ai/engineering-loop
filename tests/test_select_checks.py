"""Tests for select_checks.py: check packs picked from the plan and from the real diff."""
import os

from helpers import RepoCase, run_script, write

PLAN = """# Plan 001: Export

## Tasks
### T01: export endpoint
- Sizing: files [2: src/reports/export.py, tests/test_export.py] · module [src/reports] · public interface [yes] · data or migration [no] · config or CI [no] → [full]

### T02: plain refactor
- Sizing: files [1: src/reports/rows.py] · module [src/reports] · public interface [no] · data or migration [no] · config or CI [no] → [small]

### T03: sign-in page
- Sizing: files [3: src/auth/login.py, web/pages/login.html, package.json] · module [src/auth] · public interface [no] · data or migration [no] · config or CI [no] → [full]
"""


class SelectChecks(RepoCase):
    """select_checks.py against a plan in a specs repo and a diff in the production repo."""

    def setUp(self):
        """Put the plan in a specs repo."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.plan = write(self.project, "001-export/plan.md", PLAN)

    def diff(self, *extra):
        """Run the diff selection against the working tree."""
        return run_script("select_checks.py", "diff", "--base", self.base, "--repo", self.repo, *extra)

    def test_plan_picks_areas_from_the_sizing_flags_and_the_declared_files(self):
        code, out, _ = run_script("select_checks.py", "plan", self.plan)
        self.assertEqual(code, 0, out)
        self.assertIn("checks T01 (plan): api", out)
        self.assertIn("checks T02 (plan): none", out)
        self.assertIn("checks T03 (plan): dependencies, security, ui", out)

    def test_every_pack_it_names_exists(self):
        _, out, _ = run_script("select_checks.py", "plan", self.plan)
        packs = [line.split("pack: ", 1)[1] for line in out.splitlines() if "pack: " in line]
        self.assertTrue(packs)
        for pack in packs:
            self.assertTrue(os.path.exists(pack), pack)

    def test_a_separate_security_review_runs_only_for_security_or_dependencies(self):
        _, out, _ = run_script("select_checks.py", "plan", self.plan, "--task", "T01")
        self.assertIn("security reviewer agent: no", out)
        _, out, _ = run_script("select_checks.py", "plan", self.plan, "--task", "T03")
        self.assertIn("security reviewer agent: yes (dependencies, security)", out)

    def test_a_plain_change_picks_nothing(self):
        write(self.repo, "src/reports/rows.py", "def rows():\n    return [1, 2]\n")
        code, out, _ = self.diff("--plan", self.plan, "--task", "T02")
        self.assertEqual(code, 0, out)
        self.assertIn("checks (diff): none", out)

    def test_diff_picks_areas_from_changed_paths(self):
        write(self.repo, "migrations/0002_add.sql", "select 1;\n")
        write(self.repo, "web/components/Table.tsx", "export {}\n")
        _, out, _ = self.diff()
        self.assertIn("checks (diff): data, ui", out)

    def test_diff_picks_security_from_what_a_line_adds_and_shows_the_line(self):
        write(self.repo, "src/reports/rows.py", "import os\nos.system('ls ' + name)\n")
        _, out, _ = self.diff()
        self.assertIn("- security: src/reports/rows.py adds: os.system('ls ' + name)", out)

    def test_a_word_that_only_looks_risky_does_not_pick_security(self):
        write(self.repo, "src/lexer.py", "def next_token(text):\n    return text.split()[0]\n")
        write(self.repo, "src/authors.py", "AUTHORS = ['a']\n")
        _, out, _ = self.diff()
        self.assertIn("checks (diff): none", out)

    def test_an_area_the_plan_did_not_declare_is_reported(self):
        write(self.repo, "src/reports/rows.py", "password = input()\n")
        code, out, _ = self.diff("--plan", self.plan, "--task", "T02")
        self.assertEqual(code, 1)
        self.assertIn("UNDECLARED by the plan for T02: security", out)

    def test_a_declared_area_is_not_reported(self):
        write(self.repo, "src/reports/api/export.py", "def export(): return 1\n")
        code, out, _ = self.diff("--plan", self.plan, "--task", "T01")
        self.assertEqual(code, 0, out)

    def test_committed_range_is_checked_with_head(self):
        write(self.repo, "package.json", "{}\n")
        head = self.commit("[001] T03: deps")
        _, out, _ = self.diff("--head", head)
        self.assertIn("checks (diff): dependencies", out)

    def test_unknown_task_is_an_input_error(self):
        self.assertEqual(run_script("select_checks.py", "plan", self.plan, "--task", "T09")[0], 2)


if __name__ == "__main__":
    import unittest

    unittest.main()
