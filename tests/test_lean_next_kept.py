"""What the small path's tests protected at a run's start, held on the lean path: a person's own files, the
settings' commands, and every stop before anything is made."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, SH, stand_in, write
from lean_walk import REQUEST, LeanWalk, named, next_line

sys.path.insert(0, SCRIPTS)
import close_witness  # noqa: E402
import person_step  # noqa: E402

SECRET = "API_TOKEN=not-a-real-value\n"
THEIRS = {"my-notes.txt": "call the bank\n", ".env.local": SECRET}
TITLE = "Commands the loop runs without asking"


class Kept(LeanWalk):
    """A project with a lean run, and what was in the project before it."""

    def state(self):
        """Return what a refused open could have changed: branches, the head, and the specs repository."""
        return (self.git("branch", "--list", "loop/*"), self.git("rev-parse", "HEAD"),
                self.git("rev-parse", "--abbrev-ref", "HEAD"), self.git("rev-parse", "HEAD", repo=self.specs),
                self.git("status", "--porcelain", "--untracked-files=all", repo=self.specs))

    def spec(self):
        """Return the run's spec folder."""
        (found,) = [os.path.join(top, "slug") for top, folders, _ in os.walk(self.project) if "slug" in folders]
        return found

    def theirs(self):
        """Put a person's note and environment file in the project."""
        for name, text in THEIRS.items():
            write(self.repo, name, text)

    def run_texts(self):
        """Return every text the run made: its folder, its record, what was printed."""
        found = list(self.printed)
        for top, _, files in os.walk(self.spec()):
            for name in files:
                if name != "untracked-at-open":
                    with open(os.path.join(top, name), encoding="utf-8", errors="replace") as handle:
                        found.append(handle.read())
        with mock.patch.dict(os.environ, self.env):
            found.append(json.dumps(close_witness.held().get("lean", {})))
        return "\n".join(found)

    def to_build(self):
        """Open the run and give its points; return the build step."""
        out = self.step(self.first())
        self.points(out)
        return self.step(next_line(out))

    def left(self, out):
        """Go past the one step that says which files are left out."""
        return self.step(next_line(out)) if "Left out, because nobody named them" in out else out

    def committed(self):
        """Return the files the run committed."""
        return sorted(self.git("diff", "--name-only", "main..HEAD").split())


class TheirFiles(Kept):
    """A person's untracked files are never the run's."""

    def test_their_files_are_not_judged_committed_or_named(self):
        self.theirs()
        out = self.to_build()
        self.build(out)
        out = self.finish(self.left(self.step(next_line(out))))
        self.assertIn("The run is over.", out)
        self.assertEqual(self.committed(), ["slug.py", "tests/test_slug.py"])
        self.assertNotIn("Also tell the person", out)
        hint = "There before the run and not in git: my-notes.txt. Name one under Files: if the request is about it."
        said = ("Left out, because nobody named them: my-notes.txt.", "nobody named it: my-notes.txt",
                "Left as it is: my-notes.txt")
        texts = self.run_texts().replace(hint, "")  # named where the person is asked or told, and nowhere else
        for name, text in THEIRS.items():
            if name != "my-notes.txt":
                self.assertNotIn(name, texts)
            self.assertNotIn(text.strip(), texts)

    def test_one_that_changed_during_the_run_is_still_not_committed(self):
        self.theirs()
        out = self.to_build()
        self.build(out)
        write(self.repo, "my-notes.txt", "call the bank today\n")
        out = self.finish(self.left(self.step(next_line(out))))
        self.assertIn("1 changed file is not in this change, because nobody named it: my-notes.txt.", out)
        self.assertEqual(self.committed(), ["slug.py", "tests/test_slug.py"])

    def test_one_that_somebody_staged_stays_staged_and_out(self):
        self.theirs()
        out = self.to_build()
        self.build(out)
        self.git("add", "my-notes.txt")
        self.finish(self.left(self.step(next_line(out))))
        self.assertEqual(self.committed(), ["slug.py", "tests/test_slug.py"])
        self.assertIn("A  my-notes.txt", self.git("status", "--porcelain"))

    def test_the_list_is_the_first_opens_and_a_written_over_copy_does_not_count(self):
        self.theirs()
        self.to_build()
        listed = os.path.join(self.spec(), ".run", "untracked-at-open")
        write(self.repo, "later.txt", "made during the run\n")
        write(os.path.dirname(listed), "untracked-at-open", "slug.py")
        self.step(self.first())
        with open(listed, encoding="utf-8") as handle:
            self.assertEqual(sorted(handle.read().split("\0")), sorted(THEIRS))


