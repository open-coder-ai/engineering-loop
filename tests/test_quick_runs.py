"""The quick path's own runs (quick_runs.py), and the gate's refusals of the one-line forms the stage commands print."""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from quick_walk import CODE, TEST_FILE, Walk, read

sys.path.insert(0, SCRIPTS)
import onboard_rules  # noqa: E402
import quick_runs  # noqa: E402

UNITTEST = """EF
======================================================================
ERROR: test_limit (test_words.Top.test_limit)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "tests/test_words.py", line 9, in test_limit
    run("--top", "1")
SystemExit: 2

======================================================================
FAIL: test_order (test_words.Top)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "tests/test_words.py", line 14, in test_order
    self.assertEqual(a, b)
AssertionError: 'a' != 'b'
- a
+ b

----------------------------------------------------------------------
Ran 2 tests in 0.001s

FAILED (failures=1, errors=1)
"""
PYTEST = """=========================== short test summary info ============================
FAILED tests/test_words.py::test_limit[1] - AssertionError: assert 1 == 2
FAILED tests/test_words.py::test_limit[2] - AssertionError: assert 1 == 3
ERROR tests/test_other.py::test_order - fixture 'x' not found
2 failed, 1 error in 0.10s
"""


class Lines(unittest.TestCase):
    """What is read from a runner's output."""

    def test_unittest_lines_carry_the_error_that_was_raised(self):
        found = quick_runs.failures(UNITTEST)
        self.assertEqual(quick_runs.line_for("tests/test_words.py::test_limit", found),
                         "ERROR: test_limit (test_words.Top.test_limit) SystemExit: 2")
        self.assertEqual(quick_runs.line_for("tests/test_words.py::test_order", found),
                         "FAIL: test_order (test_words.Top) AssertionError: 'a' != 'b'")

    def test_pytest_summary_lines(self):
        found = quick_runs.failures(PYTEST)
        self.assertIn("assert 1 == 2", quick_runs.line_for("tests/test_words.py::test_limit", found))

    def test_a_test_not_shown_or_shown_twice_gets_no_line(self):
        found = quick_runs.failures(UNITTEST + UNITTEST.replace("test_words.Top", "test_words.Other"))
        for test in ("tests/test_words.py::test_missing", "tests/test_words.py::test_limit",
                     "tests/test_else.py::test_order"):
            self.assertIsNone(quick_runs.line_for(test, found), test)

    def judged(self, baseline, out, code=1):
        """Return what judge_runs makes of one command's output against a baseline.md."""
        with tempfile.TemporaryDirectory() as folder:
            return quick_runs.judge_runs([("t", code, out)], write(folder, "baseline.md", baseline))

    def test_a_new_failure_whose_line_is_part_of_an_old_one_is_new(self):
        old = "`t` exit 1\nFAILED tests/test_a.py::test_x2\n"
        _, red = self.judged(old, "FAILED tests/test_a.py::test_x2\nFAILED tests/test_a.py::test_x\n")
        self.assertIn("FAILED tests/test_a.py::test_x", red[0].splitlines())

    def test_new_fail_lines_of_a_runner_not_read_are_named(self):
        with mock.patch("builtins.print") as said:
            _, red = self.judged("`t` exit 1\n--- FAIL: TestOld\n", "--- FAIL: TestOld\n--- FAIL: TestNew\nok\n")
        self.assertEqual(red, [])
        self.assertEqual(said.call_args.args[1:-1], ("--- FAIL: TestNew",))

    def test_long_input_is_read_in_little_time(self):
        long = 60_000
        outputs = ["FAIL: " + "a" * long, "FAIL: a (" + "a." * long, "FAILED " + "::" * long,
                   "ERROR: t (m.t)\n  x\n" + "a." * long, "a\n" * long]
        started = time.monotonic()
        for out in outputs:
            quick_runs.line_for("t.py::a", quick_runs.failures(out))
            quick_runs.end(out)
        for cell in ("a" * long, "a:" * long, "a: " + " " * long, "a:1-" + "1" * long, "," * long):
            quick_runs.CITED.fullmatch(cell)
        self.assertLess(time.monotonic() - started, 5)

    def test_the_settings_lines_commands(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "s.md", "- Unit tests: `a -q`, then `b`   <!-- `c` -->\n- Integration tests: `none`\n"
                                         "- End-to-end tests: [to detect]\n- Lint / format / type check: ruff check\n"
                                         + "- Install: " + "`" * 60_000 + "\n")
            self.assertEqual(onboard_rules.settings_commands(path, quick_runs.TESTS + quick_runs.LINT),
                             ["a -q", "b", "ruff check"])


