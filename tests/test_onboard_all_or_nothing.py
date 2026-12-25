"""ONBOARD-FIX: a setup that fails partway leaves everything made and pushed, or nothing, and says what is left."""
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script
import test_onboard
import test_onboard_es3

sys.path.insert(0, SCRIPTS)
import interpreter
import onboard
import onboard_make
import onboard_remote


class Base(unittest.TestCase):
    """The harness of test_onboard and test_onboard_es3, without their tests."""

    setUp, onboard, git = test_onboard.Onboard.setUp, test_onboard.Onboard.onboard, test_onboard.Onboard.git
    fake_gh = test_onboard_es3.Doctor.fake_gh

    def main(self, *words, fail_push=()):
        """Run onboard.main in this process; a push in a folder named in fail_push fails. Return (code, stderr)."""
        real = onboard_remote.loop_paths.run_git
        failing = {os.path.realpath(folder) for folder in fail_push}

        def run_git(folder, *args):
            """Fail only a push in a named folder."""
            if args[:1] == ("push",) and os.path.realpath(folder) in failing:
                return 1, "", "denied"
            return real(folder, *args)
        with mock.patch.dict(os.environ, self.env), mock.patch.object(onboard_remote.loop_paths, "run_git", run_git), \
                mock.patch("sys.stderr", io.StringIO()) as said, mock.patch("sys.stdout", io.StringIO()):
            code = onboard.main(["run", "--repo", self.project, *words, *test_onboard.MODELS])
        return code, said.getvalue()


class SpecsPushFails(Base):
    """F1 and S-I5: a failed specs push does not leave the project repository made and empty."""

    both = ("--git-init", "--remote", "github", "--project-remote", "github")

    def test_a_failed_specs_push_still_commits_and_pushes_the_project_and_names_both(self):
        specs, project = self.fake_gh()
        code, said = self.main(*self.both, fail_push=[os.path.join(self.top, "proj-specs")])
        self.assertEqual(code, 1, said)
        self.assertIn("Initial commit", self.git(self.project, "log", "--format=%s"))
        self.assertIn("Initial commit", self.git(project, "log", "--format=%s", "-1", "HEAD"))
        self.assertIn("proj-specs", said)
        self.assertIn("octo/proj", said)
        self.assertIn(f"git -C {interpreter.path_word(os.path.join(self.top, 'proj-specs'))} push -u origin HEAD", said)
        self.assertNotIn("all of it was removed", said)

    def test_when_both_pushes_fail_the_message_names_both_repositories_and_both_commands(self):
        self.fake_gh()
        code, said = self.main(*self.both, fail_push=[os.path.join(self.top, "proj-specs"), self.project])
        self.assertEqual(code, 1, said)
        self.assertIn(f"git -C {interpreter.path_word(os.path.join(self.top, 'proj-specs'))} push -u origin HEAD", said)
        self.assertIn(f"git -C {interpreter.path_word(self.project)} push -u origin HEAD", said)
        self.assertIn("octo/proj", said)
        self.assertIn("proj-specs", said)

    def test_a_project_that_was_never_asked_for_is_not_mentioned_when_the_specs_push_fails(self):
        self.fake_gh()
        code, said = self.main("--git-init", "--remote", "github", fail_push=[os.path.join(self.top, "proj-specs")])
        self.assertEqual(code, 1, said)
        self.assertNotIn("octo/proj ", said)
        self.assertNotIn(f"git -C {interpreter.path_word(self.project)} push", said)

    def test_a_setup_where_every_push_works_still_goes_through(self):
        specs, project = self.fake_gh()
        code, said = self.main(*self.both)
        self.assertEqual(code, 0, said)
        self.assertIn("Initial commit", self.git(project, "log", "--format=%s", "-1", "HEAD"))
        self.assertIn("settings and project claim", self.git(specs, "log", "--format=%s", "-1", "HEAD"))


