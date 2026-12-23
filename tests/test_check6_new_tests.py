"""CHECK6-NEW-TESTS: check 6 does not fail a command for a test folder the backlog says a feature will make.

A command naming a folder that a feature makes later (tests/invariants, tests/e2e) is "not run", with the reason.
A path the backlog does not name, a command that exists and fails, and one that runs nothing in a folder the backlog
does not name all still fail. Also: an npm install that fails in the box gets a plain cause, and a node project whose
commands passed no longer reads "not provisioned ... run npm ci".
"""
import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import preflight_commands  # noqa: E402
import preflight_commands_new  # noqa: E402
import preflight_commands_why  # noqa: E402
import toolchain  # noqa: E402
import verify_box  # noqa: E402
from test_check6_cause import PRE, Project  # noqa: E402

BACKLOG = ("# Backlog: demo\n\n## M1: first\n\n### W001: skeleton\n- Goal: the package\n\n"
           "### W002: invariants\n- Goal: rule tests\n- Must:\n  - tests/invariants/test_rules.py proves P1\n\n"
           "### W003: flow\n- Goal: end to end\n- Must:\n  - `tests/e2e` runs the whole flow\n")
UNIT = "`python3 -m unittest discover -s tests -q`"
INVARIANTS = "`python3 -m unittest discover -s tests/invariants -q`"
END_TO_END = "`python3 -m unittest discover -s tests/e2e -q`"
NPM_TAIL = ("Warning: Ignoring extra certs from <bundle>, load failed: "
            "error:8000000D:system library::Permission denied\n"
            "npm error Exit handler never called!\n"
            "npm error This is an error with npm itself. Please report this error at:\n")


@contextlib.contextmanager
def tempfile_dir():
    """A folder standing for a clone."""
    with tempfile.TemporaryDirectory() as folder:
        yield folder


class Folder(Project):
    """The fresh project of the check 6 cause tests, with a split folder that holds a backlog.md."""

    def setUp(self):
        super().setUp()
        self.folder = os.path.join(self.top, "split")
        write(self.folder, "backlog.md", BACKLOG)

    def check(self, **commands):
        """Run check 6 with a split folder in the context; return (status, text)."""
        label = lambda name: name.replace("_", " ").replace("End to end", "End-to-end")  # noqa: E731
        lines = "".join(f"- {label(name)}: {value}\n" for name, value in commands.items())
        return preflight_commands.check_commands({"root": self.root, "pre": PRE + lines, "timeout": 120,
                                                  "repo_only": False, "folder": self.folder})

    def commit(self):
        """Commit what the test wrote into the project."""
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x.y", "commit", "-qm", "more"], cwd=self.root,
                       check=True, capture_output=True)


