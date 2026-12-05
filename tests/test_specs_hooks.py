"""P5b round 3: the driver's git in the specs repo runs no hook, and refuses a changed config or hooks folder.

A session that gets a file into <specs>/.git/hooks (an unpacker, a download, an editor: the gate cannot name every
writer) would have the driver run it as the person at the next commit. The driver and the step scripts therefore run git
in a specs repo with core.hooksPath at an empty folder the loop owns, and take a hash of .git/config and the whole
.git/hooks tree at the first git command of the process; a change since refuses with the steps to restore. A feature's
own checkout is no specs repo: its hooks (the project's own, Chock and pre-commit) still run.
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import project_run  # noqa: E402
import project_verify  # noqa: E402

HOOK = "#!/bin/sh\necho ran > \"$MARKER\"\n"


@unittest.skipIf(os.name == "nt", "the planted hook is a shell script")
class SpecsHooks(RepoCase):
    """A specs repo, a loop home, and a production clone."""

    def setUp(self):
        """Name the specs repo and the loop home in the environment, and clear the process's anchors."""
        super().setUp()
        self.specs, _ = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = os.path.realpath(home.name)
        self.marker = os.path.join(self.home, "marker")
        env = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home,
                                           "MARKER": self.marker, "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@e.x",
                                           "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@e.x"})
        env.start()
        self.addCleanup(env.stop)
        getattr(loop_paths, "ANCHORS", {}).clear()
        self.addCleanup(getattr(loop_paths, "ANCHORS", {}).clear)

    def plant(self, repo, name="pre-commit"):
        """Write an executable hook into a repo that records that it ran."""
        path = os.path.join(repo, ".git", "hooks", name)
        write(os.path.dirname(path), name, HOOK)
        os.chmod(path, 0o755)

    def runners(self):
        """Return (name, function(repo, *args) -> exit code) for each runner that commits."""
        return (("loop_paths", lambda repo, *args: loop_paths.run_git(repo, *args)[0]),
                ("project_run", lambda repo, *args: project_run.run_git(repo, *args)[0]),
                ("project_verify", lambda repo, *args: project_verify.run_git(repo, *args)[0]))

    def commit_through(self, runner, repo, name):
        """Commit one changed file of a repo through a runner; return the exit code."""
        write(repo, name, f"{name}\n")
        self.git("add", name, repo=repo)
        return runner(repo, "-c", "user.name=T", "-c", "user.email=t@e.x", "commit", "-q", "-m", "x", "--", name)

    def test_a_planted_hook_in_the_specs_repo_does_not_run_when_a_step_commits(self):
        self.plant(self.specs)
        for name, runner in self.runners():
            getattr(loop_paths, "ANCHORS", {}).clear()
            with self.subTest(runner=name):
                self.assertEqual(self.commit_through(runner, self.specs, f"{name}.md"), 0)
                self.assertFalse(os.path.exists(self.marker), "the planted pre-commit hook ran")

    def script(self, name="runs.sh"):
        """Write an executable program into the loop home that records that it ran, and return its path."""
        path = os.path.join(self.home, name)
        write(self.home, name, "#!/bin/sh\necho ran > \"$MARKER\"\n")
        os.chmod(path, 0o755)
        return path

    def plant_config(self, kind):
        """Plant one config that makes git run a program or read a file, before any step began; return the git
        arguments that would trigger it."""
        config = os.path.join(self.specs, ".git", "config")
        program = self.script()
        text = {"fsmonitor": f"[core]\n\tfsmonitor = {program}\n",
                "include": f"[include]\n\tpath = {os.path.join(self.home, 'extra.cfg')}\n",
                "smudge": f"[filter \"x\"]\n\tsmudge = {program}\n",
                "alias": f"[alias]\n\tst = !{program}\n"}[kind]
        if kind == "include":
            write(self.home, "extra.cfg", f"[core]\n\tfsmonitor = {program}\n")
        if kind == "smudge":
            if not os.path.exists(os.path.join(self.specs, ".gitattributes")):
                write(self.specs, ".gitattributes", "*.txt filter=x\n")
                write(self.specs, "f.txt", "a\n")
                self.git("add", "-A", repo=self.specs)
                self.git("commit", "-q", "-m", "f", repo=self.specs)
            if os.path.exists(os.path.join(self.specs, "f.txt")):
                os.remove(os.path.join(self.specs, "f.txt"))
        with open(config, "a", encoding="utf-8") as handle:
            handle.write(text)
        return {"smudge": ["checkout", "--", "f.txt"], "alias": ["st"]}.get(kind, ["status", "-s"])

    def test_a_config_that_runs_a_program_is_refused_before_any_command_and_nothing_runs(self):
        for kind in ("fsmonitor", "include", "smudge", "alias"):
            for name, runner in self.runners():
                with self.subTest(kind=kind, runner=name):
                    getattr(loop_paths, "ANCHORS", {}).clear()
                    config = os.path.join(self.specs, ".git", "config")
                    with open(config, encoding="utf-8") as handle:
                        before = handle.read()
                    args = self.plant_config(kind)
                    try:
                        with self.assertRaises(loop_paths.NotSet) as caught:
                            runner(self.specs, *args)
                        self.assertIn("restore", str(caught.exception))
                        self.assertFalse(os.path.exists(self.marker), "the planted program ran")
                    finally:
                        with open(config, "w", encoding="utf-8") as handle:
                            handle.write(before)

    def test_a_setting_from_the_environment_or_the_account_config_does_not_run_a_program(self):
        program = self.script("env.sh")
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        write(home.name, ".gitconfig", f"[core]\n\tfsmonitor = {program}\n")
        for name, env in (("GIT_CONFIG_COUNT", {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.fsmonitor",
                                                 "GIT_CONFIG_VALUE_0": program}),
                          ("the account's .gitconfig", {"HOME": home.name, "XDG_CONFIG_HOME": home.name}),
                          ("GIT_CONFIG_GLOBAL", {"GIT_CONFIG_GLOBAL": os.path.join(home.name, ".gitconfig")})):
            for runner_name, runner in self.runners():
                with self.subTest(source=name, runner=runner_name), mock.patch.dict(os.environ, env):
                    self.assertEqual(runner(self.specs, "status", "-s"), 0)
                    self.assertFalse(os.path.exists(self.marker), "the program ran")

    def test_a_hook_of_a_feature_checkout_still_runs(self):
        self.plant(self.repo)
        for name, runner in self.runners():
            with self.subTest(runner=name):
                if os.path.exists(self.marker):
                    os.remove(self.marker)
                self.assertEqual(self.commit_through(runner, self.repo, f"{name}.md"), 0)
                self.assertTrue(os.path.exists(self.marker), "the production hook did not run")

    def test_a_config_changed_after_the_first_git_command_is_refused(self):
        self.assertEqual(loop_paths.run_git(self.specs, "status", "-s")[0], 0)
        with open(os.path.join(self.specs, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write("[core]\n\tfsmonitor = touch /tmp/x\n")
        for name, runner in self.runners():
            with self.subTest(runner=name), self.assertRaises(loop_paths.NotSet) as caught:
                runner(self.specs, "status", "-s")
            self.assertIn(".git/config", str(caught.exception))
            self.assertIn("restore", str(caught.exception))

    def test_a_hook_added_or_changed_after_the_first_command_is_refused(self):
        quiet = os.path.join(self.specs, ".git", "hooks", "applypatch-msg")
        folder = os.path.dirname(quiet)
        for change in (lambda: self.plant(self.specs, "post-commit"), lambda: write(folder, "applypatch-msg", "x\n"),
                       lambda: os.chmod(quiet, 0o600)):
            getattr(loop_paths, "ANCHORS", {}).clear()
            self.plant(self.specs, "applypatch-msg")
            self.assertEqual(loop_paths.run_git(self.specs, "status", "-s")[0], 0)
            change()
            with self.assertRaises(loop_paths.NotSet) as caught:
                loop_paths.run_git(self.specs, "status", "-s")
            self.assertIn(".git/hooks", str(caught.exception))
            for name in ("post-commit", "applypatch-msg"):
                if os.path.lexists(os.path.join(os.path.dirname(quiet), name)):
                    os.remove(os.path.join(os.path.dirname(quiet), name))

    def test_the_empty_folder_is_refused_when_it_holds_a_file_or_is_a_link(self):
        folder = os.path.join(self.home, loop_paths.HOOKS_FOLDER)
        os.makedirs(folder)
        write(folder, "pre-commit", HOOK)
        with self.assertRaises(loop_paths.NotSet):
            loop_paths.run_git(self.specs, "status", "-s")
        os.remove(os.path.join(folder, "pre-commit"))
        os.rmdir(folder)
        os.symlink(self.repo, folder)
        with self.assertRaises(loop_paths.NotSet):
            loop_paths.run_git(self.specs, "status", "-s")


if __name__ == "__main__":
    unittest.main()