class ExistingProjectFolder(Base):
    """F2: the settings file is taken back when the project's folder in the specs repo was already there."""

    def test_a_late_failure_takes_back_the_settings_file_and_the_next_run_goes_through(self):
        code, out, err = self.onboard("run", "--remote", "local", "--git-init")
        self.assertEqual(code, 0, out + err)
        settings = os.path.join(self.project, ".engineering-loop", "proj", "engineering-loop.md")
        os.remove(settings)  # a person starts again: the folder and its claim stay
        self.git(os.path.join(self.project, ".engineering-loop"), "commit", "-q", "-am", "remove the settings file")
        with mock.patch.object(onboard_make, "git_hooks", side_effect=onboard_make.StepFailed("boom")):
            code, said = self.main("--remote", "local", "--git-hooks", "yes")
        self.assertEqual(code, 1, said)
        self.assertIn("all of it was removed", said)
        self.assertFalse(os.path.exists(settings), "the settings file is still there")
        code, out, err = self.onboard("run", "--remote", "local")  # a new process, as a person's next run is
        self.assertEqual(code, 0, out + err)
        self.assertTrue(os.path.exists(settings))

    def test_a_settings_file_identical_to_the_committed_one_needs_no_commit(self):
        code, out, err = self.onboard("run", "--remote", "local", "--git-init")
        self.assertEqual(code, 0, out + err)
        specs = os.path.join(self.project, ".engineering-loop")
        settings = os.path.join(specs, "proj", "engineering-loop.md")
        before = self.git(specs, "rev-parse", "HEAD")
        os.remove(settings)  # removed and not committed: the rerun writes the same file
        code, out, err = self.onboard("run", "--remote", "local")
        self.assertEqual(code, 0, out + err)
        self.assertTrue(os.path.exists(settings))
        self.assertEqual(self.git(specs, "rev-parse", "HEAD"), before)
        self.assertEqual(self.git(specs, "status", "--porcelain").strip(), "")

    def test_a_commit_that_fails_shows_what_git_printed_on_stdout(self):
        plan = {"specs": self.project, "name": "proj"}
        self.git(self.project, "init", "-q")
        with open(os.path.join(self.project, "a.md"), "w", encoding="utf-8") as handle:
            handle.write("x\n")
        real = onboard_make.loop_paths.run_git

        def run_git(folder, *args):
            """Fail the commit with git's habit: the reason on stdout, nothing on stderr."""
            return (1, "nothing to commit, working tree clean", "") if args[:1] == ("commit",) else real(folder, *args)
        with mock.patch.dict(os.environ, self.env), mock.patch.object(onboard_make.loop_paths, "run_git", run_git):
            with self.assertRaises(onboard_make.StepFailed) as raised:
                onboard_make.commit(plan, {"specs": self.project}, ["a.md"])
        self.assertIn("nothing to commit", str(raised.exception))

    def test_the_folder_the_run_did_not_make_and_its_claim_stay(self):
        self.onboard("run", "--remote", "local", "--git-init")
        folder = os.path.join(self.project, ".engineering-loop", "proj")
        os.remove(os.path.join(folder, "engineering-loop.md"))
        self.git(os.path.join(self.project, ".engineering-loop"), "commit", "-q", "-am", "remove the settings file")
        before = sorted(os.listdir(folder))
        with mock.patch.object(onboard_make, "git_hooks", side_effect=onboard_make.StepFailed("boom")):
            self.main("--remote", "local", "--git-hooks", "yes")
        self.assertEqual(sorted(os.listdir(folder)), [name for name in before if name != "engineering-loop.md"])


class GitHubName(Base):
    """F3: a folder name GitHub would not take is refused before any gh call that names a repository."""

    def run_named(self, name):
        """Run setup with both repositories on GitHub in a folder called name; return (code, said, the gh calls)."""
        calls = []

        def gh(*args):
            """Answer the sign-in; record the rest and fail it."""
            calls.append(args)
            return (0, "octo", "") if args[:2] == ("api", "user") else (1, "", "no")
        self.project = os.path.join(self.top, name)
        os.mkdir(self.project)
        with mock.patch.object(onboard_remote, "gh", gh):
            code, said = self.main("--git-init", "--remote", "github", "--project-remote", "github")
        return code, said, [call for call in calls if call[:2] != ("api", "user")]

    def test_a_question_mark_and_a_space_are_refused_before_a_repository_is_asked_for(self):
        for name in ("x?", "my proj", "a#b", "x%y"):
            if os.name == "nt" and name == "x?":
                continue  # Windows cannot name a folder with a question mark: there is no such project folder to set up
            with self.subTest(name=name):
                code, said, calls = self.run_named(name)
                self.assertEqual(code, 1, said)
                self.assertEqual(calls, [], "gh was asked about a repository")
                self.assertIn(name, said)
                self.assertFalse(os.path.exists(os.path.join(self.project, ".git")))
                self.assertFalse(os.path.exists(os.path.join(self.top, name + "-specs")))

    def test_the_names_github_takes_are_accepted(self):
        for name in ("proj", "my-proj_1.x", "A.b-c", "x" * 90, "proj.github", "git", "a.git.b"):
            with self.subTest(name=name):
                self.assertIsNone(onboard_remote.name_problem(name))

    def test_the_names_it_does_not_take_are_named(self):
        for name in ("", ".", "..", "x?", "my proj", "a#b", "x%y", "a/b", "é", "x" * 101, "a\nb", "proj.git", "X.GIT", ".git"):
            with self.subTest(name=name):
                self.assertTrue(onboard_remote.name_problem(name))


