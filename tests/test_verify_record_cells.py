"""verify.md's result cells, `command:` proofs and Rust inline tests: what is read, and the attack list refused."""
import os
import sys

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import verify_record_form  # noqa: E402

SPEC = "# Spec\n\n## Requirements\n| ID | Requirement |\n| --- | --- |\n| R1 | The help names --export |\n"
PLAN = ("# Plan\n\n## Requirement coverage\n| ID | Where | Tests to write |\n| --- | --- | --- |\n"
        "| R1 | README.md | {tests} |\n")
RUST = """pub fn parse(s: &str) -> usize { s.len() }

#[cfg(test)]
mod tests {
    #[test]
    fn parses_empty() { assert_eq!(super::parse(""), 0); }

    #[test]
    #[ignore]
    fn parses_slow() {}

    // #[test]
    // fn parses_commented() {}
    /* #[test]
       fn parses_blocked() {} */

    fn helper() {}
}
"""
RESULT_ATTACKS = (
    "pass?", "PASS?", "mostly pass", "not pass", "not **pass**", "", "**pass**?", "**pass", "pass**", "*pass**",
    "~~pass~~", "<del>pass</del>", "passed", "pass / fail", "pass (mostly)", "pass (see notes)",
    "pass (see R1 failing)", "pass (see R1), fails on empty", "pass (see R1) (not)", "pass (not run)", "p**a**ss",
    "`pass`", "p\u0430ss", "pass\u200b", "**fail**", "fail (see R1)", "**cannot tell**", "**not pass**",
    "** pass **",
)
COMMAND = "command: app --help"
COMMAND_ATTACKS = (  # (the 'Tests that prove it' cell, the 'Ran and passed' cell)
    (COMMAND, "exit 0"), (COMMAND, "printed `--export`"), (COMMAND, "exit 0, printed ``"),
    (COMMAND, "exit 0, printed ` `"), (COMMAND, "exit 0, no output"), (COMMAND, "exit 1, printed `--export`"),
    (COMMAND, "exit 0, printed --export"), (COMMAND, "exit 0, not printed `--export`"),
    (COMMAND, "exit 0, printed `--export` but wrongly"), (COMMAND, "exit 0, should print `--export`"),
    (COMMAND, "exit 0?, printed `--export`"), (COMMAND, "exit 0, exit 1, printed `--export`"),
    (COMMAND, "exit 2 (required), printed `--export`"), (COMMAND, "exit 0, `5 failed`"),
    (COMMAND, "exit 0, `0 tests`"), (COMMAND, "exit 0, `OK (0 tests, 0 assertions)`"),
    (COMMAND, "`exit 0`, printed `--export`"), ("command:", "exit 0, printed `--export`"),
    ("`command:`", "exit 0, printed `--export`"), ("the help", "exit 0, printed `--export`"),
)
PROOFS = (
    "exit 0, printed `--export`", "printed `--export`, exit 0", "exit code 0; output: `--export  write a CSV`",
    "exit status 0, stdout `a` `b`", "exit 2 (as required), stderr: `usage: app [--export]`",
    "exit 0, no output (as required)",
)


ERROR_OUTPUTS = (  # exit 0, and the output is itself the report of a failure, or nothing at all
    "Traceback (most recent call last)", "bash: app: command not found", "panic: x", "FAIL", "Segmentation fault",
    "error: no such file", "app: error: unrecognised argument", "Error: ENOENT", "fatal: not a repository",
    "not run", "...", "\u2026", "build failed", "Exception in thread main", '{"error": "boom"}', "core dumped",
    "cat: x: No such file or directory", "Permission denied", "did not start", "Killed",
)
HONEST_OUTPUTS = (
    "usage: app [--error-format json] FILE", "  -e, --error  show error details", "usage: app [--fail-fast]",
    "- 0.3.1: fixed the error message on empty input", '{"errors": [], "failed": 0, "error": null}',
    '{"status": "ok", "items": []}', "[]", "0", "0 errors, 0 warnings",
)


