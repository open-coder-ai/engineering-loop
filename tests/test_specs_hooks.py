"""P5b round 3: the driver's git in the specs repo runs no hook, and refuses a changed config or hooks folder.

A session that gets a file into <specs>/.git/hooks (an unpacker, a download, an editor: the gate cannot name every
writer) would have the driver run it as the person at the next commit. The driver and the step scripts therefore run git
in a specs repo with core.hooksPath at an empty folder the loop owns, and take a hash of .git/config and the whole
.git/hooks tree at the first git command of the process; a change since refuses with the steps to restore. A feature's
own checkout is no specs repo: its hooks (the project's own, Chock and pre-commit) still run.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import helpers
from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import check_tests_locked  # noqa: E402
import project_guard  # noqa: E402
import verify_checkout  # noqa: E402
import gate_layout2  # noqa: E402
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

    def test_a_file_or_a_link_where_the_old_empty_folder_was_runs_no_hook_and_refuses_nothing(self):
        """Round 10: git's hooks path is the null device, so the folder the loop once checked is neither made nor read."""
        folder = os.path.join(self.home, "empty-hooks")
        os.makedirs(folder)
        write(folder, "pre-commit", HOOK)
        self.assertEqual(loop_paths.run_git(self.specs, "status", "-s")[0], 0)
        self.assertFalse(os.path.exists(self.marker), "a hook of the old folder ran")
        os.remove(os.path.join(folder, "pre-commit"))
        os.rmdir(folder)
        os.symlink(self.repo, folder)
        self.assertEqual(loop_paths.run_git(self.specs, "status", "-s")[0], 0)
        self.assertFalse(os.path.exists(self.marker))

    def test_git_runs_in_a_specs_repo_with_the_null_device_as_hooks_path_and_no_folder_is_made(self):
        argv, env = loop_paths.harden(["git", "-C", self.specs, "status"], None, dict(os.environ), snapshot=True)
        self.assertIn(f"core.hooksPath={os.devnull}", argv)
        self.assertEqual(env["XDG_CONFIG_HOME"], os.devnull)
        loop_paths.SNAPSHOTS.clear()
        self.assertFalse(os.path.exists(os.path.join(self.home, "empty-hooks")))
        self.assertFalse(os.path.exists(os.path.join(self.home, "empty-xdg")))

    def test_a_process_filling_every_folder_of_the_loop_home_with_hooks_runs_none_in_two_hundred_calls(self):
        import threading
        names = ("pre-commit", "commit-msg", "post-commit", "post-checkout", "reference-transaction", "post-index-change")
        stop = threading.Event()

        def fill():
            while not stop.is_set():
                for folder in {os.path.join(self.home, "empty-hooks"), self.home, os.path.join(self.home, "hooks")}:
                    try:
                        os.makedirs(folder, exist_ok=True)
                        for name in names:
                            path = os.path.join(folder, name)
                            with open(path, "w", encoding="utf-8") as handle:
                                handle.write(HOOK)
                            os.chmod(path, 0o755)
                    except OSError:
                        pass
        worker = threading.Thread(target=fill, daemon=True)
        worker.start()
        try:
            for number in range(100):
                write(self.specs, f"f{number}.txt", "x\n")
                loop_paths.run_git(self.specs, "add", "-A")
                loop_paths.run_git(self.specs, "commit", "-q", "-m", f"m{number}")
                loop_paths.run_git(self.specs, "checkout", "-q", "--", ".")
        finally:
            stop.set()
            worker.join(5)
        self.assertFalse(os.path.exists(self.marker), "a hook planted in the loop home ran")

    def refused_through_all(self, args, why):
        """Assert every runner refuses (NotSet naming `why` and the restore steps) and no program ran."""
        for name, runner in self.runners():
            getattr(loop_paths, "ANCHORS", {}).clear()
            with self.subTest(runner=name, why=why):
                with self.assertRaises(loop_paths.NotSet) as caught:
                    runner(self.specs, *args)
                self.assertIn(why.lower(), str(caught.exception).lower())
                self.assertIn("restore", str(caught.exception))
                self.assertFalse(os.path.exists(self.marker), "the planted program ran")

    def test_a_setting_the_deny_list_missed_is_refused_by_name_and_nothing_runs(self):
        program = self.script()
        alternates = os.path.join(self.specs, ".git", "objects", "info", "alternates")
        write(os.path.dirname(alternates), "alternates", os.path.join(self.repo, ".git", "objects") + "\n")
        for key, text in (("gpg.ssh.defaultKeyCommand", f"[commit]\n\tgpgsign = true\n[gpg]\n\tformat = ssh\n"
                                                         f"[gpg \"ssh\"]\n\tdefaultKeyCommand = {program}\n"),
                          ("trailer.x.command", f"[trailer \"x\"]\n\tcommand = {program}\n"),
                          ("core.alternateRefsCommand", f"[core]\n\talternateRefsCommand = {program}\n"),
                          ("credential.helper", f"[credential]\n\thelper = !{program}\n"),
                          ("insteadOf", "[url \"/tmp/x\"]\n\tinsteadOf = y\n"),
                          ("core.worktree", "[core]\n\tworktree = /tmp\n"),
                          ("remote.origin.url", f"[remote \"origin\"]\n\turl = ext::{program} x\n"),
                          ("branch.main.remote", f"[branch \"main\"]\n\tremote = ext::{program}\n"),
                          ("some.unknown", "[some]\n\tunknown = 1\n")):
            config = os.path.join(self.specs, ".git", "config")
            with open(config, encoding="utf-8") as handle:
                before = handle.read()
            with open(config, "a", encoding="utf-8") as handle:
                handle.write(text)
            try:
                self.refused_through_all(["status", "-s"], key)
            finally:
                with open(config, "w", encoding="utf-8") as handle:
                    handle.write(before)

    def test_the_settings_the_loop_and_git_write_pass(self):
        config = os.path.join(self.specs, ".git", "config")
        with open(config, "a", encoding="utf-8") as handle:
            handle.write(f"[user]\n\tname = T\n\temail = t@e.x\n[remote \"origin\"]\n\turl = {self.repo}\n"
                         "\tfetch = +refs/heads/*:refs/remotes/origin/*\n[branch \"main\"]\n\tremote = origin\n"
                         "\tmerge = refs/heads/main\n[core]\n\tautocrlf = false\n[extensions]\n"
                         "\tworktreeConfig = true\n[commit]\n\tgpgsign = false\n[engineeringloop]\n\tdryrun = true\n")
        loop_paths.allow_local_remote(self.repo)  # round 7: a local path is a remote only when the loop home lists it
        for name, runner in self.runners():
            getattr(loop_paths, "ANCHORS", {}).clear()
            for args in (("status", "-s"), ("fetch", "-q", "origin"), ("config", "--get", "user.name")):
                with self.subTest(runner=name, args=args):
                    self.assertEqual(runner(self.specs, *args), 0, args)

    def move_git(self, name, common=False):
        """Make .git of the specs repo a gitfile naming a folder inside it; return that folder."""
        moved = os.path.join(self.specs, name)
        os.rename(os.path.join(self.specs, ".git"), moved)
        with open(os.path.join(self.specs, ".git"), "w", encoding="utf-8") as handle:
            handle.write(f"gitdir: {name}\n")
        return moved

    def test_a_gitfile_is_followed_and_its_config_is_checked(self):
        moved = self.move_git(".gitdata")
        self.assertEqual(loop_paths.run_git(self.specs, "status", "-s")[0], 0)
        with open(os.path.join(moved, "config"), "a", encoding="utf-8") as handle:
            handle.write(f"[core]\n\tfsmonitor = {self.script()}\n")
        self.refused_through_all(["status", "-s"], "core.fsmonitor")

    def test_a_gitfile_to_a_folder_outside_the_specs_repo_is_refused(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        elsewhere = os.path.join(os.path.realpath(outside.name), "git")
        shutil.copytree(os.path.join(self.specs, ".git"), elsewhere)
        helpers.rmtree(os.path.join(self.specs, ".git"))
        with open(os.path.join(self.specs, ".git"), "w", encoding="utf-8") as handle:
            handle.write(f"gitdir: {elsewhere}\n")
        self.refused_through_all(["status", "-s"], "outside the specs repo")

    def test_commondir_and_config_worktree_are_checked_and_commondir_outside_is_refused(self):
        common = self.move_git(".common")
        gitdir = os.path.join(self.specs, ".gitdata")
        os.makedirs(gitdir)
        write(gitdir, "HEAD", "ref: refs/heads/main\n")
        write(gitdir, "commondir", "../.common\n")
        with open(os.path.join(self.specs, ".git"), "w", encoding="utf-8") as handle:
            handle.write("gitdir: .gitdata\n")
        self.assertEqual(loop_paths.run_git(self.specs, "status", "-s")[0], 0)
        for where in (common, gitdir):
            name = "config" if where == common else "config.worktree"
            path = os.path.join(where, name)
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(f"[core]\n\tfsmonitor = {self.script()}\n")
            self.refused_through_all(["status", "-s"], "core.fsmonitor")
            os.remove(path) if name == "config.worktree" else None
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        write(gitdir, "commondir", os.path.join(os.path.realpath(outside.name), "x") + "\n")
        self.refused_through_all(["status", "-s"], "outside the specs repo")

    def test_the_repository_is_never_taken_from_the_environment(self):
        other = os.path.join(self.repo, ".git")
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        env = {"GIT_DIR": other, "GIT_WORK_TREE": self.repo, "GIT_INDEX_FILE": os.path.join(elsewhere.name, "index"),
               "GIT_OBJECT_DIRECTORY": os.path.join(elsewhere.name, "objects"),
               "GIT_ALTERNATE_OBJECT_DIRECTORIES": os.path.join(self.repo, ".git", "objects"),
               "GIT_COMMON_DIR": other, "GIT_NAMESPACE": "x"}
        with mock.patch.dict(os.environ, env):
            for name, runner in self.runners():
                with self.subTest(runner=name):
                    code, out, _ = loop_paths.run_git(self.specs, "rev-parse", "--show-toplevel")
                    self.assertEqual((code, os.path.realpath(out)), (0, self.specs))
            self.assertTrue(os.path.realpath(project_run.run_git(self.specs, "rev-parse", "--show-toplevel")[1])
                            == self.specs)
            self.assertEqual(loop_paths.specs_env()["GIT_CONFIG_NOSYSTEM"], "1")
            self.assertFalse(set(env) & set(loop_paths.specs_env()))

    def test_the_other_git_calls_on_a_specs_repo_are_hardened_too(self):
        write(self.specs, ".gitattributes", "*.txt filter=x\n")
        write(self.specs, "f.txt", "a\n")
        with open(os.path.join(self.specs, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write(f"[filter \"x\"]\n\tclean = {self.script()}\n[core]\n\tfsmonitor = {self.script()}\n")
        self.assertEqual(check_tests_locked.stored_bytes(self.specs, ["f.txt"]), {})
        self.assertFalse(os.path.exists(self.marker), "git ran the planted clean filter")
        folder = os.path.join(self.specs, "proj")
        os.makedirs(os.path.join(folder, "spec"))
        with self.assertRaises(check_tests_locked.GitFailed):
            check_tests_locked.committed_lock_bytes(folder, "spec")
        with self.assertRaises(check_tests_locked.HistoryUnreadable):
            check_tests_locked.history_of(os.path.join(folder, "spec"))
        with self.assertRaises(check_tests_locked.HistoryUnreadable):
            check_tests_locked.mode_and_blob_at(self.specs, "HEAD", "README.md")
        self.assertFalse(gate_layout2.lock_untouched(os.path.join(self.specs, "proj", "s"), self.specs))
        self.assertFalse(os.path.exists(self.marker))

    def test_the_other_git_calls_run_when_the_config_is_ordinary(self):
        folder = os.path.join(self.specs, "proj")
        os.makedirs(folder)
        self.assertIsNone(check_tests_locked.committed_lock_bytes(folder, "spec"))
        self.assertEqual(check_tests_locked.mode_and_blob_at(self.specs, "HEAD", "README.md")[0], "100644")
        self.assertEqual(len(check_tests_locked.stored_bytes(self.specs, ["README.md"])), 1)

    def plant_filter(self):
        """Commit a file a clean filter applies to, change it, and plant the filter (a program that records it ran)."""
        write(self.specs, ".gitattributes", "*.txt filter=x\n")
        write(self.specs, "f.txt", "a\n")
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "f", repo=self.specs)
        write(self.specs, "f.txt", "changed\n")
        with open(os.path.join(self.specs, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write(f"[filter \"x\"]\n\tclean = {self.script()}\n")

    def test_loop_git_verify_checkout_and_project_guard_run_no_program_in_a_specs_repo(self):
        self.plant_filter()
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "loop_git.py"), "status", self.specs],
                                  capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("restore", done.stderr)
        self.assertFalse(os.path.exists(self.marker), "loop_git.py ran the planted clean filter")
        with self.assertRaises(SystemExit):
            verify_checkout.git(self.specs, "status", "-s")
        self.assertFalse(os.path.exists(self.marker), "verify_checkout ran the planted clean filter")
        with self.assertRaises(loop_paths.NotSet):
            project_guard.committed_outside(self.specs, os.path.join(self.specs, "README.md"))

    def test_the_same_three_still_work_in_a_feature_checkout_and_on_an_ordinary_specs_repo(self):
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "loop_git.py"), "status", self.repo],
                                  capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(verify_checkout.git(self.specs, "status", "-s").returncode, 0)
        self.assertIsNotNone(project_guard.committed_outside(self.specs, os.path.join(self.specs, "README.md")))


if __name__ == "__main__":
    unittest.main()
