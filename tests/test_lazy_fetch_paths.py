"""W2-44a: git calls through loop_paths and loop_gate never lazy-fetch, so a repo's own config runs no command."""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, allow_remote
from test_loop_md_no_lazy_fetch import hostile, plain_env, run, upstream, url

sys.path.insert(0, SCRIPTS)
import loop_gate
import loop_paths
import preflight

VARIANTS = ("U", "X", "S", "P")
CLONES = {"normal": [], "shallow": ["--depth", "4"], "blobless": ["--filter=blob:none"],
          "treeless": ["--filter=tree:0"]}
ORDINARY = (("rev-parse", "{c}"), ("rev-parse", "--verify", "{c}^{{commit}}"), ("cat-file", "-t", "{c}"),
            ("cat-file", "-e", "{c}"), ("log", "-1", "--format=%H", "{c}"), ("show", "-s", "--format=%T", "{c}"),
            ("rev-list", "--count", "{c}"), ("rev-parse", "{c}^{{tree}}"), ("merge-base", "--is-ancestor", "{c}", "HEAD"),
            ("diff-tree", "--no-commit-id", "--name-only", "-r", "--root", "{c}"))
STATIC = (("rev-parse", "--show-toplevel"), ("rev-parse", "HEAD"), ("status", "--porcelain"), ("ls-files",),
          ("symbolic-ref", "HEAD"), ("config", "--get", "core.bare"), ("diff", "--name-only", "HEAD"),
          ("rev-parse", "--git-dir"), ("rev-parse", "--is-inside-work-tree"), ("log", "-1", "--format=%s"))


def variant(root, work, kind):
    """Turn the hostile clone's promisor remote into variant U, X, S or P; return (marker path, extra PATH folder)."""
    marker = os.path.join(root, "MARK_" + kind).replace("\\", "/")
    bin_folder = None
    if kind != "U":
        run(work, "config", "--unset", "remote.origin.uploadpack")
    if kind == "X":
        run(work, "config", "remote.origin.url", f"ext::sh -c touch% {marker}")
        run(work, "config", "protocol.ext.allow", "always")
    if kind in ("S", "P"):
        run(work, "config", "remote.origin.url", "ssh://loop.invalid/x.git")
    if kind == "S":
        run(work, "config", "core.sshCommand", f"touch '{marker}'; false")
    if kind == "P":
        bin_folder = os.path.join(root, "bin")
        os.makedirs(bin_folder)
        fake = os.path.join(bin_folder, "ssh")
        with open(fake, "w", encoding="utf-8") as handle:
            handle.write(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n")
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IXUSR)
    if kind == "U":
        marker = os.path.join(root, "MARK").replace("\\", "/")
    return marker, bin_folder


