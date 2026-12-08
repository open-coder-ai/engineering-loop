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

from helpers import SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)
import loop_md

IDENTITY = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]
HEAD_FILES = ["a/f0.txt", "a/f1.txt", "a/f2.txt", "b/g0.txt", "b/g1.txt"]
FETCH_LINE = "the loop's git reads never fetch one"


def plain_env():
    """Return os.environ without the setting under test, as a read made before this change had it."""
    return {key: value for key, value in os.environ.items() if key != "GIT_NO_LAZY_FETCH"}


def run(repo, *args):
    """Run git in a folder and return its output; fail the test when git fails."""
    result = subprocess.run(["git", "-C", repo, *IDENTITY, *args], capture_output=True, text=True, check=True,
                            env=plain_env())
    return result.stdout.strip()


def upstream(root, commits=3):
    """Create a repo with commits that each change files in two folders, served to partial clones; return its path."""
    folder = os.path.join(root, "upstream")
    os.makedirs(folder)
    run(folder, "init", "-q", "-b", "main")
    run(folder, "config", "uploadpack.allowFilter", "true")
    for number in range(commits):
        for name in (f"a/f{number % 3}.txt", f"b/g{number % 2}.txt"):
            os.makedirs(os.path.dirname(os.path.join(folder, name)), exist_ok=True)
            with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
                handle.write(f"{number}\n")
        run(folder, "add", "-A")
        run(folder, "commit", "-q", "-m", f"commit {number}")
    return folder


def url(path):
    """Return a file:// URL for a folder, so git clones it over the transport a remote uses."""
    return "file://" + ("/" if not path.startswith("/") else "") + path.replace("\\", "/")


def hostile(root):
    """Build a partial clone whose promisor remote runs a command that leaves a marker, with one commit missing.

    Return (the clone, the missing commit, the marker path). The commit is the parent of HEAD, so a read that names it
    asks git for an object the clone does not have, and git would fetch it from the promisor remote.
    """
    work, packs = os.path.join(root, "work"), os.path.join(root, "packs")
    run(root, "clone", "-q", "--no-local", upstream(root), work)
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


def stopped(case, call, *args):
    """Call a loop_md function that must stop; return (exit code, stderr)."""
    err = io.StringIO()
    with mock.patch.dict(os.environ, plain_env(), clear=True), contextlib.redirect_stderr(err):
        with case.assertRaises(SystemExit) as stop:
            call(*args)
    return stop.exception.code, err.getvalue()


def reads(repo):
    """Return the ordinary reads the loop makes, as (function, arguments), over every commit of a clone."""
    commits = run(repo, "rev-list", "HEAD").split()
    found = [(loop_md.git, (repo, "ls-files", "-z")),
             (loop_md.git, (repo, "ls-files", "--others", "--exclude-standard", "-z")),
             (loop_md.git, (repo, "diff", "--name-only", "--no-renames", "-z", "HEAD"))]
    for older, newer in zip(commits[1:], commits):
        found.append((loop_md.git, (repo, "diff", "--name-only", "--no-renames", "-z", older, newer)))
    for commit in commits:
        found.append((loop_md.git, (repo, "diff-tree", "--no-commit-id", "--name-only", "--no-renames", "-r", "-z",
                                    "--root", commit)))
        found.append((loop_md.tracked_at, (repo, commit)))
    return found


class Hostile(unittest.TestCase):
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

    def test_loop_md_git_does_not_run_the_command_and_stops_with_the_reason(self):
        code, err = stopped(self, loop_md.git, self.work, "diff", "--name-only", "--no-renames", "-z", self.missing,
                            "HEAD")
        self.assertFalse(os.path.exists(self.marker))
        self.assertEqual(code, 2)
        self.assertIn(FETCH_LINE, err)
        self.assertIn(self.missing, err)
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_tracked_at_does_not_run_the_command_and_stops_with_the_reason(self):
        code, err = stopped(self, loop_md.tracked_at, self.work, self.missing)
        self.assertFalse(os.path.exists(self.marker))
        self.assertEqual(code, 2)
        self.assertIn(FETCH_LINE, err)
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_a_git_that_names_only_the_missing_object_still_gets_the_reason(self):
        # git on the CI image prints only this for ls-tree of the missing commit, without the lazy fetch warning
        code, err = stopped(self, loop_md.git_failed, self.work, "git ls-tree X", "fatal: not a tree object")
        self.assertEqual(code, 2)
        self.assertIn(FETCH_LINE, err)
        self.assertIn("fatal: not a tree object", err)
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_an_ordinary_read_of_objects_the_clone_has_still_works(self):
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            self.assertEqual(loop_md.git(self.work, "ls-files", "-z"), HEAD_FILES)
            self.assertEqual(loop_md.tracked_at(self.work), set(HEAD_FILES))
        self.assertFalse(os.path.exists(self.marker))


