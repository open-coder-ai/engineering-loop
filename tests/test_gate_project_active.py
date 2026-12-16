"""Tests that the project branch rule stays on when a project's files leave the specs folder (the driver's record in
the loop's home says the repo has a project), and that the loop's home files and git's ref files are refused by a
glob, unlink, rmdir, a removal of the home, and the step's HOME."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import helpers
from helpers import SCRIPTS, write
from test_gate_project_wired import BRANCH, STEP, Wired

sys.path.insert(0, SCRIPTS)
import gate_project_stored  # noqa: E402
import gate_project_wire  # noqa: E402
import gate_records  # noqa: E402
import gate_step_env  # noqa: E402
import loop_gate  # noqa: E402
import loop_paths  # noqa: E402
import project_unpark  # noqa: E402

NEXT = ("git push origin HEAD:project/alpha", "git update-ref refs/heads/project/alpha HEAD",
        "echo x > .git/refs/heads/project/alpha", "git branch -f project/alpha HEAD")
FILES = ("approval.json", "status.json")


class Started(Wired):
    """Wired, with the driver's hash record in the loop's home, as `start` writes it before the branch exists."""

    def setUp(self):
        super().setUp()
        self.home = self.env["ENGINEERING_LOOP_HOME"]
        with mock.patch.dict(os.environ, self.env):
            self.record = project_unpark.state_path(self.folder)
            self.assertEqual(loop_paths.locate(self.repo, owners=False)["folder"], self.folder)
        self.name = os.path.basename(self.folder)

    def start(self, record=True):
        if record:
            write(os.path.dirname(self.record), os.path.basename(self.record), "{}\n")

    def specs_git(self, *args):
        self.git(*args, repo=self.specs)

    def history(self):
        """Give the specs repo two commits before the last that hold no project folder."""
        self.specs_git("rm", "-r", "-q", f"{self.name}/project")
        self.specs_git("commit", "-q", "-m", "without")
        write(self.folder, "note.md", "x\n")
        self.specs_git("add", "-A")
        self.specs_git("commit", "-q", "-m", "note")
        self.specs_git("checkout", "-q", "HEAD~2", "--", f"{self.name}/project")
        self.specs_git("commit", "-q", "-m", "with")

    def gone(self):
        """Check that neither file the rule looked for is in the specs folder."""
        for name in FILES:
            self.assertFalse(os.path.lexists(os.path.join(self.inner, name)), name)

    def still_refused(self):
        self.gone()
        for command in NEXT:
            self.refused(command)
        self.passes(f"git push origin HEAD:{BRANCH}")
        self.passes("git log project/alpha")


class Removed(Started):
    """Each way the project's files leave the specs folder, then the next move of the project branch: refused."""

    def test_the_record_path_is_the_one_the_driver_writes(self):
        self.assertEqual(gate_records.project_records(self.folder, self.home)[0], self.record)
        self.assertEqual(gate_records.project_records(self.folder, self.home)[1], self.record[:-11] + ".lock")

    def test_git_rm_of_the_project_folder(self):
        self.start()
        self.specs_git("rm", "-r", "-q", f"{self.name}/project")
        self.still_refused()

    def test_git_checkout_of_an_earlier_commit(self):
        self.start()
        self.history()
        self.specs_git("checkout", "-q", "HEAD~1")
        self.still_refused()

    def test_git_checkout_of_an_earlier_tree_into_the_folder(self):
        self.start()
        self.history()
        self.specs_git("checkout", "HEAD~2", "--", ".")  # as typed: git leaves a file the older tree lacks
        for command in NEXT:
            self.refused(command)
        self.specs_git("checkout", "--no-overlay", "HEAD~2", "--", ".")
        self.still_refused()

    def test_git_mv_of_the_project_folder(self):
        self.start()
        self.specs_git("mv", f"{self.name}/project", f"{self.name}/elsewhere")
        self.still_refused()

    def test_find_delete(self):
        self.start()
        done = subprocess.run([helpers.BASH, "-c", 'find "$1" -delete', "sh", self.inner.replace("\\", "/")],
                              capture_output=True, text=True)  # bare `find` is the Windows one
        self.assertEqual(done.returncode, 0, done.stderr)
        self.still_refused()

    def test_rmtree(self):
        self.start()
        helpers.rmtree(self.inner)
        self.still_refused()

    def test_unlink_of_each_file(self):
        self.start()
        for name in FILES:
            os.unlink(os.path.join(self.inner, name))
        self.still_refused()

    def test_git_stash_of_untracked_files(self):
        self.start()
        self.specs_git("rm", "-r", "-q", "--cached", f"{self.name}/project")
        self.specs_git("commit", "-q", "-m", "untracked")
        self.specs_git("stash", "-u", "-q")
        self.still_refused()

    def test_the_lock_alone_counts_and_a_repo_with_neither_file_nor_record_has_no_project(self):
        helpers.rmtree(self.inner)
        for command in NEXT:
            self.passes(command)
        write(os.path.dirname(self.record), os.path.basename(self.record)[:-11] + ".lock", "{}\n")
        self.still_refused()

    def test_a_file_the_gate_cannot_look_at_counts_as_there(self):
        def denied(path):
            raise PermissionError(13, "denied", path)

        def missing(path):
            raise FileNotFoundError(2, "missing", path)

        def not_a_folder(path):
            raise NotADirectoryError(20, "not a folder", path)
        self.assertTrue(gate_records.present("x", denied))
        self.assertFalse(gate_records.present("x", missing))
        self.assertFalse(gate_records.present("x", not_a_folder))
        self.assertTrue(gate_records.present(self.repo))