class GhHelper(unittest.TestCase):
    """F4: only a credential helper for github.com, or a global one, counts as the gh helper."""

    def missing(self, config):
        """Return gh_helper_missing() for a global git config with this text."""
        folder = self.enterContext(tempfile.TemporaryDirectory())
        path = os.path.join(folder, "config")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(config)
        env = {"GIT_CONFIG_GLOBAL": path, "HOME": folder, "GIT_CONFIG_NOSYSTEM": "1"}
        with mock.patch.dict(os.environ, env):
            return onboard_remote.gh_helper_missing()

    HELPER = "!gh auth git-credential"

    def test_a_helper_for_another_host_is_not_the_github_helper(self):
        self.assertTrue(self.missing(f'[credential "https://ghe.example.com"]\n\thelper = {self.HELPER}\n'))

    def test_a_helper_for_a_host_that_only_ends_like_github_is_not_the_github_helper(self):
        self.assertTrue(self.missing(f'[credential "https://notgithub.com"]\n\thelper = {self.HELPER}\n'))
        self.assertTrue(self.missing(f'[credential "https://github.com.evil.example"]\n\thelper = {self.HELPER}\n'))

    def test_no_helper_is_missing(self):
        self.assertTrue(self.missing("[user]\n\tname = x\n"))

    def test_a_helper_for_github_com_counts(self):
        self.assertFalse(self.missing(f'[credential "https://github.com"]\n\thelper = {self.HELPER}\n'))

    def test_a_global_helper_counts(self):
        self.assertFalse(self.missing(f"[credential]\n\thelper = {self.HELPER}\n"))

    def test_a_helper_that_is_not_gh_still_does_not_count(self):
        self.assertTrue(self.missing('[credential "https://github.com"]\n\thelper = store\n'))


class IdentityFailure(Base):
    """S-I4: the fix after an identity failure is one a person can take once the clone is gone."""

    def no_identity(self):
        """Point git's global config at nothing."""
        empty = os.path.join(self.top, "empty")
        os.mkdir(empty)
        self.config = os.path.join(empty, ".gitconfig")  # git reads the account's global file here
        self.env.update(GIT_CONFIG_GLOBAL=self.config, HOME=empty, USERPROFILE=empty)

    def test_the_message_does_not_send_a_person_to_a_clone_the_run_removed(self):
        self.no_identity()
        code, _, said = self.onboard("run", "--remote", "local", "--git-init")
        self.assertEqual(code, 1, said)
        self.assertFalse(os.path.exists(os.path.join(self.project, ".engineering-loop")))
        self.assertNotIn("in that clone", said)
        self.assertIn("git config --global user.name", said)
        self.assertIn("git config --global user.email", said)

    def test_the_rerun_after_the_fix_the_message_names_goes_through(self):
        self.no_identity()
        self.assertEqual(self.onboard("run", "--remote", "local", "--git-init")[0], 1)
        with open(self.config, "w", encoding="utf-8") as handle:
            handle.write("[user]\n\tname = Test Person\n\temail = person@example.com\n")
        code, out, err = self.onboard("run", "--remote", "local", "--git-init")
        self.assertEqual(code, 0, out + err)
        self.assertTrue(os.path.isdir(os.path.join(self.project, ".engineering-loop", ".git")))

    def test_a_specs_clone_the_person_already_has_stays_and_its_own_fix_still_works(self):
        self.no_identity()
        specs = os.path.join(self.top, "mine-specs")
        os.mkdir(specs)
        self.git(specs, "init", "-q")
        code, _, said = self.onboard("run", "--specs", specs, "--remote", "local", "--git-init")
        self.assertEqual(code, 1, said)
        self.assertTrue(os.path.isdir(os.path.join(specs, ".git")))
        self.assertIn(specs, said)
        with open(self.config, "w", encoding="utf-8") as handle:
            handle.write("[user]\n\tname = Test Person\n\temail = person@example.com\n")
        code, out, err = self.onboard("run", "--specs", specs, "--remote", "local", "--git-init")
        self.assertEqual(code, 0, out + err)


class StatusWithAFolderInTheWay(Base):
    """S-I6: `status` can take the fix it names."""

    def test_a_non_git_specs_folder_in_the_way_is_stopped_with_a_fix_status_can_take(self):
        folder = os.path.join(self.top, "proj-specs")
        os.mkdir(folder)
        with open(os.path.join(folder, "notes.txt"), "w", encoding="utf-8") as handle:
            handle.write("mine\n")
        os.mkdir(os.path.join(self.project, ".engineering-loop"))
        open(os.path.join(self.project, ".engineering-loop", "theirs"), "w", encoding="utf-8").close()
        code, out, err = run_script("onboard.py", "status", cwd=self.project, env=self.env)
        self.assertEqual(code, 2, out + err)
        self.assertIn("--specs", err)
        other = os.path.join(self.top, "elsewhere-specs")
        code, out, err = run_script("onboard.py", "status", "--specs", other, cwd=self.project, env=self.env)
        self.assertEqual(code, 1, out + err)
        self.assertIn(other, out)

    def test_status_without_a_folder_in_the_way_is_as_before(self):
        code, out, err = run_script("onboard.py", "status", cwd=self.project, env=self.env)
        self.assertEqual(code, 1, out + err)
        self.assertIn(os.path.join("proj", ".engineering-loop"), out)


if __name__ == "__main__":
    unittest.main()
