"""W2-44b: the git helpers that strip every GIT_* name never lazy-fetch, so a repo's own config runs no command."""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, allow_remote
from test_lazy_fetch_paths import CLONES, ORDINARY, STATIC, VARIANTS, variant
from test_loop_md_no_lazy_fetch import hostile, plain_env, run, upstream, url

sys.path.insert(0, SCRIPTS)
import loop_git
import project_guard_run
import suite_clone
import verify_checkout
from guard_checks import gitchange


def via_loop_git(repo, *args):
    """Run loop_git.git; return (exit code, output)."""
    done = loop_git.git(repo, *args)
    return done.returncode, done.stdout


def via_gitchange(repo, *args):
    """Run gitchange.run_git; return (exit code, output)."""
    done = gitchange.run_git(repo, *args, check=False)
    return done.returncode, done.stdout.decode("utf-8", "replace")


def via_suite_clone(repo, *args):
    """Run suite_clone.git; return (exit code, output)."""
    return suite_clone.git(repo, *args)


def via_verify_checkout(repo, *args):
    """Run verify_checkout.git; return (exit code, output)."""
    done = verify_checkout.git(repo, *args)
    return done.returncode, done.stdout


def via_project_guard_run(repo, missing):
    """Run project_guard_run's two git calls on a commit; return nothing (they swallow a failure)."""
    project_guard_run.commits_of(repo, missing, "HEAD")
    project_guard_run.auto_merge(repo, [missing, "HEAD"])


HELPERS = {"loop_git.git": via_loop_git, "gitchange.run_git": via_gitchange, "suite_clone.git": via_suite_clone,
           "verify_checkout.git": via_verify_checkout}
NAMING = (("log", "-1", "{m}"), ("rev-parse", "--verify", "{m}^{{commit}}"), ("cat-file", "-p", "{m}"),
          ("rev-list", "{m}"), ("diff", "--name-only", "{m}", "HEAD"), ("show", "-s", "--format=%T", "{m}"))


def hostile_calls(work, missing):
    """Make every helper's calls that name the missing commit, the way its callers do."""
    for helper in HELPERS.values():
        for shape in NAMING:
            helper(work, *[part.format(m=missing) for part in shape])
    via_project_guard_run(work, missing)


