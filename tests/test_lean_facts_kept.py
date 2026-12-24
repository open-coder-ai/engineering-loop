"""What the old small path's tests protected, held on the lean path's facts: one twin for each, the old name kept."""
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from guard_fixtures import AWS  # imports helpers: hermetic environment first
from lean_samples import ADDED, BASE, CHANGE, NEW_TEST, PY, SOURCE, Project, git, lean_facts, write

import lean_facts_red as red
import lean_facts_report as report
import lean_facts_tree as trees

NO_TEST = "P1: no test: not asked here\n"
ENV = f"API_KEY={AWS}\n"


def commit(project, files, message="more"):
    """Commit files in the sample and return the commit."""
    write(project.repo, files)
    git(project.repo, "add", "-A", "--", *files)
    git(project.repo, "commit", "-qm", message)
    return git(project.repo, "rev-parse", "HEAD")


def at_open(project, *names):
    """Keep the names that were untracked when the run opened, as the open step does."""
    write(project.run, {"untracked-at-open": "\0".join(names)})


def also(project, *names):
    """Name files the builder changed besides the points' own, as shown.md's `Also:` line does."""
    with open(os.path.join(project.run, "shown.md"), encoding="utf-8") as handle:
        text = handle.read()
    write(project.run, {"shown.md": f"{text}Also: {', '.join(names)}\n"})


def linked(case, project):
    """Set the sample up as a lean run's repository is: linked in the loop's home, on its loop branch."""
    home = tempfile.TemporaryDirectory()
    case.addCleanup(home.cleanup)
    repo, specs = os.path.realpath(project.repo), os.path.join(home.name, "specs")
    write(home.name, {"repos.json": json.dumps({"projects": {repo: {"root": repo, "specs": specs}}})})
    git(project.repo, "init", "-q", specs)
    git(project.repo, "checkout", "-q", "-B", "loop/x")
    return mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": home.name})


class Untracked(unittest.TestCase):
    """A person's own files stop nothing; what the run brings is named."""

    def test_a_persons_note_and_env_file_stop_nothing_and_reach_no_text(self):
        project = Project(self)
        write(project.repo, {".env": ENV, "todo-notes.txt": "my own notes\n"})
        trees.note_untracked(project.run, project.repo)
        facts = project.take()
        self.assertEqual((facts["secrets"], facts["left_out"], lean_facts.blocking(facts)), ([], [], []), facts)
        for name in ("todo-notes", ".env", AWS):
            self.assertNotIn(name, json.dumps(facts))

    def test_a_secret_named_file_made_during_the_run_is_left_out_and_said(self):
        project = Project(self)
        trees.note_untracked(project.run, project.repo)
        write(project.repo, {".env.local": ENV})
        facts = project.take()
        self.assertEqual(facts["left_out"], [".env.local"], facts)
        self.assertEqual((facts["secrets"], lean_facts.blocking(facts)), ([], []))
        self.assertNotIn(".env.local", facts["files"]["changed"])
        self.assertNotIn(AWS, json.dumps(facts))

    def test_an_env_file_that_is_staged_is_still_a_secret(self):
        project = Project(self)
        write(project.repo, {".env": ENV})
        git(project.repo, "add", ".env")
        self.assertEqual(project.take()["secrets"], [], "what the commit does not take refuses nothing")
        also(project, ".env")
        self.assertTrue(project.take()["secrets"])

    def test_a_file_new_since_the_run_began_is_named_and_not_refused(self):
        project = Project(self)
        write(project.repo, {"older-note.txt": "mine\n"})
        at_open(project, "older-note.txt")
        write(project.repo, {"helper.py": "x = 1\n"})
        also(project, "helper.py")
        facts = project.take()
        self.assertEqual(facts["files"]["unsaid"], ["helper.py"], facts)
        self.assertEqual(lean_facts.blocking(facts), [])
        self.assertNotIn("older-note", json.dumps(facts))

    def test_the_open_step_can_record_what_was_untracked(self):
        project = Project(self)
        write(project.repo, {"older-note.txt": "mine\n"})
        trees.note_untracked(project.run, project.repo)
        write(project.repo, {"helper.py": "x = 1\n"})
        trees.note_untracked(project.run, project.repo)  # once: a later call adds nothing
        also(project, "helper.py")
        self.assertEqual(project.take()["files"]["unsaid"], ["helper.py"])

    def test_an_untracked_tool_config_is_still_named(self):
        facts = Project(self, change={**CHANGE, "pytest.ini": "[pytest]\n"}).take()
        self.assertIn("pytest.ini", facts["files"]["unsaid"])
        self.assertEqual(facts["old_tests"]["settings"], ["pytest.ini"])


