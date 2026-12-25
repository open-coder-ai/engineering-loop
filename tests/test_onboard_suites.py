"""A second suite in a project: setup finds, runs and saves both; one that is not run is said at the end."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import helpers
from helpers import SCRIPTS, run_script
from lean_samples import ADDED, BASE, CHANGE, PYTEST, Project, lean_facts, write

import lean_end
import lean_show
import onboard_detect
import onboard_short
import onboard_suites

PYTHON = {"pyproject.toml": "[tool.pytest.ini_options]\n", "tests/test_a.py": ""}
PY = onboard_short.python_word()
WEB_TEST = ("const test = require('node:test');\nconst assert = require('node:assert');\n"
            "test('one word stays', () => assert.equal(require('./slug.js').slug('a'), 'a'));\n")


def package(script, **more):
    """Return a package.json with this test script."""
    return json.dumps({"scripts": {"test": script}, **more})


WEB = {"web/package.json": package("jest"), "web/a.test.js": ""}
NODE = {"package.json": package("node --test"), "web/slug.test.js": ""}


class LeftOut(unittest.TestCase):
    """Which suites of a project some commands do not run."""

    CASES = {
        "a script beside a Makefile that runs pytest": (
            {"Makefile": "test:\n\tpytest -q\n", **NODE}, ["make test"], ["npm test"]),
        "a folder with its own package": ({**PYTHON, **WEB}, [f"{PY} -m pytest"], ["cd web && npm test"]),
        "two folders, one of them run": (
            {**PYTHON, **WEB, "admin/package.json": package("jest"), "admin/a.test.js": "",
             "Makefile": "test:\n\tpytest\n\tcd web && npx jest\n"}, ["make test"], ["cd admin && npm test"]),
        "python left out by a folder's command": ({**PYTHON, **WEB}, ["cd web && npm test"], [f"{PY} -m pytest"]),
        "a program that starts one of them": (
            {**PYTHON, **NODE, "tools/check.py": "run('pytest')\n"}, ["python3 tools/check.py"], ["npm test"]),
        "go beside python": ({**PYTHON, "go.mod": "module m\n", "a_test.go": ""}, ["tox"], ["go test ./..."]),
    }
    CASES.update({
        "rspec beside the web part": (
            {"spec/spec_helper.rb": "", "spec/a_spec.rb": "", "Gemfile": "", "package.json": package("vitest run"),
             "a.test.js": ""}, ["bundle exec rspec"], ["npm test"]),
        "a folder no option of mocha's reaches": (
            {"package.json": package("mocha -r ts-node/register"), "test/a.js": "", **WEB}, ["npm test"],
            ["cd web && npm test"]),
        "a target whose name begins like another": (
            {**PYTHON, **NODE, "Makefile": "test-js:\n\tnpm test\n\ntest: lint\n\tpytest\n"}, ["make test"],
            ["npm test"]),
        "members of a workspace count once": (
            {**PYTHON, "Cargo.toml": "[workspace]\nmembers = ['core']\n", "src/lib.rs": "",
             "core/Cargo.toml": "[package]\n", "core/lib.rs": ""}, ["pytest"], ["cargo test"]),
    })
    QUIET = {
        "both named": ({**PYTHON, **WEB}, ["pytest", "npm test --prefix web"]),
        "a target that needs both": (
            {**PYTHON, **NODE, "Makefile": "test: unit web\nunit:\n\tpytest\nweb:\n\tnpm test\n"}, ["make test"]),
        "a script of the project that runs both": (
            {**PYTHON, **NODE, "all.sh": "pytest\nnpm test\n", "Makefile": "test:\n\tsh all.sh\n"}, ["make test"]),
        "a program of the project that starts both": (
            {**PYTHON, **NODE, "tools/check.py": "for one in ('pytest', 'npm test'):\n    run(one)\n"},
            ["python3 tools/check.py --all"]),
        "a tox file that runs the web part too": ({**PYTHON, **WEB, "tox.ini": "[testenv:web]\ncommands = npm test\n"},
                                                  ["tox"]),
        "a package's script that runs both": (
            {**PYTHON, **WEB, "package.json": package("npm --prefix web test && pytest")}, ["npm test"]),
        "a variable of the Makefile": ({**PYTHON, "Makefile": "RUN = python3 -m pytest\ntest:\n\t$(RUN)\n"},
                                       ["make test"]),
        "one kind, another command": ({**PYTHON}, ["pytest tests/unit -x"]),
        "a workspace run from the top": ({"package.json": package("npm test --workspaces", workspaces=["web"]), **WEB},
                                         ["npm test"]),
        "what the command runs cannot be told": ({**NODE, "Makefile": "test:\n\t./run\n"}, ["make test"]),
        "a package without a test": ({**PYTHON, "package.json": package("jest")}, ["pytest"]),
        "npm's placeholder": ({**PYTHON, "package.json": package("echo \"Error: no test specified\" && exit 1"),
                               "a.test.js": ""}, ["pytest"]),
        "examples and documents": ({**PYTHON, **{path.replace("web", name): text for path, text in WEB.items()
                                                 for name in ("docs", "examples")}}, ["pytest"]),
        "no command": ({**PYTHON, **NODE}, []),
    }

    def left(self, files, commands, seen=()):
        with tempfile.TemporaryDirectory() as root:
            write(root, files)
            return [one["command"] for one in onboard_suites.left_out(root, commands, seen)]

    def test_a_suite_no_command_runs_is_named(self):
        for name, (files, commands, want) in self.CASES.items():
            with self.subTest(name):
                self.assertEqual(self.left(files, commands), want)

    def test_what_is_run_or_cannot_be_told_is_not_claimed(self):
        for name, (files, commands) in self.QUIET.items():
            with self.subTest(name):
                self.assertEqual(self.left(files, commands), [])

    def test_a_suite_whose_tests_were_reported_was_run(self):
        self.assertEqual(self.left({**PYTHON, **WEB}, ["pytest"], ["web/a.test.js"]), [])

    def test_a_recipe_that_leads_to_itself_ends(self):
        self.assertEqual(self.left({**NODE, "Makefile": "test: all\nall: test\n\tpytest\n\tmake test\n"},
                                   ["make test"]), ["npm test"])


class Offer(unittest.TestCase):
    """The step that offers a setup names every command it will run."""

    def test_both_commands_stand_in_the_question(self):
        for files, said in (({**PYTHON, **WEB}, f"`{PY} -m pytest` and `cd web && npm test`, run once when we"),
                            (PYTHON, f"`{PY} -m pytest`, run once when we start and saved"),
                            ({}, "Which one runs them?")):
            with self.subTest(said), tempfile.TemporaryDirectory() as root:
                write(root, files)
                subprocess.run(["git", "init", "-q", root], check=True)
                plan = {"root": root, "specs": root, "why": "named", "is_repo": True}
                with mock.patch("onboard.project", return_value=plan), \
                        mock.patch("onboard.platform_stop", return_value=""):
                    self.assertIn(said, lean_show.setup(root, "slug", [])[1])


class First(unittest.TestCase):
    """The first-run detection names every suite, and the settings line holds those that work."""

    def test_both_are_found_and_the_failing_one_is_said(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, {"Makefile": "test:\n\tpytest\n", **NODE})
            unit = onboard_detect.commands(root)["unit"]
            self.assertEqual((unit["command"], [one["command"] for one in unit["more"]]), ("make test", ["npm test"]))
            found = onboard_detect.commands(root, lambda command, *_: (command != "npm test", "went"), True)
            said = "\n".join(onboard_detect.report({"commands": found, "branch": "main", "origin": True, "ci": []}))
            self.assertIn("a further suite: `npm test` (from package.json): went; it is not saved, and each run's end "
                          "says it was not run", said)


@unittest.skipUnless(shutil.which("node") and shutil.which("npm") and shutil.which("make"), "no node or make")
class Short(unittest.TestCase):
    """The short setup of a lean run."""

    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.top, True)
        config = os.path.join(self.top, ".gitconfig")
        write(self.top, {".gitconfig": "[user]\n\tname = Test Person\n\temail = person@example.com\n"})
        self.env = {"ENGINEERING_LOOP_HOME": os.path.join(self.top, "loop-home"), "GIT_CONFIG_GLOBAL": config,
                    "HOME": self.top, "USERPROFILE": self.top, "ENGINEERING_LOOP_MARKETPLACE_URL": helpers.file_url(
                        os.path.join(SCRIPTS, "..", ".claude-plugin", "plugin.json"))}
        self.project = os.path.join(self.top, "proj")

    def setup(self, web):
        """Set a project up whose Makefile runs a python line and whose package.json runs this web test."""
        write(self.project, {"Makefile": f"test:\n\t{helpers.sys.executable} -m unittest discover -s tests\n",
                             "tests/test_a.py": BASE["tests/test_greet.py"].replace("app.greet('a')", "'hello a'")
                             .replace("import app\n", ""), "package.json": package("node --test"),
                             "web/slug.test.js": web, "web/slug.js": "exports.slug = (t) => t;\n"})
        subprocess.run(["git", "-C", self.project, "init", "-q"], check=True, env={**os.environ, **self.env})
        code, out, err = run_script("onboard.py", "run", "--short", "--no-models", "--runs", "80", "--tokens", "1000",
                                    "--git-hooks", "no", cwd=self.project, env=self.env)
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(self.project, ".engineering-loop", "proj", "engineering-loop.md"), encoding="utf-8") as handle:
            return out, next(line for line in handle if line.startswith("- Unit tests:"))

    def test_both_suites_are_run_and_saved(self):
        out, line = self.setup(WEB_TEST)
        self.assertIn("a further suite: `npm test` (from package.json): passed", out)
        self.assertTrue(line.startswith("- Unit tests: `make test`, `npm test` "), line)

    def test_a_second_suite_that_fails_today_is_said_and_not_saved(self):
        out, line = self.setup("throw new Error('x');\n")
        self.assertIn("a further suite: `npm test` (from package.json): failed", out)
        self.assertTrue(line.startswith("- Unit tests: `make test` "), line)


@unittest.skipUnless(shutil.which("node") and shutil.which("npm"), "node is not installed")
class End(unittest.TestCase):
    """The end of a run in a project with Python and a web part whose old test the change breaks."""

    BASE = {**BASE, "package.json": package("node --test"), "web/slug.js": "exports.slug = (t) => t;\n",
            "web/slug.test.js": WEB_TEST}
    WRONG = {**CHANGE, "app.py": ADDED, "web/slug.js": "exports.slug = (t) => t + '!';\n"}

    def end(self, commands, change):
        facts = Project(self, base=self.BASE, change=change, commands=commands).take()
        return facts, lean_end.block(facts, None, None)

    def test_a_suite_that_is_not_run_is_named(self):
        facts, words = self.end(PYTEST, self.WRONG)
        self.assertEqual(facts["old_tests"]["unrun"], ["npm test"])
        self.assertIn("- Tests not run: `npm test`, which engineering-loop.md does not name.", words)
        self.assertNotIn("every one that passed before still passes", words)

    def test_both_run_find_the_broken_test_and_are_quiet_about_a_right_change(self):
        facts, _ = self.end(f"{PYTEST}`, `npm test", self.WRONG)
        self.assertEqual(facts["old_tests"]["broken"], ["web/slug.test.js::one word stays"], facts)
        facts, words = self.end(f"{PYTEST}`, `npm test", CHANGE)
        self.assertEqual(lean_facts.blocking(facts), [])
        self.assertIn("- Old tests: every one that passed before still passes.", words)
        self.assertNotIn("not run:", words)


if __name__ == "__main__":
    unittest.main()
