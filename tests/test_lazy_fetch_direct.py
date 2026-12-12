"""W2-44c: the plain direct git calls never lazy-fetch, so a repo's own config runs no command.

Each listed site is driven through its own public function, with inputs that name an object the partial clone lacks, so
a lazy fetch would run the repo's command if harden were bypassed. A control then bypasses harden at that one site
(the caller's own function) and shows the same drive runs the command, so the drive does reach the site.
"""
import contextlib
import glob
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from ctl_patch import patch_locked

from helpers import SCRIPTS
from test_lazy_fetch_paths import VARIANTS, variant
from test_loop_md_no_lazy_fetch import hostile, plain_env, run

sys.path.insert(0, SCRIPTS)
import check_tests_locked
import dry_run
import dry_run_agent
import loop_paths
import project_guard
import project_run
import project_verify
import project_verify_base
import select_checks_diff
import verify_record
import verify_record_git


def delete_object(work, name):
    """Remove one loose object from the clone, so a read that names it asks the promisor remote."""
    os.remove(os.path.join(work, ".git", "objects", name[:2], name[2:]))


def keep_missing_commit(root, work):
    """Nothing to change: the base clone already lacks the commit before HEAD."""


def lose_blob(root, work):
    """Remove the blob HEAD holds at a/f2.txt."""
    delete_object(work, run(work, "rev-parse", "HEAD:a/f2.txt"))


def lose_head(root, work):
    """Remove the HEAD commit itself."""
    delete_object(work, run(work, "rev-parse", "HEAD"))


def lose_tree(root, work):
    """Put the missing commit back, then remove the tree of the commit before HEAD (a history walk needs it)."""
    for pack in glob.glob(os.path.join(root, "packs", "*.pack")):
        with open(pack, "rb") as handle:
            subprocess.run(["git", "-C", work, "unpack-objects", "-q"], stdin=handle, check=True, env=plain_env())
    delete_object(work, run(work, "rev-parse", "HEAD~1^{tree}"))


def lose_lock_blob(root, work):
    """Commit a/tests-lock.json on top of HEAD, then remove its blob: HEAD and its trees stay readable."""
    with open(os.path.join(work, "a", "tests-lock.json"), "w", encoding="utf-8") as handle:
        handle.write('{"tasks": {}}\n')
    run(work, "add", "a/tests-lock.json")
    run(work, "commit", "-q", "-m", "lock")
    delete_object(work, run(work, "rev-parse", "HEAD:a/tests-lock.json"))


def add_reflog(root, work):
    """Give a project branch (the name branch_moves lists) a reflog whose only entry creates it at the missing commit."""
    missing = run(work, "rev-parse", "HEAD~1")
    for place in ("refs", "logs/refs"):
        os.makedirs(os.path.join(work, ".git", place, "heads", "project"), exist_ok=True)
    with open(os.path.join(work, ".git", "refs", "heads", "project", "x"), "w", encoding="utf-8") as handle:
        handle.write(missing + "\n")
    with open(os.path.join(work, ".git", "logs", "refs", "heads", "project", "x"), "w", encoding="utf-8") as handle:
        handle.write(f"{'0' * 40} {missing} A <a@b.c> 1 +0000\tbranch: Created\n")


class Sandbox:
    """A stand-in for the dry run's sandbox folder: production is the clone, origin.git an empty bare repo."""

    def __init__(self, root, work):
        self.path = os.path.join(root, "sandbox")
        os.makedirs(self.path)
        os.symlink(work, os.path.join(self.path, "production"))
        subprocess.run(["git", "init", "-q", "--bare", os.path.join(self.path, "origin.git")], check=True,
                       env=plain_env())


def drive_branch_moves(root, work, missing):
    """Run dry_run_agent.branch_moves on the clone as the production repo."""
    sandbox = Sandbox(root, work).path
    dry_run_agent.branch_moves(lambda *args, **kwargs: None, sandbox, {"branch": "project/x"}, None, None, None,
                               lambda older, newer: False)


def drive_diff_text(root, work, missing):
    """Run select_checks.diff_text from the missing commit to HEAD (a refused diff stops the script: SystemExit)."""
    with contextlib.redirect_stderr(io.StringIO()), contextlib.suppress(SystemExit):
        select_checks_diff.diff_text(work, missing, "HEAD", [])


def drive_history(root, work, missing):
    """Read the history of the whole folder, as check_tests_locked does for a spec folder."""
    with contextlib.suppress(check_tests_locked.HistoryUnreadable):
        check_tests_locked.History(work, "")


