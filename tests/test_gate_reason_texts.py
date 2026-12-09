"""The gate's "cannot check" reasons for a repo git cannot read name the folder, git's reason and the one action."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402
import loop_paths  # noqa: E402


class ReasonTexts(unittest.TestCase):
    """stuck_repo, which every refusal and `check commit` or `check push` quotes, says what a person does."""

    def setUp(self):
        """A real repository in a folder of its own."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = os.path.realpath(folder.name)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        self.dot_git = os.path.join(self.repo, ".git")

    def git_says(self, **environment):
        """Return the first line git prints for this folder."""
        with mock.patch.dict(os.environ, environment):
            result = subprocess.run(["git", "-C", self.repo, "rev-parse", "--git-dir"], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        return result.stderr.splitlines()[0]

    def reason(self, **environment):
        """Return why the gate says it cannot check this folder, and assert that it is one line."""
        with mock.patch.dict(os.environ, environment):
            why = loop_gate.stuck_repo(self.repo)
        self.assertTrue(why)
        self.assertEqual(why.splitlines(), [why])
        return why

    def assert_text(self, why, folder, said, remedy):
        """Assert the reason names the folder, quotes git's own line and gives the action."""
        for part in (folder, said, remedy):
            self.assertIn(part, why)

    def test_dubious_ownership_gives_the_safe_directory_command(self):
        said = f"fatal: detected dubious ownership in repository at '{self.repo}'"
        with mock.patch.object(loop_paths, "run_git", return_value=(128, "", said)):
            why = self.reason()
        remedy = f"a person who trusts that folder has to run git config --global --add safe.directory {self.repo}"
        self.assert_text(why, self.repo, said, remedy)

    def test_a_git_file_pointing_at_a_missing_path_says_what_to_restore_or_delete(self):
        shutil.rmtree(self.dot_git)
        with open(self.dot_git, "w", encoding="utf-8") as handle:
            handle.write("gitdir: ../gone/worktrees/w\n")
        said = self.git_says()
        missing = os.path.normpath(os.path.join(self.repo, "../gone/worktrees/w"))
        remedy = f"a person has to restore that folder or delete the file {self.dot_git}"
        self.assert_text(self.reason(), missing, said, remedy)

    def test_a_link_loop_says_to_delete_the_link(self):
        shutil.rmtree(self.dot_git)
        os.symlink(".git", self.dot_git)
        said = self.git_says()
        remedy = "a person has to delete that link and restore the repo there"
        self.assert_text(self.reason(), self.dot_git, said, remedy)
        self.assertIn(f"{self.dot_git} is a link to .git,", self.reason())

    def test_an_empty_git_folder_says_to_delete_it_and_clone_again(self):
        shutil.rmtree(self.dot_git)
        os.mkdir(self.dot_git)
        said = self.git_says()
        self.assert_text(self.reason(), self.dot_git, said, "a person has to delete it, then run git -C")

    def test_a_head_that_is_a_folder_says_what_to_write_in_its_place(self):
        head = os.path.join(self.dot_git, "HEAD")
        os.remove(head)
        os.mkdir(head)
        said = self.git_says()
        self.assert_text(self.reason(), head, said, "a person has to delete that folder and write the branch it names")

    def test_git_dir_is_named_as_an_environment_variable_to_unset(self):
        named = os.path.join(self.repo, "no-such-git-dir")
        said = self.git_says(GIT_DIR=named)
        remedy = "a person has to unset GIT_DIR or set it to the .git folder of a repo"
        self.assert_text(self.reason(GIT_DIR=named), named, said, "the GIT_DIR environment variable names")
        self.assertIn(remedy, self.reason(GIT_DIR=named))


class RemediesWork(unittest.TestCase):
    """The printed action puts the repo right; unreadable or odd names change the words only, never the decision."""

    def setUp(self):
        """A scratch folder, and git told who it is."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        patcher = mock.patch.dict(os.environ, {"GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@b",
                                                "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@b"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def git(self, folder, *args):
        """Run git in a folder and return its exit code and output."""
        result = subprocess.run(["git", "-c", "protocol.file.allow=always", "-C", folder, *args],
                                capture_output=True, text=True)
        return result.returncode, result.stdout + result.stderr

    def path(self, *names):
        """Return a path under the scratch folder."""
        return os.path.join(self.root, *names)

    def test_a_worktree_whose_main_repo_moved_is_put_right_by_git_worktree_repair(self):
        main = self.path("main")
        subprocess.run(["git", "init", "-q", main], check=True)
        self.git(main, "commit", "-q", "--allow-empty", "-m", "i")
        wt = self.path("wt")
        self.git(main, "worktree", "add", "-q", wt, "-b", "w")
        with open(os.path.join(wt, "work.txt"), "w", encoding="utf-8") as handle:
            handle.write("work")
        moved = self.path("main2")
        os.rename(main, moved)
        why = loop_gate.stuck_repo(wt)
        self.assertIn(f"git worktree repair {wt}", why)
        self.assertLess(why.index("git worktree repair"), why.index("delete the file"))  # repair first
        self.assertEqual(self.git(moved, "worktree", "repair", wt)[0], 0)
        self.assertIsNone(loop_gate.stuck_repo(wt) or None)
        self.assertEqual(self.git(wt, "status", "--short")[0], 0)
        self.assertTrue(os.path.exists(os.path.join(wt, "work.txt")))

    def test_a_submodule_whose_modules_folder_moved_is_put_right_as_the_text_says(self):
        sub, parent = self.path("sub"), self.path("par")
        for repo in (sub, parent):
            subprocess.run(["git", "init", "-q", repo], check=True)
            self.git(repo, "commit", "-q", "--allow-empty", "-m", "i")
        self.git(parent, "submodule", "add", "-q", sub, "s")
        folder = os.path.join(parent, "s")
        with open(os.path.join(folder, "work.txt"), "w", encoding="utf-8") as handle:
            handle.write("work")
        os.rename(os.path.join(parent, ".git", "modules"), os.path.join(parent, ".git", "gone"))
        why = loop_gate.stuck_repo(folder)
        self.assertIn("git submodule update --init from the repo that directly contains this folder", why)
        self.assertIn("never pushed are lost", why)
        self.assertNotIn("delete the file", why)
        aside = self.path("aside")  # the text's steps: move the files aside, update --init, move them back
        os.rename(folder, aside)
        os.mkdir(folder)
        self.assertEqual(self.git(parent, "submodule", "update", "--init")[0], 0)
        shutil.copy(os.path.join(aside, "work.txt"), folder)
        self.assertEqual(loop_gate.stuck_repo(folder), "")
        self.assertEqual(self.git(folder, "status", "--short")[0], 0)
        self.assertTrue(os.path.exists(os.path.join(folder, "work.txt")))

    def test_an_unreadable_git_folder_keeps_the_decision_and_the_generic_text(self):
        repo = self.path("r")
        subprocess.run(["git", "init", "-q", repo], check=True)
        shutil.rmtree(os.path.join(repo, ".git"))
        os.mkdir(os.path.join(repo, ".git"))
        with mock.patch("os.listdir", side_effect=PermissionError("denied")):
            why = loop_gate.stuck_repo(repo)
            self.assertIn("git cannot read the repo at", why)
            loop_gate.known.cache_clear()
            self.assertTrue(loop_gate.known(repo))

    def test_the_safe_directory_command_is_printed_inert(self):
        folder = self.path("h $(touch X); x")
        subprocess.run(["git", "init", "-q", folder], check=True)
        error = f"fatal: detected dubious ownership in repository at '{folder}'"
        with mock.patch.object(loop_paths, "run_git", return_value=(128, "", error)):
            why = loop_gate.stuck_repo(folder)
        self.assertIn("safe.directory '" + folder + "'", why)

    def test_the_empty_git_folder_steps_work(self):
        repo, origin = self.path("r"), self.path("origin")
        subprocess.run(["git", "init", "-q", "-b", "trunk", origin], check=True)
        with open(os.path.join(origin, "tracked.txt"), "w", encoding="utf-8") as handle:
            handle.write("t")
        self.git(origin, "add", "tracked.txt")
        self.git(origin, "commit", "-q", "-m", "i")
        os.makedirs(os.path.join(repo, ".git"))
        for name, text in (("work.txt", "work"), ("tracked.txt", "edited, never committed")):
            with open(os.path.join(repo, name), "w", encoding="utf-8") as handle:
                handle.write(text)
        why = loop_gate.stuck_repo(repo)
        steps = re.findall(r"git -C \S+ (?:init -b <branch>|remote add origin <url>|fetch origin|"
                           r"reset origin/<branch>|status)", why)
        self.assertEqual(len(steps), 5, why)
        os.rmdir(os.path.join(repo, ".git"))  # "delete it"
        for step in steps:  # the printed commands, with the placeholders filled in and nothing preset
            words = step.replace("<url>", origin).replace("<branch>", "trunk").split()  # git -C folder ...
            self.assertEqual(self.git(repo, *words[3:])[0], 0, step)
        self.assertEqual(loop_gate.stuck_repo(repo), "")
        self.assertEqual(self.git(repo, "status", "--short")[0], 0)
        for name, text in (("work.txt", "work"), ("tracked.txt", "edited, never committed")):
            with open(os.path.join(repo, name), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), text, name)  # the untracked file and the edit are exactly as left
        self.assertIn("tracked.txt", self.git(repo, "status", "--short")[1])
        self.assertEqual(self.git(repo, "branch", "--show-current")[1].strip(), "trunk")

    def test_a_worktree_whose_main_repo_is_gone_is_told_it_can_delete_the_file(self):
        repo = self.path("wt")
        subprocess.run(["git", "init", "-q", repo], check=True)
        shutil.rmtree(os.path.join(repo, ".git"))
        with open(os.path.join(repo, ".git"), "w", encoding="utf-8") as handle:
            handle.write(f"gitdir: {self.path('gone', '.git', 'worktrees', 'wt')}\n")
        why = loop_gate.stuck_repo(repo)
        self.assertIn("or that repo no longer exists, delete the file", why)
        self.assertIn("keeps its files without history", why)

    def test_a_worktree_whose_admin_folder_was_pruned_is_told_what_to_do_if_repair_cannot_find_it(self):
        main, wt = self.path("main"), self.path("wt")
        subprocess.run(["git", "init", "-q", main], check=True)
        self.git(main, "commit", "-q", "--allow-empty", "-m", "i")
        self.git(main, "worktree", "add", "-q", wt, "-b", "w")
        with open(os.path.join(wt, "work.txt"), "w", encoding="utf-8") as handle:
            handle.write("work")
        shutil.rmtree(os.path.join(main, ".git", "worktrees"))
        why = loop_gate.stuck_repo(wt)
        self.assertIn("if repair says it cannot find the repository", why)
        self.assertNotEqual(self.git(main, "worktree", "repair", wt)[0] or 1, 0)  # repair cannot help here
        os.remove(os.path.join(wt, ".git"))  # the text's other way out
        self.assertEqual(loop_gate.stuck_repo(wt), "")
        self.assertTrue(os.path.exists(os.path.join(wt, "work.txt")))

    def test_every_format_and_control_character_is_written_out(self):
        for char in ("\u061c", "\u00ad", "\U000e0041", "\u2029", "\u200b"):
            folder = self.path(f"a{char}b")
            subprocess.run(["git", "init", "-q", folder], check=True)
            shutil.rmtree(os.path.join(folder, ".git"))
            os.mkdir(os.path.join(folder, ".git"))
            why = loop_gate.stuck_repo(folder)
            self.assertNotIn(char, why)
            self.assertEqual(why.splitlines(), [why])

    def test_a_folder_that_needed_escaping_is_not_named_in_a_runnable_command(self):
        folder = self.path("a\nb")
        subprocess.run(["git", "init", "-q", folder], check=True)
        error = "fatal: detected dubious ownership in repository"
        with mock.patch.object(loop_paths, "run_git", return_value=(128, "", error)):
            why = loop_gate.stuck_repo(folder)
        self.assertIn("safe.directory the folder shown above", why)
        self.assertIn("a\\x0ab", why)
        shutil.rmtree(os.path.join(folder, ".git"))
        os.mkdir(os.path.join(folder, ".git"))
        self.assertIn("git -C the folder shown above init", loop_gate.stuck_repo(folder))

    def test_bidi_and_format_controls_are_written_out(self):
        folder = self.path("a\u202eb\u2066c\u200fd")
        subprocess.run(["git", "init", "-q", folder], check=True)
        shutil.rmtree(os.path.join(folder, ".git"))
        os.mkdir(os.path.join(folder, ".git"))
        why = loop_gate.stuck_repo(folder)
        for mark in ("\u202e", "\u2066", "\u200f"):
            self.assertNotIn(mark, why)
        self.assertIn("a\\u202eb\\u2066c\\u200fd", why)

    def test_a_newline_and_escape_in_a_name_or_a_pointer_stay_on_one_line(self):
        folder = self.path("a\nb\x1b[31mc")
        os.mkdir(folder)
        with open(os.path.join(folder, ".git"), "w", encoding="utf-8") as handle:
            handle.write("gitdir: ../gone\nx\x1b[0m\n")
        why = loop_gate.stuck_repo(folder)
        self.assertEqual(why.splitlines(), [why])
        self.assertNotIn("\x1b", why)
        self.assertIn("a\\x0ab\\x1b[31mc", why)
        with mock.patch.dict(os.environ, {"GIT_DIR": self.path("g\nh\x1b")}):
            why = loop_gate.stuck_repo(self.root)
        self.assertEqual(why.splitlines(), [why])
        self.assertIn("g\\x0ah\\x1b", why)


if __name__ == "__main__":
    unittest.main()