class Runs(unittest.TestCase):
    """The settings file's commands: judged, limited, and never a red suite when they cannot run."""

    def take(self, commands, **more):
        """Return the facts of the sample under these test commands."""
        more.setdefault("shown", NO_TEST)
        return Project(self, commands=commands, **more).take()

    def test_a_command_the_gate_refuses_is_not_run(self):
        for where, more in (("tests", {}), ("lint", {"lint": "git push origin main"})):
            with self.subTest(where):
                command = "git push origin main" if where == "tests" else f"{PY} -c pass"
                project = Project(self, commands=command, shown=NO_TEST, **more)
                origin = os.path.join(os.path.dirname(project.repo), "origin.git")
                git(project.repo, "init", "-q", "--bare", origin)
                git(project.repo, "remote", "add", "origin", origin)
                with linked(self, project):
                    facts = project.take()
                found = facts["old_tests"] if where == "tests" else facts["lint"]
                self.assertEqual(found["state"], "not-run", facts)
                self.assertIn("default branch", found["why"])
                self.assertEqual(git(project.repo, "ls-remote", "origin"), "")

    def test_a_command_past_the_time_is_said_so(self):
        facts = self.take(f'{PY} -c "import time; time.sleep(30)"', limit="1 s")
        self.assertIn("did not end in 1 s", facts["old_tests"]["why"], facts)

    def test_a_tool_that_is_missing_could_not_run_and_is_never_a_red_suite(self):
        for command in ("no-such-runner-here test", f"{PY} -m no_such_runner_here"):
            with self.subTest(command):
                facts = self.take(command, lint="no-such-linter-here")
                self.assertEqual(facts["old_tests"]["state"], "not-run", facts)
                self.assertEqual((facts["old_tests"]["broken"], facts["lint"]["state"]), ([], "not-run"))
                self.assertEqual(lean_facts.blocking(facts), [])

    def test_a_suite_that_never_passed_is_not_a_pass(self):
        facts = self.take(f"{PY} -c \"raise SystemExit(1)\"")
        self.assertEqual(facts["old_tests"]["state"], "not-run", facts)
        self.assertEqual(lean_facts.blocking(facts), [])

    def test_a_test_that_does_not_fail_is_never_recorded(self):
        passes = NEW_TEST.replace("app.shout('a'), 'HELLO A'", "1, 1")
        facts = Project(self, change={"app.py": ADDED, "tests/test_shout.py": passes}).take()
        self.assertEqual(facts["points"][0]["state"], "not-shown", facts)
        self.assertIn("passes without the change", facts["points"][0]["why"])

    def test_a_file_nobody_committed_is_found_in_the_clean_copy(self):
        uses = "from joiner import greet\n\n\ndef shout(name):\n    return greet(name).upper()\n"
        project = Project(self, change={**CHANGE, "app.py": uses, "joiner.py": SOURCE})
        facts = project.take()
        self.assertIn("joiner.py", facts["files"]["changed"])
        self.assertIn("joiner.py", facts["files"]["unsaid"])
        git(project.repo, "add", "app.py", "tests/test_shout.py")
        self.assertNotEqual(git(project.repo, "write-tree"), facts["tree"], "a commit without it has other facts")
        ignored = Project(self, base={**BASE, ".gitignore": "joiner.py\n"},
                          change={**CHANGE, "app.py": uses, "joiner.py": SOURCE}).take()
        self.assertEqual(ignored["points"][0]["state"], "not-shown", ignored)
        self.assertTrue(ignored["old_tests"]["broken"], "a file no commit can hold is not in the copy")

    def test_caches_are_no_part_of_the_tree_and_a_changed_tracked_file_is(self):
        project = Project(self)
        write(project.repo, {"__pycache__/app.cpython-311.pyc": "x", "tests/__pycache__/a.pyc": "x",
                             ".pytest_cache/v": "x"})
        facts = project.take()
        self.assertEqual(facts["files"]["changed"], ["app.py", "tests/test_shout.py"], facts)
        self.assertEqual(trees.tree_id(project.repo, project.run), facts["tree"])
        write(project.repo, {"app.py": SOURCE})
        self.assertNotEqual(trees.tree_id(project.repo, project.run), facts["tree"])