class Clones(unittest.TestCase):
    """Normal, shallow and blobless clones read as before; a treeless one stops on a missing tree, never empty."""

    @classmethod
    def setUpClass(cls):
        """Build one upstream with 12 commits and clone it four ways."""
        cls.folder = tempfile.TemporaryDirectory()
        root = os.path.realpath(cls.folder.name)
        source = url(upstream(root, commits=12))
        cls.clones = {}
        for kind, flags in {"normal": [], "shallow": ["--depth", "4"], "blobless": ["--filter=blob:none"],
                            "treeless": ["--filter=tree:0"]}.items():
            cls.clones[kind] = os.path.join(root, kind)
            run(root, "clone", "-q", "--no-local", *flags, source, cls.clones[kind])

    @classmethod
    def tearDownClass(cls):
        """Remove the clones."""
        cls.folder.cleanup()

    def answers(self, repo):
        """Return {(read, arguments after the repo): its answer, or the exit code it stopped with}."""
        found = {}
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            for call, args in reads(repo):
                with contextlib.redirect_stderr(io.StringIO()):
                    try:
                        answer = sorted(call(*args))
                    except SystemExit as stop:
                        answer = stop.code
                found[(call.__name__, args[1:])] = answer
        return found

    def test_normal_shallow_and_blobless_clones_answer_every_read_as_the_full_history_does(self):
        full = self.answers(self.clones["normal"])
        self.assertEqual(len(full), 3 + 11 + 2 * 12)
        self.assertTrue(all(isinstance(answer, list) for answer in full.values()))
        self.assertEqual(self.answers(self.clones["blobless"]), full)
        shallow = self.answers(self.clones["shallow"])
        boundary = run(self.clones["shallow"], "rev-list", "HEAD").split()[-1]
        self.assertEqual(len(shallow), 3 + 3 + 2 * 4)
        for key, answer in shallow.items():
            with self.subTest(read=key):
                self.assertIsInstance(answer, list)
                if not (key[0] == "git" and key[1][0] == "diff-tree" and key[1][-1] == boundary):
                    self.assertEqual(answer, full[key])  # git reads the boundary commit as a root, with or without

    def test_a_treeless_clone_stops_on_an_old_commit_with_the_reason_never_an_empty_answer(self):
        repo = self.clones["treeless"]
        old = run(repo, "rev-list", "HEAD").split()[-1]
        for call, args in ((loop_md.tracked_at, (repo, old)),
                           (loop_md.git, (repo, "diff-tree", "--no-commit-id", "--name-only", "--no-renames", "-r",
                                          "-z", "--root", old))):
            with self.subTest(call=call.__name__):
                code, err = stopped(self, call, *args)
                self.assertEqual(code, 2)
                self.assertIn(FETCH_LINE, err)
                self.assertIn("git fetch --refetch --no-filter origin", err)
                self.assertEqual(len(err.strip().splitlines()), 1)

    def test_a_clone_made_with_a_filter_is_a_partial_clone_and_the_others_are_not(self):
        # git clone --filter marks remote.origin.promisor; it does not set extensions.partialClone
        found = {kind: loop_md.partial_clone(repo) for kind, repo in self.clones.items()}
        self.assertEqual(found, {"normal": False, "shallow": False, "blobless": True, "treeless": True})

    def test_a_treeless_clone_still_reads_head(self):
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            self.assertEqual(loop_md.tracked_at(self.clones["treeless"]), loop_md.tracked_at(self.clones["normal"]))


class Callers(unittest.TestCase):
    """A caller of tracked_at stops when git cannot list HEAD, instead of reading every path as untracked."""

    def test_record_stops_rather_than_leave_a_tracked_test_under_build_out_of_the_hand_over(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        repo = os.path.realpath(folder.name)
        for name in ("build/test_x.py", "tests/test_a.py"):
            os.makedirs(os.path.dirname(os.path.join(repo, name)), exist_ok=True)
            with open(os.path.join(repo, name), "w", encoding="utf-8") as handle:
                handle.write("before\n")
        run(repo, "init", "-q", "-b", "main")
        run(repo, "add", "-A")
        run(repo, "commit", "-q", "-m", "tests")
        tree = run(repo, "rev-parse", "HEAD:build")
        os.remove(os.path.join(repo, ".git", "objects", tree[:2], tree[2:]))
        for name in ("build/test_x.py", "tests/test_a.py"):
            with open(os.path.join(repo, name), "w", encoding="utf-8") as handle:
                handle.write("after\n")
        manifest = os.path.join(repo, ".run", "handoff", "T01", "manifest.json")
        code, out, err = run_script("check_tests_locked.py", "record", "--repo", repo, "--manifest", manifest)
        self.assertEqual(code, 2, out + err)
        self.assertIn("git ls-tree HEAD", err)
        self.assertFalse(os.path.exists(manifest))


class NoCommitYet(unittest.TestCase):
    """A repo with no commit yet still has no tracked paths, as before."""

    def test_tracked_at_in_a_repo_with_no_commit_is_empty(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        run(folder.name, "init", "-q")
        self.assertEqual(loop_md.tracked_at(folder.name), set())


if __name__ == "__main__":
    unittest.main()
