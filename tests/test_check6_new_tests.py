"""CHECK6-NEW-TESTS: check 6 does not fail a command for a test folder the backlog says a feature will make.

A command naming a folder that a feature makes later (tests/invariants, tests/e2e) is "not run", with the reason.
A path the backlog does not name, a command that exists and fails, and one that runs nothing in a folder the backlog
does not name all still fail. Also: an npm install that fails in the box gets a plain cause, and a node project whose
commands passed no longer reads "not provisioned ... run npm ci".
"""
import os
import shutil
import subprocess
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import preflight_commands  # noqa: E402
import preflight_commands_new  # noqa: E402
import preflight_commands_why  # noqa: E402
import toolchain  # noqa: E402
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

    def test_a_folder_that_ran_nothing_waits_only_when_named(self):
        """pytest exit 5 ("no tests ran") in a folder that exists reads as not run when the backlog names it."""
        stub = "import sys\nprint('no tests ran in 0.01s')\nsys.exit(5)\n"
        write(self.root, "tests/e2e/stub.py", stub)
        self.commit()
        status, text = self.check(Unit_tests=UNIT, End_to_end_tests="`python3 tests/e2e/stub.py`")
        self.assertEqual((status, "holds no test yet" in text), ("pass", True), text)
        write(self.folder, "backlog.md", BACKLOG.replace("tests/e2e", "tests/flow"))
        status, text = self.check(Unit_tests=UNIT, End_to_end_tests="`python3 tests/e2e/stub.py`")
        self.assertEqual(status, "fail", text)

    def test_an_exit_other_than_five_is_never_read_as_waiting(self):
        write(self.root, "tests/e2e/stub.py", "import sys\nprint('no tests ran')\nsys.exit(1)\n")
        self.commit()
        status, text = self.check(Unit_tests=UNIT, End_to_end_tests="`python3 tests/e2e/stub.py`")
        self.assertEqual(status, "fail", text)


class Paths(unittest.TestCase):
    """What counts as a path a command names."""

    def test_paths_of(self):
        paths = preflight_commands_new.paths_of
        self.assertEqual(paths("pytest tests/invariants tests/e2e/test_a.py::test_x -q"),
                         ["tests/invariants", "tests/e2e/test_a.py"])
        self.assertEqual(paths(".venv/bin/python -m pytest --cov=src/pkg tests/e2e"), ["tests/e2e"])
        self.assertEqual(paths("pytest ../tests /tmp/x tests/$DIR tests/*.py https://a/b"), [])
        self.assertEqual(paths("python3 -m unittest discover -s tests"), [])

    def test_a_name_must_be_a_whole_path(self):
        named = preflight_commands_new.named_by
        self.assertEqual(named(BACKLOG, "tests/invariants"), "W002")
        self.assertEqual(named(BACKLOG, "tests/e2e/"), "W003")
        self.assertEqual(named("### W001: x\nmytests/e2e and tests/e2e2\n", "tests/e2e"), "")
        self.assertEqual(named("", "tests/e2e"), "")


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