class Lines(unittest.TestCase):
    """Hostile output is read in little time."""

    def test_long_input_is_read_in_little_time(self):
        long = 60_000
        outputs = ["FAIL: " + "a" * long, "test " + "a ... " * long, "---- " + "a stdout " * long,
                   "{" + "[" * long, '{"Action": ' + "[" * long, "Running " + "a.rs " * long, "a\n" * long,
                   "cannot find function " * long, "FileNotFoundError " * long, "ENOENT" * long,
                   "open " * long, "1" * long + " faile", " " * long + "x"]
        started = time.monotonic()
        for out in outputs:
            report.go_json(out, "m")
            report.cargo_text(out)
            red.judge(out, {"a"}, ["a.py"])
            lean_facts.lean_tests.judge({"tests": [], "loads": {}, "whole": True, "read": False, "expected": False,
                                         "out": out, "limit": 1}, 0)
        red.checks_little("a.test.js", "test('a', () => {\n" + "a " * long + "\n});")
        red.checks_little("a.test.js", "test('" + "a\\'" * long)
        self.assertLess(time.monotonic() - started, 5)

    def test_a_long_build_output_and_a_deep_report_line_are_read(self):
        event = json.dumps({"ImportPath": "m", "Action": "build-output", "Output": "x" * 100})
        started = time.monotonic()
        report.go_json("\n".join([event] * 20_000), "m")
        with open(os.path.join(os.environ["HOME"], "lean-report.jsonl"), "w", encoding="utf-8") as handle:
            handle.write("[" * 100_000 + "\n" + "\n".join([json.dumps({"noise": "a", "err": "y" * 100})] * 20_000))
        self.addCleanup(os.remove, handle.name)
        report.reported(handle.name, os.environ["HOME"])
        self.assertLess(time.monotonic() - started, 5)


class Moving(unittest.TestCase):
    """The default branch moves during a run: only what origin's default branch holds leaves the run's change."""

    LONG = SOURCE + "\n" * 8 + "def other():\n    return 1\n"

    def merged(self, project, name, text):
        """Commit a file on origin's main from another clone, then commit the run's work and merge main in."""
        root = os.path.dirname(project.repo)
        origin, other = os.path.join(root, "origin.git"), os.path.join(root, "other")
        git(project.repo, "clone", "-q", "--bare", project.repo, origin)
        git(project.repo, "remote", "add", "origin", origin)
        git(project.repo, "fetch", "-q", "origin")
        git(project.repo, "checkout", "-q", "-b", "loop/x")
        git(project.repo, "add", "-A")
        git(project.repo, "commit", "-qm", "the run's work")
        git(project.repo, "clone", "-q", origin, other)
        commit(SimpleRepo(other), {name: text}, "someone else's work")
        git(other, "push", "-q", "origin", "HEAD")
        git(project.repo, "fetch", "-q", "origin")
        branch = git(other, "rev-parse", "--abbrev-ref", "HEAD")
        git(project.repo, "merge", "-q", "--no-edit", f"origin/{branch}")
        project.ctx.default = branch

    def test_an_unrelated_file_on_main_does_not_stop_the_run(self):
        project = Project(self)
        theirs = "raise RuntimeError('theirs')\nKEY = 1\n"
        self.merged(project, "other.py", theirs)
        facts = project.take()
        self.assertEqual(facts["files"], {"changed": ["app.py", "tests/test_shout.py"], "unsaid": []}, facts)
        self.assertEqual(lean_facts.blocking(facts), [])
        self.assertNotEqual(facts["base"], project.ctx.base)

    def test_a_clean_merge_into_a_file_of_the_run_is_no_change_of_the_run(self):
        ours = self.LONG.replace("def other", "def shout(name):\n    return greet(name).upper()\n\n\ndef other")
        project = Project(self, base={**BASE, "app.py": self.LONG}, change={**CHANGE, "app.py": ours})
        self.merged(project, "app.py", self.LONG.replace("return 1", "return 2"))
        facts = project.take()
        self.assertEqual(facts["files"]["changed"], ["app.py", "tests/test_shout.py"], facts)
        self.assertEqual((facts["points"][0]["state"], lean_facts.blocking(facts)), ("shown", []), facts)

    def test_a_file_the_run_added_stays_unsaid_after_the_merge(self):
        project = Project(self, change={**CHANGE, "extra.py": "y = 2\n"})
        self.merged(project, "other.py", "x = 1\n")
        self.assertEqual(project.take()["files"]["unsaid"], ["extra.py"])


class SimpleRepo:
    """What commit() needs of a sample: its folder."""

    def __init__(self, repo):
        self.repo = repo


if __name__ == "__main__":
    unittest.main()
