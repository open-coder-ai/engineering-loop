"""Tests for check_sizing.py."""
import json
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
        self.assertIn("src/reports/export.py\tsource", out)

    def test_committed_range_is_checked_with_head(self):
        write(self.repo, "src/reports/export.py", "x = 1\n")
        head = self.commit("[001] T01: export")
        write(self.repo, "unrelated.py", "later work\n")
        code, out, _ = self.sizing("T01", "--head", head)
        self.assertEqual(code, 0, out)
        self.assertIn("actual 1", out)
        self.assertNotIn("unrelated.py", out)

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

    def test_the_files_listing_names_each_changed_file_as_test_or_source(self):
        write(self.repo, "src/reports/export.py", "x = 1\n")
        write(self.repo, "tests/test_export.py", "y = 1\n")
        code, out, _ = self.sizing("T01")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.splitlines(), ["sizing T01: files declared 2, actual 2",
                                            "src/reports/export.py\tsource", "tests/test_export.py\ttest"])

    def test_a_hostile_file_name_stays_on_one_line_in_the_listing(self):
        write(self.repo, "src/reports/a\x1b[31m\nfake.py", "x = 1\n")
        code, out, _ = self.sizing("T01")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(out.splitlines()), 2, out)
        self.assertNotIn("\x1b", out)

    def answer(self, **changes):
        """Write a sizing reviewer's answer for T01 after one changed file; return its path."""
        write(self.repo, "src/reports/export.py", "x = 1\n")
        found = {"task": "T01", "declared": 2, "actual": 1, "path": "small", "findings": [], "notes": [],
                 "verdict": "ok"}
        found.update(changes)
        return write(self.project, "001-export/.run/sizing-T01.json", json.dumps(found))

    def test_a_checked_answer_with_no_findings_passes_and_one_with_findings_is_exceeded(self):
        code, out, err = self.sizing("T01", "--check", self.answer())
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("sizing T01: ok (files declared 2, actual 1)", out)
        found = ["files: 3 changed, 2 declared"]
        code, out, _ = self.sizing("T01", "--check", self.answer(findings=found, verdict="exceeded"))
        self.assertEqual(code, 1, out)
        self.assertIn("sizing T01: EXCEEDED", out)
        self.assertIn("- files: 3 changed, 2 declared", out)

    def test_an_answer_that_misreports_a_fact_the_code_reads_is_exit_2_never_a_pass(self):
        for changes in ({"actual": 0}, {"declared": 9}, {"task": "T02"}, {"path": "full"}, {"verdict": "fine"},
                        {"findings": ["x"], "verdict": "ok"}, {"findings": "none"}, {"notes": [1]}):
            code, out, err = self.sizing("T01", "--check", self.answer(**changes))
            self.assertEqual(code, 2, (changes, out, err))
            self.assertIn("does not match the diff", err)

    def test_an_answer_that_is_not_json_or_not_an_object_is_exit_2(self):
        path = self.answer()
        write(self.project, "001-export/.run/sizing-T01.json", "{")
        self.assertEqual(self.sizing("T01", "--check", path)[0], 2)
        write(self.project, "001-export/.run/sizing-T01.json", "[]")
        self.assertEqual(self.sizing("T01", "--check", path)[0], 2)


if __name__ == "__main__":
    unittest.main()