class NotYetThere(Folder):
    """A command naming a folder the backlog says a feature makes."""

    def test_a_folder_a_feature_makes_is_not_run_and_not_failed(self):
        """The wrong case: the folder is missing, the command would exit, and the person had to approve again."""
        status, text = self.check(Unit_tests=UNIT, Rule_tests=INVARIANTS, End_to_end_tests=END_TO_END)
        self.assertEqual(status, "pass", text)
        self.assertIn("1 command(s) ran and passed", text)
        for part in ("tests/invariants does not exist yet", "(W002)", "tests/e2e does not exist yet", "(W003)",
                     "not run"):
            self.assertIn(part, text)

    def test_every_command_not_run_is_skipped_not_passed(self):
        """Nothing ran: the line must not say a command passed."""
        status, text = self.check(Rule_tests=INVARIANTS)
        self.assertEqual(status, "skipped", text)
        self.assertIn("no command ran", text)
        self.assertNotIn("passed", text)

    def test_the_same_folder_fails_when_the_backlog_does_not_name_it(self):
        """The control: a typo or a forgotten folder is not named, so it is still a failure."""
        write(self.folder, "backlog.md", BACKLOG.replace("tests/invariants", "tests/rules"))
        status, text = self.check(Unit_tests=UNIT, Rule_tests=INVARIANTS)
        self.assertEqual(status, "fail", text)
        self.assertIn("tests/invariants", text)

    def test_a_path_that_exists_and_fails_still_fails_though_the_backlog_names_it(self):
        write(self.root, "tests/invariants/test_rules.py", "import unittest\n\n\nclass T(unittest.TestCase):\n"
              "    def test_p1(self):\n        self.assertEqual(1, 2)\n")
        self.commit()
        status, text = self.check(Unit_tests=UNIT, Rule_tests=INVARIANTS)
        self.assertEqual(status, "fail", text)
        self.assertIn("exited", text)

    def test_one_named_path_and_one_unnamed_path_fail(self):
        """Only a command whose every missing path is named waits."""
        status, text = self.check(Unit_tests=UNIT, Rule_tests="`python3 -m unittest tests/invariants tests/nope`")
        self.assertEqual(status, "fail", text)

    def test_exit_5_in_a_folder_that_exists_fails_even_when_named(self):
        """Review 5: pytest -k nothere in an existing named folder is a failure, never not run."""
        write(self.root, "tests/e2e/stub.py", "import sys\nprint('no tests ran in 0.01s')\nsys.exit(5)\n")
        self.commit()
        status, text = self.check(Unit_tests=UNIT, End_to_end_tests="`python3 tests/e2e/stub.py`")
        self.assertEqual(status, "fail", text)

    def test_an_exit_other_than_five_fails(self):
        write(self.root, "tests/e2e/stub.py", "import sys\nprint('no tests ran')\nsys.exit(1)\n")
        self.commit()
        status, text = self.check(Unit_tests=UNIT, End_to_end_tests="`python3 tests/e2e/stub.py`")
        self.assertEqual(status, "fail", text)

    def test_a_command_with_a_path_that_exists_runs(self):
        """Review 1: `unittest tests/e2e tests/unit` with tests/unit present must run and fail on the missing one."""
        write(self.root, "tests/unit/test_a.py", "")
        self.commit()
        status, text = self.check(Unit_tests=UNIT, End_to_end_tests="`python3 -m unittest tests/e2e tests/unit`")
        self.assertEqual(status, "fail", text)

    def test_a_compound_command_runs(self):
        """Review 1: &&, ||, ; and | never skip: the other half of the line still has to pass."""
        for joined in ("python3 -c 'import sys; sys.exit(3)' && python3 -m unittest discover -s tests/e2e",
                       "python3 -m unittest discover -s tests/e2e && false",
                       "python3 -m unittest discover -s tests/e2e; false",
                       "python3 -m unittest discover -s tests/e2e | cat"):
            status, text = self.check(Unit_tests=UNIT, End_to_end_tests=f"`{joined}`")
            self.assertNotIn("not run", text, joined)  # the pipe's exit is cat's, so only the others must fail
            self.assertEqual(status, "pass" if "| cat" in joined else "fail", f"{joined}: {text}")

    def test_a_typo_under_an_existing_folder_fails(self):
        """Review 3: tally/sub exists, so a backlog line "Makes tally/sub" does not excuse tally/sub/typo."""
        write(self.root, "tally/sub/__init__.py", "")
        self.commit()
        write(self.folder, "backlog.md", "### W001: a\n- Must:\n  - Makes tally/sub, the package\n")
        status, text = self.check(Unit_tests=UNIT, End_to_end_tests="`python3 -m unittest discover -s tally/sub/typo`")
        self.assertEqual(status, "fail", text)

    def test_a_sentence_ending_in_the_path_names_it(self):
        """Review 4: "Makes tests/e2e." names the folder."""
        write(self.folder, "backlog.md", BACKLOG.replace("`tests/e2e` runs the whole flow", "Makes tests/e2e."))
        status, text = self.check(Unit_tests=UNIT, End_to_end_tests=END_TO_END)
        self.assertEqual(status, "pass", text)
        self.assertIn("(W003)", text)

    def test_text_before_any_item_and_the_two_labelled_lines_name_nothing(self):
        """Review 2: a note above the first item, a "Not doing" line and an "Out of scope" line are not making it."""
        for text in ("Notes: tests/e2e comes later.\n\n### W001: a\n- Goal: x\n",
                     "### W001: a\n- Goal: x\n- Not doing: tests/e2e (W004)\n",
                     "### W001: a\n- Goal: x\n- Must:\n  - Out of scope: tests/e2e\n"):
            write(self.folder, "backlog.md", text)
            status, why = self.check(Unit_tests=UNIT, End_to_end_tests=END_TO_END)
            self.assertEqual(status, "fail", f"{text!r}: {why}")


