"""Tests for verify_record.py: one schema and one policy for verify.md."""
import hashlib
import os
import subprocess
import sys
import tempfile

from helpers import SCRIPTS, RepoCase, run_script, seal, write

sys.path.insert(0, SCRIPTS)
import verify_record  # noqa: E402

SPEC = """# Spec 001: Export

## Requirements
| ID | Requirement | How it is tested |
| --- | --- | --- |
| R1 | When a user clicks Export, the system returns a CSV | unit |
| R2 | When the report is empty, the system returns a header row only | unit |
"""
R1 = "| R1 | - | tests/test_export.py, csv | yes: 1 passed | e | pass | |"
R2 = "| R2 | - | tests/test_export.py, empty | 1 passed | e | pass | |"
TABLE = """
## Every requirement
| ID | Wording (from the spec) | Tests that prove it (file, name) | Ran and passed | Code (file, lines) | Result | Reason |
| --- | --- | --- | --- | --- | --- | --- |
"""


class VerifyRecord(RepoCase):
    """verify_record.py against a spec folder in a specs repo and a production repo."""

    def setUp(self):
        """Put a spec in a specs repo."""
        super().setUp()
        _, project = self.specs_repo()
        self.spec = os.path.join(project, "001-export")
        write(self.spec, "spec.md", SPEC)
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        self.commit("tests")

    def stamp(self):
        """Return the header line for the current candidate."""
        code, out, err = run_script("verify_record.py", "stamp", self.spec, "--repo", self.repo)
        self.assertEqual(code, 0, err)
        return out.strip()

    def record(self, rows=(R1, R2), header=None):
        """Write verify.md with the given header (default: a fresh stamp) and rows."""
        write(self.spec, "verify.md", "# Verify 001: Export\n\n" + (header or self.stamp()) + "\n" + TABLE + "\n".join(rows) + "\n")
        if header is None or verify_record.STAMP_LINE.match(header):  # only a line in the stamp's form can be sealed
            seal(self.spec)

    def check(self, *extra):
        """Run the check and return (exit code, output)."""
        code, out, err = run_script("verify_record.py", "check", self.spec, "--repo", self.repo, *extra)
        return code, out + err

    def refused(self, says, *extra):
        """Assert the check refuses and names the problem."""
        code, out = self.check(*extra)
        self.assertEqual(code, 1, out)
        self.assertIn(says, out)

    def test_a_row_that_copies_the_spec_wording_is_refused_and_an_ids_only_row_stands(self):
        wording = "When a user clicks Export, the system returns a CSV"
        self.record((R1.replace("| - |", f"| {wording} |"), R2))
        self.refused("verify.md: R1 copies the spec's wording; leave that cell '-' and name it by ID only")
        self.record((R1, R2))
        self.assertEqual(self.check()[0], 0)

    def test_a_spec_row_without_a_leading_pipe_needs_its_own_verify_row(self):
        write(self.spec, "spec.md", SPEC + "R3 | When the user has no admin role, the system refuses the export | unit\n")
        self.record()
        self.refused("verify.md: R3 has no row.")

    def test_a_stamped_all_pass_record_stands_and_may_merge(self):
        self.record()
        self.assertEqual(self.check()[0], 0)
        self.assertEqual(self.check("--merge")[0], 0)

    def test_stamp_names_the_commit_the_spec_and_no_tests_lock(self):
        line = self.stamp()
        self.assertIn(f"Commit verified: {self.git('rev-parse', 'HEAD')} · Spec: sha256 ", line)
        self.assertIn("Tests lock: sha256 none", line)
        write(self.spec, "tests-lock.json", "{}\n")
        self.assertNotIn("Tests lock: sha256 none", self.stamp())

    def test_form_problems_are_each_named(self):
        cases = (
            ((R1,), "R2 has no row"),
            ((R1, R2, R2), "R2 has more than one row"),
            ((R1, R2, R2.replace("R2", "R5")), "R5 is not a requirement in the spec"),
            ((R1, R2.replace("| pass |", "|  |")), "result is ''"),
            ((R1, R2.replace("| pass |", "| PASSED |")), "must be exactly pass, fail or cannot tell"),
            ((R1, R2.replace("tests/test_export.py, empty", "")), "names no file"),
            ((R1, R2.replace("tests/test_export.py, empty", "the unit tests")), "names no file"),
            ((R1, R2.replace("| 1 passed |", "| 0 passed, 3 failed |")), "'Ran and passed' says '0 passed, 3 failed'"),
            ((R1, R2.replace("tests/test_export.py, empty", "x.y")), "names no file the production repo has"),
            ((R1, R2.replace("| 1 passed |", "| 2 passed, 1 failed |")), "'Ran and passed' says '2 passed, 1 failed'"),
            ((R1, R2.replace("| 1 passed |", "| 3 passed, 1 error |")), "'Ran and passed' says '3 passed, 1 error'"),
            ((R1, R2.replace("| 1 passed |", "| FAILED |")), "'Ran and passed' says 'FAILED'"),
            ((R1, R2.replace("| 1 passed |", "| yes (0 passed) |")), "'Ran and passed' says 'yes (0 passed)'"),
            ((R1, R2.replace("| 1 passed |", "| no |")), "'Ran and passed' says 'no'"),
            ((R1, R2.replace("| 1 passed |", "| not ok 1 - export |")), "'Ran and passed' says 'not ok 1 - export'"),
            ((R1, R2.replace("| 1 passed |", "| skipped |")), "'Ran and passed' says 'skipped'"),
            ((R1, R2.replace("| 1 passed |", "| . |")), "'Ran and passed' says '.'"),
            ((R1, R2.replace("| 1 passed |", "|  |")), "'Ran and passed' says ''"),
            ((R1, R2.replace("| 1 passed |", "| not run |")), "'Ran and passed' says 'not run'"),
            ((R1, R2.replace("| pass | |", "| fail | |")), "'fail' with no reason"),
            ((R1, R2.replace("| pass | |", "| cannot tell | |")), "'cannot tell' with no reason"),
        )
        for rows, says in cases:
            self.record(rows)
            self.refused(says)

    def ran(self, cell):
        """Record R2 with the given 'Ran and passed' cell."""
        self.record((R1, R2.replace("| 1 passed |", f"| {cell} |")))

    def test_a_test_runners_own_passing_line_is_evidence(self):
        cells = (
            "4 passed, 0 failed", "3 passed", "3 passed, 0 failed, 0 skipped", "yes, 12 passed in 0.4s",
            "yes: 1 passed", "3 passed, 2 skipped", "0 errors, 5 passed", "4 tests passed", "12 passed in 0.4s",
            "Ran 3 tests in 0.01s OK", "Ran 5 tests in 0.01s OK (skipped=4)", "3 passed, exit 0",
            "Tests run: 5, Failures: 0, Errors: 0, Skipped: 0", "Tests run: 5, Failures: 0, Errors: 0, Skipped: 4",
            "Tests: 1 skipped, 2 passed, 3 total", "Test Suites: 1 passed, 1 total Tests: 3 passed, 3 total",
            "test result: ok. 3 passed; 0 failed; 0 ignored", "ok  pkg 0.2s", "ok  github.com/acme/errors 0.2s",
            "3 passing", "5 examples, 0 failures", "5 examples, 0 failures, 2 pending",
            "tests/errors_test.py::test_x PASSED", "3 passed, 0 crashed", "3 passed, interrupted: 0",
            "3 passed, 0 timed out", "3 passed, 0 killed", "3 passed, 0 aborted", "3 passed, timeouts=0 0 timeout",
            "3 passed, crashed=0",
        )
        for cell in cells:
            self.ran(cell)
            self.assertEqual(self.check("--merge")[0], 0, cell)

    def test_a_negation_no_pass_a_failure_a_nonzero_exit_or_no_count_is_not_evidence(self):
        cells = (
            "not passed", "did not pass", "no tests ran", "nothing ran", "0 passed", "passed: 0",
            "tests run: 4, skipped: 4", "Ran 4 tests in 0.01s OK (skipped=4)", "Tests run: 0, Failures: 0, Errors: 0",
            "5 skipped", "5 examples, 0 failures, 5 pending", "3 passed, 1 failed", "3 passed, 1 error",
            "Tests run: 5, Failures: 1, Errors: 0, Skipped: 0", "Tests run: 5, Failures: 0, Errors: 2",
            "FAILED (failures=1)", "FAIL github.com/acme/errors 0.2s", "BUILD FAILED in 3s", "FAILED", "1 error",
            "4 passed, 0 failed, exit 1", "3 passed, exit status 1", "3 passed, returned 2", "3 passed, 4 passed",
            "Tests run: 5, Failures: 0, Errors: 0 and 3 passed", "Ran 3 tests in 0.01s",
            "yes", "Yes: no failures", "PASS", "passed", "OK", "ok", "BUILD SUCCESSFUL in 3s", "skipped",
            "yes (0 passed)", ".", "not run", "3 passed, 1 crashed", "3 passed, interrupted: 2", "3 passed, 10 killed",
            "3 passed, 0 crashed, 1 timed out", "3 passed, aborted: 0, killed",
        )
        for cell in cells:
            self.ran(cell)
            self.refused("'Ran and passed' says", "--merge")

    def test_a_failed_suite_or_a_failure_word_or_any_nonzero_exit_form_is_refused(self):
        cells = (
            "Test Suites: 1 failed, 1 passed, 2 total Tests: 3 passed, 3 total",
            "Test Suites: 1 errored, 1 passed, 2 total Tests: 3 passed, 3 total",
            "Test Files  1 failed, 1 passed (2) Tests  5 passed (5)",
            "3 passed, exit 1", "3 passed, exit code: 1", "3 passed, exit status 1", "3 passed, rc=1",
            "3 passed, status: 1", "3 passed, returned 1", "3 passed, exited with code 2",
            "3 passed, timeout", "3 passed, timed out", "3 passed, then crashed", "3 passed, crash",
            "3 passed, panicked at x", "3 passed, killed", "3 passed, aborted", "3 passed, segmentation fault",
            "3 passed, segfault", "3 passed, core dumped", "3 passed, interrupted", "3 passed, cancelled",
            "3 PASSED, Timed Out",
        )
        for cell in cells:
            self.ran(cell)
            self.refused("'Ran and passed' says", "--merge")

    def test_real_multi_line_summaries_are_evidence_and_gradle_alone_is_not(self):
        cells = (
            "Test Files  1 passed (1) Tests  5 passed (5)",
            "test result: ok. 3 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s "
            "test result: ok. 4 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.01s",
            "test result: ok. 0 passed; 0 failed; 0 ignored test result: ok. 2 passed; 0 failed; 0 ignored",
            "Tests run: 3, Failures: 0, Errors: 0, Skipped: 0 Tests run: 2, Failures: 0, Errors: 0, Skipped: 0",
            "Tests run: 3, Failures: 0, Errors: 0, Skipped: 0 Tests run: 2, Failures: 0, Errors: 0, Skipped: 0 "
            "Results: Tests run: 5, Failures: 0, Errors: 0, Skipped: 0",
            "ok  pkg (cached)", "ok  github.com/acme/errors (cached) ok  github.com/acme/x 0.2s",
        )
        for cell in cells:
            self.ran(cell)
            self.assertEqual(self.check("--merge")[0], 0, cell)
        for cell in (
            "test result: FAILED. 3 passed; 1 failed; 0 ignored",
            "test result: ok. 3 passed; 0 failed; 0 ignored test result: FAILED. 0 passed; 1 failed; 0 ignored",
            "test result: ok. 0 passed; 0 failed; 3 ignored test result: ok. 0 passed; 0 failed; 0 ignored",
            "Tests run: 3, Failures: 0, Errors: 0 Tests run: 2, Failures: 1, Errors: 0 "
            "Results: Tests run: 5, Failures: 1, Errors: 0",
            "Tests run: 3, Failures: 0, Errors: 0, Skipped: 3 Tests run: 2, Failures: 0, Errors: 0, Skipped: 2",
            "ok  pkg (cached) FAIL other 0.1s", "BUILD SUCCESSFUL in 3s", "BUILD SUCCESSFUL",
        ):
            self.ran(cell)
            self.refused("'Ran and passed' says", "--merge")

    def test_a_bare_yes_is_refused_as_insufficient_and_the_cell_is_quoted_to_60_characters(self):
        self.ran("yes")
        self.refused("'Ran and passed' says 'yes'; no test count found; say what ran: the runner's summary line")
        self.ran("x" * 90)
        code, out = self.check()
        self.assertIn("says '" + "x" * 60 + "...'", out)
        self.assertNotIn("x" * 61, out)

    def test_a_long_requirement_id_cell_is_quoted_to_60_characters_in_every_finding(self):
        """D2: the id cell was echoed whole in the unknown-id, duplicate-row and result findings."""
        long_id = "Z" * 90
        bad = R2.replace("R2", long_id).replace("| pass |", "| PASSED |")
        for rows, says in (((R1, R2, bad), " is not a requirement in the spec"),
                           ((R1, R2, bad, bad), " has more than one row"),
                           ((R1, R2, bad), " result is 'PASSED'")):
            with self.subTest(says=says):
                self.record(rows)
                code, out = self.check()
                self.assertEqual(code, 1, out)
                self.assertIn("verify.md: " + "Z" * 60 + "..." + says, out)
                self.assertNotIn("Z" * 61, out)
        self.record((R1, R2.replace("R2", long_id).replace("| pass |", "| fail |")))
        said = "\n".join(verify_record.not_all_pass(self.spec))
        self.assertIn(("Z" * 60) + "... is 'fail' in verify.md", said)
        self.assertNotIn("Z" * 61, said)

    def test_a_long_result_cell_is_quoted_to_60_characters_like_the_ran_cell(self):
        """CodeQL 3 and 4: the finding echoed an agent-written result cell whole."""
        self.record((R1, R2.replace("| pass |", f"| {'y' * 90} |")))
        code, out = self.check()
        self.assertIn("result is '" + "y" * 60 + "...'; it must be exactly pass, fail or cannot tell", out)
        self.assertNotIn("y" * 61, out)
        self.record((R1, R2.replace("| pass |", "| PASSED |")))
        self.refused("result is 'PASSED'; it must be exactly")

    def test_a_tests_cell_may_name_the_test_inside_the_file_or_a_class_whose_file_exists(self):
        write(self.repo, "src/test/java/com/acme/LoginTest.java", "class LoginTest {}\n")
        self.commit("java test")
        for cell in ("tests/test_export.py::test_empty", "tests/test_export.py:test_empty",
                     "tests/test_export.py#test_empty", "tests/test_export.py (test_empty)", "test_export.py",
                     "com.acme.LoginTest", "com.acme.LoginTest#rejectsWrongPassword"):
            self.record((R1, R2.replace("tests/test_export.py, empty", cell)))
            self.assertEqual(self.check("--merge")[0], 0, cell)
        for cell in ("x.y", "com.acme.MissingTest", "tests/nothing.py::test_x", "the export tests"):
            self.record((R1, R2.replace("tests/test_export.py, empty", cell)))
            self.refused("names no file the production repo has", "--merge")

    def lock_tests(self, *files):
        """Lock files of the production repo in the spec folder with the real script."""
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--task", "T01", "--also", *files,
                                    "--repo", self.repo)
        self.assertEqual(code, 0, out + err)

    def test_with_a_tests_lock_a_cell_must_name_a_locked_file_or_a_test_not_readme_or_production_code(self):
        write(self.repo, "src/main.py", "def main(): pass\n")
        write(self.repo, "docs/guide.md", "guide\n")
        self.commit("production files")
        self.lock_tests("tests/test_export.py")
        for cell in ("README.md", "src/main.py", "main.py", "docs/guide.md, empty"):
            self.record((R1, R2.replace("tests/test_export.py, empty", cell)))
            self.refused("names no file the production repo has", "--merge")
        for cell in ("tests/test_export.py, empty", "test_export.py", "command: python -m app export"):
            self.record((R1, R2.replace("tests/test_export.py, empty", cell)))
            self.assertEqual(self.check("--merge")[0], 0, cell)

    def test_with_a_tests_lock_a_tracked_file_that_looks_like_a_test_still_names_evidence(self):
        names = ("tests/test_login.py", "src/__tests__/a.js", "web/login.spec.ts", "pkg/login_test.go",
                 "web/login.test.js", "src/test/java/com/acme/LoginTest.java")
        for name in names:
            write(self.repo, name, "x\n")
        self.commit("more tests")
        self.lock_tests("tests/test_export.py")
        for name in names:
            self.record((R1, R2.replace("tests/test_export.py, empty", name)))
            self.assertEqual(self.check("--merge")[0], 0, name)

    def test_a_dotted_name_is_a_test_module_not_any_file_by_its_stem(self):
        write(self.repo, "docs/README.md", "x\n")
        self.commit("a doc")
        for cell, code in (("see app.README", 1), ("tests.test_export", 0)):
            self.record((R1, R2.replace("tests/test_export.py, empty", cell)))
            self.assertEqual(self.check("--merge")[0], code, cell)

    def test_without_a_tests_lock_any_tracked_file_still_names_evidence(self):
        self.record((R1, R2.replace("tests/test_export.py, empty", "README.md")))
        self.assertEqual(self.check("--merge")[0], 0)

    def test_a_hash_in_a_code_fence_does_not_end_the_requirements_table_section(self):
        fenced = TABLE.replace("## Every requirement\n", "## Every requirement\n\n```sh\n# a comment\n```\n\n")
        text = "# Verify 001: Export\n\n" + self.stamp() + "\n" + fenced + "\n".join((R1, R2)) + "\n"
        write(self.spec, "verify.md", text)
        seal(self.spec)
        self.assertEqual(self.check("--merge")[0], 0)

    def test_a_requirement_proven_by_running_the_program_names_the_command(self):
        self.record((R1, R2.replace("tests/test_export.py, empty", "command: python -m app export --empty")))
        self.assertEqual(self.check("--merge")[0], 0)

    def test_a_named_test_file_must_exist_at_the_verified_commit(self):
        self.record((R1, R2.replace("tests/test_export.py, empty", "tests/test_missing.py, empty")))
        self.refused("names no file the production repo has")
        self.record((R1, R2.replace("tests/test_export.py, empty", "`./tests/test_export.py::test_empty`")))
        self.assertEqual(self.check("--merge")[0], 0)

    def test_a_fail_may_not_open_a_pull_request_and_cannot_tell_may(self):
        self.record((R1, R2.replace("| pass | |", "| cannot tell | prod only |")))
        self.assertEqual(self.check("--pr")[0], 0)
        self.record((R1, R2.replace("| pass | |", "| fail | returns JSON |")))
        self.refused("R2 is 'fail'", "--pr")

    def test_result_is_read_trimmed_and_without_regard_to_case(self):
        self.record((R1, R2.replace("| pass |", "|   Pass  |")))
        self.assertEqual(self.check("--merge")[0], 0)

    def test_header_problems_are_each_named(self):
        good = self.stamp()
        commit = self.git("rev-parse", "HEAD")
        cases = (
            (good.replace(commit, commit[:7]), "full 40-character commit hash"),
            (good.replace("- Commit verified: " + commit + " · ", "- "), "full 40-character commit hash"),
            (good.split(" · Spec:")[0] + " · Tests lock: sha256 none", "64-character hash of spec.md"),
            (good.replace(" · Tests lock: sha256 none", ""), "'Tests lock: sha256'"),
            (good.replace("Tests lock: sha256 none", "Tests lock: sha256 abc"), "'Tests lock: sha256'"),
        )
        for header, says in cases:
            self.record(header=header)
            self.refused(says)

    def test_a_missing_record_and_an_unusable_spec_are_named(self):
        self.refused("has no verify.md")
        self.record()
        write(self.spec, "spec.md", "# Spec 001: Export\n\nno table here\n")
        self.refused("spec.md has no requirement rows")
        write(self.spec, "spec.md", SPEC + "| R1 | Again | unit |\n")
        self.refused("spec.md lists R1 more than once")

    def test_a_later_commit_makes_the_record_stale(self):
        self.record()
        write(self.repo, "src/export.py", "x = 1\n")
        self.commit("a fix after verification")
        self.refused("but the branch is now at")

    def test_an_edited_spec_makes_the_record_stale(self):
        self.record()
        write(self.spec, "spec.md", SPEC.replace("returns a CSV", "returns a TSV"))
        self.refused("spec.md has changed since it was verified")

    def test_a_changed_tests_lock_makes_the_record_stale(self):
        write(self.spec, "tests-lock.json", '{"files": {}}\n')
        self.record()
        self.assertEqual(self.check()[0], 0)
        write(self.spec, "tests-lock.json", '{"files": {"tests/test_export.py": "0"}}\n')
        self.refused("tests-lock.json is not the one that was verified")

    def test_evidence_copied_from_an_older_commit_is_stale(self):
        self.record()
        old = self.stamp()
        write(self.repo, "src/export.py", "x = 1\n")
        self.commit("new work")
        self.record(header=old)
        self.refused("Verify again with a fresh verifier agent")

    def test_a_fail_and_a_cannot_tell_stand_as_records_but_may_not_merge(self):
        self.record((R1.replace("| pass | |", "| fail | returns JSON |"), R2.replace("| pass | |", "| cannot tell | prod only |")))
        self.assertEqual(self.check()[0], 0)
        self.refused("R1 is 'fail' in verify.md. Fix it through the plan stage", "--merge")
        self.refused("R2 is 'cannot tell' in verify.md. The loop may not merge this itself", "--merge")

    def test_outside_a_repository_it_cannot_check(self):
        self.record()
        outside = os.path.dirname(self.repo)
        code, out, err = run_script("verify_record.py", "check", self.spec, "--repo", outside,
                                    env={"GIT_CEILING_DIRECTORIES": os.path.dirname(outside)})
        self.assertEqual(code, 2, out + err)

    def test_a_check_that_stands_says_it_read_the_table_and_ran_no_tests(self):
        self.record()
        for extra, says in (((), "verify record: pass ("), (("--merge",), "verify record: pass to merge (")):
            code, out = self.check(*extra)
            self.assertEqual(code, 0, out)
            self.assertIn(says + "the verifier's table, read as written; this check runs no tests)", out)

    def crlf(self, name):
        """Rewrite a spec folder file with CRLF line endings, as a checkout with core.autocrlf writes it."""
        path = os.path.join(self.spec, name)
        with open(path, "rb") as handle:
            raw = handle.read()
        with open(path, "wb") as handle:
            handle.write(raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))

    def test_the_stamp_reads_the_spec_and_the_tests_lock_the_same_with_either_line_ending(self):
        lock = '{\n  "changes": [],\n  "tasks": {}\n}\n'
        write(self.spec, "tests-lock.json", lock)
        self.record()
        for name in ("spec.md", "tests-lock.json"):
            self.crlf(name)
            self.assertEqual(self.check("--merge")[0], 0, name)
        self.assertEqual(self.stamp().split(" · ")[1:3], [
            f"Spec: sha256 {hashlib.sha256(SPEC.encode()).hexdigest()}",
            f"Tests lock: sha256 {hashlib.sha256(lock.encode()).hexdigest()}"])
        write(self.spec, "spec.md", SPEC.replace("CSV", "TSV").replace("\n", "\r\n"))
        self.refused("spec.md has changed since it was verified")

    def test_a_new_stamp_is_marked_as_hashed_over_the_text_and_only_an_unmarked_one_is_read_as_raw_bytes(self):
        lf, crlf = hashlib.sha256(SPEC.encode()).hexdigest(), hashlib.sha256(SPEC.replace("\n", "\r\n").encode())
        crlf = crlf.hexdigest()
        marked = self.stamp()
        self.assertIn(" · Hashed: text, LF line endings · Verified by", marked)
        unmarked = marked.replace(" · Hashed: text, LF line endings", "")
        self.record(header=unmarked)
        self.assertEqual(self.check("--merge")[0], 0)
        self.record(header=unmarked.replace("Spec: sha256 ", "Spec: sha256 [").replace(" · Tests", "] · Tests"))
        self.assertEqual(self.check("--merge")[0], 0)
        self.crlf("spec.md")
        self.record(header=unmarked.replace(lf, crlf))
        self.assertEqual(self.check("--merge")[0], 0)
        self.record(header=marked.replace(lf, crlf))
        self.refused("spec.md has changed since it was verified", "--merge")
        self.record(header=marked)
        self.assertEqual(self.check("--merge")[0], 0)
        lock = '{\n  "changes": [],\n  "tasks": {}\n}\n'
        write(self.spec, "tests-lock.json", lock.replace("\n", "\r\n"))
        raw = hashlib.sha256(lock.replace("\n", "\r\n").encode()).hexdigest()
        old = unmarked.replace(lf, crlf).replace("Tests lock: sha256 none", f"Tests lock: sha256 {raw}")
        self.record((R1, R2.replace("| pass | |", "| pass | x · Hashed: text, LF line endings · y |")), header=old)
        self.assertEqual(self.check("--merge")[0], 0)
        write(self.spec, "tests-lock.json", lock.replace("\n", "\r\r\n"))
        self.refused("tests-lock.json is not the one that was verified", "--merge")
        write(self.spec, "tests-lock.json", lock.replace("\n", "\r\n"))
        raw = hashlib.sha256(lock.replace("\n", "\r\n").encode()).hexdigest()
        for header in (unmarked.replace(lf, crlf).replace("Tests lock: sha256 none", f"Tests lock: sha256 {raw}"),
                       self.stamp()):
            self.record(header=header)
            self.assertEqual(self.check("--merge")[0], 0, header)
            write(self.spec, "tests-lock.json", lock.replace("\n", "\r\r\n"))
            self.refused("tests-lock.json is not the one that was verified", "--merge")
            write(self.spec, "tests-lock.json", lock.replace("\n", "\r\n"))

    def item(self):
        """Make the spec folder an item of a project."""
        write(self.spec, "item.json", "{}\n")

    def rules(self, *rows):
        """Write a record whose 'Project rules' table holds these rows."""
        header = "\n## Project rules\n| Rule | Its test | The runner's line |\n| --- | --- | --- |\n"
        self.record()
        path = os.path.join(self.spec, "verify.md")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(header + "\n".join(rows) + "\n")

    def test_an_item_record_with_a_project_rules_table_stands(self):
        self.item()
        self.rules("| P1 | tests/test_export.py | 3 passed |")
        self.assertEqual(self.check("--merge")[0], 0)

    def test_an_item_record_without_the_project_rules_table_is_refused_and_a_single_run_is_not(self):
        self.record()
        self.assertEqual(self.check()[0], 0)
        self.item()
        self.refused("'## Project rules' table")

    def test_a_project_rules_table_with_no_row_or_a_missing_cell_or_a_failing_line_is_refused(self):
        self.item()
        self.rules()
        self.refused("has no row")
        self.rules("| P1 | tests/test_export.py | |")
        self.refused("project rule 'P1' needs its test and the runner's line")
        self.rules("| P1 | | 3 passed |")
        self.refused("project rule 'P1' needs its test and the runner's line")
        self.rules("| P1 | tests/test_export.py | 3 passed, 1 failed |")
        self.refused("project rule 'P1': the runner's line is no proof")

    def test_an_item_with_no_rule_tests_passes_with_one_explicit_none_row(self):
        self.item()
        self.rules("| none | none | none |")
        self.assertEqual(self.check("--merge")[0], 0)
        self.rules("| None | | |")
        self.assertEqual(self.check("--merge")[0], 0)
        self.rules("| none | none | none |", "| P1 | tests/test_export.py | 3 passed |")
        self.refused("project rule 'none': the runner's line is no proof")

    def test_the_refusal_of_an_empty_table_and_the_skill_name_the_row_of_a_project_without_rules(self):
        """Live dry run 2: an item of a project whose rules.md holds no rule left the table empty, was refused, and
        parked, because nothing it read named the one row that passes."""
        self.item()
        self.rules()
        self.refused("a project with no rule writes the one row | none | none | none |")
        with open(os.path.join(os.path.dirname(SCRIPTS), "skills", "rules", "project-mode.md"),
                  encoding="utf-8") as handle:
            self.assertIn("writes the one row `| none | none | none |`", " ".join(handle.read().split()))

    def unittest_summary(self, *outcomes):
        """Run a real unittest module whose methods have these outcomes; return its 'Ran' and status lines, joined."""
        bodies = {"pass": "    def test_{n}(self):\n        pass\n",
                  "skip": "    @unittest.skip('offline')\n    def test_{n}(self):\n        pass\n",
                  "xfail": "    @unittest.expectedFailure\n    def test_{n}(self):\n        self.fail('pending')\n",
                  "xpass": "    @unittest.expectedFailure\n    def test_{n}(self):\n        pass\n",
                  "fail": "    def test_{n}(self):\n        self.fail('no')\n"}
        folder = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, folder)
        write(folder, "test_case.py", "import unittest\n\n\nclass Case(unittest.TestCase):\n" + "".join(
            bodies[kind].format(n=n) for n, kind in enumerate(outcomes)))
        result = subprocess.run([sys.executable, "-m", "unittest", "test_case"], cwd=folder, capture_output=True,
                                text=True, check=False, timeout=60)
        lines = [line for line in result.stderr.splitlines() if line.startswith(("Ran ", "OK", "FAILED"))]
        self.assertEqual(len(lines), 2, result.stderr)
        return " ".join(lines)

    def test_unittest_outcomes_are_read_one_by_one_and_an_ordinary_pass_is_needed(self):
        for outcomes in (("skip", "xfail"), ("skip", "xfail", "xfail"), ("skip", "skip", "xfail"), ("skip",),
                         ("xfail",), ("pass", "fail"), ("pass", "xpass")):
            line = self.unittest_summary(*outcomes)
            self.assertIsNotNone(verify_record.ran_verdict(line), line)
            self.ran(line)
            self.refused("'Ran and passed' says", "--merge")
        for outcomes in (("pass",), ("pass", "skip", "xfail"), ("pass", "skip", "xfail", "xfail"),
                         ("pass", "skip", "skip", "xfail"), ("pass", "pass", "skip")):
            line = self.unittest_summary(*outcomes)
            self.assertIsNone(verify_record.ran_verdict(line), line)
            self.ran(line)
            self.assertEqual(self.check("--merge")[0], 0, line)
        for line in ("Ran 2 tests in 0.001s OK (skipped=1, expected failures=1)",
                     "Ran 3 tests in 0.001s OK (skipped=1, expected failures=2)",
                     "Ran 1 test in 0.001s OK (unexpected successes=1)", "Ran 2 tests in 0.001s OK (skipped=1, x=1)",
                     "Ran 2 tests in 0.001s OK (skipped=1, skipped=1)", "Ran 3 tests OK (skipped=\u00b2)",
                     "Ran 3 tests OK (skipped=\u0661)", "Ran 3 tests OK, 1 passed, 2 passed",
                     "Ran 2 tests OK [skipped=2]", "Ran 2 tests in 0.002s OK 2 skipped",
                     "Ran 2 tests in 0.002s OK, 2 skipped", "Ran 2 tests in 0.002s OK - skipped: 2",
                     "Ran 2 tests in 0.002s OK skipped=2", "Ran 2 tests in 0.002s OK (skipped=2",
                     "Ran 2 tests in 0.002s OK {skipped=2}", "Ran 2 tests in 0.002s OK 2 tests skipped",
                     "Ran 2 tests in 0.002s OK [expected failures=2]", "Ran 2 tests in 0.002s OK unexpected successes=2",
                     "Ran 3 tests in 0.002s OK (skipped=1) [expected failures=2]"):
            self.assertIsNotNone(verify_record.ran_verdict(line), line)
        for line in ("Ran 3 tests in 0.001s OK (skipped=1, expected failures=1)",
                     "Ran 4 tests in 0.001s OK (skipped=1, expected failures=2)",
                     "Ran 3 tests in 0.01s OK, 3 passed", "Ran 3 tests in 0.01s\n\nOK",
                     "Ran 3 tests in 0.002s OK [skipped=2]", "Ran 3 tests in 0.002s OK, 1 skipped, expected failures=1",
                     "Ran 5 tests OK (skipped=2); pytest: 3 passed, 2 skipped",
                     "unittest Ran 3 (skipped=2); pytest 4 passed, 2 skipped",
                     "unittest Ran 3 tests in 0.1s OK (skipped=2); pytest 4 passed, 2 skipped",
                     "Ran 3 tests OK (skipped=2) 2 skipped"):
            self.assertIsNone(verify_record.ran_verdict(line), line)
        for line in ("Ran 3 tests OK two skipped", "Ran 3 tests OK 3 deselected", "Ran 3 tests in 0.01s OK, 4 passed"):
            self.assertIsNone(verify_record.ran_verdict(line), f"a stated limit: {line}")

    def test_a_runner_summary_in_the_bun_node_and_jest_forms_is_read(self):
        for line in ("5 pass, 0 fail", "ℹ pass 5\nℹ fail 0", "Tests: 1 todo, 3 passed, 4 total", "3 passed, 1 todo"):
            self.assertIsNone(verify_record.ran_verdict(line), line)
        for line in ("2 pass, 1 fail", "1 passed, 1 failed/errored", "3 passed, 1 failed/errored", "1 passed, 1 errored"):
            self.assertIn("failure", verify_record.ran_verdict(line), line)

    # Each runner's own full green output; the basis is the runner's docs or source, cited in the pull request.
    NODE_GREEN = "\n".join(("\u2139 tests 3", "\u2139 suites 0", "\u2139 pass 3", "\u2139 fail 0", "\u2139 cancelled 0",
                            "\u2139 skipped 0", "\u2139 todo 0", "\u2139 duration_ms 54.6"))
    BUN_GREEN = "\n".join(("test/package.json:", "\u2713 test/package.json [0.88ms]", "", " 4 pass", " 0 fail",
                           " 4 expect() calls", "Ran 4 tests across 1 file. [8.00ms]"))
    GRADLE_GREEN = "\n".join(("> Task :app:compileJava", "> Task :app:compileTestJava", "> Task :app:testClasses",
                              "> Task :app:test", "> Task :app:check", "", "BUILD SUCCESSFUL in 4s",
                              "7 actionable tasks: 7 executed"))

    def test_the_full_green_output_of_node_bun_and_gradle_is_evidence(self):
        for output in (self.NODE_GREEN, self.NODE_GREEN.replace("\u2139", "#"), self.BUN_GREEN, self.GRADLE_GREEN):
            self.assertIsNone(verify_record.ran_verdict(output), output)
            self.ran(output.replace("\n", " "))
            self.assertEqual(self.check("--merge")[0], 0, output)

    def test_a_green_line_paired_with_a_failure_is_refused_in_the_node_bun_and_gradle_forms(self):
        task = "> Task :app:test\n"
        cells = (
            task + "3 tests completed, 1 failed\nBUILD SUCCESSFUL",
            task + "3 tests completed, 1 failed\n\nBUILD   SUCCESSFUL",
            task + "3 TESTS COMPLETED, 1 FAILED\nbuild successful in 2s",
            task + "AppTest > t() FAILED\nBUILD SUCCESSFUL",
            "> Task :app:test FAILED\nBUILD SUCCESSFUL", task + "2 tests completed, 2 failed\nBUILD\tSUCCESSFUL",
            task + "BUILD FAILED in 1s\nBUILD SUCCESSFUL in 3s", task + "BUILD SUCCESSFUL\n1 test failed",
            task + "BUILD SUCCESSFUL\nfailed: 1", "\u2139 tests 3\n\u2139 pass 3\n\u2139 fail 2\n\u2139 cancelled 0",
            "# tests 3\n# pass 1\n# fail 2\n# cancelled 0", "# tests 3\n# pass 3\n# fail 0\n# cancelled 1",
            "#TESTS 3\n#PASS 3\n#FAIL 0\n#CANCELLED  1", "# pass 3\n#cancelled 0\n# fail   2",
            "# pass 3\n# CANCELLED 0\n# FAIL 1", "# pass 3\n# fail 0\n# cancelled 0\n# cancelled 1",
            "# pass 3\n# fail 0\n# cancelled 01", "# pass 3\n# fail 0\n# cancelled 0 # timed out 2",
            " 3 pass\n 1 fail\nRan 4 tests across 1 file.", " 3 PASS\n 2  FAIL\nran 5 tests across 1 file.",
            " 3 pass\n 0 fail\n 1 error\nRan 4 tests across 1 file.",
            " 3 pass\n(fail) a [1ms]\n 0 fail\nRan 3 tests across 1 file.",
            " 3 pass\n 0 fail\n 1 fail\nRan 3 tests across 1 file.",
            "Ran 3 tests across 1 file.", " 3 pass\nRan 3 tests across 1 file.", "Ran 3 tests across 1 file. 0 fail",
            "BUILD SUCCESSFUL", "BUILD SUCCESSFUL in 3s\n3 actionable tasks: 3 executed",
            "> Task :app:test UP-TO-DATE\nBUILD SUCCESSFUL", "> Task :app:test NO-SOURCE\nBUILD SUCCESSFUL",
            "> Task :app:testClasses\n> Task :app:compileTestJava\nBUILD SUCCESSFUL",
            "> Task :app:latest\nBUILD SUCCESSFUL", "> Task :mytest\nBUILD SUCCESSFUL",
            "> Task :app:integrationTest\nBUILD SUCCESSFUL", "> Task :app:test\n0 tests completed\nBUILD SUCCESSFUL",
            "> Task :app:test\n0 TESTS COMPLETED\nBUILD SUCCESSFUL", "> Task :app:test\ntests: 0\nBUILD SUCCESSFUL",
        )
        for cell in cells:
            self.assertIsNotNone(verify_record.ran_verdict(cell), repr(cell))

    def test_two_hundred_ordinary_green_summaries_are_none_of_them_refused(self):
        forms = ("{n} passed", "{n} passed in 0.{n}s", "Ran {n} tests in 0.0{n}s\n\nOK", "Tests: {n} passed, {n} total",
                 "{n} pass\n 0 fail", "Tests run: {n}, Failures: 0, Errors: 0, Skipped: 0", "{n} examples, 0 failures",
                 "test result: ok. {n} passed; 0 failed; 0 ignored", "ok  pkg/p{n} 0.{n}s",
                 "\u2139 pass {n}\n\u2139 fail 0\n\u2139 cancelled 0", "{n} passed, 0 failed, 0 timed out",
                 "Test Files  1 passed (1) Tests  {n} passed ({n})", "{n} tests, {n} passed, 0 failures",
                 "{n} passed (1.{n}s)", "Ran {n} tests across 1 file. [8.00ms]\n {n} pass\n 0 fail")
        cells = [form.format(n=n) for form in forms for n in range(1, 15)]
        cells += [form.format(n=n) for n in (1, 2, 3, 4, 5, 6) for form in (self.NODE_GREEN, self.BUN_GREEN)]
        cells += [self.GRADLE_GREEN, self.NODE_GREEN.replace("\u2139", "#")]
        cells = cells[:200] if len(cells) > 200 else cells
        self.assertEqual(len(cells), 200)
        refused = [cell for cell in cells if verify_record.ran_verdict(cell)]
        self.assertEqual(refused, [])


if __name__ == "__main__":
    import unittest

    unittest.main()
