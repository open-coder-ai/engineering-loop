"""No git the loop starts fetches a missing object through the remote a repository's own config names (W2-44e, W2-44f).

A promisor remote is fetched from on demand when a partial clone lacks an object. The repository's config names that
remote and how git reaches it, so a planted config would run a command, or reach a host, on a plain read. The loop sets
GIT_NO_LAZY_FETCH=1 on every git it starts, after any cleaning of the environment: the read fails instead.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS

POSIX = unittest.skipIf(os.name == "nt", "the planted commands are shell commands")
VARIANTS = ("U", "X", "S", "P")
READS = (["log", "--oneline", "-1", "HEAD~1"], ["show", "HEAD:a.txt"], ["ls-tree", "HEAD"],
         ["diff", "--no-ext-diff", "--no-textconv", "HEAD~1", "HEAD"], ["cat-file", "-p", "HEAD:b.txt"])
CASE = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
import loop_paths, loop_git, project_guard_run
how, repo, trusted = sys.argv[2:5]
if trusted:
    loop_paths.trust_local(trusted)
if how == "checkout":
    loop_paths.trust_checkout(repo)
reads = json.loads(sys.argv[5])
seen = []
if how == "guard":
    seen.append(str(project_guard_run.commits_of(repo, "HEAD~1", "HEAD"))[:60])
    seen.append(str(project_guard_run.auto_merge(repo, ["HEAD", "HEAD~1"])))
for args in reads if how != "guard" else []:
    try:
        if how == "loop_git":
            seen.append(loop_git.git(repo, *args).returncode)
        else:
            seen.append(loop_paths.run_in(repo, args, capture_output=True, check=False, timeout=60).returncode)
    except (loop_paths.NotSet, SystemExit) as error:
        seen.append("refused: " + str(error)[:60])
print(json.dumps(seen))
"""


def git(folder, *args):
    """Run git in a folder for the fixture; fail the test when it fails."""
    subprocess.run(["git", "-C", folder, *args], check=True, capture_output=True)


