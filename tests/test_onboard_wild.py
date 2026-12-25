"""The setup and the first tests of projects unlike ours: a watching test script, PHPUnit, no tests, slow ones."""
import contextlib
import io
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import time
import types
import unittest
from unittest import mock

from helpers import SCRIPTS, write  # noqa: F401  (hermetic environment first)
from lean_samples import ADDED, PY, SOURCE, Project

import lean_facts_named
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
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            kept = self.detected(None, (False, "did not finish in 300 seconds"), files)
        self.assertEqual(kept["commands"]["unit"]["state"], "saved")
        self.assertEqual(len([line for line in said.getvalue().splitlines() if "saved as it is" in line]), 1)
        self.assertNotIn("passed", said.getvalue())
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


class Job(unittest.TestCase):
    """The command and what it starts go together: on Windows the shell alone is not the whole run."""

    def test_the_command_starts_in_a_job_that_is_ended_when_it_ends_or_runs_out_of_time(self):
        real, held = onboard_detect.loop_run_ended.job, []

        def watched():
            """Return the real job, its calls written down."""
            job = real()
            for name in ("adopt", "end", "close"):
                setattr(job, name, mock.Mock(wraps=getattr(job, name)))
            held.append(job)
            return job

        for seconds, over in ((60, False), (0.2, True)):
            command = f'"{PY}" -c "import time; time.sleep({int(over) * 30})"'
            with mock.patch.object(onboard_detect.loop_run_ended, "job", watched):
                passed, said = onboard_detect.run_once(command, project(self, {}), seconds)
            self.assertEqual((passed, said.startswith("did not finish")), (not over, over), said)
            self.assertEqual([held[-1].adopt.call_count, held[-1].end.call_count, held[-1].close.call_count], [1, 1, 1])


class Brackets(unittest.TestCase):
    """A named test file in a folder such as app/(tabs) or app/[id] is the one that runs."""

    FILES = ["app/(tabs)/a.test.js", "app/[id]/b.test.js"]

    def test_jest_takes_the_files_as_names(self):
        for path in self.FILES:
            with self.subTest(path):
                (line,) = lean_facts_named.commands("npm test", "npm test jest", [path])
                self.assertEqual(shlex.split(line)[2:], ["--", "--runTestsByPath", path])
        self.assertEqual(lean_facts_named.commands("npm test", "npm test jest", ["a.test.js"]),
                         ["npm test -- a.test.js"])

    @unittest.skipUnless(shutil.which("node"), "node is not on this machine")
    def test_node_runs_the_named_file(self):
        root = project(self, {name: "require('node:test')('one', () => {});\n" for name in self.FILES[1:]})
        (line,) = lean_facts_named.commands("node --test", "node --test", self.FILES[1:])
        out = subprocess.run(shlex.split(line), cwd=root, capture_output=True, text=True, check=False).stdout
        self.assertIn("tests 1", out)


class Reason(unittest.TestCase):
    """The lines setup shows of a run that failed."""

    def test_gradles_reason_is_shown_not_its_footer(self):
        root = project(self, {"out.txt": "> Task :test\n\n* What went wrong:\nCould not resolve junit.\n\n"
                                         "* Try:\n> Run with --scan.\n\n\n\n\nBUILD FAILED in 2s\n"})
        tail = []
        # Python, not the shell's own words: setup runs a command in cmd on Windows
        say = f'"{PY}" -c "import sys; print(open(\'out.txt\').read()); sys.exit(1)"'
        onboard_detect.run_once(say, root, 30, tail)
        self.assertIn("Could not resolve junit.", tail)
        plain = []
        onboard_detect.run_once(f'"{PY}" -c "print(chr(10).join(\'123456\'))"', root, 30, plain)
        self.assertEqual(plain, ["2", "3", "4", "5", "6"])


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