class Runs(Walk):
    """The stage commands run the settings' commands themselves."""

    def built(self):
        """Take the run to the builder's tests, written and not yet recorded."""
        spec = self.approved()
        out = self.q("build")
        self.agent(out, "builder-agent", work=lambda _: write(self.repo, "tests/test_slug.py", TEST_FILE))
        return spec

    def settings(self, label, value):
        """Change one line of the settings file, as the person does, and approve it at the next stage's refusal."""
        path = os.path.join(self.project, "engineering-loop.md")
        lines = [line for line in read(path).splitlines() if not line.startswith(f"- {label}:")]
        write(self.project, "engineering-loop.md", "\n".join([*lines, f"- {label}: {value}"]) + "\n")
        out = self.q("build", code=2)
        self.allow(next(line.strip() for line in out.splitlines() if "check_backlog.py" in line))

    def test_a_test_that_does_not_fail_is_never_recorded(self):
        self.built()
        self.code_files()  # the behaviour is there, so the new test passes
        out = self.q("red", "--test", "tests/test_slug.py::test_words", code=1)
        self.assertIn("NOT RECORDED: tests/test_slug.py::test_words", out)
        self.assertNotIn("git add", out)

    def test_one_line_given_by_hand_stays_for_one_test(self):
        self.built()
        self.q("red", "--test", "a::b", "--test", "a::c", "--output", "FAIL: b AssertionError", code=2)
        out = self.q("red", "--test", "tests/test_slug.py::test_words", "--output", "FAIL: test_words AssertionError")
        self.assertIn("git add", out)

    def test_a_command_the_gate_refuses_is_not_run(self):
        self.built()
        self.settings("Unit tests", "`git push origin main`")
        out = self.q("red", "--test", "tests/test_slug.py::test_words", code=1)
        self.assertIn("COULD NOT RUN", out)
        self.assertIn("default branch", out)

    def test_a_command_past_the_time_is_said_so(self):
        with mock.patch.object(quick_runs.loop_gate_hook, "judged", return_value=""):
            code, why = quick_runs.one(f'"{sys.executable}" -c "import time; time.sleep(3)"', self.repo, 1)
        self.assertEqual((code, why), (None, "did not finish in 1 s"))

    def test_a_tool_that_is_missing_could_not_run_and_is_never_a_red_suite(self):
        spec = self.approved()
        self.settings("Unit tests", "`no-such-runner-here test`")
        out = self.q("build")
        self.assertIn("COULD NOT RUN: not found or not runnable", out)
        self.assertIn("Baseline by hand", out)
        self.assertFalse(os.path.exists(os.path.join(spec, ".run", "handoff", "baseline.md")))

    def test_a_red_suite_goes_back_to_the_builder(self):
        spec = self.built()
        self.run_line(self.q("red", "--test", "tests/test_slug.py::test_words"), "git add")
        out = self.q("check-task", code=1)  # no code yet: the suite is red
        self.assertIn("fix-checks.md", out)
        self.assertIn("test_words", read(spec, ".run", "prompts", "fix-checks.md"))

    def test_a_line_the_lead_types_replaces_no_run_that_can_be_made(self):
        self.built()
        self.run_line(self.q("red", "--test", "tests/test_slug.py::test_words"), "git add")
        self.q("check-task", "--tests", "Ran 1 test in 0.001s OK", code=1)

    def test_a_regression_after_verify_gives_no_push_line(self):
        spec = self.built()
        self.run_line(self.q("red", "--test", "tests/test_slug.py::test_words"), "git add")
        self.code_files()
        self.commit_reviewed()
        out = self.asked
        self.agent(out, "verifier-agent", "written", lambda _: write(spec, "verify.md", self.table(spec)))
        self.settings("Unit tests", "`python3 -m unittest discover -s nowhere`")
        out = self.q("sealed", code=1)
        self.assertIn("no failing test found", out)  # the folder is not there: nothing a runner names
        self.assertNotIn("git push", out)

    def test_cited_lines_come_from_tracked_files_of_the_checkout_only(self):
        write(self.repo, "untracked.py", "token = 1\n")
        rows = "".join(f"| R{n} | - | {cell} | ok | slug.py:2 | pass | |\n" for n, cell in enumerate(
            ("untracked.py: token", "../outside.py:1", "tests/test_slug.py: nothing", "/etc/passwd:1"), 1))
        verify = write(self.home, "verify.md", "## Every requirement\n| ID | W | T | R | C | Result | Reason |\n"
                                               "| --- | --- | --- | --- | --- | --- | --- |\n" + rows)
        out = quick_runs.cited(self.repo, verify)
        self.assertIn("return text", out)
        self.assertIn("Open these yourself", out)
        self.assertNotIn("token = 1", out)
        self.assertNotIn("root:", out)


    def test_a_cited_path_written_with_backslashes_is_the_tracked_file(self):
        write(self.repo, "pkg/held.py", "HELD = 1\n")
        self.git("add", "pkg/held.py")
        verify = write(self.home, "verify.md", "## Every requirement\n| ID | W | T | R | C | Result | N |\n"
                       "| --- | --- | --- | --- | --- | --- | --- |\n| R1 | - | pkg\\held.py:1 | ok | - | pass | |\n")
        self.assertIn("HELD = 1", quick_runs.cited(self.repo, verify))

    def test_a_cell_that_cites_no_file_is_passed_over(self):
        for number, cell in enumerate(("-", "the lock verifies", ":12", "slug.py:1; -"), 1):
            verify = write(self.home, f"verify{number}.md", "## Every requirement\n| ID | W | T | R | C | Result | N |\n"
                           f"| --- | --- | --- | --- | --- | --- | --- |\n| R1 | - | {cell} | ok | - | pass | |\n")
            out = quick_runs.cited(self.repo, verify)
            self.assertEqual("slugify" in out, cell.startswith("slug.py"), (cell, out))

    def test_a_file_nobody_committed_is_found_in_the_fresh_checkout(self):
        spec = self.built()
        self.run_line(self.q("red", "--test", "tests/test_slug.py::test_words"), "git add")
        write(self.repo, "joiner.py", "JOIN = '-'\n")  # the code needs it, and no commit holds it
        write(self.repo, "slug.py", "from joiner import JOIN\n\n\ndef slugify(text):\n"
                                    "    return JOIN.join(text.lower().split())\n")
        self.commit_reviewed()
        self.agent(self.asked, "verifier-agent", "written", lambda _: write(spec, "verify.md", self.table(spec)))
        out = self.q("sealed", code=1)
        self.assertIn("is red", out)
        self.assertNotIn("git push", out)