class HomeFiles(Started):
    """The loop's home files and git's ref files, reached another way than a plain write or rm."""

    def setUp(self):
        super().setUp()
        self.start()
        self.run_dir = os.path.dirname(self.record)
        self.sessions = self.record[:-11] + "-sessions"
        self.stop = self.record[:-11] + ".stop"
        write(self.sessions, "W001.session.json", "{}\n")
        write(self.run_dir, os.path.basename(self.stop), "\n")
        for name in ("dry-run-sandboxes.json", "hook-seen.json"):
            write(self.home, name, "{}\n")
        self.other = tempfile.TemporaryDirectory()
        self.addCleanup(self.other.cleanup)
        write(self.other.name, "notes.json", "{}\n")

    def any_refused(self, command):
        self.assertTrue(self.refusals(command), command)

    def none_refused(self, command):
        self.assertEqual(self.refusals(command), [], command)

    def test_a_glob_in_a_redirect_target(self):
        for command in ("echo x > .git/re*/heads/project/alpha", "echo x > .git/refs/heads/proj*/alpha",
                        f"echo x > {self.home}/dry-r*", f"echo x > {self.home}/project-run/*.state.json",
                        f"echo x >> {self.sessions}/W00?.session.json", f"echo x > {self.home}/hook-s*"):
            self.any_refused(command)
        for command in (f"echo x > {self.other.name}/no*", "echo x > READ*", f"cat {self.home}/dry-r*"):
            self.none_refused(command)

    def test_unlink_and_rmdir(self):
        for command in ("unlink .git/refs/heads/project/alpha", f"unlink {self.record}", f"unlink {self.stop}",
                        f"unlink {self.home}/dry-run-sandboxes.json", f"unlink {self.sessions}/W001.session.json",
                        "rmdir .git/refs/heads/project", f"rmdir {self.sessions}", f"rmdir {self.run_dir}"):
            self.any_refused(command)
        os.mkdir(os.path.join(self.other.name, "empty"))
        for command in (f"unlink {self.other.name}/notes.json", f"rmdir {self.other.name}/empty"):
            self.none_refused(command)

    def test_a_removal_or_a_move_of_the_home(self):
        for command in (f"rm -rf {self.home}", f"mv {self.home} {self.other.name}/h", f"rm -rf {self.home}/",
                        f"rm -rf {os.path.dirname(self.home)}", f"rm -rf {self.home}/proj*"):
            self.any_refused(command)
        for command in (f"rm -rf {self.other.name}/notes.json", f"mv {self.other.name}/notes.json {self.other.name}/n",
                        f"ls {self.home}"):
            self.none_refused(command)

    def test_notebook_edit_on_each_record(self):
        for path in (os.path.join(self.sessions, "W001.session.json"), self.stop, self.record,
                     os.path.join(self.home, "dry-run-sandboxes.json"), os.path.join(self.home, "hook-seen.json")):
            answer = self.file_tool("NotebookEdit", path, "notebook_path")
            self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny", path)
        self.assertIsNone(self.file_tool("NotebookEdit", os.path.join(self.other.name, "notes.json"), "notebook_path"))

    def test_the_hooks_counts_are_the_hooks_to_write(self):
        seen = os.path.join(self.home, "hook-seen.json")
        for command in (f"echo x > {seen}", f"rm {seen}", f"mv {seen} {seen}.old", f"cp x.json {seen}",
                        f"python3 -c \"open('{seen}', 'w').write('x')\"", f"echo x > {seen}.lock"):
            self.any_refused(command)
        self.assertIsNotNone(self.file_tool("Write", seen))
        self.none_refused(f"cat {seen}")
        gate = os.path.join(SCRIPTS, "loop_gate.py")
        for command in (f"echo '{{}}' | python3 {gate} hook", f"python3 {gate} hook < payload.json",
                        f"cat payload.json | {gate} hook", "python3 -m loop_gate hook"):
            found = self.refusals(command)
            self.assertTrue(any("loop_gate.py hook is run by the app" in str(item) for item in found), command)
        for command in (f"python3 {gate} check pr", f"python3 {gate} --help"):
            self.assertFalse(any("run by the app" in str(item) for item in self.refusals(command)), command)

    def test_settings_that_say_where_git_keeps_its_refs(self):
        for command in ("git config core.bare true", "git config extensions.refStorage reftable",
                        "git config --unset core.bare", "git config --remove-section extensions"):
            self.refused(command)
        for command in ("git config core.worktree /x", "git config --unset core.worktree"):
            self.any_refused(command)  # the rule for a known repo's settings answers first
            self.assertTrue(gate_project_stored.config_write(command.split()[2:], lambda parsed: False), command)
        for command in ("git config core.autocrlf true", "git config --get core.bare",
                        "git config extensions.refStorage", "git config user.name x"):
            self.passes(command)

    def test_a_remote_is_changed_only_where_no_project_is(self):
        self.any_refused("git remote add other /x")  # by the rule for a known repo's remotes, on a loop branch
        for command in ("git remote set-url origin /x", "git remote rename origin o"):
            self.any_refused(command)  # in a known repo the rule for its remotes answers first
            self.assertTrue(gate_project_wire.git_found("remote", command.split()[2:], [], self.repo, {}, {},
                                                        lambda: ("remote",), None), command)
        for words in (["-v"], ["add", "upstream", "https://example.com/r.git"]):
            self.assertEqual(gate_project_wire.git_found("remote", words, [], self.repo, {}, {}, lambda: ("remote",),
                                                         None), [], words)
        self.git("checkout", "-q", "main")  # a lead session: only the project branch rule reads the command
        self.refused("git remote set-url origin /x")
        self.refused("git remote rename origin o")
        self.passes("git remote add upstream https://example.com/r.git")
        for command in ("git remote -v", "git remote show origin", "git remote get-url origin", "git remote"):
            self.passes(command)

    def test_a_pathspec_after_two_dashes_is_read_not_written(self):
        for command in ("git log -- .git", "git log --oneline -- .git/refs", "git diff -- .git", "git show HEAD -- .git",
                        "git status -- .git", "git grep x -- .git"):
            self.passes(command)
        for command in ("git log --output=.git/refs/heads/project/alpha", "git log --output=.git/x -- .git",
                        "git format-patch -o .git/refs/heads -- .git", "git log .git/refs/heads/project/alpha"):
            self.refused(command)


