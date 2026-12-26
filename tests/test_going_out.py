"""A project that uses a way the next version takes out (folder mode, strict mode, the first record layout) is told so
in one line, once a session, at the start of a run or stage; every other project is told nothing."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import uuid

from helpers import MODEL_FLAGS, SCRIPTS, RepoCase, run_script, write
from step_layout2 import StepLayout2
from test_project_step import StepHarness

MARK = "the next version of the Engineering loop"
LAYOUT, FOLDER, STRICT = "first record layout", "folder mode", "strict mode"


def told(text):
    """Return the lines of a text that say what goes out."""
    return [line for line in text.splitlines() if MARK in line]


class Told(unittest.TestCase):
    """What the tests of each way share: one session after another, with a folder of its own for the marks."""

    def one_line(self, text, way):
        """Assert that a text holds one such line, and that it is about this way."""
        self.assertEqual(len(told(text)), 1, text)
        self.assertIn(way, told(text)[0])

    def session(self):
        """Return the environment of a new session."""
        marks = tempfile.TemporaryDirectory()
        self.addCleanup(marks.cleanup)
        return {"CLAUDE_CODE_SESSION_ID": str(uuid.uuid4()), "TMPDIR": marks.name, "TEMP": marks.name,
                "TMP": marks.name}


class Layout(RepoCase, Told):
    """The first record layout: a project/ folder or NNN-* folders with no marker."""

    def setUp(self):
        """Link the repository to a specs repo."""
        super().setUp()
        self.specs, self.folder = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = {"ENGINEERING_LOOP_HOME": home.name, "ENGINEERING_LOOP_SPECS": ""}
        code, _, err = self.paths("set", "--specs", self.specs, "--repo", self.repo)
        self.assertEqual(code, 0, err)

    def paths(self, *args, env=None):
        """Run loop_paths.py in the test's loop home."""
        return run_script("loop_paths.py", *args, env={**self.home, **(env or {})})

    def test_it_is_told_once_a_session_and_the_answer_stays_as_it_was(self):
        write(self.folder, "001-csv/spec.md", "# spec\n")
        first, second = self.session(), self.session()
        code, out, err = self.paths("show", "--repo", self.repo, env=first)
        self.assertEqual((code, told(out)), (0, []), err)
        self.one_line(err, LAYOUT)
        self.assertIn("loop_migrate.py", err)
        self.assertEqual(self.paths("show", "--repo", self.repo, env=first), (0, out, ""))
        self.one_line(self.paths("show", "--repo", self.repo, env=second)[2], LAYOUT)

    def test_a_stage_used_alone_is_told_too_and_its_own_answer_comes_last(self):
        write(self.folder, "project/brief.md", "# brief\n")
        code, out, err = self.paths("folder-check", "--folder", self.repo, env=self.session())
        self.assertEqual((code, out), (2, ""))
        self.one_line(err, LAYOUT)
        self.assertIn("folder mode is not set for", err.splitlines()[-1])

    def test_a_small_run_is_told_before_it_is_refused(self):
        write(self.folder, "001-csv/spec.md", "# spec\n")
        write(self.folder, "engineering-loop.md", "# settings\n- Default branch: main\n- Unit tests: `true`\n")
        env = {**self.home, **self.session()}
        code, out, err = run_script("lean_step.py", "next", "csv-export", cwd=self.repo, env=env)
        self.assertNotEqual(code, 0, out)
        self.one_line(out + err, LAYOUT)

    def test_an_item_session_and_the_guard_say_nothing(self):
        write(self.folder, "001-csv/spec.md", "# spec\n")
        env = self.session()
        self.assertEqual(self.paths("show", "--repo", self.repo,
                                    env={**env, "ENGINEERING_LOOP_ITEM_SESSION": "1"})[2], "")
        call = json.dumps({"session_id": env["CLAUDE_CODE_SESSION_ID"], "tool_name": "Bash", "cwd": self.repo,
                           "tool_input": {"command": "git status"}})
        code, out, err = run_script("loop_gate.py", "hook", cwd=self.repo, env={**self.home, **env}, stdin=call)
        self.assertEqual((code, told(out + err)), (0, []), out + err)

    def test_a_project_of_today_and_one_with_no_run_yet_are_told_nothing(self):
        for text in (None, "specs-layout: 2\n"):
            if text:
                write(self.folder, ".layout", text)
                write(self.folder, "single/split.md", "kind: single\n")
            env = self.session()
            self.assertEqual(self.paths("show", "--repo", self.repo, env=env)[2], "")
            code, _, err = self.paths("folder-check", "--folder", self.repo, env=env)
            self.assertEqual((code, len(err.splitlines()), told(err)), (2, 1, []), err)