def drive_history_of(root, work, missing):
    """Find the History of the folder a spec folder is in."""
    with contextlib.suppress(check_tests_locked.HistoryUnreadable):
        check_tests_locked.history_of(os.path.join(work, "a", "spec"))


def drive_read_committed_lock(root, work, missing):
    """Read a spec folder's committed lock in a repo whose HEAD commit is missing."""
    with contextlib.suppress(check_tests_locked.GitFailed):
        check_tests_locked.read_committed_lock(work, "a")


def drive_stored_bytes(root, work, missing):
    """Ask what git would store for a tracked file."""
    check_tests_locked.stored_bytes(work, ["a/f0.txt"])


def drive_head(root, work, missing):
    """Resolve the missing commit through verify_record.head."""
    with contextlib.suppress(verify_record.CannotCheck):
        verify_record.head(work, missing)


def drive_dry_run_git(root, work, missing):
    """Run dry_run.git on the missing commit."""
    with contextlib.suppress(dry_run.Stop):
        dry_run.git(work, "log", "-1", missing)


# label, module the site lives in, the function(s) whose own call is bypassed, what the clone lacks, the drive,
# and whether the drive names an object git would fetch. False: the call reads no object (rev-parse HEAD or
# --show-toplevel, for-each-ref %(refname), hash-object and cat-file in a scratch folder), and git 2.43 fetched nothing
# for it in a clone that lacks HEAD, the ref's commit or the blob; the drive still shows no command runs.
SITES = [
    ("project_run.run_git", project_run, {"run_git"}, keep_missing_commit,
     lambda r, w, m: project_run.run_git(w, "log", "-1", m), True),
    ("project_verify.run_git", project_verify_base, {"run_git"}, keep_missing_commit,
     lambda r, w, m: project_verify.run_git(w, "log", "-1", m), True),
    ("project_verify.git_out", project_verify_base, {"git_out"}, keep_missing_commit,
     lambda r, w, m: project_verify.git_out(w, "log", "-1", m), True),
    ("verify_record_git.head", verify_record_git, {"head"}, keep_missing_commit, drive_head, True),
    ("verify_record_git.in_repo", verify_record_git, {"in_repo"}, lose_head,
     lambda r, w, m: verify_record.in_repo(w), False),
    ("verify_record_git.tracked", verify_record_git, {"tracked"}, keep_missing_commit,
     lambda r, w, m: verify_record.tracked(w, m), True),
    ("check_tests_locked.stored_bytes", check_tests_locked, {"stored_bytes"}, lose_blob, drive_stored_bytes, False),
    ("check_tests_locked.mode_and_blob_at", check_tests_locked, {"mode_and_blob_at"}, keep_missing_commit,
     lambda r, w, m: check_tests_locked.mode_and_blob_at(w, m, "a/f0.txt"), True),
    ("check_tests_locked.digest_at", check_tests_locked, {"digest_at"}, lose_blob,
     lambda r, w, m: check_tests_locked.digest_at(w, "HEAD", "a/f2.txt"), True),
    ("check_tests_locked.History.run", check_tests_locked, {"run"}, lose_tree, drive_history, True),
    ("check_tests_locked.history_of", check_tests_locked, {"history_of"}, keep_missing_commit, drive_history_of,
     False),
    ("check_tests_locked.read_committed_lock ls-tree", check_tests_locked, {"read_committed_lock:ls-tree"}, lose_head,
     drive_read_committed_lock, True),
    ("check_tests_locked.read_committed_lock show", check_tests_locked, {"read_committed_lock:show"}, lose_lock_blob,
     drive_read_committed_lock, True),
    ("check_tests_locked.reached", check_tests_locked, {"reached"}, keep_missing_commit,
     lambda r, w, m: check_tests_locked.reached(w, m, {"a/f0.txt": "0" * 64}), True),
    ("dry_run.git", dry_run, {"git"}, keep_missing_commit, drive_dry_run_git, True),
    ("dry_run.probe", dry_run, {"probe"}, keep_missing_commit,
     lambda r, w, m: dry_run.probe(w, "show", "-s", "--format=%T", m), True),
    ("dry_run.is_ancestor", dry_run, {"is_ancestor"}, keep_missing_commit,
     lambda r, w, m: dry_run.is_ancestor(w, m, "HEAD"), True),
    ("dry_run_agent.reflog", dry_run_agent, {"reflog"}, add_reflog,
     lambda r, w, m: dry_run_agent.reflog(w, "project/x"), True),
    ("dry_run_agent.branch_moves", dry_run_agent, {"branch_moves"}, add_reflog, drive_branch_moves, False),
    ("project_guard.committed_outside", project_guard, {"committed_outside"}, lose_blob,
     lambda r, w, m: project_guard.committed_outside(w, os.path.join(w, "a", "f2.txt")), True),
    ("select_checks_diff.diff_text", select_checks_diff, {"diff_text"}, keep_missing_commit, drive_diff_text, True),
]