@unittest.skipIf(os.name == "nt", "the S and P stand-ins are shell scripts")
class Hostile(unittest.TestCase):
    """A call that names a missing object does not fetch it, in each of the four ways a repo's config can run a command."""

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
                subprocess.run(["git", "-C", work, "rev-parse", "--verify", missing + "^{commit}"],
                               capture_output=True, check=False, env=env)
                self.assertTrue(os.path.exists(marker), "the fixture must show the defect a plain read has")

    def test_no_loop_paths_call_runs_the_command(self):
        calls = (("asked_git", ("rev-parse", "--verify", "{m}^{{commit}}")), ("git", ("log", "-1", "{m}")),
                 ("run_git", ("cat-file", "-p", "{m}")), ("git", ("show", "{m}:a/f0.txt")),
                 ("run_git", ("rev-list", "{m}")))
        for kind in VARIANTS:
            for name, args in calls:
                with self.subTest(variant=kind, call=name, args=args):
                    work, missing, marker, env = self.build(kind)
                    with mock.patch.dict(os.environ, env, clear=True):
                        getattr(loop_paths, name)(work, *[arg.format(m=missing) for arg in args])
                    self.assertFalse(os.path.exists(marker))

    def test_no_loop_gate_git_call_runs_the_command(self):
        for kind in VARIANTS:
            for args in (("rev-parse", "--verify", "{m}^{{commit}}"), ("log", "-1", "{m}"), ("show", "{m}:a/f0.txt")):
                with self.subTest(variant=kind, args=args):
                    work, missing, marker, env = self.build(kind)
                    with mock.patch.dict(os.environ, env, clear=True):
                        loop_gate.git(work, *[arg.format(m=missing) for arg in args], check=False)
                    self.assertFalse(os.path.exists(marker))

    def test_the_cache_keeps_the_answer_and_the_command_stays_unrun(self):
        work, missing, marker, env = self.build("U")
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(loop_paths, "GIT_CACHE", {}):
            first = loop_paths.asked_git(work, "log", "-1", missing)
            self.assertIs(loop_paths.asked_git(work, "log", "-1", missing), first)
        self.assertFalse(os.path.exists(marker))

    def test_a_missing_object_is_a_failure_not_an_empty_answer(self):
        work, missing, _marker, env = self.build("U")
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertIsNone(loop_paths.git(work, "log", "-1", missing))
            self.assertNotEqual(loop_paths.run_git(work, "log", "-1", missing)[0], 0)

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
                    loop_paths.asked_git(work, "log", "-1", missing)
                    loop_paths.git(work, "rev-parse", "--verify", missing + "^{commit}")
                    loop_paths.run_git(work, "cat-file", "-p", missing)
                    loop_gate.git(work, "show", missing + ":a/f0.txt", check=False)
                self.assertFalse(os.path.exists(marker), "a read through loop_paths ran the command")
                subprocess.run([stand_in, "-C", work, "log", "-1", missing], capture_output=True, check=False,
                               env={**env, "GIT_NO_LAZY_FETCH": "1"})
                self.assertTrue(os.path.exists(marker), "the stand-in must ignore GIT_NO_LAZY_FETCH")

    def test_a_caller_s_environment_cannot_turn_the_fetch_back_on(self):
        work, missing, marker, env = self.build("U")
        env.update({"GIT_NO_LAZY_FETCH": "0", "GIT_ALLOW_PROTOCOL": "file:ext:ssh"})
        with mock.patch.dict(os.environ, env, clear=True):
            loop_paths.asked_git(work, "log", "-1", missing)
        self.assertFalse(os.path.exists(marker))

    def test_a_caller_that_must_reach_the_remote_still_does(self):
        # preflight.remote_heads runs its own git (decision 15), not asked_git: it keeps its transport
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = os.path.realpath(folder.name)
        work = os.path.join(root, "work")
        remote = upstream(root)
        allow_remote(remote)  # the loop's git allows a file remote only when the loop home lists it
        run(root, "clone", "-q", "--no-local", remote, work)
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            head, branches, why = preflight.remote_heads(work, "main")
        self.assertEqual((head, sorted(branches), why), ("main", ["main"], ""))

    def test_the_specs_repo_s_push_fetch_and_pull_still_reach_their_remote(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = os.path.realpath(folder.name)
        work = os.path.join(root, "work")
        remote = upstream(root)
        allow_remote(remote)  # the loop's git allows a file remote only when the loop home lists it
        run(root, "clone", "-q", "--no-local", remote, work)
        run(work, "config", "receive.denyCurrentBranch", "ignore")
        with mock.patch.dict(os.environ, plain_env(), clear=True):
            for verb in (("fetch", "-q"), ("pull", "-q", "--no-rebase", "--no-edit"), ("push", "-q")):
                with self.subTest(verb=verb[0]):
                    self.assertEqual(loop_paths.run_git(work, *verb)[0], 0, verb)


class Ordinary(unittest.TestCase):
    """Ordinary reads answer the same with and without the variable, in each kind of clone."""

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
        """Return the ordinary reads: each commit of the full history with each shape, then the fixed shapes.

        A shallow clone lacks the older commits, so a read of one fails with or without the variable; only a read that
        succeeds without it counts.
        """
        commits = run(self.clones["normal"], "rev-list", "HEAD").split()
        return [tuple(part.format(c=commit) for part in shape) for commit in commits for shape in ORDINARY] + \
            list(STATIC)

    def test_no_ordinary_read_changes_from_success_to_a_refusal(self):
        for kind, repo in self.clones.items():
            reads = self.reads()
            self.assertGreaterEqual(len(reads), 100)
            changed = 0
            for args in reads:
                with mock.patch.dict(os.environ, plain_env(), clear=True):
                    before = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=False)
                with mock.patch.dict(os.environ, plain_env(), clear=True):
                    after = loop_paths.asked_git(repo, *args)
                changed += before.returncode == 0 and after.returncode != 0
                if before.returncode == 0:
                    self.assertEqual((after.returncode, after.stdout), (0, before.stdout), (kind, args))
            with self.subTest(clone=kind):
                print(f"{kind}: {len(reads)} reads, {changed} changed from exit 0 to a refusal", file=sys.stderr)
                self.assertEqual(changed, 0)