class Names(unittest.TestCase):
    """What counts as a path a command names and as a backlog that names it."""

    def test_words_of(self):
        words = preflight_commands_new.words_of
        self.assertEqual(words(".venv/bin/python -m pytest --cov=src/pkg tests/e2e/test_a.py::test_x -q"),
                         ["pytest", "tests/e2e/test_a.py"])

    def test_a_name_must_be_a_whole_path(self):
        named = preflight_commands_new.named_by
        self.assertEqual(named(BACKLOG, "tests/invariants"), "W002")
        self.assertEqual(named(BACKLOG, "tests/e2e/"), "W003")
        self.assertEqual(named("### W001: x\nmytests/e2e and tests/e2e2\n", "tests/e2e"), "")
        self.assertEqual(named("### W001: x\nMakes tests/e2e.\n", "tests/e2e"), "W001")
        self.assertEqual(named("### W001: x\ntests/e2e.py\n", "tests/e2e"), "")
        self.assertEqual(named("", "tests/e2e"), "")

    def test_ordinary_lines_name_a_path_and_a_negation_before_it_does_not(self):
        """Round 2: later, without and a trailing negation are prose; no/not/never right before the path is not."""
        named = preflight_commands_new.named_by
        for line in ("adds tests/e2e for the login flow; later items extend it",
                     "Without network, tests/e2e mocks the API",
                     "tests/e2e proves login works without a network",
                     "- Makes tests/e2e, then W004 skips nothing",
                     "Adds tests/e2e/test_login.py for the flow",
                     "Creates `tests/e2e` (not a unit test folder)",
                     "tests/e2e: the whole flow, no mocks",
                     "Not only unit tests: tests/e2e runs the whole flow",
                     "Later, W005 uses tests/e2e too. Makes tests/e2e.",
                     "The e2e tests (tests/e2e) never touch the network"):
            self.assertEqual(named(f"### W001: x\n- {line}\n", "tests/e2e"), "W001", line)
        for line in ("no tests/e2e", "not tests/e2e", "never tests/e2e", "never add tests/e2e here"):
            self.assertEqual(named(f"### W001: x\n- {line}\n", "tests/e2e"), "", line)

    def test_a_folder_around_counts_only_when_the_clone_lacks_it(self):
        named = preflight_commands_new.named_by
        text = "### W001: x\nMakes tests/e2e.\n"
        with tempfile_dir() as tree:
            self.assertEqual(named(text, "tests/e2e/deep/x.py", tree), "W001")
            os.makedirs(os.path.join(tree, "tests", "e2e"))
            self.assertEqual(named(text, "tests/e2e/deep/x.py", tree), "")