@POSIX
class LazyFetch(unittest.TestCase):
    """The U, X, S and P variants of the audit's fixture leave no marker through the loop's git."""

    def setUp(self):
        """A scratch folder, an empty loop home, a bare remote and a folder for the markers."""
        self.scratch = os.path.realpath(tempfile.mkdtemp(prefix="lazyfetch"))
        self.addCleanup(shutil.rmtree, self.scratch, True)
        self.home = os.path.join(self.scratch, "home")
        self.marks = os.path.join(self.scratch, "marks")
        self.bare = os.path.join(self.scratch, "bare.git")
        self.bin = os.path.join(self.scratch, "bin")
        for folder in (self.home, self.marks, self.bin):
            os.makedirs(folder)
        git(self.scratch, "init", "-q", "--bare", self.bare)
        ssh = os.path.join(self.bin, "ssh")
        with open(ssh, "w", encoding="utf-8") as handle:  # P: git reached the ssh transport of the repo's remote
            handle.write(f"#!/bin/sh\ntouch {self.marks}/P\nexit 1\n")
        os.chmod(ssh, 0o755)
        self.old = os.path.join(self.scratch, "oldgit")  # a git that ignores GIT_NO_LAZY_FETCH, as git before 2.45 does
        os.makedirs(self.old)
        with open(os.path.join(self.old, "git"), "w", encoding="utf-8") as handle:
            handle.write(f"#!/bin/sh\nunset GIT_NO_LAZY_FETCH\nexec {shutil.which('git')} \"$@\"\n")
        os.chmod(os.path.join(self.old, "git"), 0o755)

    def fixture(self, variant, name="repo"):
        """Return a repo of two commits; with a variant, set up as a partial clone of a promisor remote by it, whose
        parent commit, tree and blobs are gone."""
        repo = os.path.join(self.scratch, name + (variant or ""))
        git(self.scratch, "init", "-q", "-b", "main", repo)
        for files in (("a.txt",), ("a.txt", "b.txt")):
            for file in files:
                with open(os.path.join(repo, file), "a", encoding="utf-8") as handle:
                    handle.write(f"{file} {len(files)}\n")
            git(repo, "add", *files)
            git(repo, "-c", "user.name=t", "-c", "user.email=t@invalid", "commit", "-q", "-m", str(len(files)))
        doomed = [subprocess.run(["git", "-C", repo, "rev-parse", name], check=True, capture_output=True,
                                 text=True).stdout.strip() for name in ("HEAD~1", "HEAD^{tree}", "HEAD:a.txt",
                                                                        "HEAD:b.txt")]
        if variant is None:
            return repo
        settings = [("core.repositoryformatversion", "1"), ("extensions.partialClone", "origin"),
                    ("remote.origin.promisor", "true"), ("remote.origin.partialclonefilter", "blob:none")]
        settings += {"U": [("remote.origin.url", self.bare),
                           ("remote.origin.uploadpack", f"touch {self.marks}/U; git-upload-pack")],
                     "X": [("remote.origin.url", f"ext::sh -c touch% {self.marks}/X"),
                           ("protocol.ext.allow", "always")],
                     "S": [("remote.origin.url", "ssh://loop.invalid/x.git"),
                           ("core.sshCommand", f"touch {self.marks}/S; false")],
                     "P": [("remote.origin.url", "ssh://loop.invalid/x.git")]}[variant]
        for key, value in settings:
            git(repo, "config", key, value)
        for sha in doomed:
            os.unlink(os.path.join(repo, ".git", "objects", sha[:2], sha[2:]))
        return repo

    def run_case(self, how, repo, specs="", trusted="", old=False):
        """Run the reads in a fresh process the way the loop does (with the old git first, if asked); return what each
        gave."""
        first = [self.old] if old else []
        env = {**os.environ, "ENGINEERING_LOOP_HOME": self.home, "ENGINEERING_LOOP_SPECS": specs,
               "PATH": os.pathsep.join([*first, self.bin, os.environ.get("PATH", "")])}
        done = subprocess.run([sys.executable, "-c", CASE, SCRIPTS, how, repo, trusted, json.dumps(READS)],
                              capture_output=True, text=True, env=env, timeout=300, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def assert_no_marker(self, how, specs=False, trusted=False, old=False):
        """Each variant through one way of running git: nothing the repo's config names ran."""
        for variant in VARIANTS:
            with self.subTest(how=how, variant=variant, specs=specs, trusted=trusted, old=old):
                repo = self.fixture(variant, how + ("old" if old else "") + ("s" if specs else "") + ("t" if trusted
                                                                                                        else ""))
                seen = self.run_case(how, repo, repo if specs else "", self.bare if trusted else "", old)
                marked = os.listdir(self.marks)
                for name in marked:
                    os.unlink(os.path.join(self.marks, name))
                self.assertEqual(marked, [], seen)
                self.assertTrue(seen)

    def test_run_in_on_a_repo_that_is_not_the_specs_repo(self):
        self.assert_no_marker("run_in")
        self.assertEqual(self.run_case("run_in", self.fixture("P", "partial")), [128, 128, 128, 128, 128])
        self.assertEqual(os.listdir(self.marks), [])  # the read fails: the object is not fetched
        for how in ("run_in", "checkout", "loop_git"):  # in a whole repo the same reads work as before
            self.assertEqual(self.run_case(how, self.fixture(None, how)), [0, 0, 0, 0, 0], how)
        listed, merged = self.run_case("guard", self.fixture(None, "whole"))
        self.assertTrue(listed.startswith("[(") and re.match(r"^[0-9a-f]{40}$", merged), (listed, merged))

    def test_run_in_on_a_repo_whose_local_remote_this_process_trusts(self):
        self.assert_no_marker("run_in", trusted=True)

    def test_run_in_on_the_specs_repo(self):
        self.assert_no_marker("run_in", specs=True)

    def test_run_in_on_a_driver_checkout(self):
        self.assert_no_marker("checkout")

    def test_loop_git(self):
        self.assert_no_marker("loop_git")

    def test_the_guard_runs_commit_listing_and_merge(self):
        self.assert_no_marker("guard")

    def test_the_guard_runs_listing_with_a_trusted_local_remote(self):
        self.assert_no_marker("guard", trusted=True)

    def test_a_git_that_ignores_the_variable_reaches_no_remote_either(self):
        for how, specs, trusted in (("run_in", False, False), ("run_in", False, True), ("run_in", True, False),
                                    ("checkout", False, False), ("loop_git", False, False), ("guard", False, False),
                                    ("guard", False, True)):
            self.assert_no_marker(how, specs, trusted, old=True)
        for how in ("run_in", "checkout", "loop_git"):  # in a whole repo the reads work through that git too
            self.assertEqual(self.run_case(how, self.fixture(None, how + "oldwhole"), old=True), [0, 0, 0, 0, 0], how)


if __name__ == "__main__":
    unittest.main()