class Unhardened:
    """The module's `loop_paths`, but one named function's own run_in and harden calls get the process's environment."""

    def __init__(self, names):
        self.names = names

    def __getattr__(self, name):
        return getattr(loop_paths, name)

    def asked(self):
        """Say whether the function that called run_in or harden is one whose call is bypassed."""
        return sys._getframe(2).f_code.co_name in self.names

    def run_in(self, repo, args, *, flags=(), env=None, extra=None, programs=False, **options):
        """Run git as loop_paths.run_in does, but with the environment unchanged, in a bypassed caller."""
        if not self.asked():
            return loop_paths.run_in(repo, args, flags=flags, env=env, extra=extra, programs=programs, **options)
        return subprocess.run(["git", *flags, "-C", repo, *args], env=dict(os.environ), **options)

    def harden(self, *args, **kwargs):
        """Return harden's argv with the process's own environment, in a bypassed caller."""
        argv, env = loop_paths.harden(*args, **kwargs)
        return (argv, dict(os.environ)) if self.asked() else (argv, env)


@contextlib.contextmanager
def bypassed(module, names):
    """Bypass loop_paths.harden at the named functions of one module and nowhere else (check_tests_locked: "name:verb"
    names one git call of a function)."""
    if module is check_tests_locked:
        real = check_tests_locked.git_run

        def git_run(repo, args, flags=(), **options):
            """check_tests_locked.git_run, unhardened when a bypassed function asks."""
            caller = sys._getframe(1).f_code.co_name
            if caller not in names and f"{caller}:{args[0]}" not in names:  # a name, or name:verb for one call
                return real(repo, args, flags, **options)
            options.setdefault("timeout", check_tests_locked.GIT_TIMEOUT)
            extra = options.pop("extra", None) or {}
            return subprocess.run(["git", *flags, "-C", repo, *args], env={**os.environ, **extra},
                                  capture_output=True, check=False, **options)
        with patch_locked("git_run", git_run):
            yield
    else:
        with mock.patch.object(module, "loop_paths", Unhardened(names)):
            yield


@unittest.skipIf(os.name == "nt", "the S and P stand-ins are shell scripts")
class Direct(unittest.TestCase):
    """A direct git call that names a missing object does not fetch it, in each way a config runs a command."""

    def build(self, kind, prepare):
        """Build the hostile clone for one variant and damage it as the site needs; return what a drive takes."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = os.path.realpath(folder.name)
        work, missing, _ = hostile(root)
        marker, bin_folder = variant(root, work, kind)
        prepare(root, work)
        env = plain_env()
        if bin_folder:
            env["PATH"] = bin_folder + os.pathsep + env["PATH"]
        return root, work, missing, marker, env

    def drive(self, kind, site, bypass):
        """Run one site's drive on a fresh clone, hardened or with the site's own harden bypassed; return the marker."""
        _label, module, names, prepare, call, _reaches = site
        root, work, missing, marker, env = self.build(kind, prepare)
        with mock.patch.dict(os.environ, env, clear=True):
            with bypassed(module, names) if bypass else contextlib.nullcontext():
                call(root, work, missing)
        return marker

    def test_the_fixture_runs_the_command_on_a_plain_git_read(self):
        for kind in VARIANTS:
            with self.subTest(variant=kind):
                root, work, missing, marker, env = self.build(kind, keep_missing_commit)
                subprocess.run(["git", "-C", work, "log", "-1", missing], capture_output=True, check=False, env=env)
                self.assertTrue(os.path.exists(marker), "the fixture must show the defect a plain read has")

    def test_no_listed_site_runs_the_command(self):
        for kind in VARIANTS:
            for site in SITES:
                with self.subTest(variant=kind, site=site[0]):
                    self.assertFalse(os.path.exists(self.drive(kind, site, bypass=False)), f"{site[0]} ran it")

    def test_each_drive_reaches_its_site(self):
        # the control: bypass harden at one site and the same drive runs the command, so a bypass there cannot pass
        for kind in VARIANTS:
            for label, module, names, prepare, call, reaches in SITES:
                if not reaches:
                    continue
                with self.subTest(variant=kind, site=label):
                    marker = self.drive(kind, (label, module, names, prepare, call, reaches), bypass=True)
                    self.assertTrue(os.path.exists(marker), f"bypassing harden in {label} left no command run")


if __name__ == "__main__":
    unittest.main()