class Npm(unittest.TestCase):
    """An npm install that fails in the box says why."""

    def test_a_failed_install_gets_the_plain_cause(self):
        why = preflight_commands_why.cause("npm install", NPM_TAIL, {}, "")
        for part in ("needs the network", "package-lock.json", "npm ci", "Permission denied", "changes nothing"):
            self.assertIn(part, why)

    def test_other_installs_and_other_commands_get_no_network_cause(self):
        """The control: a broken package.json, and `npm test` after a failed install, are not the cut network."""
        broken = "npm error code EJSONPARSE\nnpm error JSON.parse Invalid package.json\n"
        self.assertEqual(preflight_commands_why.cause("npm install", broken, {}, ""), "")
        self.assertEqual(preflight_commands_why.cause("npm test", NPM_TAIL, {}, ""), "")
        self.assertEqual(preflight_commands_why.cause("npm ci", "npm error code ENOTFOUND\n", {}, "")[:11],
                         "the install")


class NotFound(Folder):
    """Exit 127 names the program the box could not find."""

    def test_127_names_the_missing_program(self):
        why = preflight_commands_why.cause("npm test", "sh: 1: jest: not found\n", {}, "", 127)
        self.assertIn("`jest` was not found in the box", why)
        why = preflight_commands_why.cause("npm test", "bash: tsc: command not found\n", {}, "", 127)
        self.assertIn("`tsc` was not found", why)

    def test_the_same_words_with_another_exit_are_not_read_as_missing(self):
        """The control: a test that prints 'not found' and exits 1 is a failing test."""
        self.assertEqual(preflight_commands_why.cause("npm test", "sh: 1: jest: not found\n", {}, "", 1), "")
        self.assertEqual(preflight_commands_why.cause("npm test", "sh: 1: jest: not found\n", {}, ""), "")

    def test_a_command_that_exits_127_fails_with_the_cause_end_to_end(self):
        status, text = self.check(Unit_tests="`nosuchprogramxyz --run`")
        self.assertEqual(status, "fail", text)
        self.assertIn("`nosuchprogramxyz` was not found in the box", text)


class RealNpm(Folder):
    """The same, with the npm of this machine."""

    @unittest.skipUnless(shutil.which("npm"), "npm is not installed here")
    @unittest.skipUnless(verify_box.available()[0], "no verify box on this system, so nothing cuts Install off the network")
    def test_a_real_install_of_an_unreachable_package_fails_with_the_cause(self):
        """Measured end to end: the box gives Install no network, so a package the cache lacks cannot come."""
        write(self.root, "package.json", '{"name": "d", "version": "1.0.0", "private": true, "dependencies": '
              '{"el-test-no-such-package-xyz": "1.0.0"}}\n')
        self.commit()
        status, text = self.check(Install="`npm install --no-audit --no-fund --fetch-retries=0 --fetch-timeout=3000`")
        self.assertEqual(status, "fail", text)
        self.assertIn("needs the network", text)


class PassLine(Folder):
    """A node project whose commands passed does not read as a fault."""

    def test_a_pass_with_node_on_path_says_so_plainly(self):
        write(self.root, "package.json", '{"name": "d", "version": "1.0.0", "private": true}\n')
        self.commit()
        real = shutil.which
        with mock.patch.object(toolchain.shutil, "which", side_effect=lambda tool, path=None: f"/u/{tool}"
                               if tool in ("node", "npm") else real(tool, path=path)):
            status, text = self.check(Unit_tests=UNIT)
        self.assertEqual(status, "pass", text)
        self.assertIn("node: on PATH; the loop does not install it, and the commands passed", text)
        self.assertNotIn("run npm ci", text)

    def test_a_pass_without_node_keeps_the_fix(self):
        """The control: a missing tool is still said, with its fix."""
        write(self.root, "package.json", '{"name": "d", "version": "1.0.0", "private": true}\n')
        self.commit()
        with mock.patch.object(toolchain.shutil, "which", return_value=None):
            line = preflight_commands_new.settle(toolchain.not_provisioned("node", self.root, {}), self.root)
        self.assertIn("node: not provisioned (`node` is not on PATH; `npm` is not on PATH)", line)
        self.assertIn("run npm ci", line)


if __name__ == "__main__":
    unittest.main()