USES = "from notes import joined\n\n\ndef slugify(text):\n    return joined(text)\n"
NOTES = "def joined(text):\n    return '-'.join(text.lower().split())\n"
NAMED = "Request:\n{request}\nP1: slugify joins the words with a hyphen\nFiles: {files}\nTouches: none\nAssumed: none\n"


class Begun(Kept):
    """A file the person began, never added, and asks the run to finish."""

    def begun(self, files="slug.py, tests/test_slug.py, notes.py", edited=None, asks=False):
        """Walk a run whose points name these files; the change needs the begun file."""
        write(self.repo, "notes.py", "def joined(text):\n    return text\n")
        out = self.step(self.first())
        self.put(named(out, "points.md"), NAMED.format(request=REQUEST, files=files))
        out = self.yes(named(out, "points.md"), next_line(out)) if asks else self.step(next_line(out))
        if edited:
            self.put(named(out, "points.md") or os.path.join(self.spec(), ".run", "points.md"),
                     NAMED.format(request=REQUEST, files=edited))
            out = self.step(next_line(out), code=1)
            self.assertIn("was changed", out)
            out = self.step(next_line(out))
        write(self.repo, "notes.py", NOTES)
        self.build(out, code=USES)
        return self.step(next_line(out))

    def facts(self):
        """Return the recorded facts."""
        with mock.patch.dict(os.environ, self.env):
            return close_witness.held()["lean"][os.path.realpath(self.spec())]["facts"]

    def test_the_points_step_names_the_files_that_are_not_in_git(self):
        self.theirs()
        said = "There before the run and not in git: my-notes.txt. Name one under Files: if the request is about it."
        out = self.step(self.first())
        self.assertIn(said, out)
        self.assertNotIn(".env", out)

    def test_the_fix_step_says_that_a_left_out_file_is_asked_for(self):
        out = self.begun("slug.py, tests/test_slug.py")
        self.assertIn("`notes.py` was there before the run, isn't in git and isn't named", out)

    def test_named_it_is_judged_run_committed_and_said(self):
        out = self.begun(asks=True)
        facts = self.facts()
        self.assertIn("notes.py", facts["files"]["changed"])
        self.assertEqual([point["state"] for point in facts["points"]], ["shown"], "the tests ran with the file")
        out = self.finish(out)
        self.assertEqual(self.committed(), ["notes.py", "slug.py", "tests/test_slug.py"])
        self.assertIn("notes.py held changes from before the run and is in the commit", out)
        self.assertEqual(self.step(self.first()), out, "the last step is said again as it was")

    def test_not_named_it_stays_the_persons(self):
        out = self.begun("slug.py, tests/test_slug.py")
        self.assertNotIn("notes.py", self.facts()["files"]["changed"])
        self.assertIn("to fix", out, "without the file the change does not work")

    def test_named_by_hand_after_the_choice_it_is_not_taken(self):
        out = self.begun("slug.py, tests/test_slug.py", edited="slug.py, tests/test_slug.py, notes.py")
        self.assertNotIn("notes.py", self.facts()["files"]["changed"])
        self.assertIn("to fix", out)

    def test_a_secret_named_file_is_never_taken(self):
        self.theirs()
        self.git("add", "-A")
        out = self.step(self.first())
        self.put(named(out, "points.md"), NAMED.format(request=REQUEST, files="slug.py, .env.local, ./my-notes.txt"))
        out = self.yes(named(out, "points.md"), next_line(out))
        self.build(out)
        out = self.finish(self.left(self.step(next_line(out))))
        self.assertEqual(self.committed(), ["my-notes.txt", "slug.py", "tests/test_slug.py"])
        self.assertNotIn(".env", out)


