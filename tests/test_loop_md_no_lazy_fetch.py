"""W2-42: a git read through loop_md never lazy-fetches, so a repo's own config cannot make it run a command."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import helpers
from helpers import SCRIPTS, RepoCase, run_script, write

sys.path.insert(0, SCRIPTS)
import loop_md

# No automatic background maintenance: its maintenance.lock appears and vanishes under a test that removes the git
# folder. Passed per command, as tests/helpers.py does, so nothing is written to the repo's own config.
IDENTITY = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false",
            "-c", "maintenance.auto=false", "-c", "gc.auto=0"]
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
    helpers.remove(os.path.join(work, ".git", "objects", missing[:2], missing[2:]))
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
        code, err = stopped(self, loop_md.git_failed, "git ls-tree X", "fatal: not a tree object")
        self.assertEqual(code, 2)
        self.assertIn(FETCH_LINE, err)
        self.assertIn("fatal: not a tree object", err)
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_a_transport_refusal_or_a_bad_tree_still_gets_the_reason(self):
        # what a git that ignores GIT_NO_LAZY_FETCH prints when the empty GIT_ALLOW_PROTOCOL stops the fetch
        for message in ("fatal: transport 'ext' not allowed", "fatal: transport 'file' not allowed\nfatal: bad tree "
                        "object 0123456789abcdef0123456789abcdef01234567"):
            with self.subTest(message=message):
                code, err = stopped(self, loop_md.git_failed, "git diff-tree X", message)
                self.assertEqual(code, 2)
                self.assertIn(FETCH_LINE, err)
                self.assertEqual(len(err.strip().splitlines()), 1)

    @unittest.skipIf(os.name == "nt", "the stand-in git is a POSIX shell script")
    def test_a_git_that_ignores_no_lazy_fetch_still_runs_no_command(self):
        # upstream git honours GIT_NO_LAZY_FETCH from 2.45.0; this stand-in drops it, as an older git ignores it
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        real = shutil.which("git")
        stand_in = os.path.join(folder.name, "git")
        with open(stand_in, "w", encoding="utf-8") as handle:
            handle.write(f"#!/bin/sh\nunset GIT_NO_LAZY_FETCH\nexec '{real}' \"$@\"\n")
        os.chmod(stand_in, 0o700)
        env = {**plain_env(), "PATH": folder.name + os.pathsep + os.environ.get("PATH", "")}
        reads_made = [(loop_md.git, (self.work, "diff", "--name-only", "--no-renames", "-z", self.missing, "HEAD")),
                      (loop_md.git, (self.work, "diff-tree", "-r", "--name-only", "-z", self.missing)),
                      (loop_md.tracked_at, (self.work, self.missing))]
        for call, args in reads_made:
            err = io.StringIO()
            with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit):
                    call(*args)
            self.assertIn(FETCH_LINE, err.getvalue())  # git says "transport 'file' not allowed" here
        self.assertFalse(os.path.exists(self.marker), "a read through loop_md ran the command")
        unprotected = subprocess.run([stand_in, "-C", self.work, "diff", "--name-only", self.missing, "HEAD"],
                                     capture_output=True, check=False, env={**env, "GIT_NO_LAZY_FETCH": "1"})
        self.assertEqual(unprotected.returncode, 0)
        self.assertTrue(os.path.exists(self.marker), "the stand-in must ignore GIT_NO_LAZY_FETCH")

    def test_a_caller_s_environment_cannot_turn_the_fetch_back_on(self):
        env = {**plain_env(), "GIT_NO_LAZY_FETCH": "0", "GIT_ALLOW_PROTOCOL": "file:ext:ssh",
               "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "protocol.allow", "GIT_CONFIG_VALUE_0": "always"}
        with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                loop_md.git(self.work, "diff", "--name-only", "--no-renames", "-z", self.missing, "HEAD")
        self.assertFalse(os.path.exists(self.marker))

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
                self.assertIn("git fetch --refetch --no-filter <remote>", err)
                self.assertEqual(len(err.strip().splitlines()), 1)

    def test_an_unrelated_failure_in_a_partial_clone_keeps_git_s_cause_and_no_fetch_line(self):
        for kind in ("blobless", "treeless"):
            with self.subTest(kind=kind):
                code, err = stopped(self, loop_md.git, self.clones[kind], "diff", "--name-only", "-z", "nosuch", "HEAD")
                self.assertEqual(code, 2)
                self.assertNotIn(FETCH_LINE, err)
                self.assertIn("unknown revision", err)
                self.assertEqual(len(err.strip().splitlines()), 1)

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
        helpers.remove(os.path.join(repo, ".git", "objects", tree[:2], tree[2:]))
        for name in ("build/test_x.py", "tests/test_a.py"):
            with open(os.path.join(repo, name), "w", encoding="utf-8") as handle:
                handle.write("after\n")
        manifest = os.path.join(repo, ".run", "handoff", "T01", "manifest.json")
        code, out, err = run_script("check_tests_locked.py", "record", "--repo", repo, "--manifest", manifest)
        self.assertEqual(code, 2, out + err)
        self.assertIn("git ls-tree HEAD", err)
        self.assertFalse(os.path.exists(manifest))


class FirstRun(RepoCase):
    """A new project with staged files and no commit yet: the lock commands work as before."""

    def setUp(self):
        """Replace the repo RepoCase made with a new one that has staged files and no commit."""
        super().setUp()
        helpers.rmtree(os.path.join(self.repo, ".git"))
        os.remove(os.path.join(self.repo, "README.md"))
        write(self.repo, "tests/test_a.py", "assert 1\n")
        write(self.repo, "build/test_x.py", "assert 2\n")
        write(self.repo, "src/a.py", "x = 1\n")
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")

    def test_record_files_and_lock_also_and_verify_lock_exit_0(self):
        specs, project = self.specs_repo()
        spec = os.path.join(project, "001-x")
        manifest = os.path.join(spec, ".run", "handoff", "T01", "tests-lock.json")
        code, out, err = run_script("check_tests_locked.py", "record", "tests/test_a.py", "--manifest", manifest,
                                    "--repo", self.repo)
        self.assertEqual(code, 0, out + err)
        code, out, err = run_script("check_tests_locked.py", "lock", spec, "--task", "T01", "--also", "tests/test_a.py",
                                    "--repo", self.repo)
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(spec, "tests-lock.json"), encoding="utf-8") as handle:
            self.assertEqual(list(json.load(handle)["tasks"]["T01"]["files"]), ["tests/test_a.py"])
        # W2-57: a staged build/ file is not tracked until a commit says so, so naming it is refused, as on main
        code, out, err = run_script("check_tests_locked.py", "lock", spec, "--task", "T02", "--also", "build/test_x.py",
                                    "--repo", self.repo)
        self.assertEqual(code, 1, out + err)
        self.assertIn("build output, never test files", out)
        code, out, err = run_script("check_tests_locked.py", "verify-lock", spec, "--repo", self.repo)
        self.assertEqual(code, 0, out + err)


class Fsmonitor(unittest.TestCase):
    """The command a repo's core.fsmonitor names never runs on a read through loop_md."""

    def test_no_read_runs_the_fsmonitor_command(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = os.path.realpath(folder.name)
        repo = upstream(root)
        marker = os.path.join(root, "FSMONITOR")
        hook = os.path.join(root, "hook.sh")
        with open(hook, "w", encoding="utf-8") as handle:
            handle.write(f"#!/bin/sh\ntouch '{marker}'\n")
        os.chmod(hook, 0o700)
        run(repo, "config", "core.fsmonitor", hook.replace("\\", "/"))
        with open(os.path.join(repo, "a", "f0.txt"), "a", encoding="utf-8") as handle:
            handle.write("edit\n")
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            loop_md.git(repo, "ls-files", "-z")
            loop_md.untracked(repo)
            loop_md.git(repo, "diff", "--name-only", "--no-renames", "-z", "HEAD")
            loop_md.git(repo, "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", "HEAD")
            loop_md.tracked_at(repo)
        self.assertFalse(os.path.exists(marker))
        subprocess.run(["git", "-C", repo, "diff", "--name-only", "HEAD"], capture_output=True, check=False,
                       env=plain_env())
        self.assertTrue(os.path.exists(marker), "the fixture must show a plain read runs the fsmonitor command")


def broken(repo, state):
    """Put a repo with commits into a state where git cannot say what HEAD tracks; return the folder to read."""
    config = os.path.join(repo, ".git", "config")
    if state == "bogus extension":
        run(repo, "config", "core.repositoryformatversion", "1")
        run(repo, "config", "extensions.bogus", "true")
    elif state == "broken config line":
        with open(config, "a", encoding="utf-8") as handle:
            handle.write("[core\n\tbroken = \n")
    elif state == "garbage HEAD":
        with open(os.path.join(repo, ".git", "HEAD"), "w", encoding="utf-8") as handle:
            handle.write("garbage\n")
    elif state == "orphan branch":
        run(repo, "checkout", "-q", "--orphan", "other")
    elif state == "not a repository":
        helpers.rmtree(os.path.join(repo, ".git"))
    elif state == "missing folder":
        return os.path.join(repo, "nothing-here")
    elif state == "branch names a missing commit":
        with open(os.path.join(repo, ".git", "refs", "heads", "main"), "w", encoding="utf-8") as handle:
            handle.write("1" * 40 + "\n")
    elif state in ("HEAD commit missing", "HEAD tree missing"):
        name = run(repo, "rev-parse", "HEAD" if state == "HEAD commit missing" else "HEAD^{tree}")
        run(repo, "repack", "-q", "-a", "-d")
        packs = os.path.join(repo, ".git", "objects", "pack")
        for pack in [os.path.join(packs, entry) for entry in os.listdir(packs) if entry.endswith(".pack")]:
            with open(pack, "rb") as handle:
                data = handle.read()
            for entry in os.listdir(packs):
                helpers.remove(os.path.join(packs, entry))
            subprocess.run(["git", "-C", repo, "unpack-objects", "-q"], input=data, check=True)
        helpers.remove(os.path.join(repo, ".git", "objects", name[:2], name[2:]))
    return repo


STATES = ("bogus extension", "broken config line", "garbage HEAD", "not a repository",
          "missing folder", "branch names a missing commit", "HEAD commit missing", "HEAD tree missing")


class CannotAnswer(unittest.TestCase):
    """tracked_at stops wherever git cannot say what HEAD tracks; it is empty only for a repo with nothing yet."""

    def repo(self):
        """Return a fresh repo with three commits."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return upstream(os.path.realpath(folder.name))

    def test_every_state_where_git_cannot_answer_stops(self):
        for state in STATES:
            with self.subTest(state=state):
                code, err = stopped(self, loop_md.tracked_at, broken(self.repo(), state))
                self.assertEqual(code, 2, err)
                self.assertEqual(len(err.strip().splitlines()), 1)

    def owner(self, repo, **config):
        """Return a caller environment where git takes the repo for another user's, with only the given config."""
        # A runner's global config may list safe.directory=*, so no global or system config is read unless given.
        empty = os.path.join(os.path.dirname(repo), "gitconfig")
        with open(empty, "w", encoding="utf-8") as handle:
            handle.write("".join(f"[safe]\n\tdirectory = {value}\n" for value in config.get("file", [])))
        extra = config.get("count", [])
        return {**plain_env(), "GIT_TEST_ASSUME_DIFFERENT_OWNER": "1", "GIT_CONFIG_GLOBAL": empty,
                "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_COUNT": str(len(extra)),
                **{f"GIT_CONFIG_KEY_{n}": "safe.directory" for n in range(len(extra))},
                **{f"GIT_CONFIG_VALUE_{n}": value for n, value in enumerate(extra)}}

    def test_a_different_owner_stops(self):
        repo = self.repo()
        err = io.StringIO()
        with mock.patch.dict(os.environ, self.owner(repo), clear=True), contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as stop:
                loop_md.tracked_at(repo)
        self.assertEqual(stop.exception.code, 2, err.getvalue())

    def test_a_different_owner_the_caller_trusts_in_its_own_config_reads(self):
        for how in ("file", "count"):
            with self.subTest(safe_directory_from=how):
                repo = self.repo()
                trusted = repo.replace(chr(92), "/")  # git matches a safe.directory spelled with /
                with mock.patch.dict(os.environ, self.owner(repo, **{how: [trusted]}), clear=True):
                    self.assertEqual(loop_md.tracked_at(repo), set(HEAD_FILES))
                    self.assertEqual(sorted(loop_md.git(repo, "ls-files", "-z")), HEAD_FILES)

    def test_a_git_dir_kept_elsewhere_on_purpose_reads(self):
        repo = self.repo()
        kept = os.path.join(os.path.dirname(repo), "kept.git")
        shutil.move(os.path.join(repo, ".git"), kept)
        for env in ({"GIT_DIR": kept, "GIT_WORK_TREE": repo}, {"GIT_DIR": kept}):
            with self.subTest(env=sorted(env)), mock.patch.dict(os.environ, {**plain_env(), **env}, clear=True):
                self.assertEqual(loop_md.tracked_at(repo), set(HEAD_FILES))
                self.assertEqual(sorted(loop_md.git(repo, "ls-files", "-z")), HEAD_FILES)

    def test_objects_kept_elsewhere_read(self):
        for name in ("GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES"):
            with self.subTest(variable=name):
                repo = self.repo()
                store = os.path.join(os.path.dirname(repo), "store")
                shutil.move(os.path.join(repo, ".git", "objects"), store)
                os.makedirs(os.path.join(repo, ".git", "objects"))
                with mock.patch.dict(os.environ, {**plain_env(), name: store}, clear=True):
                    self.assertEqual(loop_md.tracked_at(repo), set(HEAD_FILES))
                    first = run(repo, "rev-list", "--max-parents=0", "HEAD")
                    self.assertEqual(sorted(loop_md.git(repo, "diff-tree", "--no-commit-id", "--root", "--name-only",
                                                        "-r", "-z", first)), ["a/f0.txt", "b/g0.txt"])

    def test_a_hook_s_git_dir_for_the_same_repo_reads(self):
        repo = self.repo()
        for value in (".git", os.path.join(repo, ".git")):
            with self.subTest(git_dir=value), mock.patch.dict(os.environ, {**plain_env(), "GIT_DIR": value},
                                                              clear=True):
                self.assertEqual(loop_md.tracked_at(repo), set(HEAD_FILES))

    def test_a_caller_s_git_dir_cannot_point_the_read_at_another_repo(self):
        repo, other = self.repo(), self.repo()
        run(other, "rm", "-q", "-r", "a")
        run(other, "commit", "-q", "-m", "fewer")
        with mock.patch.dict(os.environ, {**plain_env(), "GIT_DIR": os.path.join(other, ".git")}, clear=True):
            self.assertEqual(loop_md.tracked_at(repo), set(HEAD_FILES))
            self.assertEqual(sorted(loop_md.git(repo, "ls-files", "-z")), HEAD_FILES)

    def test_an_unborn_head_answers_with_what_the_index_holds(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "build/test_x.py", "x\n")
        write(folder.name, "src/a.py", "y\n")
        run(folder.name, "init", "-q")
        run(folder.name, "add", "build/test_x.py")
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            self.assertEqual(loop_md.tracked_at(folder.name), {"build/test_x.py"})
        repo = broken(self.repo(), "orphan branch")
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            self.assertEqual(loop_md.tracked_at(repo), set(HEAD_FILES))


class DropUnderABrokenRepo(RepoCase):
    """lock --drop of a tracked test under build/ is refused, never allowed, when git cannot list HEAD."""

    def test_the_drop_never_passes(self):
        specs, project = self.specs_repo()
        spec = os.path.join(project, "001-x")
        write(self.repo, "build/test_x.py", "assert 1\n")
        write(self.repo, "tests/test_a.py", "assert 2\n")
        tests = self.commit("[001] T01 tests: both")
        code, out, err = run_script("check_tests_locked.py", "lock", spec, "--task", "T01", "--commit", tests,
                                    "--repo", self.repo)
        self.assertEqual(code, 0, out + err)
        for state in ("broken config line", "orphan branch", "garbage HEAD", "bogus extension"):
            with self.subTest(state=state):
                with open(os.path.join(self.repo, ".git", "config"), encoding="utf-8") as handle:
                    config = handle.read()
                with open(os.path.join(self.repo, ".git", "HEAD"), encoding="utf-8") as handle:
                    head = handle.read()
                broken(self.repo, state)
                code, out, err = run_script("check_tests_locked.py", "lock", spec, "--task", "T01", "--drop",
                                            "build/test_x.py", "--reason", "r", "--approved-by", "reviewer-agent",
                                            "--repo", self.repo)
                with open(os.path.join(self.repo, ".git", "config"), "w", encoding="utf-8") as handle:
                    handle.write(config)
                with open(os.path.join(self.repo, ".git", "HEAD"), "w", encoding="utf-8") as handle:
                    handle.write(head)
                self.assertNotEqual(code, 0, out + err)
                with open(os.path.join(spec, "tests-lock.json"), encoding="utf-8") as handle:
                    self.assertIn("build/test_x.py", handle.read())


class ShownOnOneLine(unittest.TestCase):
    """A name with control characters in a failed read prints escaped, on one line."""

    def test_control_characters_are_escaped(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        repo = upstream(os.path.realpath(folder.name))
        name = "t\x1b[31mRED\x1b]0;title\x07\rx\nerror: forged line"
        for call, args in ((loop_md.git, (repo, "diff", "--name-only", "-z", name, "HEAD")),
                           (loop_md.tracked_at, (repo, name))):
            with self.subTest(call=call.__name__):
                code, err = stopped(self, call, *args)
                self.assertEqual(code, 2)
                self.assertEqual(len(err.rstrip("\n").splitlines()), 1, repr(err))
                self.assertFalse(any(ord(c) < 32 for c in err.rstrip("\n")), repr(err))
                self.assertIn("\\x1b", err)


class NoCommitYet(unittest.TestCase):
    """A repo with no commit yet still has no tracked paths, as before."""

    def test_tracked_at_in_a_repo_with_no_commit_is_empty(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        run(folder.name, "init", "-q")
        self.assertEqual(loop_md.tracked_at(folder.name), set())


class PathsPrintEscaped(unittest.TestCase):
    """W2-52: a path loop_md.read_text names in a stop prints on one line, control characters escaped."""

    def test_an_absent_file_with_a_hostile_name_stops_on_one_clean_line(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        names = ["t\x1b[31mRED\x1b]0;title\x07\rx\nerror: forged line", "a\nb", "\x1b[2J", "tab\there", "\x7f", "\x85",
                 "\u202eevil", "plain-name"]
        for name in names:
            with self.subTest(name=name):
                code, err = stopped(self, loop_md.read_text, os.path.join(folder.name, name))
                self.assertEqual(code, 2)
                self.assertEqual(len(err.rstrip("\n").splitlines()), 1, repr(err))
                self.assertTrue(all(c.isprintable() for c in err.rstrip("\n")), repr(err))

    def test_a_directory_and_a_plain_missing_file_still_name_the_path(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        code, err = stopped(self, loop_md.read_text, folder.name)
        self.assertIn(f"cannot check {folder.name}: it is a directory", err)
        missing = os.path.join(folder.name, "nothing.md")
        code, err = stopped(self, loop_md.read_text, missing)
        self.assertIn(f"cannot read {missing}: No such file or directory", err)


def unborn_repo(case, staged=()):
    """Return a repo whose HEAD is a branch with no commit, holding the given staged files."""
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    repo = os.path.realpath(folder.name)
    run(repo, "init", "-q", "-b", "main")
    for name in staged:
        write(repo, name, "x = 1\n")
    if staged:
        run(repo, "add", "-f", *staged)
    return repo


class DropWithNothingToCheckAgainst(RepoCase):
    """W2-55: lock --drop with no commit and nothing staged has no tracked set to check against, so it stops."""

    def lock_in_a_repo_with_history(self):
        """Lock build/test_x.py from a commit; return (the spec folder, its lock bytes)."""
        specs, project = self.specs_repo()
        spec = os.path.join(project, "001-x")
        write(self.repo, "build/test_x.py", "assert 1\n")
        tests = self.commit("[001] T01 tests: build")
        code, out, err = run_script("check_tests_locked.py", "lock", spec, "--task", "T01", "--commit", tests,
                                    "--repo", self.repo)
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(spec, "tests-lock.json"), "rb") as handle:
            return spec, handle.read()

    def drop(self, spec, repo):
        """Run lock --drop build/test_x.py with an approver in a repo."""
        return run_script("check_tests_locked.py", "lock", spec, "--task", "T01", "--drop", "build/test_x.py",
                          "--reason", "r", "--approved-by", "reviewer-agent", "--repo", repo)

    def test_no_commit_and_an_emptied_index_stops_with_one_line_and_leaves_the_lock(self):
        spec, before = self.lock_in_a_repo_with_history()
        for emptied in (True, False):
            with self.subTest(emptied=emptied):
                repo = unborn_repo(self, staged=["src/a.py"] if emptied else [])
                if emptied:
                    run(repo, "rm", "-q", "--cached", "-r", ".")
                code, out, err = self.drop(spec, repo)
                self.assertEqual(code, 2, out + err)
                self.assertEqual(len(err.strip().splitlines()), 1, err)
                self.assertIn("--drop", err)
                with open(os.path.join(spec, "tests-lock.json"), "rb") as handle:
                    self.assertEqual(handle.read(), before)

    def test_no_commit_with_a_staged_file_and_a_repo_with_a_commit_still_drop(self):
        spec, before = self.lock_in_a_repo_with_history()
        repo = unborn_repo(self, staged=["src/a.py"])
        code, out, err = self.drop(spec, repo)
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(spec, "tests-lock.json"), "rb") as handle:
            self.assertNotEqual(handle.read(), before)


class StagedBuildOutputIsNotTracked(unittest.TestCase):
    """W2-57: with no commit, a forced-staged file under build/ is still build output; only a commit says tracked."""

    def test_refuse_build_output_reads_the_committed_set_only(self):
        import check_tests_locked
        repo = unborn_repo(self, staged=["tests/test_a.py", "build/test_x.py"])
        with mock.patch.dict(os.environ, plain_env(), clear=True), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(check_tests_locked.refuse_build_output(["build/test_x.py"], "--also", repo), 1)
            self.assertIsNone(check_tests_locked.refuse_build_output(["tests/test_a.py"], "--also", repo))
        self.assertEqual(loop_md.tracked_at(repo, committed=True), set())

    def test_after_a_commit_a_tracked_file_under_build_is_not_build_output(self):
        import check_tests_locked
        repo = unborn_repo(self, staged=["build/test_x.py"])
        run(repo, "commit", "-q", "-m", "c")
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            self.assertIsNone(check_tests_locked.refuse_build_output(["build/test_x.py"], "--also", repo))
            self.assertEqual(loop_md.tracked_at(repo, committed=True), {"build/test_x.py"})

    def test_a_repo_git_cannot_read_still_stops_for_the_committed_set(self):
        for state in STATES:
            with self.subTest(state=state):
                folder = tempfile.TemporaryDirectory()
                self.addCleanup(folder.cleanup)
                repo = broken(upstream(os.path.realpath(folder.name)), state)
                code, err = stopped(self, loop_md.tracked_at, repo, "HEAD", True)
                self.assertEqual(code, 2, err)


class LocationVariables(unittest.TestCase):
    """W2-57: GIT_INDEX_FILE is cross-checked like GIT_DIR; a ceiling that hides the folder's repo is dropped."""

    def repo(self):
        """Return a fresh repo with three commits."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return upstream(os.path.realpath(folder.name))

    def test_another_repo_s_index_cannot_change_what_the_reads_list(self):
        repo, other = self.repo(), self.repo()
        run(other, "rm", "-q", "-r", "a")
        index = os.path.join(other, ".git", "index")
        for value in (index, os.path.relpath(index, repo)):
            with self.subTest(index=value), mock.patch.dict(os.environ, {**plain_env(), "GIT_INDEX_FILE": value},
                                                            clear=True):
                self.assertEqual(sorted(loop_md.git(repo, "ls-files", "-z")), HEAD_FILES)

    def test_an_index_kept_in_the_repo_s_own_git_folder_is_read(self):
        repo = self.repo()
        alternate = os.path.join(repo, ".git", "alternate-index")
        env = {**plain_env(), "GIT_INDEX_FILE": alternate}
        subprocess.run(["git", "-C", repo, "read-tree", "HEAD"], check=True, env=env)
        subprocess.run(["git", "-C", repo, "rm", "-q", "--cached", "-r", "a"], check=True, env=env)
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(sorted(loop_md.git(repo, "ls-files", "-z")), ["b/g0.txt", "b/g1.txt"])

    def test_a_ceiling_at_the_repo_does_not_stop_a_folder_inside_it(self):
        repo = self.repo()
        inside = os.path.join(repo, "a")
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            expected = loop_md.tracked_at(inside)
        with mock.patch.dict(os.environ, {**plain_env(), "GIT_CEILING_DIRECTORIES": repo}, clear=True):
            self.assertEqual(loop_md.tracked_at(inside), expected)
            self.assertEqual(sorted(loop_md.git(inside, "ls-files", "-z")), sorted(
                name[2:] for name in HEAD_FILES if name.startswith("a/")))

    def test_a_ceiling_above_the_repo_changes_nothing_and_a_non_repo_still_stops(self):
        repo = self.repo()
        with mock.patch.dict(os.environ, {**plain_env(), "GIT_CEILING_DIRECTORIES": os.path.dirname(repo)},
                             clear=True):
            self.assertEqual(loop_md.tracked_at(repo), set(HEAD_FILES))
        empty = tempfile.TemporaryDirectory()
        self.addCleanup(empty.cleanup)
        with mock.patch.dict(os.environ, {**plain_env(), "GIT_CEILING_DIRECTORIES": empty.name}, clear=True):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
                loop_md.tracked_at(os.path.join(os.path.realpath(empty.name), "nothing-here"))
            self.assertEqual(stop.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