class Folder(Told):
    """Folder mode: a folder with no git, recorded with set --folder."""

    def test_it_is_told_when_it_is_chosen_and_at_the_first_stage_of_each_later_session(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        top = os.path.realpath(holder.name)
        folder, specs = os.path.join(top, "work"), os.path.join(top, "specs")
        write(folder, "a.txt", "one\n")
        write(specs, "README.md", "specs\n")
        home = {"ENGINEERING_LOOP_HOME": os.path.join(top, "home"), "GIT_CEILING_DIRECTORIES": top}
        first, later = self.session(), self.session()
        code, out, err = run_script("loop_paths.py", "set", "--folder", folder, "--specs-folder", specs,
                                    env={**home, **first})
        self.assertEqual((code, err), (0, ""))
        self.one_line(out, FOLDER)
        check = ("loop_paths.py", "folder-check", "--folder", folder)
        self.assertEqual(told(run_script(*check, env={**home, **first})[2]), [])
        code, out, err = run_script(*check, env={**home, **later})
        self.assertEqual((code, out), (2, ""))
        self.one_line(err, FOLDER)
        self.assertIn("git init", told(err)[0])
        self.assertIn("no anchor given", err.splitlines()[-1])
        subprocess.run(["git", "init", "-q", folder], check=True)  # what the line says to do
        code, out, err = run_script(*check, env={**home, **self.session()})
        self.assertEqual((code, out, told(err)), (2, "", []))
        self.assertIn("folder mode is not set for", err)


class Strict(StepLayout2, Told):
    """Strict mode: `Permissions: strict` in the preflight of a split."""

    def permissions(self, line):
        """Write the split's preflight with this line, approved."""
        path = os.path.join(self.project, self.SPLIT, "preflight.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read() + line
        write(os.path.dirname(path), "preflight.md", text)
        approval = os.path.join(self.project, self.SPLIT, "approval.json")
        with open(approval, encoding="utf-8") as handle:
            held = json.load(handle)
        held["files"]["preflight.md"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
        write(os.path.dirname(approval), "approval.json", json.dumps(held))

    def said(self, name, env):
        """Run a step in a session and return what it says."""
        done = subprocess.run(self.argv(name), capture_output=True, text=True, check=False, env={**self.env, **env},
                              timeout=300)
        return done.stdout + done.stderr

    def test_it_is_told_at_the_start_and_not_again_in_the_session(self):
        self.permissions("- Permissions: strict\n")
        env = self.session()
        self.one_line(self.said("start", env), STRICT)
        self.assertEqual(told(self.said("tip", env)), [])

    def test_auto_and_no_line_are_told_nothing(self):
        for line in ("", "- Permissions: auto\n"):
            self.permissions(line)
            self.assertEqual(told(self.said("start", self.session())), [])

    def test_the_check_before_the_approval_tells_it(self):
        self.permissions("- Permissions: strict\n")
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "preflight.py"), "draft",
                               os.path.join(self.project, self.SPLIT), "--repo", self.repo, "--gh", "false"],
                              capture_output=True, text=True, check=False, env={**self.env, **self.session()},
                              timeout=300)
        self.one_line(done.stdout + done.stderr, STRICT)


class FirstLayoutProject(StepHarness, Told):
    """A project of the first record layout, led by the driver's steps."""

    def test_the_start_of_its_run_tells_it(self):
        done = subprocess.run(self.argv("start", models=MODEL_FLAGS), capture_output=True, text=True, check=False,
                              env={**os.environ, **self.env, **self.session()}, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.one_line(done.stderr, LAYOUT)


if __name__ == "__main__":
    unittest.main()