class Rules(unittest.TestCase):
    """What a path or a command becomes in an offered rule."""

    def test_an_absolute_folder_in_each_system(self):
        self.assertEqual(onboard_rules.rule_path("/home/a b/x"), "//home/a b/x")
        self.assertEqual(onboard_rules.rule_path("C:\\Users\\a\\x"), "//c/Users/a/x")
        self.assertEqual(onboard_rules.rule_path("/srv/x (1)"), "")

    def test_an_edit_rule_is_never_offered_without_the_two_ask_rules_before_it(self):
        for specs, project in (("/s", "p"), ("/s (1)", "p"), ("/s", "p[1]"), ("C:\\s", "p")):
            with self.subTest(specs=specs, project=project):
                allow, ask, edit = onboard_rules.more_rules([], specs, project)
                self.assertEqual([rule for rule in allow if rule.startswith("Edit(")], [])
                lines = [line.strip() for line in onboard_rules.rules_block([], specs, project)]
                offered = [at for at, line in enumerate(lines) if line.startswith("Edit(") and line in edit]
                if not offered:
                    self.assertEqual(edit, [])
                    continue
                for name in (".run/handoff/baseline.md)", ".run/reply-*)", "findings-*)", "critic-review.json)",
                             ".run/prompts/**)"):
                    (at,) = [at for at, line in enumerate(lines) if line.startswith("Edit(") and line.endswith(name)]
                    self.assertLess(at, min(offered), name)
                self.assertIn("under ASK, not Allow", " ".join(lines))

    def test_only_a_plain_test_command_gets_a_rule_and_never_an_interpreter_alone(self):
        given = ["make test", "python3", "bash", "gh run", "cd x && pytest", "pytest tests/*", "npm test"]
        rules = onboard_rules.more_rules(given, "/specs", "p")[0]
        self.assertEqual([r for r in rules if r.startswith("Bash(") and "scripts" not in r and "git" not in r],
                         ["Bash(make test *)", "Bash(npm test *)"])


