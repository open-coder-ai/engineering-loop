"""A test with no red run (a pin test) is shown to be one that can fail: the verifier breaks a copy of the code and runs
the project's own tests on it, with the printed line, also outside an item session."""
import json
import os
import re
import sys
import unittest

from helpers import SCRIPTS, bashed, run_script, write
from test_dry_run_walk import Session
from test_full_path_gate import FullRun

sys.path.insert(0, SCRIPTS)
import run_in_checkout  # noqa: E402

PRINTED = "python3 -m unittest discover -s build/scratch/tests -t build/scratch"  # as the verifier agent's file has it
OWN = "python3 -m unittest discover -s tests"
CODE = "from words import split\n\n\ndef count(text):\n    return len(split(text))\n"
PIN = ("import unittest\n\nfrom app import count\nfrom sample import TEXT\n\n\nclass Pin(unittest.TestCase):\n"
       "    def test_two_words(self):\n        self.assertEqual(count(TEXT), 2)\n")


class Scratch(FullRun):
    """A project whose tests folder is no package, and a recorded checkout of its commit."""

    def setUp(self):
        super().setUp()
        for name, text in (("app.py", CODE), ("words.py", "def split(text):\n    return text.split()\n"),
                           ("tests/sample.py", "TEXT = 'a b'\n"), ("tests/test_app.py", PIN)):
            write(self.repo, name, text)
        os.remove(os.path.join(self.repo, "tests", "__init__.py"))
        self.settings(OWN)
        self.prepared()

    def prepared(self):
        """Commit the project and make the verify checkout of it."""
        self.commit("the project")
        self.checkout = re.search(r"checkout: (.*)", self.tool("verify_checkout.py", "prepare")).group(1)
        self.copy = os.path.join(self.checkout, "build", "scratch")

    def settings(self, tests):
        """Write the unit test command into the project's settings file."""
        path = os.path.join(self.project, "engineering-loop.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        write(self.project, "engineering-loop.md", re.sub(r"- Unit tests: .*", f"- Unit tests: `{tests}`", text))

    def tool(self, name, words, code=0):
        """Type a plugin script's line, past the hook."""
        return self.shell(self.lines([f'python3 "SCRIPTS/{name}" {words}'])[0], code)

    def run_it(self, command, code=0, folder=None):
        """Type run_in_checkout.py's printed line."""
        return self.tool("run_in_checkout.py", f"{bashed(folder or self.checkout)} {command}", code)

    def broken(self):
        """Break the behaviour in the copy, as the verifier does with its Write tool: one file, nothing else."""
        write(self.copy, "app.py", CODE.replace("return len(split(text))", "return 1"))


class Shown(Scratch):
    """The printed line runs the project's tests on the broken copy."""

    def test_the_pin_test_goes_red_on_the_broken_copy_and_the_checkout_stays_as_it_was(self):
        self.broken()
        out = self.run_it(PRINTED, 1)
        self.assertIn("FAIL: test_two_words", out)
        self.assertIn("1 != 2", out)
        self.assertNotIn("ImportError", out)
        self.assertIn("OK", self.run_it(OWN))  # the checkout's own code
        self.assertIn("build output: build", self.tool("verify_checkout.py", "status " + bashed(self.checkout)))
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_an_unbroken_copy_is_green_and_python_may_have_either_name(self):
        self.assertIn("OK", self.run_it(PRINTED))
        self.settings(OWN.replace("python3", "python"))
        self.assertIn("OK", self.run_it(PRINTED))

    def test_one_test_file_and_a_log_work_too(self):
        self.broken()
        self.settings("python3 -m unittest")
        log = bashed(os.path.join(self.top, ".run", "handoff", "verify", "pin.log"))
        self.tool("run_in_checkout.py", f"--log {log} {bashed(self.checkout)} python3 -m unittest "
                                        "build/scratch/tests/test_app.py", 1)
        with open(log, encoding="utf-8") as handle:
            self.assertIn("Ran 1 test", handle.read())

    def test_tests_that_are_a_package_keep_their_top_folder(self):
        write(self.repo, "tests/__init__.py", "")
        write(self.repo, "tests/test_app.py", PIN.replace("from sample", "from .sample"))
        self.prepared()
        self.broken()
        for own in (OWN + " -t .", OWN):
            self.settings(own)
            self.assertIn("1 != 2", self.run_it(PRINTED, 1))

    def test_an_item_session_runs_it_by_its_preflights_command(self):
        self.broken()
        allowed = {**self.env, run_in_checkout.ALLOWED: json.dumps([OWN])}  # as the driver passes it
        code, out, err = run_script("run_in_checkout.py", self.checkout, *PRINTED.split(), env=allowed, cwd=self.repo)
        self.assertEqual(code, 1, out + err)
        self.assertIn("1 != 2", out + err)


class Refused(Scratch):
    """What is no test of the project runs nowhere, and nothing is written outside the copy."""

    def nothing(self, command, words, folder=None):
        """Assert the command is refused before it runs."""
        self.assertIn(words, self.run_it(command, 2, folder))
        self.assertFalse(os.path.exists(os.path.join(self.repo, "ran")))
        self.assertFalse(os.path.exists(os.path.join(self.checkout, "ran")))

    def test_another_program_or_a_file_that_is_no_test_command(self):
        write(self.copy, "write.py", "open('ran', 'w').close()\n")
        for command in ("python3 build/scratch/write.py", "touch ran build/scratch/ran", "python3 -m write build/scratch",
                        "python3 -m unittest discover -s build/scratch/tests -t build/scratch -p write.py",
                        "python3 -m compileall build/scratch/tests"):
            self.nothing(command, "is not a command of the project's settings file")
            self.assertFalse(os.path.exists(os.path.join(self.copy, "ran")))

    def test_a_word_a_program_reads_as_more_than_a_path(self):
        for name in ("@args.txt", "SHELL=x"):
            write(self.copy, name, "x\n")
            for command in (f"{OWN} build/scratch/{name}", f"{PRINTED} {name}"):
                self.nothing(command, "is not a command of the project's settings file")

    def test_a_path_out_of_the_copy(self):
        self.nothing("python3 -m unittest discover -s build/scratch/../../tests -t build/scratch", "leaves the scratch")
        self.nothing(f"python3 -m unittest discover -s {bashed(self.repo)}/tests -t build/scratch",
                     "is not a command of the project's settings file")

    def test_a_copy_that_links_into_the_project(self):
        os.makedirs(self.copy)
        try:
            os.symlink(os.path.join(self.repo, "tests"), os.path.join(self.copy, "tests"))
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not allowed here")
        self.nothing(PRINTED, "leaves the scratch copy")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_the_project_itself_is_no_checkout(self):
        self.nothing(PRINTED, "is not a verify checkout", folder=self.repo)

    def test_a_project_that_names_no_command(self):
        self.settings("none")
        self.nothing("python3 -m unittest", "is not a command of the project's settings file")


class DryRun(Session):
    """In a dry run the settings file is the sandbox's."""

    def test_the_suite_and_the_copys_tests_run_directly_and_through_exec(self):
        self.build()
        out = self.script("prepare", "verify_checkout.py", "prepare")
        checkout = re.search(r"checkout: (.*)", out).group(1)
        for through in (False, True):
            for step, command in (("the suite", OWN), ("the copy", PRINTED)):
                self.script(f"{step}, through exec: {through}", "run_in_checkout.py", checkout, *command.split(),
                            through=through)
        self.assertEqual(self.failed, [])


if __name__ == "__main__":
    unittest.main()
