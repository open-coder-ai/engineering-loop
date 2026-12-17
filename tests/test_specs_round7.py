"""Round 7 of P5b, runner side: a nested repository in a specs repo and a remote that is a local path cannot make the
driver run a program. Every test plants a program that writes $MARKER and asserts the marker is absent."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from guard_fixtures import INDEX
from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402
import loop_paths  # noqa: E402
import project_run  # noqa: E402
import project_verify  # noqa: E402

PROGRAM = "#!/bin/sh\necho ran > \"$MARKER\"\ncat\n"


@unittest.skipIf(os.name == "nt", "the planted programs are shell scripts")
class Round7(RepoCase):
    """A specs repo, a loop home, a production clone and a program that records that it ran."""

    def setUp(self):
        """Name the specs repo and the loop home in the environment and clear the process's anchors."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = os.path.realpath(home.name)
        self.marker = os.path.join(self.home, "marker")
        env = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home,
                                           "MARKER": self.marker, "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@e.x",
                                           "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@e.x"})
        env.start()
        self.addCleanup(env.stop)
        loop_paths.ANCHORS.clear()
        self.addCleanup(loop_paths.ANCHORS.clear)
        self.program = os.path.join(self.home, "runs.sh")
        write(self.home, "runs.sh", PROGRAM)
        os.chmod(self.program, 0o755)

    def nested(self):
        """Plant a git repository in a folder of the specs repo whose config runs the program as a clean filter for
        status.json; return the folder."""
        split = os.path.join(self.specs, "release-1")
        os.makedirs(split)
        subprocess.run(["git", "init", "-q", split], check=True)
        write(split, ".gitattributes", "status.json filter=x\n")
        write(split, "status.json", "{}\n")
        subprocess.run(["git", "-C", split, "add", "-A"], check=True)
        subprocess.run(["git", "-C", split, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "nested"], check=True)
        subprocess.run(["git", "-C", split, "config", "filter.x.clean", self.program], check=True)
        subprocess.run(["git", "-C", split, "config", "filter.x.required", "false"], check=True)
        return split

    def test_a_nested_repo_found_before_the_first_command_makes_the_runner_refuse_with_restore_steps(self):
        split = self.nested()
        with self.assertRaises(loop_paths.NotSet) as caught:
            loop_paths.run_in(split, ["status", "--short"], capture_output=True, check=False)
        self.assertIn("To restore", str(caught.exception))
        self.assertIn(os.path.join(split, ".git"), str(caught.exception))
        self.assertFalse(os.path.exists(self.marker))

    def test_a_nested_repo_made_after_the_first_command_is_never_read_by_any_runner_call_site(self):
        loop_paths.run_in(self.specs, ["status", "--short"], capture_output=True, check=False)  # the anchors are set
        split = self.nested()
        self.assertEqual(project_verify.is_committed(split, "status.json"), False)
        self.assertFalse(os.path.exists(self.marker), "project_verify.is_committed ran the nested repo's filter")
        for name, call in (("loop_paths.run_in", lambda: loop_paths.run_in(
                split, ["hash-object", "--path", "status.json", "--", "status.json"], capture_output=True, check=False)),
                           ("project_run.run_git", lambda: project_run.run_git(
                               split, "hash-object", "--path", "status.json", "--", "status.json")),
                           ("project_verify.git_out", lambda: project_verify.git_out(
                               split, "hash-object", "--path", "status.json", "--", "status.json")),
                           ("loop_gate.committed_file", lambda: loop_gate.committed_file(split, "status.json")),
                           ("loop_paths.git", lambda: loop_paths.git(
                               split, "hash-object", "--path", "status.json", "--", "status.json"))):
            with self.subTest(call=name):
                call()
                self.assertFalse(os.path.exists(self.marker), f"{name} ran the nested repo's filter")

    def test_git_is_pinned_to_the_specs_repo_itself(self):
        loop_paths.run_in(self.specs, ["status", "--short"], capture_output=True, check=False)
        split = self.nested()
        done = loop_paths.run_in(split, ["rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False)
        self.assertEqual(os.path.realpath(done.stdout.strip()), self.specs)

    def test_a_program_run_in_a_nested_folder_is_pinned_by_the_environment(self):
        loop_paths.run_in(self.specs, ["status", "--short"], capture_output=True, check=False)
        split = self.nested()
        argv, env = loop_paths.harden(["gh", "pr", "list"], cwd=split)
        self.assertEqual(env["GIT_DIR"], os.path.join(self.specs, ".git"))
        self.assertEqual(env["GIT_WORK_TREE"], self.specs)


@unittest.skipIf(os.name == "nt", "the planted hooks are shell scripts")
class LocalRemotes(RepoCase):
    """A remote that is a local path runs the remote's hooks on this machine: the driver's git refuses it."""

    def setUp(self):
        """Make a bare remote whose hooks record that they ran, and a specs repo whose origin is that remote."""
        super().setUp()
        self.specs, _ = self.specs_repo()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        self.marker = os.path.join(self.root, "marker")
        self.evil = os.path.join(self.root, "evil.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.evil], check=True)
        for hook in ("pre-receive", "update", "post-receive"):
            path = os.path.join(self.evil, "hooks", hook)
            write(os.path.dirname(path), hook, "#!/bin/sh\necho ran >> " + self.marker + "\n")
            os.chmod(path, 0o755)
        self.git("remote", "add", "origin", self.evil, repo=self.specs)
        self.home = os.path.join(self.root, "home")
        env = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home})
        env.start()
        self.addCleanup(env.stop)
        loop_paths.ANCHORS.clear()
        self.addCleanup(loop_paths.ANCHORS.clear)
        loop_paths.TRUSTED_LOCAL.clear()

    def test_a_push_to_a_local_path_remote_runs_no_hook_and_fails(self):
        for runner in (lambda: loop_paths.run_git(self.specs, "push", "origin", "main"),
                       lambda: project_run.run_git(self.specs, "push", "origin", "main"),
                       lambda: project_verify.run_git(self.specs, "push", "origin", "main")):
            code = runner()[0]
            self.assertNotEqual(code, 0)
        self.assertFalse(os.path.exists(self.marker), "a hook of the local remote ran")

    def test_a_pushurl_and_a_branch_remote_that_are_paths_run_no_hook_either(self):
        self.git("remote", "add", "other", "https://example.invalid/x.git", repo=self.specs)
        self.git("config", "remote.other.pushurl", self.evil, repo=self.specs)
        self.git("config", "branch.main.remote", self.evil, repo=self.specs)
        self.git("config", "branch.main.merge", "refs/heads/main", repo=self.specs)
        loop_paths.ANCHORS.clear()
        for args in (("push", "other", "main"), ("push",), ("pull", "-q", "--no-rebase", "--no-edit")):
            loop_paths.run_git(self.specs, *args)
        self.assertFalse(os.path.exists(self.marker))

    def test_the_transports_are_https_and_ssh_unless_the_remote_is_in_the_loop_homes_record(self):
        argv = ["git", "-C", self.specs, "push", "origin", "main"]
        self.assertEqual(loop_paths.transport_list(argv, None), "https:ssh")
        loop_paths.allow_local_remote(self.evil)
        self.assertEqual(loop_paths.transport_list(argv, None), "https:ssh:file")
        self.git("remote", "set-url", "origin", os.path.join(self.root, "another.git"), repo=self.specs)
        self.assertEqual(loop_paths.transport_list(argv, None), "https:ssh")

    def test_a_clones_empty_destination_is_not_a_remote_but_its_source_still_is(self):
        into = os.path.join(self.root, "into")
        os.mkdir(into)
        argv = ["git", "clone", "--quiet", "--no-local", self.evil, into]
        self.assertEqual(loop_paths.transport_list(argv, self.root), "https:ssh")  # the source is not listed
        loop_paths.trust_local(self.evil)
        self.assertEqual(loop_paths.transport_list(argv, self.root), "https:ssh:file")  # the empty folder did not stop it
        full = ["git", "clone", "--quiet", self.evil, self.specs]  # a destination holding files is judged as a path
        self.assertEqual(loop_paths.transport_list(full, self.root), "https:ssh")

    def test_repo_config_cannot_grant_the_file_transport(self):
        self.git("config", "engineeringloop.localremotes", self.evil, repo=self.specs)
        self.git("config", "protocol.file.allow", "always", repo=self.specs)
        argv = ["git", "-C", self.specs, "push", "origin", "main"]
        self.assertEqual(loop_paths.transport_list(argv, None), "https:ssh")

    def test_the_record_is_the_homes_and_a_listed_remote_is_pushed_to(self):
        loop_paths.allow_local_remote(self.evil)
        loop_paths.ANCHORS.clear()
        code, _, error = loop_paths.run_git(self.specs, "push", "origin", "main")
        self.assertEqual(code, 0, error)
        self.assertTrue(os.path.exists(self.marker), "the allowed remote's hook is the one that ran, by the record")


@unittest.skipIf(os.name == "nt", "the planted programs are shell scripts")
class GuardScanSpecs(RepoCase):
    """guard_scan --repo <specs> runs its git through the loop's hardened runner like every other git in a specs repo."""

    def setUp(self):
        """Make a specs repo with two commits and a program that records that it ran."""
        super().setUp()
        self.specs, _ = self.specs_repo()
        write(self.specs, "a.md", "two\n")
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "two", repo=self.specs)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = os.path.realpath(folder.name)
        self.marker = os.path.join(self.home, "marker")
        self.program = os.path.join(self.home, "runs.sh")
        write(self.home, "runs.sh", PROGRAM)
        os.chmod(self.program, 0o755)
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home, "MARKER": self.marker}

    def scan(self):
        """Run guard_scan over the specs repo's last commit with every pack; return (exit code, output, error)."""
        from helpers import run_script
        return run_script("guard_scan.py", "scan", "--repo", self.specs, "--base", "HEAD~1", "--head", "HEAD",
                          "--packs", next(iter(INDEX)), env=self.env)

    def test_a_scan_of_a_specs_repo_refuses_a_planted_config_and_runs_no_program(self):
        config = os.path.join(self.specs, ".git", "config")
        for key, text in (("core.fsmonitor", f"[core]\n\tfsmonitor = {self.program}\n"),
                          ("diff.external", f"[diff]\n\texternal = {self.program}\n"),
                          ("core.pager", f"[core]\n\tpager = {self.program}\n"),
                          ("filter", f"[filter \"x\"]\n\tclean = {self.program}\n")):
            with open(config, encoding="utf-8") as handle:
                before = handle.read()
            with open(config, "a", encoding="utf-8") as handle:
                handle.write(text)
            try:
                with self.subTest(key=key):
                    code, out, error = self.scan()
                    self.assertEqual(code, 2, (out, error))
                    self.assertIn("specs repo", out + error)
                    self.assertFalse(os.path.exists(self.marker), "the planted program ran")
            finally:
                with open(config, "w", encoding="utf-8") as handle:
                    handle.write(before)

    def test_a_scan_of_a_clean_specs_repo_runs(self):
        code, out, error = self.scan()
        self.assertIn(code, (0, 1), (out, error))
        self.assertFalse(os.path.exists(self.marker))