@unittest.skipIf(os.name == "nt", "the S and P stand-ins are shell scripts")
class Hostile(unittest.TestCase):
    """A helper call naming a missing object does not fetch it, in each of the four ways a config runs a command."""

    def build(self, kind):
        """Build the hostile clone for one variant; return (clone, missing commit, marker, environment)."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = os.path.realpath(folder.name)
        work, missing, _ = hostile(root)
        marker, bin_folder = variant(root, work, kind)
        env = plain_env()
        if bin_folder:
            env["PATH"] = bin_folder + os.pathsep + env["PATH"]
        return work, missing, marker, env

    def test_the_fixture_runs_the_command_on_a_plain_git_read(self):
        for kind in VARIANTS:
            with self.subTest(variant=kind):
                work, missing, marker, env = self.build(kind)
                subprocess.run(["git", "-C", work, "log", "-1", missing], capture_output=True, check=False, env=env)
                self.assertTrue(os.path.exists(marker), "the fixture must show the defect a plain read has")

    def test_no_helper_call_runs_the_command(self):
        for kind in VARIANTS:
            for name, helper in HELPERS.items():
                for shape in NAMING:
                    with self.subTest(variant=kind, helper=name, call=shape):
                        work, missing, marker, env = self.build(kind)
                        with mock.patch.dict(os.environ, env, clear=True):
                            helper(work, *[part.format(m=missing) for part in shape])
                        self.assertFalse(os.path.exists(marker))

    def test_project_guard_run_calls_run_no_command(self):
        for kind in VARIANTS:
            with self.subTest(variant=kind):
                work, missing, marker, env = self.build(kind)
                with mock.patch.dict(os.environ, env, clear=True):
                    via_project_guard_run(work, missing)
                self.assertFalse(os.path.exists(marker))

    def test_a_git_that_ignores_no_lazy_fetch_still_runs_no_command(self):
        # upstream git honours GIT_NO_LAZY_FETCH from 2.45.0; this stand-in drops it, as an older git ignores it
        for kind in VARIANTS:
            with self.subTest(variant=kind):
                work, missing, marker, env = self.build(kind)
                folder = tempfile.TemporaryDirectory()
                self.addCleanup(folder.cleanup)
                stand_in = os.path.join(folder.name, "git")
                with open(stand_in, "w", encoding="utf-8") as handle:
                    handle.write(f"#!/bin/sh\nunset GIT_NO_LAZY_FETCH\nexec '{shutil.which('git')}' \"$@\"\n")
                os.chmod(stand_in, 0o700)
                env["PATH"] = folder.name + os.pathsep + env["PATH"]
                with mock.patch.dict(os.environ, env, clear=True):
                    hostile_calls(work, missing)
                self.assertFalse(os.path.exists(marker), "a helper ran the command")
                subprocess.run([stand_in, "-C", work, "log", "-1", missing], capture_output=True, check=False,
                               env={**env, "GIT_NO_LAZY_FETCH": "1"})
                self.assertTrue(os.path.exists(marker), "the stand-in must ignore GIT_NO_LAZY_FETCH")

    def test_a_caller_s_environment_cannot_turn_the_stops_off(self):
        work, missing, marker, env = self.build("U")
        env.update({"GIT_NO_LAZY_FETCH": "0", "GIT_ALLOW_PROTOCOL": "file:ext:ssh"})
        with mock.patch.dict(os.environ, env, clear=True):
            hostile_calls(work, missing)
        self.assertFalse(os.path.exists(marker))

    def test_a_caller_git_dir_still_cannot_redirect_a_helper(self):
        work, missing, marker, env = self.build("U")
        env["GIT_DIR"] = os.path.join(work, "no-such-folder")
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(via_loop_git(work, "rev-parse", "--is-inside-work-tree"), (0, "true\n"))


class Environment(unittest.TestCase):
    """The environment each helper hands git: the variable and the empty protocol list, and what keeps its transport."""

    def seen(self, call):
        """Run call with subprocess.run replaced; return the environment of the one process it started."""
        with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")) as fake:
            with mock.patch.dict(os.environ, {**plain_env(), "GIT_NO_LAZY_FETCH": "0", "GIT_ALLOW_PROTOCOL": "file",
                                              "GIT_DIR": "x", "GIT_SSH_COMMAND": "y"}, clear=True):
                call()
        self.assertEqual(fake.call_count, 1)
        return fake.call_args.kwargs["env"]

    def test_every_read_gets_both_stops_and_no_caller_git_name(self):
        calls = {"loop_git": lambda: loop_git.git("r", "rev-parse", "HEAD"),
                 "gitchange": lambda: gitchange.run_git("r", "rev-parse", "HEAD", check=False),
                 "suite_clone": lambda: suite_clone.git("r", "log", "-1"),
                 "verify_checkout": lambda: verify_checkout.git("r", "log", "-1"),
                 "commits_of": lambda: project_guard_run.commits_of("r", "a", "b"),
                 "environment": lambda: subprocess.run(["x"], env=project_guard_run.environment())}
        for name, call in calls.items():
            with self.subTest(helper=name):
                env = self.seen(call)
                self.assertEqual(env["GIT_NO_LAZY_FETCH"], "1")
                self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "")
                # a helper hardens a specs repo or a verify checkout's git, so the loop sets its own names beside the two
                # stops (the null config files, its private git folder); nothing the caller set (GIT_DIR x, GIT_SSH_COMMAND y)
                # reaches git
                loops_own = ("GIT_NO_LAZY_FETCH", "GIT_ALLOW_PROTOCOL", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM",
                             "GIT_DIR", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY", "GIT_OPTIONAL_LOCKS",
                             "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CONFIG_COUNT", "GIT_GRAFT_FILE")  # W2-41: info/grafts is off
                self.assertFalse([key for key in env if key.startswith("GIT_") and key not in loops_own
                                  and not key.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))])
                self.assertNotIn(env.get("GIT_DIR"), ("x",))
                self.assertNotIn("GIT_SSH_COMMAND", env)

    def test_the_blob_readers_get_both_stops(self):
        class Seen(Exception):
            """Stops the read once the environment is known."""
        env = {}

        def fake(prefix, repo, given):
            """Record the environment Blobs would start its processes with."""
            env.update(given)
            raise Seen
        for call in (lambda: gitchange.changed_files("r", None, "HEAD"),
                     lambda: gitchange.head_files("r", "HEAD", ("f0.txt",), 10, 10)):
            env.clear()
            with self.subTest(call=call), mock.patch.object(gitchange, "Blobs", fake), \
                    mock.patch.object(gitchange, "resolve", return_value="a" * 40), \
                    mock.patch.object(gitchange, "empty_tree", return_value="b" * 40), \
                    mock.patch.object(gitchange, "run_git", return_value=subprocess.CompletedProcess(
                        [], 0, b"100644 blob " + b"c" * 40 + b"\tf0.txt\0", b"")), \
                    mock.patch.dict(os.environ, {"GIT_NO_LAZY_FETCH": "0", "GIT_DIR": "x"}):
                with self.assertRaises(Seen):
                    call()
                self.assertEqual((env["GIT_NO_LAZY_FETCH"], env["GIT_ALLOW_PROTOCOL"]), ("1", ""))
                self.assertNotIn("GIT_DIR", env)

    def test_only_the_verb_in_front_keeps_its_transport(self):
        for verb in loop_git.TRANSPORT_VERBS:
            with self.subTest(verb=verb):
                env = loop_git.stripped_env((verb, "x"), {"GIT_ALLOW_PROTOCOL": "file", "PATH": "p"})
                self.assertEqual((env["GIT_NO_LAZY_FETCH"], "GIT_ALLOW_PROTOCOL" in env), ("1", False))
        for args in (("log", "fetch"), ("rev-parse", "push"), ("-C", "d", "fetch"), ("-c", "x=y", "log", "fetch"),
                     ("-c", "fetch"), ("--git-dir", "d", "fetch"), ("ls-remote", "origin"), ("remote", "update"), (),
                     ("-c", "x=y"), ("checkout", "x")):
            with self.subTest(args=args):
                self.assertEqual(loop_git.stripped_env(args, {"PATH": "p"})["GIT_ALLOW_PROTOCOL"], "")
        for args in (("-c", "core.symlinks=false", "clone", "x"), ("-c", "a=b", "-c", "c=d", "fetch")):
            with self.subTest(args=args):
                self.assertNotIn("GIT_ALLOW_PROTOCOL", loop_git.stripped_env(args, {"PATH": "p"}))
        self.assertEqual(loop_git.stripped_env(("fetch",), {"PATH": "p"})["PATH"], "p")

    def test_a_remote_verb_through_a_helper_still_reaches_its_remote(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = os.path.realpath(folder.name)
        remote = upstream(root)
        allow_remote(remote)  # the loop's git allows a file remote only when the loop home lists it
        source = url(remote)
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            code, output = suite_clone.git(root, "clone", "--quiet", "--no-local", "--no-checkout", source, "a")
            self.assertEqual(code, 0, output)
            self.assertEqual(suite_clone.git(os.path.join(root, "a"), "fetch", "--quiet", source)[0], 0)
            verify_checkout.run_git(root, "clone", "--quiet", "--no-local", "--no-checkout", source, "b")
            verify_checkout.run_git(os.path.join(root, "b"), "fetch", "--quiet", source, "HEAD")
            elsewhere = os.path.join(root, "elsewhere")  # a file remote the loop home does not list
            os.makedirs(elsewhere)
            self.assertNotEqual(suite_clone.git(root, "ls-remote", url(upstream(elsewhere)))[0], 0,
                                "no verb keeps a file transport for a remote the loop home does not list")


class Ordinary(unittest.TestCase):
    """Ordinary reads answer the same through each helper as a plain git read, in each kind of clone."""

    @classmethod
    def setUpClass(cls):
        """Build one upstream with 12 commits and clone it four ways."""
        cls.folder = tempfile.TemporaryDirectory()
        root = os.path.realpath(cls.folder.name)
        source = url(upstream(root, commits=12))
        cls.clones = {}
        for kind, flags in CLONES.items():
            cls.clones[kind] = os.path.join(root, kind)
            run(root, "clone", "-q", "--no-local", *flags, source, cls.clones[kind])

    @classmethod
    def tearDownClass(cls):
        """Remove the clones."""
        cls.folder.cleanup()

    def reads(self):
        """Return the ordinary reads: each commit of the full history with each shape, then the fixed shapes."""
        commits = run(self.clones["normal"], "rev-list", "HEAD").split()
        return [tuple(part.format(c=commit) for part in shape) for commit in commits for shape in ORDINARY] + \
            list(STATIC)

    def test_no_ordinary_read_changes_from_success_to_a_refusal(self):
        for kind, repo in self.clones.items():
            reads = self.reads()
            self.assertGreaterEqual(len(reads), 100)
            for name, helper in HELPERS.items():
                changed = 0
                for args in reads:
                    with mock.patch.dict(os.environ, plain_env(), clear=True):
                        before = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=False)
                        after = helper(repo, *args)
                    changed += before.returncode == 0 and after[0] != 0
                    if before.returncode == 0:
                        self.assertEqual(after[0], 0, (kind, name, args))
                        private = os.path.join(tempfile.gettempdir(), "loop-git-")
                        if args == ("rev-parse", "--git-dir") and after[1].strip().startswith(private):
                            continue  # the hardened lenient runner reads the loop's private copy of the git folder
                        self.assertEqual(after[1].strip(), before.stdout.strip(), (kind, name, args))
                with self.subTest(clone=kind, helper=name):
                    print(f"{kind} {name}: {len(reads)} reads, {changed} changed from exit 0 to a refusal",
                          file=sys.stderr)
                    self.assertEqual(changed, 0)


class Refusal(unittest.TestCase):
    """In a blobless or treeless clone a read needing a missing object is "cannot check": exit 2, one line, a way out."""

    @classmethod
    def setUpClass(cls):
        """Build one upstream and clone it blobless and treeless."""
        cls.folder = tempfile.TemporaryDirectory()
        root = os.path.realpath(cls.folder.name)
        source = url(upstream(root, commits=6))
        cls.clones = {}
        for kind in ("blobless", "treeless"):
            cls.clones[kind] = os.path.join(root, kind)
            run(root, "clone", "-q", "--no-local", *CLONES[kind], source, cls.clones[kind])

    @classmethod
    def tearDownClass(cls):
        """Remove the clones."""
        cls.folder.cleanup()

    def one_line(self, text):
        """Assert the text is one line that says cannot check and names the way out."""
        self.assertEqual(len(text.strip().splitlines()), 1, text)
        self.assertIn("cannot check", text)
        self.assertIn("git fetch --refetch --no-filter", text)
        self.assertNotIn("warning:", text)

    def test_the_cli_diff_in_a_partial_clone_says_cannot_check_in_one_line(self):
        for kind, repo in self.clones.items():
            with self.subTest(clone=kind), mock.patch.dict(os.environ, plain_env(), clear=True):
                done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "loop_git.py"), "diff-stat", repo,
                                       "HEAD~2", "HEAD"], capture_output=True, text=True, check=False)
                self.assertEqual((done.returncode, done.stdout), (2, ""))
                self.one_line(done.stderr)

    def test_the_gitchange_reads_in_a_partial_clone_say_cannot_check_in_one_line(self):
        calls = {"blobless": lambda repo: gitchange.run_git(repo, "diff", "--stat", "HEAD~2", "HEAD"),
                 "treeless": lambda repo: gitchange.changed_files(repo, "HEAD~2", "HEAD")}
        for kind, repo in self.clones.items():
            with self.subTest(clone=kind), mock.patch.dict(os.environ, plain_env(), clear=True):
                err = io.StringIO()
                with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stopped:
                    calls[kind](repo)
                self.assertEqual(stopped.exception.code, 2)
                self.one_line(err.getvalue())

    def test_a_failure_that_is_not_a_missing_object_keeps_git_s_own_words(self):
        err = io.StringIO()
        with mock.patch.dict(os.environ, plain_env(), clear=True), contextlib.redirect_stderr(err), \
                self.assertRaises(SystemExit):
            gitchange.run_git(self.clones["blobless"], "rev-parse", "--verify", "nosuchthing^{commit}")
        self.assertNotIn("--refetch", err.getvalue())
        self.assertIn("nosuchthing", err.getvalue())


if __name__ == "__main__":
    unittest.main()
