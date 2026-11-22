"""Tests for check_sizing.py."""
import os
import unittest

from helpers import RepoCase, run_script, write

PLAN = """# Plan 001: Export

## Tasks
### T01: export
- Do: build it
- Sizing: files [2: src/reports/export.py, tests/test_export.py] · module [src/reports] · public interface [no] · data or migration [no] · config or CI [no] → [small]

### T02: schema
- Sizing: files 3: src/db/models.py, migrations/0002.sql, pyproject.toml · module src/db · public interface yes · data or migration yes · config or CI yes -> full

### T03: mislabelled
- Sizing: files [7] · module [core] · public interface [no] · data or migration [no] · config or CI [no] → [small]

### T04: incomplete
- Sizing: files [1: a.py] · module [core]
"""


class CheckSizing(RepoCase):
    """check_sizing.py against a real diff."""

    def setUp(self):
        """Put the plan in a specs repo, and a source folder in the production repo."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.plan = write(self.project, "001-export/plan.md", PLAN)
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": os.path.join(self.specs, ".none")}
        write(self.repo, "src/reports/__init__.py", "")
        self.base = self.commit("source folder")

    def sizing(self, task, *extra):
        """Run the check for a task against the working tree."""
        return run_script("check_sizing.py", self.plan, task, "--base", self.base, "--repo", self.repo, *extra,
                          env=self.env)

    def test_diff_inside_the_block_passes(self):
        write(self.repo, "src/reports/export.py", "x = 1\n")
        write(self.repo, "tests/test_export.py", "y = 1\n")
        code, out, _ = self.sizing("T01")
        self.assertEqual(code, 0, out)
        self.assertIn("declared 2, actual 2", out)

    def test_files_written_to_the_specs_repo_do_not_count(self):
        write(self.repo, "src/reports/export.py", "x = 1\n")
        write(self.project, "001-export/.run/progress.md", "p\n")
        write(self.project, "engineering-loop.md", "- Small-task line: [5] files\n")
        code, out, _ = self.sizing("T01")
        self.assertEqual(code, 0, out)
        self.assertIn("actual 1", out)

    def test_committed_range_is_checked_with_head(self):
        write(self.repo, "src/reports/export.py", "x = 1\n")
        head = self.commit("[001] T01: export")
        write(self.repo, "unrelated.py", "later work\n")
        code, out, _ = self.sizing("T01", "--head", head)
        self.assertEqual(code, 0, out)

    def test_too_many_files_fails(self):
        for name in ("export.py", "csv.py", "rows.py"):
            write(self.repo, f"src/reports/{name}", "x = 1\n")
        code, out, _ = self.sizing("T01")
        self.assertEqual(code, 1)
        self.assertIn("files: 3 changed, 2 declared", out)

    def test_file_outside_the_module_fails(self):
        write(self.repo, "src/billing/invoice.py", "x = 1\n")
        code, out, _ = self.sizing("T01")
        self.assertEqual(code, 1)
        self.assertIn("module: outside 'src/reports'", out)
        self.assertIn("src/billing/invoice.py", out)

    def test_undeclared_file_in_the_module_is_only_a_note(self):
        write(self.repo, "src/reports/rows.py", "x = 1\n")
        code, out, _ = self.sizing("T01")
        self.assertEqual(code, 0, out)
        self.assertIn("note: changed but not in the declared list: src/reports/rows.py", out)

    def test_undeclared_ci_change_fails(self):
        write(self.repo, ".github/workflows/ci.yml", "on: push\n")
        code, out, _ = self.sizing("T01")
        self.assertEqual(code, 1)
        self.assertIn("config or CI: declared no", out)

    def test_undeclared_migration_fails(self):
        write(self.repo, "src/reports/migrations/0001.py", "x = 1\n")
        code, out, _ = self.sizing("T01")
        self.assertEqual(code, 1)
        self.assertIn("data or migration: declared no", out)

    def test_undeclared_interface_file_fails(self):
        write(self.repo, "src/reports/api.proto", "syntax = 'proto3';\n")
        code, out, _ = self.sizing("T01")
        self.assertEqual(code, 1)
        self.assertIn("public interface: declared no", out)

    def test_declared_yes_allows_the_change(self):
        write(self.repo, "src/db/models.py", "x = 1\n")
        write(self.repo, "migrations/0002.sql", "select 1;\n")
        write(self.repo, "pyproject.toml", "[project]\n")
        code, out, _ = self.sizing("T02")
        self.assertEqual(code, 0, out)

    def test_small_label_on_a_full_block_fails(self):
        code, out, _ = self.sizing("T03")
        self.assertEqual(code, 1)
        self.assertIn("path: declared small", out)
        self.assertIn("module: not checked", out)

    def test_small_task_line_is_read_from_the_settings_in_the_specs_repo(self):
        write(self.project, "engineering-loop.md", "- Small-task line: [8] files\n")
        self.assertEqual(self.sizing("T03")[0], 0)

    def test_small_task_line_can_be_given_a_settings_file(self):
        settings = write(self.specs, "elsewhere.md", "- Small-task line: [8] files\n")
        self.assertEqual(self.sizing("T03", "--settings", settings)[0], 0)

    def test_incomplete_block_is_an_input_error(self):
        code, _, err = self.sizing("T04")
        self.assertEqual(code, 2)
        self.assertIn("incomplete", err)

    def test_unknown_task_is_an_input_error(self):
        code, _, err = self.sizing("T09")
        self.assertEqual(code, 2)
        self.assertIn("no task T09", err)

    def test_unknown_base_is_an_input_error(self):
        code, _, _ = run_script("check_sizing.py", self.plan, "T01", "--base", "nope", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 2)

    def test_build_output_and_ignored_files_do_not_count(self):
        write(self.repo, ".gitignore", "scratch.txt\n")
        self.base = self.commit("ignore file")
        write(self.repo, "src/reports/export.py", "x = 1\n")
        write(self.repo, "src/reports/__pycache__/export.cpython-313.pyc", "bytes")
        write(self.repo, "node_modules/a/index.js", "x\n")
        write(self.repo, "scratch.txt", "x\n")
        code, out, _ = self.sizing("T01")
        self.assertEqual(code, 0, out)
        self.assertIn("actual 1", out)
        self.assertNotIn("pyc", out)


if __name__ == "__main__":
    unittest.main()