class TheList(Kept):
    """The run's own file in the loop's home: protected, small in the accept record, gone when the run is over."""

    def own(self):
        """Return the run's files in the loop's home."""
        folder = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "project-run")
        return [os.path.join(folder, name) for name in os.listdir(folder) if name.startswith("lean-open-")]

    def test_the_guard_refuses_a_write_and_a_removal_of_it(self):
        self.theirs()
        self.to_build()
        (path,) = self.own()
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Write",
                   "tool_input": {"file_path": path, "content": "{}"}}
        self.assertIn('"deny"', self.hook("loop_gate.py", payload, "hook"))
        self.assertIn('"deny"', self.gate(f"rm {path}"))

    def test_the_accept_record_holds_its_hash_only_and_it_goes_with_the_run(self):
        self.theirs()
        out = self.to_build()
        with mock.patch.dict(os.environ, self.env):
            held = json.dumps(close_witness.held())
        self.assertNotIn("my-notes", held)
        self.build(out)
        self.finish(self.step(next_line(out)))
        self.assertEqual(self.own(), [])

    def test_one_written_over_stops_the_run(self):
        self.theirs()
        out = self.to_build()
        (path,) = self.own()
        write(os.path.dirname(path), os.path.basename(path), "{}")
        self.assertIn("is not the file written when the run opened", self.shell(next_line(out), code=2))


