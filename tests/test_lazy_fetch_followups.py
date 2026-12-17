"""Follow-ups to the no-lazy-fetch change (W2-54): the list of contacting commands is pinned, `archive` reaches a remote
only when it is asked to, the three undo calls of a snapshot stop all transports, and a read that needs an object a
partial clone lacks ends in one "cannot check" line with exit 2, never as git's fatal text or as an empty answer."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import PY, SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_md  # noqa: E402
import loop_paths  # noqa: E402

POSIX = unittest.skipIf(os.name == "nt", "the fixture removes loose objects")
CHILD = r"""
import sys
sys.path.insert(0, sys.argv[1])
import loop_md
repo, how = sys.argv[2:4]
if how == "tracked_at":
    print(sorted(loop_md.tracked_at(repo, sys.argv[4])))
else:
    print(loop_md.git(repo, "ls-tree", "-r", "-z", "--name-only", sys.argv[4]))
"""


class Pinned(unittest.TestCase):
    """What the loop counts as a command that contacts a remote is a fixed list."""

    def test_the_contacting_commands_are_these_and_no_others(self):
        self.assertEqual(loop_paths.CONTACTS, ("clone", "fetch", "pull", "push", "ls-remote", "remote", "submodule",
                                               "archive", "fetch-pack", "send-pack"))

    def test_a_local_archive_gets_no_transport_and_a_remote_one_does(self):
        local = loop_paths.git_transports(["git", "archive", "HEAD"], os.getcwd())
        self.assertEqual((local["GIT_ALLOW_PROTOCOL"], local["GIT_NO_LAZY_FETCH"]), ("", "1"))
        far = loop_paths.git_transports(["git", "archive", "--remote=ssh://h/x.git", "HEAD"], os.getcwd())
        self.assertTrue(far["GIT_ALLOW_PROTOCOL"].startswith("https:ssh"), far)
        for word in ("fetch", "pull", "push", "ls-remote", "clone"):
            self.assertTrue(loop_paths.git_transports(["git", word], os.getcwd())["GIT_ALLOW_PROTOCOL"], word)
        for word in ("log", "show", "diff", "status", "cat-file"):
            self.assertEqual(loop_paths.git_transports(["git", word], os.getcwd())["GIT_ALLOW_PROTOCOL"], "", word)


class Undo(unittest.TestCase):
    """Each of the three calls that undo a snapshot's change runs with no lazy fetch and no transport."""

    def seen(self, run):
        """Return the environments of the git calls a snapshot method makes."""
        found = []
        snap = object.__new__(loop_paths.Snapshot)
        snap.top, snap.folder, snap.originals, snap.word = os.getcwd(), os.getcwd(), {"HEAD": b"a"}, "merge"
        with mock.patch.object(loop_paths, "RAW_RUN", lambda argv, **kw: found.append((argv, kw["env"])) or
                                  subprocess.CompletedProcess(argv, 1, b"", b"")), \
                mock.patch.object(loop_paths.Snapshot, "env", return_value={"GIT_DIR": "x"}), \
                mock.patch.object(loop_paths.Snapshot, "resolve", side_effect=["aaa", "bbb"]), \
                mock.patch.object(loop_paths.Snapshot, "private_now", return_value={}), \
                mock.patch.object(loop_paths.Snapshot, "restore_modes"):
            run(snap)
        return found

    def test_abort_rollback_and_undo_unmerged(self):
        for name, run in (("abort", lambda s: s.abort("MERGE_HEAD")), ("rollback", lambda s: s.rollback()),
                          ("undo_unmerged", lambda s: s.undo_unmerged())):
            with self.subTest(name):
                found = self.seen(run)
                self.assertEqual(len(found), 1, found)
                env = found[0][1]
                self.assertEqual((env["GIT_NO_LAZY_FETCH"], env["GIT_ALLOW_PROTOCOL"]), ("1", ""))


class English(unittest.TestCase):
    """git's messages are English in every git the loop starts, so a text it reads is not a translation."""

    def test_the_loops_git_environments_set_the_c_locale(self):
        import project_guard_run
        for argv in (["git", "log"], ["git", "fetch"], ["git", "archive", "--remote=x"]):
            env = loop_paths.harden(argv, os.getcwd(), {"LC_ALL": "de_DE.UTF-8", "LANGUAGE": "de"})[1]
            self.assertEqual((env["LC_ALL"], env["LANGUAGE"]), ("C", "C"), argv)
        guard = project_guard_run.git_environment()
        self.assertEqual((guard["LC_ALL"], guard["LANGUAGE"]), ("C", "C"))
        self.assertEqual(loop_paths.LOCAL_ONLY["LC_ALL"], "C")


