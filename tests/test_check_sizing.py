"""Tests for check_sizing.py."""
import os
import unittest

import sys

from helpers import SCRIPTS, RepoCase, run_script, write

sys.path.insert(0, SCRIPTS)
import check_sizing  # noqa: E402

PLAN = """# Plan 001: Export

## Tasks
### T01: export
- Do: build it
- Sizing: files [2: src/reports/export.py, tests/test_export.py] · module [src/reports] · public interface [no] · data or migration [no] · config or CI [no] → [small]

### T02: schema
- Sizing: files 3: src/db/models.py, migrations/0002.sql, pyproject.toml · module src/db · public interface yes · data or migration yes · config or CI yes -> full

### T03: mislabelled
- Sizing: files [7] · module [core] · public interface [no] · data or migration [no] · config or CI [no] → [small]

### T05: flat layout, no module folder
- Sizing: files [2: src/app.py, tests/test_app.py] · module [app] · public interface [no] · data or migration [no] · config or CI [no] → [small]

### T06: same, full path
- Sizing: files [2: src/app.py, tests/test_app.py] · module [app] · public interface [no] · data or migration [no] · config or CI [no] → [full]

### T07: module folder, small
- Sizing: files [2: src/reports/export.py, tests/test_export.py] · module [src/reports] · public interface [no] · data or migration [no] · config or CI [no] → [small]

### T08: misspelled path
- Sizing: files [2: src/reports/export.py, tests/test_export.py] · module [src/reports] · public interface [no] · data or migration [no] · config or CI [no] → [smal]

### T04: incomplete
- Sizing: files [1: a.py] · module [core]
"""


class IsTest(unittest.TestCase):
    """C14: the folders and names of other ecosystems' tests are tests too."""

    def test_spec_folders_and_other_ecosystems_names_are_tests(self):
        for path in ("spec/models/user_spec.rb", "spec/helper.rb", "lib/spec/x.rb", "app/user_spec.rb",
                     "src/main/FooTest.java", "src/test/FooTests.java", "App.Tests/OrderTests.cs", "a/FooTest.kt",
                     "tests/x.py", "web/__tests__/a.js", "src/a.test.ts", "src/a.spec.ts", "test_a.py", "a_test.go"):
            self.assertTrue(check_sizing.is_test(path), path)

    def test_ordinary_files_are_not_tests(self):
        for path in ("src/app.py", "lib/inspect.rb", "docs/specification.md", "src/Contest.java", "src/Latest.cs",
                     "specs/plan.md", "src/Footest.java"):
            self.assertFalse(check_sizing.is_test(path), path)

    def test_a_document_under_a_docs_folder_in_a_spec_folder_is_not_a_test(self):
        """D2: docs/spec/*.md was an unlocked test, so A10.11 parked an item that only wrote a spec document."""
        for path in ("docs/spec/api.md", "docs/v2/spec/design.rst", "doc/spec/notes.TXT"):
            self.assertFalse(check_sizing.is_test(path), path)

    def test_everything_else_in_a_spec_or_tests_folder_stays_a_test_whatever_its_extension(self):
        for path in ("spec/fixtures/expected.txt", "spec/fixtures/a.md", "spec/README.md", "spec/data/x.rst",
                     "spec/snap.markdown", "spec/helper.rb", "docs/spec/example.py", "docs/spec/fixtures/a.json",
                     "tests/notes.md", "docs/tests/a.md", "test/golden/b.txt", "spec/models/user_spec.rb"):
            self.assertTrue(check_sizing.is_test(path), path)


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

    def test_a_path_that_is_not_exactly_small_or_full_is_refused(self):
        write(self.repo, "src/reports/export.py", "x = 1\n")
        code, out, err = self.sizing("T08")
        self.assertEqual(code, 2, out + err)
        self.assertIn("'[smal]', not exactly small or full", err)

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

    def test_undeclared_file_in_the_module_is_still_noted_and_fails_a_small_task(self):
        write(self.repo, "src/reports/rows.py", "x = 1\n")
        code, out, _ = self.sizing("T01")
        self.assertEqual(code, 1, out)
        self.assertIn("note: changed but not in the declared list: src/reports/rows.py", out)

    def test_a_declared_file_directly_under_src_does_not_make_the_whole_of_src_the_module(self):
        write(self.repo, "src/app.py", "x = 1\n")
        write(self.repo, "src/other_service/auth.py", "y = 1\n")
        code, out, _ = self.sizing("T06")
        self.assertEqual(code, 1, out)
        self.assertIn("module: outside 'app'", out)
        self.assertIn("src/other_service/auth.py", out)
        self.assertNotIn("src/app.py,", out)

    def test_a_flat_layout_task_that_changes_only_its_declared_files_passes(self):
        write(self.repo, "src/app.py", "x = 1\n")
        write(self.repo, "tests/test_app.py", "y = 1\n")
        for task in ("T05", "T06"):
            code, out, _ = self.sizing(task)
            self.assertEqual(code, 0, out)
            self.assertNotIn("note:", out)

    def test_a_small_task_that_changes_an_undeclared_source_file_fails_and_says_what_to_do(self):
        write(self.repo, "src/reports/export.py", "x = 1\n")
        write(self.repo, "src/reports/rows.py", "x = 1\n")
        code, out, _ = self.sizing("T07")
        self.assertEqual(code, 1, out)
        self.assertIn("path: declared small, but the diff changes files the plan does not declare: "
                      "src/reports/rows.py", out)
        self.assertIn("escalate or update the plan", out)

    def test_a_small_task_swapping_one_declared_source_file_for_a_sibling_fails(self):
        write(self.repo, "src/reports/b.py", "x = 1\n")
        write(self.repo, "tests/test_export.py", "y = 1\n")
        code, out, _ = self.sizing("T07")
        self.assertEqual(code, 1, out)
        self.assertIn("src/reports/b.py", out)

    def test_a_small_task_that_changes_an_undeclared_test_file_only_gets_a_note(self):
        write(self.repo, "src/reports/export.py", "x = 1\n")
        write(self.repo, "tests/test_rows.py", "z = 1\n")
        code, out, _ = self.sizing("T07")
        self.assertEqual(code, 0, out)
        self.assertIn("note: changed but not in the declared list: tests/test_rows.py", out)

    def test_a_correct_small_task_stays_silent(self):
        write(self.repo, "src/reports/export.py", "x = 1\n")
        write(self.repo, "tests/test_export.py", "y = 1\n")
        code, out, _ = self.sizing("T07")
        self.assertEqual(code, 0, out)
        self.assertNotIn("note:", out)

    def test_a_full_task_with_an_undeclared_source_file_in_its_module_is_only_a_note(self):
        write(self.repo, "src/db/models.py", "x = 1\n")
        write(self.repo, "src/db/extra.py", "x = 1\n")
        write(self.repo, "migrations/0002.sql", "select 1;\n")
        code, out, _ = self.sizing("T02")
        self.assertEqual(code, 0, out)
        self.assertIn("note: changed but not in the declared list: src/db/extra.py", out)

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