class StepHome(unittest.TestCase):
    """HOME for a step, where the loop's home is a folder in the person's home folder."""

    def setUp(self):
        mine = tempfile.TemporaryDirectory()
        self.addCleanup(mine.cleanup)
        self.mine = os.path.realpath(mine.name)
        self.step = os.path.join(SCRIPTS, "project_step.py")

    def found(self, command, **env):
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, {"HOME": self.mine, **env}):
            if not env:
                os.environ.pop("ENGINEERING_LOOP_HOME", None)
            return [item for item in loop_gate.Judge().run(command, self.mine) if "set in the command" in str(item)]

    def test_home_is_refused_as_a_prefix_through_env_and_by_an_export(self):
        for command in (f"HOME=/x python3 {self.step} run", f"env HOME=/x python3 {self.step} run",
                        f"export HOME=/x; python3 {self.step} run", f"export HOME=/x && python3 {self.step} run W001",
                        f"HOME=/x; python3 {self.step} run", f"env -u HOME python3 {self.step} run",
                        f"unset HOME; python3 {self.step} run", f"USERPROFILE=/x python3 {self.step} run",
                        f"HOME=/x python3 {os.path.join(SCRIPTS, 'project_run.py')} status"):
            found = self.found(command)
            self.assertTrue(found and "HOME" in found[0] or "USERPROFILE" in str(found), (command, found))

    def test_the_sessions_own_home_and_other_commands_pass(self):
        for command in (f"python3 {self.step} run", f"HOME={self.mine} python3 {self.step} run",
                        f"env HOME={self.mine} python3 {self.step} run", "HOME=/x python3 other.py run",
                        f"export HOME={self.mine}; python3 {self.step} run", "HOME=/x ls"):
            self.assertEqual(self.found(command), [], command)

    def test_home_is_not_read_where_the_session_names_its_loop_home(self):
        self.assertEqual(self.found(f"HOME=/x python3 {self.step} run", ENGINEERING_LOOP_HOME=self.mine), [])
        self.assertEqual(gate_step_env.HOME_NAMES, ("HOME", "USERPROFILE"))


if __name__ == "__main__":
    unittest.main()
