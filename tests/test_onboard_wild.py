"""The setup and the first tests of projects unlike ours: a watching test script, PHPUnit, no tests, slow ones."""
import json
import os
import tempfile
import time
import types
import unittest
from unittest import mock

from helpers import SCRIPTS, write  # noqa: F401  (hermetic environment first)
from lean_samples import ADDED, PY, SOURCE, Project

import onboard_detect
import onboard_short


def project(case, files):
    """Return a folder holding these files."""
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    for name, text in files.items():
        write(folder.name, name, text)
    return folder.name


def offered(case, files):
    """Return the test commands a project is offered."""
    return [one["command"] for one in onboard_short.candidates(project(case, files))]


def package(script):
    """Return a package.json with this test script."""
    return json.dumps({"scripts": {"test": script}})


class Offered(unittest.TestCase):
    """Which test command setup offers."""

    def test_a_script_that_watches_is_run_once(self):
        for files, want in (
                ({"package.json": package("jest --watchAll")}, "npm test -- --watchAll=false"),
                ({"package.json": package("jest --watch --coverage")}, "npm test -- --watch=false"),
                ({"package.json": package("jest --watchAll"), "yarn.lock": ""}, "yarn test --watchAll=false"),
                ({"package.json": package("jest --watchAll"), "pnpm-lock.yaml": ""}, "pnpm test --watchAll=false")):
            with self.subTest(want):
                self.assertEqual(offered(self, files), [want])

    def test_a_script_that_does_not_watch_stays_as_it_is(self):
        for script in ("jest", "jest --watchAll=false", "jest --watch=false", "jest --watch false",
                       "jest --watchman=false", "vitest run", "node --test --watch"):
            with self.subTest(script):
                self.assertEqual(offered(self, {"package.json": package(script)}), ["npm test"])

    def test_phpunit_is_found_where_it_is_installed_and_set_up(self):
        files = {"phpunit.xml": "<phpunit/>\n", "vendor/bin/phpunit": "#!/usr/bin/env php\n"}
        self.assertEqual(offered(self, files), ["vendor/bin/phpunit"])
        for missing in files:
            with self.subTest(without=missing):
                self.assertEqual(offered(self, {name: text for name, text in files.items() if name != missing}), [])


class Saved(unittest.TestCase):
    """What setup saves of the person's answer."""

    def detected(self, chosen, outcome=(True, "passed"), files=None, save=False):
        """Run setup's detection with this command; return its result."""
        root = project(self, files or {"README.md": "x\n"})
        args = types.SimpleNamespace(test_command=chosen, save_failing=save)
        with mock.patch.object(onboard_detect, "run_once", lambda *a, **k: outcome), \
                mock.patch.object(onboard_detect, "git_facts", lambda root, branch: (branch, False)):
            return onboard_short.detected({"root": root, "branch": "main"}, args)

    def test_the_place_for_the_command_is_no_command(self):
        with self.assertRaisesRegex(ValueError, "no command"):
            self.detected("[command]")

    def test_no_tests_is_an_answer(self):
        found = self.detected("none")
        self.assertIn("no tests yet", found["commands"]["unit"]["said"])

    def test_slow_tests_are_not_called_failing(self):
        files = {"Makefile": "test:\n\ttrue\n"}
        with self.assertRaisesRegex(ValueError, "nothing of whether the tests pass.*--save-failing"):
            self.detected(None, (False, "did not finish in 300 seconds"), files)
        with self.assertRaisesRegex(ValueError, "the project's tests fail today"):
            self.detected(None, (False, "failed (exit 1)"), files)
        saved = self.detected(None, (False, "did not finish in 300 seconds"), files, save=True)
        self.assertEqual(saved["commands"]["unit"]["state"], "saved")


@unittest.skipIf(os.name == "nt", "a process group is ended this way on POSIX")
class TimeOut(unittest.TestCase):
    """A command that runs out of time."""

    def test_what_the_command_started_is_ended_with_it(self):
        root = project(self, {})
        passed, said = onboard_detect.run_once("(sleep 2; : > late) & wait", root, 0.5)
        self.assertEqual((passed, said), (False, "did not finish in 0.5 seconds"))
        time.sleep(3)
        self.assertFalse(os.path.exists(os.path.join(root, "late")))


# a runner that names no single test, as Maven does: with no test file it says so and ends well
RUNNER = """import glob, sys
found = glob.glob("tests/*_case.py")
if not found:
    print("No tests to run.")
    sys.exit(EXIT)
sys.path.insert(0, ".")
for name in found:
    exec(open(name).read(), {})
print("OK")
"""


class FirstTest(unittest.TestCase):
    """A project's first test, under a runner that names no single test."""

    def point(self, empty_exit):
        """Return the point of a change that brings the first test."""
        sample = Project(self, base={"app.py": SOURCE, "run.py": RUNNER.replace("EXIT", str(empty_exit))},
                         change={"app.py": ADDED, "tests/shout_case.py": "from app import shout\n"
                                 "assert shout('a') == 'HELLO A'\n"},
                         shown="P1: tests/shout_case.py::shout", commands=f"{PY} run.py")
        return sample.take()["points"][0]

    def test_it_shows_its_point_when_there_were_none_before(self):
        row = self.point(0)
        self.assertEqual(row["state"], "shown", row["why"])

    def test_a_run_before_that_failed_still_shows_nothing(self):
        row = self.point(1)
        self.assertEqual(row["state"], "not-shown")
        self.assertIn("were not green before the change", row["why"])


if __name__ == "__main__":
    unittest.main()
