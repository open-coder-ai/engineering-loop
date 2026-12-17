"""The loop's git and the programs it starts run no code of a remote it does not trust (review C-L items 6, 9, 10, 11).

Each case plants a bare repository whose hooks write $marker and sends the loop's git (or a program) at it by one of
the ways the review found; the marker must stay absent. Each refusal has a control: a push, fetch or clone to a remote
the loop trusts (a local bare repository the loop made, https, ssh) still works.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402


@unittest.skipIf(os.name == "nt", "the planted hooks are shell scripts")
class Untrusted(RepoCase):
    """A production repo and a specs repo whose origin is a trusted bare repo; an untrusted one runs hooks."""

    def setUp(self):
        """Make the two bare repositories (the untrusted one with hooks that record that they ran), and the loop home."""
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        self.marker = os.path.join(self.root, "marker")
        self.evil = self.bare("evil.git")
        for hook in ("pre-receive", "update", "post-receive", "pre-push"):
            path = os.path.join(self.evil, "hooks", hook)
            write(os.path.dirname(path), hook, "#!/bin/sh\necho ran >> " + self.marker + "\n")
            os.chmod(path, 0o700)
        self.good = self.bare("good.git")
        self.specs, _ = self.specs_repo()
        self.home = os.path.join(self.root, "home")
        env = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home})
        env.start()
        self.addCleanup(env.stop)
        loop_paths.ANCHORS.clear()
        self.addCleanup(loop_paths.ANCHORS.clear)
        loop_paths.TRUSTED_LOCAL.clear()
        self.addCleanup(loop_paths.TRUSTED_LOCAL.clear)
        loop_paths.trust_local(self.good)

    def bare(self, name):
        """Make an empty bare repository in the temporary folder and return its path."""
        path = os.path.join(self.root, name)
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", path], check=True)
        return path

    def pushed(self, repo, *args):
        """Run `git push *args` through the loop's runner in a repo; return the completed process. The current branch
        is pushed when no refspec is given (`--repo` makes a positional word the repository, not a refspec)."""
        return loop_paths.run_in(repo, ["push", *args], flags=["-c", "push.default=current"], capture_output=True,
                                 text=True, check=False)

    def head_of(self, bare):
        """Return the commit a bare repository's main points at, or None."""
        done = subprocess.run(["git", "-C", bare, "rev-parse", "-q", "--verify", "refs/heads/main"],
                              capture_output=True, text=True, check=False)
        return done.stdout.strip() or None

    def test_a_program_run_in_a_specs_repo_cannot_push_to_a_local_remote_that_is_not_trusted(self):
        self.git("remote", "add", "origin", self.evil, repo=self.specs)
        argv, env = loop_paths.harden(["sh", "-c", "git push origin main"], cwd=self.specs)
        self.assertEqual(env.get("GIT_ALLOW_PROTOCOL"), "https:ssh")
        subprocess.run(argv, env=env, cwd=self.specs, capture_output=True, check=False)
        self.assertFalse(os.path.exists(self.marker), "a hook of the local remote ran")
        self.assertIsNone(self.head_of(self.evil))

    def test_a_program_gets_no_file_transport_even_when_the_repos_remotes_are_trusted(self):
        self.git("remote", "add", "origin", self.good, repo=self.specs)
        argv, env = loop_paths.harden(["sh", "-c", f"git push {self.evil} main"], cwd=self.specs)
        self.assertEqual(env.get("GIT_ALLOW_PROTOCOL"), "https:ssh")
        subprocess.run(argv, env=env, cwd=self.specs, capture_output=True, check=False)
        self.assertFalse(os.path.exists(self.marker), "a hook of the untrusted repo ran")
        self.assertIsNone(self.head_of(self.evil))

    def test_a_trusted_local_remote_is_still_pushed_through_the_loops_own_git(self):
        self.git("remote", "add", "origin", self.good, repo=self.specs)
        done = self.pushed(self.specs, "origin", "main")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.head_of(self.good), self.git("rev-parse", "main", repo=self.specs))

    def test_config_env_naming_a_remote_setting_allows_no_file_transport(self):
        self.git("remote", "add", "origin", self.good)
        for flags in (["--config-env=remote.origin.pushurl=EVIL"], ["--config-env", "remote.origin.pushurl=EVIL"]):
            with self.subTest(flags=flags):
                done = loop_paths.run_in(self.repo, ["push", "origin", "main"], flags=flags,
                                         extra={"EVIL": self.evil}, capture_output=True, text=True, check=False)
                self.assertNotEqual(done.returncode, 0)
                self.assertFalse(os.path.exists(self.marker), "a hook of the untrusted repo ran")
        argv = ["git", "--config-env=remote.origin.pushurl=EVIL", "push", "origin"]
        self.assertEqual(loop_paths.transport_list(argv, self.repo), "https:ssh")

    def test_config_env_of_a_setting_that_is_no_remote_leaves_the_file_transport_as_it_was(self):
        self.git("remote", "add", "origin", self.good)
        argv = ["git", "--config-env=user.name=NAME", "push", "origin"]
        self.assertEqual(loop_paths.transport_list(argv, self.repo), "https:ssh:file")

    def test_a_remote_named_by_git_config_global_or_by_config_count_variables_runs_no_hook(self):
        self.git("remote", "add", "origin", self.good)
        glob = os.path.join(self.root, "global.cfg")
        write(self.root, "global.cfg", f"[remote \"side\"]\n\turl = {self.evil}\n")
        for name, variables in (("GIT_CONFIG_GLOBAL", {"GIT_CONFIG_GLOBAL": glob}),
                                ("GIT_CONFIG_COUNT", {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "remote.side.url",
                                                      "GIT_CONFIG_VALUE_0": self.evil})):
            with self.subTest(variable=name), mock.patch.dict(os.environ, variables):
                done = self.pushed(self.repo, "side", "main")
                self.assertNotEqual(done.returncode, 0)
                self.assertFalse(os.path.exists(self.marker), "a hook of the untrusted repo ran")
                self.assertEqual(loop_paths.transport_list(["git", "push", "side", "main"], self.repo), "https:ssh")

    def test_a_remote_defined_in_the_global_config_runs_no_hook(self):
        self.git("remote", "add", "origin", self.good)
        home = os.path.join(self.root, "gh")
        write(home, ".gitconfig", f"[remote \"side\"]\n\turl = {self.evil}\n")
        with mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home, "XDG_CONFIG_HOME": os.path.join(home, "x")}):
            os.environ.pop("GIT_CONFIG_GLOBAL", None)  # the harness points it at an empty file; here HOME's is read
            done = self.pushed(self.repo, "side", "main")
            self.assertNotEqual(done.returncode, 0)
            self.assertFalse(os.path.exists(self.marker), "a hook of the untrusted repo ran")
            self.assertEqual(loop_paths.transport_list(["git", "push", "side", "main"], self.repo), "https:ssh")

    def test_a_program_run_in_a_specs_repo_with_no_remote_gets_https_and_ssh(self):
        self.assertEqual(loop_paths.harden(["gh", "pr", "list"], cwd=self.specs)[1].get("GIT_ALLOW_PROTOCOL"),
                         "https:ssh")

    def test_an_insteadof_that_rewrites_a_trusted_remote_to_an_untrusted_one_runs_no_hook(self):
        for key in ("insteadOf", "pushInsteadOf"):
            with self.subTest(key=key):
                repo = os.path.join(self.root, key)
                subprocess.run(["git", "clone", "-q", self.repo, repo], check=True)
                self.git("remote", "set-url", "origin", self.good, repo=repo)
                self.git("config", f"url.{self.evil}.{key}", self.good, repo=repo)
                done = self.pushed(repo, "origin", "main")
                self.assertNotEqual(done.returncode, 0)
                self.assertFalse(os.path.exists(self.marker), f"{key}: a hook of the untrusted repo ran")

    def test_an_insteadof_on_the_command_line_runs_no_hook(self):
        self.git("remote", "add", "origin", self.good)
        done = loop_paths.run_in(self.repo, ["push", "origin", "main"],
                                 flags=["-c", f"url.{self.evil}.insteadOf={self.good}"], capture_output=True,
                                 text=True, check=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertFalse(os.path.exists(self.marker))

    def test_a_trusted_local_remote_and_an_insteadof_that_names_no_path_still_push(self):
        self.git("remote", "add", "origin", self.good)
        self.assertEqual(self.pushed(self.repo, "origin", "main").returncode, 0)
        self.assertEqual(self.head_of(self.good), self.git("rev-parse", "main"))
        self.git("config", "url.https://example.invalid/.insteadOf", "ex:")
        self.assertEqual(loop_paths.transport_list(["git", "push", "origin"], self.repo), "https:ssh:file")

    def test_a_push_with_repo_naming_an_untrusted_path_runs_no_hook(self):
        for form in ((f"--repo={self.evil}",), ("--repo", self.evil), (f"--rep={self.evil}",)):
            with self.subTest(form=form):
                done = self.pushed(self.repo, *form)
                self.assertNotEqual(done.returncode, 0)
                self.assertFalse(os.path.exists(self.marker), "a hook of the untrusted repo ran")
                self.assertEqual(loop_paths.transport_list(["git", "push", *form], self.repo), "https:ssh")

    def test_a_push_with_repo_naming_a_trusted_path_still_works(self):
        for form in ((f"--repo={self.good}",), ("--repo", self.good)):
            with self.subTest(form=form):
                done = self.pushed(self.repo, *form)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(self.head_of(self.good), self.git("rev-parse", "main"))

    def test_a_file_url_with_a_query_is_not_the_trusted_path_before_it(self):
        url = f"file://{self.good}?x"
        self.assertEqual(loop_paths.local_path(url, self.root), os.path.join(self.good + "?x"))
        for word in (f"file://{self.good}?{self.evil}", f"file://{self.good}#x"):
            self.assertEqual(loop_paths.transport_list(["git", "clone", word, os.path.join(self.root, "d")], self.root),
                             "https:ssh", word)

    def test_a_clone_and_a_fetch_of_a_trusted_file_url_still_work(self):
        self.pushed_good()
        into = os.path.join(self.root, "copy")
        argv = ["git", "clone", "-q", f"file://{self.good}", into]
        self.assertEqual(loop_paths.transport_list(argv, self.root), "https:ssh:file")
        done = loop_paths.run_in(self.root, ["clone", "-q", f"file://{self.good}", into], capture_output=True, text=True,
                                 check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.git("rev-parse", "main", repo=into), self.git("rev-parse", "main"))
        done = loop_paths.run_in(into, ["fetch", "origin"], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_remote_that_is_https_or_ssh_names_no_local_path(self):
        for url in ("https://example.invalid/x.git", "ssh://git@example.invalid/x.git", "git@example.invalid:x/y.git"):
            self.assertIsNone(loop_paths.local_path(url, self.root), url)
            self.assertEqual(loop_paths.transport_list(["git", "clone", url, os.path.join(self.root, "d")], self.root),
                             "https:ssh")

    def pushed_good(self):
        """Put the production repo's main in the trusted bare repository."""
        self.git("remote", "add", "origin", self.good)
        self.assertEqual(self.pushed(self.repo, "origin", "main").returncode, 0)
        self.git("remote", "remove", "origin")


if __name__ == "__main__":
    unittest.main()