class Cells(RepoCase):
    """problems() on one requirement and one row."""

    def setUp(self):
        super().setUp()
        _, project = self.specs_repo()
        self.spec = os.path.join(project, "001-help")
        write(self.spec, "spec.md", SPEC)
        write(self.spec, "plan.md", PLAN.format(tests="none: proven by command"))
        write(self.repo, "README.md", "help\n")
        write(self.repo, "src/lib.rs", RUST)
        write(self.repo, "tests/test_help.py", "x\n")
        self.sha = self.commit("files")

    def found(self, tests="tests/test_help.py", ran="1 passed", result="pass"):
        row = f"| R1 | - | {tests} | {ran} | a.py:1 | {result} |  |"
        write(self.spec, "verify.md", (
            f"# Verify\n\n- Commit verified: {self.sha} · Spec: sha256 {'0' * 64} · Tests lock: sha256 none\n\n"
            "## Every requirement\n| ID | Wording | Tests | Ran | Code | Result | Reason |\n"
            f"| --- | --- | --- | --- | --- | --- | --- |\n{row}\n"))
        return verify_record_form.problems(self.spec, self.repo)

    def test_a_decorated_pass_is_read(self):
        for result in ("pass", "PASS", "**pass**", "__pass__", "*pass*", "pass (see R1)", "**pass** (see R1, R2)",
                       "**pass (see R1 and R2)**"):
            with self.subTest(result):
                self.assertEqual(self.found(result=result), [])

    def test_attack_list_of_result_cells(self):
        for result in RESULT_ATTACKS:
            with self.subTest(repr(result)):
                self.assertTrue(self.found(result=result))

    def test_a_command_row_proves_a_requirement_with_no_test_in_the_plan(self):
        for ran in PROOFS:
            with self.subTest(ran):
                self.assertEqual(self.found(COMMAND, ran), [])

    def test_attack_list_of_command_rows(self):
        for tests, ran in COMMAND_ATTACKS:
            with self.subTest(f"{tests} | {ran}"):
                self.assertTrue(self.found(tests, ran))

    def test_an_exit_0_whose_output_is_an_error_proves_nothing_unless_required(self):
        for output in ERROR_OUTPUTS:
            with self.subTest(output):
                self.assertTrue(self.found(COMMAND, f"exit 0, printed `{output}`"))
                self.assertEqual(self.found(COMMAND, f"exit 0, printed `{output}` (as required)"), [])

    def test_output_that_only_mentions_an_error_still_proves(self):
        for output in HONEST_OUTPUTS:
            with self.subTest(output):
                self.assertEqual(self.found(COMMAND, f"exit 0, printed `{output}`"), [])

    def test_a_command_never_counts_where_the_plan_has_a_test(self):
        for tests in ("unit: the help text", "pin: unchanged", "", "-", "command and unit: tests/test_help.py"):
            with self.subTest(tests):
                write(self.spec, "plan.md", PLAN.format(tests=tests))
                self.assertIn("plan", " ".join(self.found(COMMAND, PROOFS[0])))
        os.remove(os.path.join(self.spec, "plan.md"))
        self.assertTrue(self.found(COMMAND, PROOFS[0]))

    def test_a_rust_inline_test_names_evidence_under_a_tests_lock(self):
        write(self.spec, "tests-lock.json", '{"changes": [], "tasks": {"T01": {"files": {"tests/test_help.py": "'
              + "0" * 64 + '"}}}}')
        for cell in ("src/lib.rs: tests::parses_empty", "`src/lib.rs::tests::parses_empty`"):
            with self.subTest(cell):
                self.assertEqual(self.found(cell, "test result: ok. 1 passed; 0 failed"), [])
        for cell in ("src/lib.rs", "src/lib.rs: tests::helper", "src/lib.rs: tests::parses_slow",
                     "src/lib.rs: tests::parses_commented", "src/lib.rs: tests::parses_blocked",
                     "src/lib.rs: tests::missing", "src/lib.rs: other::parses_empty",
                     "src/nothing.rs: tests::parses_empty", "README.md: tests::parses_empty"):
            with self.subTest(cell):
                self.assertTrue(self.found(cell))


if __name__ == "__main__":
    import unittest
    unittest.main()