class Commands(Kept):
    """The settings' command lines are seen before they run, and so is every change of them."""

    LINE = "- Unit tests: `python3 -m unittest discover -s tests -t .`"

    def allowed(self, line, code=0):
        """Run a person's step's line as the shell does once the permission prompt is past; return what it printed."""
        done = subprocess.run([SH, "-c", line], cwd=self.repo, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", check=False, timeout=60, env={**os.environ, **self.env})
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout

    def under_agent(self, line):
        """Run a person's step's line as a child of a process named claude, which refuses it; return its words."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        agent = os.path.join(folder, "claude")
        os.symlink(sys.executable, agent)
        spawn = "import subprocess, sys; sys.exit(subprocess.call(sys.argv[1:]))"
        done = subprocess.run([agent, "-c", spawn, SH, "-c", line], cwd=self.repo, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", check=False, timeout=60,
                              env={**os.environ, **self.env})
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        return done.stdout

    def change(self, command):
        """Write another unit test command into the settings file."""
        path = os.path.join(self.project, "engineering-loop.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        was = next(line for line in text.splitlines() if line.startswith("- Unit tests:"))
        write(self.project, "engineering-loop.md", text.replace(was, f"- Unit tests: `{command}`"))

    def test_they_are_printed_once_and_then_not_at_all(self):
        out = self.step(self.first())
        self.assertIn("DO: show the person these lines, once.", out)
        self.assertIn(f"{TITLE}:\n  - Unit tests: `python3 -m unittest", out)
        self.assertNotIn(TITLE, self.step(self.first()))

    def test_a_change_stops_with_old_and_new_and_an_agent_cannot_grant_it(self):
        out = self.to_build()
        self.change("touch ran-unasked")
        out = self.step(next_line(out), code=1)
        self.assertIn("Before:\n  - Unit tests: `python3 -m unittest", out)
        self.assertIn("`touch ran-unasked`", out)
        line = next_line(out)
        self.assertIn("accept-commands --hash ", line)
        if os.name != "nt":  # the stand-in agent is a link to the interpreter named claude; POSIX only
            self.assertIn("REFUSED", self.under_agent(line))  # an agent's session and no grant
        self.assertIn("changed since", self.step(self.first(), code=1))
        self.assertFalse(os.path.exists(os.path.join(self.repo, "ran-unasked")))

    def test_the_persons_grant_takes_the_new_lines(self):
        out = self.to_build()
        self.change("python3 -m unittest discover -s tests")
        line = next_line(self.step(next_line(out), code=1))
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": line},
                   "permission_mode": "default", "tool_use_id": "toolu_0"}
        self.assertIn('"ask"', self.hook("loop_gate.py", payload, "hook"), "the guard puts this step to the person")
        words = line.split()[line.split().index("accept-commands"):]
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.env["ENGINEERING_LOOP_HOME"]}):
            person_step.write_grant("lean_commands.py", words, self.repo, "x", "toolu_1", "walk")
        out = self.allowed(line)
        self.assertIn("accept-commands: recorded.", out)
        self.assertNotIn("changed since", self.step(next_line(out)))

    def test_lines_changed_again_before_the_grant_are_not_taken(self):
        out = self.to_build()
        self.change("python3 -V")
        line = next_line(self.step(next_line(out), code=1))
        self.change("python3 --version")
        self.assertIn("the lines changed again", self.allowed(line, 1))


class Starts(Kept):
    """What stops an open stops it before anything is made."""

    def refused(self, code=1):
        """Open; assert it is refused and nothing changed; return what it said."""
        before = self.state()
        out = self.shell(self.first(), code)
        self.assertEqual(self.state(), before)
        return out

    def test_hostile_repository_settings_stop_it(self):
        write(self.repo, ".claude/settings.json", json.dumps({"env": {"A": "1"}}))
        self.commit("settings of the repository")
        self.assertIn("accept-settings", self.refused())

    def test_submodules_stop_it(self):
        head = self.git("rev-parse", "HEAD").strip()
        self.git("update-index", "--add", "--cacheinfo", f"160000,{head},vendor/lib")
        self.git("commit", "-q", "-m", "a submodule")
        self.assertIn("submodules are not supported", self.refused())

    def test_an_unfinished_run_on_the_full_path_stops_it(self):
        self.step(self.first())
        with mock.patch.dict(os.environ, self.env):
            held, path = close_witness.held(), close_witness.path()
        del held["lean"]  # the folder as a full run leaves it: progress, and no lean record
        write(os.path.dirname(path), os.path.basename(path), json.dumps(held))
        write(self.spec(), ".run/progress.md", "# progress\n")
        self.git("checkout", "-q", "main")
        self.assertIn("unfinished run on the full path", self.refused())

    def test_an_unfinished_lean_run_is_opened_again_as_it_was(self):
        out = self.to_build()
        self.git("checkout", "-q", "main")
        again = self.step(self.first())
        self.assertIn("point(s) read", again)
        self.assertEqual(next_line(again), next_line(out))
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD").strip(), "loop/slug")

    def test_an_issue_of_an_untrusted_author_is_not_a_request(self):
        answer = {"author": {"login": "stranger"}, "title": "T", "body": "STRANGER TEXT", "comments": [],
                  "url": "https://github.com/acme/tool/issues/3"}
        stand_in(self.env["PATH"].split(os.pathsep)[0], "gh",
                 "#!{python}\nimport sys\nif sys.argv[1] == 'api':\n    print('read')\nelse:\n"
                 f"    print({json.dumps(json.dumps(answer))})\n")
        out = self.shell(self.first("--issue", "3"), 1)
        self.assertIn("is not a request", out)
        self.assertNotIn("STRANGER TEXT", out)
        self.assertFalse(os.path.exists(os.path.join(self.spec(), ".run", "request.md")))

    @unittest.skipIf(os.name == "nt", "the stand-in programs are sh scripts")
    def test_a_git_or_gh_lying_in_the_project_is_never_started(self):
        marks = self.env["ENGINEERING_LOOP_HOME"]
        for name in ("git", "gh"):
            write(self.repo, name, f"#!/bin/sh\n: > '{marks}/planted-{name}'\nexit 1\n")
            os.chmod(os.path.join(self.repo, name), 0o700)
        self.env["PATH"] = "." + os.pathsep + self.env["PATH"]
        self.step(self.first())
        self.assertEqual([name for name in os.listdir(marks) if name.startswith("planted-")], [])



class NoRemote(Kept):
    """A project that was never pushed anywhere."""

    remote = False

    def test_it_is_said_at_the_start(self):
        self.assertIn("No remote: the run ends with the commits on the branch", self.step(self.first()))


class NoSetup(Kept):
    """A project with no setup, as the lean path offers it."""

    def setUp(self):
        super().setUp()
        os.remove(os.path.join(self.project, "engineering-loop.md"))
        write(self.repo, "tests/test_start.py", "import unittest\n\n\nclass T(unittest.TestCase):\n"
                                                "    def test_start(self):\n        pass\n")
        self.commit("a test")
        for role in ("AUTHOR", "COMMITTER"):
            self.env.update({f"GIT_{role}_NAME": "Pat", f"GIT_{role}_EMAIL": "test@example.com"})

    def offered(self):
        """Return the setup line a first call offers."""
        return next_line(self.step(self.first(), code=1))

    def settings(self):
        """Say whether a settings file was made."""
        return os.path.isfile(os.path.join(self.project, "engineering-loop.md"))

    def test_submodules_are_said_before_any_setup_question(self):
        head = self.git("rev-parse", "HEAD").strip()
        self.git("update-index", "--add", "--cacheinfo", f"160000,{head},vendor/lib")
        self.git("commit", "-q", "-m", "a submodule")
        out = self.step(self.first(), code=1)
        self.assertIn("submodules are not supported", out)
        self.assertNotIn("onboard.py", out)

    def test_one_line_sets_up_shows_the_commands_once_and_leaves_nothing_in_the_project(self):
        out = self.shell(self.offered())
        self.assertIn(f"{TITLE}:\n  - Unit tests: ", out)
        self.assertIn("DO: write ", out)
        self.assertEqual(out.count(TITLE), 1, "the run does not show them again")
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all"), "")

    def test_a_failing_test_command_is_shown_and_nothing_is_made_until_the_person_keeps_it(self):
        write(self.repo, "tests/test_start.py", "raise SystemExit(1)\n")
        self.commit("red")
        line = self.offered().split(" && ")[0]
        self.assertIn("--save-failing", self.shell(line, code=1))
        self.assertFalse(self.settings())
        self.shell(line + " --save-failing")
        self.assertTrue(self.settings())

    def test_no_test_command_is_asked_for_and_the_one_given_is_saved_unrun(self):
        """The gate does not read a command inside another's argument, so setup runs none that the caller typed."""
        self.git("rm", "-q", "-r", "tests")
        self.git("commit", "-q", "-m", "no test")
        out = self.step(self.first(), code=1)
        self.assertIn("which command runs them?", out)
        said = self.shell(next_line(out).split(" && ")[0].replace("[command]", "touch ran-by-setup"))
        self.assertFalse(os.path.exists(os.path.join(self.repo, "ran-by-setup")))
        self.assertIn("not run by setup", said)
        with open(os.path.join(self.project, "engineering-loop.md"), encoding="utf-8") as handle:
            self.assertIn("- Unit tests: `touch ran-by-setup`", handle.read())

    def test_with_no_git_name_the_setup_step_says_so_first(self):
        for name in [name for name in self.env if name.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_"))]:
            del self.env[name]
        home = self.env["ENGINEERING_LOOP_HOME"]
        write(home, "gitconfig", "[user]\n\tuseConfigOnly = true\n")
        self.env["GIT_CONFIG_GLOBAL"] = os.path.join(home, "gitconfig")
        for repo in (self.repo, self.specs):
            for name in ("user.name", "user.email"):
                self.git("config", "--unset", name, repo=repo)
        self.assertIn('git config --global user.name "Your Name"', self.shell(self.first(), 1))


def load_tests(loader, tests, pattern):
    """Run this module's cases only, not the fixtures they stand on."""
    cases = (TheirFiles, Begun, TheList, Commands, Starts, NoRemote, NoSetup)
    return unittest.TestSuite([loader.loadTestsFromTestCase(case) for case in cases])


if __name__ == "__main__":
    unittest.main()