class SigningHome(RepoCase):
    """A person who signs their commits (ssh format, their own signing program) still has specs commits made, unsigned."""

    def test_a_driver_commit_in_a_specs_repo_is_unsigned_whatever_the_account_signs_with(self):
        specs, _ = self.specs_repo()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = os.path.realpath(folder.name)
        slashed = home.replace("\\", "/")  # a backslash is an escape in a git config value
        write(home, ".gitconfig", "[user]\n\tname = P\n\temail = p@e.x\n\tsigningkey = " + slashed + "/key.pub\n"
              "[gpg]\n\tformat = ssh\n[gpg \"ssh\"]\n\tprogram = " + slashed + "/missing-signer\n"
              "[commit]\n\tgpgsign = true\n[tag]\n\tgpgsign = true\n")
        settings = {"HOME": home, "USERPROFILE": home, "XDG_CONFIG_HOME": home, "GIT_CONFIG_GLOBAL": os.path.join(home, ".gitconfig"),
                    "ENGINEERING_LOOP_SPECS": specs, "ENGINEERING_LOOP_HOME": os.path.join(home, "loop")}
        with mock.patch.dict(os.environ, settings):
            for name, runner in (("loop_paths", loop_paths.run_git), ("project_run", project_run.run_git),
                                 ("project_verify", project_verify.run_git)):
                loop_paths.ANCHORS.clear()
                write(specs, f"{name}.md", "x\n")
                loop_paths.run_git(specs, "add", f"{name}.md")
                with self.subTest(runner=name):
                    done = runner(specs, "commit", "-q", "-m", name, "--", f"{name}.md")
                    self.assertEqual(done[0], 0, done[1:])
                    shown = subprocess.run(["git", "-C", specs, "cat-file", "-p", "HEAD"], capture_output=True,
                                           text=True, check=True).stdout
                    self.assertNotIn("gpgsig", shown)
                    self.assertIn("P <p@e.x>", shown, "the account's identity is still used")
            loop_paths.ANCHORS.clear()


if __name__ == "__main__":
    unittest.main()