@POSIX
class CannotCheck(unittest.TestCase):
    """A partial clone that lacks the tree a read needs: one line, exit 2; a repo with no commit yet is still empty."""

    def setUp(self):
        """A repo of three commits whose second commit's tree and blob are gone, with a promisor remote set."""
        self.scratch = os.path.realpath(tempfile.mkdtemp(prefix="followups"))
        self.addCleanup(shutil.rmtree, self.scratch, True)
        self.repo = self.make("partial", 3)
        gone = [self.rev(self.repo, name) for name in ("HEAD~1^{tree}", "HEAD~1:f.txt")]
        for key, value in (("core.repositoryformatversion", "1"), ("extensions.partialClone", "origin"),
                           ("remote.origin.promisor", "true"), ("remote.origin.url", "ssh://loop.invalid/x.git")):
            self.git(self.repo, "config", key, value)
        for found in gone:
            os.unlink(os.path.join(self.repo, ".git", "objects", found[:2], found[2:]))

    def git(self, repo, *args):
        """Run git in a repo for the fixture and return its output."""
        return subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@invalid", *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def rev(self, repo, name):
        """Return the object name a revision resolves to."""
        return self.git(repo, "rev-parse", name)

    def make(self, name, commits):
        """Return a repo of that many commits, each changing f.txt."""
        repo = os.path.join(self.scratch, name)
        subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True, capture_output=True)
        for number in range(commits):
            with open(os.path.join(repo, "f.txt"), "w", encoding="utf-8") as handle:
                handle.write(f"{number}\n")
            self.git(repo, "add", "-A")
            self.git(repo, "commit", "-q", "-m", str(number))
        return repo

    def child(self, repo, how, revision="HEAD"):
        """Run one loop_md read in a fresh process; return (exit code, stdout, stderr)."""
        done = subprocess.run([sys.executable, "-c", CHILD, SCRIPTS, repo, how, revision], capture_output=True,
                              text=True, check=False, timeout=120,
                              env={**os.environ, "ENGINEERING_LOOP_HOME": self.scratch})
        return done.returncode, done.stdout, done.stderr

    def test_tracked_at_an_unreadable_commit_cannot_check(self):
        code, out, err = self.child(self.repo, "tracked_at", "HEAD~1")
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertIn("cannot check", err)

    def test_git_on_an_unreadable_commit_cannot_check_in_one_line(self):
        code, out, err = self.child(self.repo, "git", "HEAD~1")
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertIn("cannot check", err)

    def test_reads_of_what_the_clone_holds_and_of_a_repo_without_a_commit_are_as_before(self):
        self.assertEqual(self.child(self.repo, "tracked_at", "HEAD")[:2], (0, "['f.txt']\n"))
        self.assertEqual(self.child(self.repo, "git", "HEAD")[:2], (0, "['f.txt']\n"))
        empty = os.path.join(self.scratch, "empty")
        subprocess.run(["git", "init", "-q", empty], check=True, capture_output=True)
        self.assertEqual(self.child(empty, "tracked_at", "HEAD")[:2], (0, "[]\n"))
        self.assertEqual(self.child(self.repo, "tracked_at", "no-such-ref")[:2], (0, "[]\n"))

    def test_a_translated_message_is_not_taken_for_an_answer(self):
        """A git whose messages are German (a shim, whatever the loop sets): the read still stops with exit 2."""
        shim = os.path.join(self.scratch, "bin")
        os.makedirs(shim)
        with open(os.path.join(shim, "git"), "w", encoding="utf-8") as handle:
            handle.write(f"#!{PY}\nimport subprocess, sys\n"
                         f"done = subprocess.run([{shutil.which('git')!r}, *sys.argv[1:]], capture_output=True)\n"
                         "sys.stdout.buffer.write(done.stdout)\n"
                         "sys.stderr.buffer.write(done.stderr.replace(b'not a tree object', b'kein Baum-Objekt')"
                         ".replace(b'lazy fetching disabled', b'Lazy-Abruf aus'))\nsys.exit(done.returncode)\n")
        os.chmod(os.path.join(shim, "git"), 0o755)
        env = {**os.environ, "ENGINEERING_LOOP_HOME": self.scratch, "PATH": shim + os.pathsep + os.environ["PATH"]}
        for how in ("tracked_at", "git"):
            done = subprocess.run([sys.executable, "-c", CHILD, SCRIPTS, self.repo, how, "HEAD~1"], env=env,
                                  capture_output=True, text=True, check=False, timeout=120)
            self.assertEqual((done.returncode, done.stdout), (2, ""), (how, done.stderr))
            self.assertIn("kein Baum-Objekt", done.stderr)

    def test_a_corrupt_repo_without_a_promisor_cannot_check_either(self):
        repo = self.make("plain", 3)
        gone = self.rev(repo, "HEAD~1^{tree}")
        os.unlink(os.path.join(repo, ".git", "objects", gone[:2], gone[2:]))
        code, out, err = self.child(repo, "tracked_at", "HEAD~1")
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertIn("cannot check", err)

    def test_the_other_failures_of_git_keep_their_own_text(self):
        code, _, err = self.child(self.repo, "git", "no-such-ref")
        self.assertEqual(code, 2)
        self.assertNotIn("cannot check", err)


if __name__ == "__main__":
    unittest.main()
