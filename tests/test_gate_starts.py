"""How many processes the guard starts to judge one command of a lean run."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, write
from test_lean_gate import LeanBase

sys.path.insert(0, SCRIPTS)
import gate_first  # noqa: E402
import gate_once  # noqa: E402
import gate_trust  # noqa: E402
import loop_paths  # noqa: E402

CHILD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gate_starts_child.py")
COMMIT = "git commit -m x -- slug.py"


class Judged(LeanBase):
    """Each command is judged in a fresh process, as the hook is run."""

    def judge(self, command, cwd=None, **env):
        """Return (what the hook printed, the argv of each process it started)."""
        out = os.path.join(self.folder_(), "starts.json")
        done = subprocess.run([sys.executable, CHILD, out, cwd or self.repo, command], capture_output=True,
                              text=True, env={**os.environ, **env}, check=False, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(out, encoding="utf-8") as handle:
            return done.stdout.strip(), json.load(handle)


class Starts(Judged):
    """The most each command may cost."""

    def allowed_within(self, command, most):
        write(self.repo, "slug.py", "def slugify(text):\n    return text.strip()\n")
        said, started = self.judge(command)
        self.assertEqual(said, "", command)
        self.assertLessEqual(len(started), most, "\n".join(" ".join(argv) for argv in started))

    def test_a_command_that_is_no_git(self):
        self.allowed_within("ls", 3)

    def test_git_status(self):
        self.allowed_within("git status", 4)

    def test_a_commit_of_named_files(self):
        self.allowed_within(COMMIT, 23)


class FirstLook(RepoCase):
    """What the one first question keeps is what each question answers on its own, or nothing is kept."""

    def looked(self, folder):
        loop_paths.GIT_CACHE, gate_once.JUDGED, gate_trust.CACHE = {}, {}, {}
        self.addCleanup(setattr, loop_paths, "GIT_CACHE", None)
        self.addCleanup(setattr, gate_once, "JUDGED", None)
        self.addCleanup(setattr, gate_trust, "CACHE", None)
        gate_first.look(folder)
        return dict(loop_paths.GIT_CACHE), dict(gate_trust.CACHE)

    def same_as_asked(self, folder, kept):
        answers, places = self.looked(folder)
        self.assertEqual(sorted(args for _, args in answers), sorted(kept), folder)
        for (where, args), done in answers.items():
            own = subprocess.run(["git", "-C", where, *args], capture_output=True, text=True, check=False)
            self.assertEqual((done.returncode, done.stdout), (own.returncode, own.stdout), (folder, args))
        for (_, where), found in places.items():
            loop_paths.GIT_CACHE, gate_once.JUDGED, gate_trust.CACHE = None, None, None
            self.assertEqual(found, gate_trust.git_places(where), folder)

    def test_each_state_of_a_repository(self):
        branch = ("symbolic-ref", "--quiet", "HEAD")
        plain = [("rev-parse", "--git-dir"), ("rev-parse", "--git-path", "MERGE_HEAD"), ("rev-parse", "--show-toplevel")]
        write(self.repo, "sub/a.txt", "a\n")
        self.commit("a file")
        self.same_as_asked(self.repo, [*plain, branch])
        self.same_as_asked(os.path.join(self.repo, "sub"), [*plain, branch])
        other = os.path.join(self.folder_(), "tree")
        self.git("worktree", "add", "-q", "-b", "side", other)
        self.same_as_asked(other, [*plain, branch])
        self.git("checkout", "-q", "--detach")
        self.same_as_asked(self.repo, plain)  # HEAD detached: symbolic-ref is asked, and fails, on its own
        unborn, bare, none = self.folder_(), self.folder_(), self.folder_()
        self.git("init", "-q", "-b", "main", repo=unborn)
        self.git("init", "-q", "--bare", repo=bare)
        for folder in (unborn, bare, none, os.path.join(self.repo, ".git"), os.path.join(none, "not there")):
            self.same_as_asked(folder, [])

    def test_a_variable_that_moves_gits_places_leaves_each_question_to_itself(self):
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_CEILING_DIRECTORIES"):
            with mock.patch.dict(os.environ, {name: self.repo}):
                self.assertEqual(self.looked(self.repo), ({}, {}), name)

    def folder_(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return os.path.realpath(folder.name)


class OneJudgement(unittest.TestCase):
    """The settings reader's answer is kept for the command being judged, and for no other."""

    def test_each_judgement_asks_again(self):
        asked = []
        read = gate_once.asked_once(lambda folder, *args: asked.append(args) or (0, str(len(asked)), ""))
        with mock.patch.object(gate_first, "look"):
            for expected in ("1", "2"):
                with gate_once.judgement("."):
                    self.assertEqual([read(".", "config")[1], read(".", "config")[1]], [expected, expected])
        self.assertEqual([read(".", "config")[1], read(".", "config")[1]], ["3", "4"])


class Refusals(Judged):
    """What the joined questions feed still refuses."""

    def test_a_protected_setting_changed_refuses_a_command_that_is_no_git(self):
        self.assertEqual(self.judge("ls")[0], "")
        self.git("config", "core.hooksPath", "elsewhere")
        for command in ("ls", "git status"):
            self.assertIn("core.hookspath", self.judge(command)[0], command)


class SecretNames(Judged):
    """The commit's two listings of untracked files are one at the top, and two in a folder below it."""

    def test_an_untracked_secret_named_by_the_commit_is_refused(self):
        write(self.repo, "sub/.env", "A=1\n")
        below = os.path.join(self.repo, "sub")
        for cwd, path in ((self.repo, "sub/.env"), (below, ".env")):
            said, _ = self.judge(f"git add {path} && git commit -m x -- {path}", cwd)
            self.assertIn("secret files: sub/.env", said, cwd)


class Transports(unittest.TestCase):
    def test_reading_an_address_gets_no_transport(self):
        for argv in (["git", "remote", "get-url", "origin"], ["git", "-C", ".", "remote", "get-url", "--push", "o"]):
            self.assertEqual(loop_paths.git_transports(argv, None)["GIT_ALLOW_PROTOCOL"], "", argv)
        for argv in (["git", "remote", "update"], ["git", "-C", "remote", "remote", "show", "origin"]):
            self.assertTrue(loop_paths.git_transports(argv, None)["GIT_ALLOW_PROTOCOL"], argv)


if __name__ == "__main__":
    unittest.main()
