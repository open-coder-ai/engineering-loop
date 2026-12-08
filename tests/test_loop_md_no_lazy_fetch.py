"""W2-42: a git read through loop_md never lazy-fetches, so a repo's own config cannot make it run a command."""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_md

IDENTITY = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]


def plain_env():
    """Return os.environ without the setting under test, as a read made before this change had it."""
    return {key: value for key, value in os.environ.items() if key != "GIT_NO_LAZY_FETCH"}


def run(repo, *args):
    """Run git in a folder and return its output; fail the test when git fails."""
    result = subprocess.run(["git", "-C", repo, *IDENTITY, *args], capture_output=True, text=True, check=True,
                            env=plain_env())
    return result.stdout.strip()


def hostile(root):
    """Build a partial clone whose promisor remote runs a command that leaves a marker, with one commit missing.

    Return (the clone, the missing commit, the marker path). The commit is the parent of HEAD, so a read that names it
    asks git for an object the clone does not have, and git would fetch it from the promisor remote.
    """
    upstream, work, packs = (os.path.join(root, name) for name in ("upstream", "work", "packs"))
    os.makedirs(upstream)
    run(upstream, "init", "-q", "-b", "main")
    for number in range(3):
        with open(os.path.join(upstream, "f.txt"), "w", encoding="utf-8") as handle:
            handle.write(f"{number}\n")
        run(upstream, "add", "-A")
        run(upstream, "commit", "-q", "-m", f"commit {number}")
    run(root, "clone", "-q", "--no-local", upstream, work)
    run(work, "repack", "-q", "-a", "-d")
    missing = run(work, "rev-parse", "HEAD~1")
    pack_folder = os.path.join(work, ".git", "objects", "pack")
    shutil.move(pack_folder, packs)
    os.makedirs(pack_folder)
    for name in sorted(os.listdir(packs)):
        if name.endswith(".pack"):
            with open(os.path.join(packs, name), "rb") as pack:
                subprocess.run(["git", "-C", work, "unpack-objects", "-q"], stdin=pack, check=True)
    os.remove(os.path.join(work, ".git", "objects", missing[:2], missing[2:]))
    marker = os.path.join(root, "MARK").replace("\\", "/")
    run(work, "config", "core.repositoryformatversion", "1")
    run(work, "config", "extensions.partialClone", "origin")
    run(work, "config", "remote.origin.promisor", "true")
    run(work, "config", "remote.origin.uploadpack", f"touch '{marker}'; git-upload-pack")
    return work, missing, marker


class NoLazyFetch(unittest.TestCase):
    """A read never fetches a missing object, so the uploadpack command a repo's config names never runs."""

    def setUp(self):
        """Build the hostile clone in a temporary folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work, self.missing, self.marker = hostile(os.path.realpath(folder.name))

    def test_the_fixture_runs_the_command_on_a_plain_git_read(self):
        subprocess.run(["git", "-C", self.work, "diff", "--name-only", "-z", self.missing, "HEAD"],
                       capture_output=True, check=False, env=plain_env())
        self.assertTrue(os.path.exists(self.marker), "the fixture must show the defect a plain read has")

    def test_loop_md_git_does_not_run_the_command_and_stops_on_the_missing_object(self):
        err = io.StringIO()
        with mock.patch.dict(os.environ, plain_env(), clear=True), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
            loop_md.git(self.work, "diff", "--name-only", "--no-renames", "-z", self.missing, "HEAD")
        self.assertFalse(os.path.exists(self.marker))
        self.assertEqual(stop.exception.code, 2)
        self.assertIn(self.missing, err.getvalue())

    def test_tracked_at_does_not_run_the_command_and_reads_the_missing_commit_as_none(self):
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            self.assertEqual(loop_md.tracked_at(self.work, self.missing), set())
        self.assertFalse(os.path.exists(self.marker))

    def test_an_ordinary_read_of_objects_the_clone_has_still_works(self):
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            self.assertEqual(loop_md.git(self.work, "ls-files", "-z"), ["f.txt"])
            self.assertEqual(loop_md.tracked_at(self.work), {"f.txt"})
        self.assertFalse(os.path.exists(self.marker))


if __name__ == "__main__":
    unittest.main()
