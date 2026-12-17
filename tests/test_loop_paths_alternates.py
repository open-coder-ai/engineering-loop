"""A specs repo whose path holds a colon, a quote or a backslash still runs git (review C-L item 3): the loop names the
real object folder to git through GIT_ALTERNATE_OBJECT_DIRECTORIES, a list that splits at the path separator."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import loop_paths_remotes  # noqa: E402

NAMES = ("my:specs", 'quo"te', "back\\slash", "semi;colon", '"starts')


@unittest.skipIf(os.name == "nt", "the folder names hold characters Windows forbids")
class Alternates(unittest.TestCase):
    """A specs repo in a folder named by each of NAMES, with one commit."""

    def specs_in(self, name):
        """Make a specs repo in a folder called `name`, name it as the loop's specs repo, return its path."""
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        specs = os.path.join(os.path.realpath(holder.name), name)
        subprocess.run(["git", "init", "-q", "-b", "main", specs], check=True)
        write(specs, "a.txt", "a\n")
        for args in (["add", "-A"], ["-c", "user.name=T", "-c", "user.email=t@e.x", "commit", "-q", "-m", "m"]):
            subprocess.run(["git", "-C", specs, *args], check=True)
        env = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_SPECS": specs, "ENGINEERING_LOOP_HOME": holder.name})
        env.start()
        self.addCleanup(env.stop)
        loop_paths.ANCHORS.clear()
        self.addCleanup(loop_paths.ANCHORS.clear)
        return specs

    def test_every_command_runs_in_a_specs_repo_whose_path_holds_a_separator_or_a_quote(self):
        for name in NAMES:
            with self.subTest(name=name):
                specs = self.specs_in(name)
                for args in (["status", "--porcelain"], ["rev-parse", "HEAD"], ["log", "--oneline"],
                             ["cat-file", "-p", "HEAD:a.txt"]):
                    done = loop_paths.run_in(specs, args, capture_output=True, text=True, check=False)
                    self.assertEqual(done.returncode, 0, f"{args}: {done.stderr}")
                self.assertEqual(done.stdout, "a\n")

    def test_a_commit_in_such_a_repo_lands_in_its_own_object_folder(self):
        specs = self.specs_in("my:specs")
        write(specs, "b.txt", "b\n")
        for args in (["add", "b.txt"], ["-c", "user.name=T", "-c", "user.email=t@e.x", "commit", "-q", "-m", "b"]):
            done = loop_paths.run_in(specs, args, capture_output=True, text=True, check=False)
            self.assertEqual(done.returncode, 0, done.stderr)
        shown = subprocess.run(["git", "-C", specs, "show", "HEAD:b.txt"], capture_output=True, text=True, check=True)
        self.assertEqual(shown.stdout, "b\n")

    def test_the_alternates_value_is_the_plain_path_when_it_needs_no_quoting(self):
        self.assertEqual(loop_paths_remotes.alternates_value("/a/b/objects"), "/a/b/objects")

    def test_the_alternates_value_is_quoted_as_git_reads_it_when_the_path_holds_the_separator_or_starts_with_a_quote(self):
        self.assertEqual(loop_paths_remotes.alternates_value(f"/a{os.pathsep}b/objects"), f'"/a{os.pathsep}b/objects"')
        self.assertEqual(loop_paths_remotes.alternates_value('"/a/objects'), '"\\"/a/objects"')
        self.assertEqual(loop_paths_remotes.alternates_value('/a"b\\c/objects'), '/a"b\\c/objects')  # only an entry that needs it


if __name__ == "__main__":
    unittest.main()