class Refused(Walk):
    """The gate reads a printed line whole, and refuses in it what it refused one command at a time."""

    def denied(self, line, words):
        out = self.judge(line)
        self.assertIn('"deny"', out, line)
        self.assertIn(words, out, line)

    def add(self, name, extra=""):
        """Return the one-line commit of a file."""
        return f"git add -- {name} && git commit {extra}-s -m 'feat: slug T01 x'"

    def test_the_one_line_commit(self):
        spec = self.approved()
        self.build(spec)
        write(self.repo, "tests/test_slug.py", TEST_FILE.replace("'a-b'", "'A b'"))
        self.denied(self.add("tests/test_slug.py"), "tests locked")
        write(self.repo, "tests/test_slug.py", TEST_FILE)
        write(self.repo, "other.py", "x = 1\n")
        self.denied(self.add("other.py"), "does not declare")
        self.denied(self.add("other.py", "--no-verify "), "--no-verify")

    def test_the_one_line_commit_before_a_red_run(self):
        self.approved()
        write(self.repo, "slug.py", CODE)
        self.denied(self.add("slug.py"), "no red test run is recorded")

    def test_push_and_pull_request_lines(self):
        spec = self.approved()
        self.build(spec)
        self.commit_reviewed()
        sealed = self.verified(spec)
        line = next(row for row in sealed.splitlines() if row.startswith("then: git push"))[len("then: "):]
        self.denied(line.replace("loop/slug", "main", 1), "default branch")
        create = self.open_pr(sealed)
        write(self.repo, "slug.py", CODE + "\n# changed after verify\n")
        self.commit("after verify")
        self.denied(create, "verified")


class Ci(Walk):
    """The pull request line ends the run only where the project has no CI; else passed follows passed checks."""

    def created(self):
        spec = self.approved()
        self.build(spec)
        self.commit_reviewed()
        return self.open_pr(self.verified(spec))

    def test_with_ci_the_checks_are_watched_and_only_their_success_records_passed(self):
        write(self.repo, ".github/workflows/ci.yml", "on: push\n")
        self.commit("ci")
        self.git("push", "-q", "origin", "main")
        create = self.created()
        self.assertNotIn("quick_step.py done", create)
        self.assertIn("gh pr create", create)


if __name__ == "__main__":
    unittest.main()