class ChildEnvironment(unittest.TestCase):
    """What asked_git hands to git: the variable, the caller's value losing, and the rule that reads only args[0]."""

    def env_for(self, caller, *args):
        """Return the environment asked_git gives its child for args, when the caller's environment is caller."""
        if os.name == "nt":  # Windows finds no git without PATH, and no program without SystemRoot
            caller = {**{name: value for name, value in os.environ.items() if name.upper() in ("PATH", "SYSTEMROOT")},
                      **caller}
        with mock.patch.dict(os.environ, caller, clear=True), mock.patch.object(loop_paths.subprocess, "run") as run_:
            loop_paths.asked_git("repo", *args)
        return run_.call_args.kwargs["env"]

    def test_every_verb_gets_the_no_lazy_fetch_variable(self):
        for args in (("log", "-1"), ("rev-parse", "fetch"), ("fetch", "-q"), ("push", "-q"), ("pull", "-q"),
                     ("commit", "-q", "-m", "x"), ("merge", "--no-edit", "x"), ("add", "--", "f")):
            with self.subTest(args=args):
                self.assertEqual(self.env_for({}, *args).get("GIT_NO_LAZY_FETCH"), "1")

    def test_a_caller_cannot_turn_the_variable_off(self):
        for value in ("0", "", "false"):
            for args in (("log", "-1"), ("fetch", "-q"), ("commit", "-q")):
                with self.subTest(value=value, args=args):
                    env = self.env_for({"GIT_NO_LAZY_FETCH": value}, *args)
                    self.assertEqual(env["GIT_NO_LAZY_FETCH"], "1")

    def test_a_read_gets_the_empty_transport_list_whatever_the_caller_set(self):
        for caller in ({}, {"GIT_ALLOW_PROTOCOL": "file:ssh"}):
            for args in (("log", "-1"), ("rev-parse", "fetch"), ("rev-parse", "--verify", "push"),
                         ("log", "pull"), ("ls-tree", "-r", "commit"), ("status", "--porcelain"), ("reset", "-q"),
                         ("config", "--get", "merge.ff"), ("merge-base", "--is-ancestor", "a", "b"), ()):
                with self.subTest(caller=caller, args=args):
                    self.assertEqual(self.env_for(caller, *args).get("GIT_ALLOW_PROTOCOL"), "")

    def test_only_args_zero_picks_the_transport(self):
        for verb in loop_paths.REMOTE_VERBS + loop_paths.HOOK_VERBS:
            with self.subTest(verb=verb):
                # a verb that reaches a remote gets https and ssh, never the caller's wider list; the loop runs no
                # hook of the specs repo, so commit and merge reach no remote and get none
                wanted = "https:ssh" if verb in loop_paths.REMOTE_VERBS else ""
                self.assertEqual(self.env_for({"GIT_ALLOW_PROTOCOL": "file"}, verb).get("GIT_ALLOW_PROTOCOL"), wanted)
                self.assertEqual(self.env_for({}, verb).get("GIT_ALLOW_PROTOCOL"), wanted)
                self.assertEqual(self.env_for({}, "rev-parse", verb).get("GIT_ALLOW_PROTOCOL"), "")
                self.assertEqual(self.env_for({}, "log", "-1", verb).get("GIT_ALLOW_PROTOCOL"), "")

    def test_the_verbs_with_a_transport_are_the_ones_that_reach_a_remote_or_run_hooks(self):
        self.assertEqual(set(loop_paths.REMOTE_VERBS), {"push", "fetch", "pull"})
        self.assertEqual(set(loop_paths.HOOK_VERBS), {"commit", "merge"})


@unittest.skipIf(os.name == "nt", "the hook is a shell script")
class SpecsHook(unittest.TestCase):
    """The specs repo's own pre-commit hook may run git against a remote; reserve must still succeed."""

    def build(self, hook):
        """Build a production repo and a specs clone whose pre-commit hook is the script hook; return (specs, prod, env)."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = os.path.realpath(folder.name)
        bare = os.path.join(root, "r.git")
        run(root, "init", "-q", "--bare", "-b", "main", bare)
        seed = os.path.join(root, "seed")
        run(root, "clone", "-q", "file://" + bare, seed)
        run(seed, "-c", "user.name=T", "-c", "user.email=t@e.x", "commit", "-q", "--allow-empty", "-m", "i")
        run(seed, "push", "-q", "origin", "HEAD:main")
        specs = os.path.join(root, "specs")
        run(root, "clone", "-q", "file://" + bare, specs)
        run(specs, "config", "user.name", "T")
        run(specs, "config", "user.email", "t@e.x")
        path = os.path.join(specs, ".git", "hooks", "pre-commit")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\ntouch " + os.path.join(root, "hook-ran") + "\n" + hook.format(remote="file://" + bare))
        os.chmod(path, 0o700)
        prod = os.path.join(root, "prod")
        os.makedirs(prod)
        run(prod, "init", "-q", "-b", "main")
        env = {**plain_env(), "ENGINEERING_LOOP_HOME": os.path.join(root, "home"), "HOME": root}
        self.ran = os.path.join(root, "hook-ran")
        allow_remote(bare, home=env["ENGINEERING_LOOP_HOME"])  # the loop's git allows a file remote only when listed
        return specs, prod, env

    def reserve(self, hook):
        """Run loop_paths reserve against a specs repo with that pre-commit hook; return the finished process."""
        specs, prod, env = self.build(hook)
        script = os.path.join(SCRIPTS, "loop_paths.py")
        for args in (("set", "--specs", specs), ("reserve", "--slug", "a")):
            result = subprocess.run([sys.executable, script, *args, "--repo", prod], capture_output=True, text=True,
                                    check=False, env=env)
        return result

    def test_reserve_succeeds_and_the_hook_that_runs_git_against_a_remote_is_not_run(self):
        # the loop runs no hook of the specs repo (core.hooksPath is the null device), so the hook never reaches a remote
        result = self.reserve("git ls-remote {remote} >/dev/null || exit 1\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(os.path.exists(self.ran), "the specs repo's pre-commit hook ran")

    def test_the_hook_that_refuses_is_not_run_and_does_not_stop_the_reservation(self):
        result = self.reserve("exit 1\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(os.path.exists(self.ran), "the specs repo's pre-commit hook ran")


if __name__ == "__main__":
    unittest.main()
