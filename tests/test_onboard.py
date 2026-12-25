"""F-EL-ONBOARD: setup runs in one step and is all-or-nothing; each failing step leaves nothing behind."""
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import helpers
from helpers import SCRIPTS, file_url, run_script

import sys
sys.path.insert(0, SCRIPTS)
import onboard
import onboard_make
import onboard_remote
import loop_paths

MODELS = ["--model-explore", "small-x", "--model-write", "mid-y", "--model-review", "big-z", "--model-lead", "big-w"]


class Onboard(unittest.TestCase):
    """onboard.py on a fresh folder, as a new user's first start meets it."""

    def setUp(self):
        """Make a parent folder, a loop home and a git config that names a person."""
        self.top = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.top, True)
        os.mkdir(os.path.join(self.top, "home"))
        config = os.path.join(self.top, "home", ".gitconfig")
        with open(config, "w", encoding="utf-8") as handle:
            handle.write("[user]\n\tname = Test Person\n\temail = person@example.com\n")
        self.env = {"ENGINEERING_LOOP_HOME": os.path.join(self.top, "loop-home"), "GIT_CONFIG_GLOBAL": config,
                    "HOME": os.path.join(self.top, "home"), "USERPROFILE": os.path.join(self.top, "home"),
                    "ENGINEERING_LOOP_MARKETPLACE_URL": file_url(os.path.join(SCRIPTS, "..", ".claude-plugin", "plugin.json"))}  # the doctor reads no network in a test
        helpers.fake_gh(self, self.env)  # a gh with nobody signed in; a test that needs more puts its own first
        self.project = os.path.join(self.top, "proj")
        os.mkdir(self.project)

    def onboard(self, *args, models=True):
        """Run onboard.py in the project folder; return (exit code, output, error)."""
        return run_script("onboard.py", *args, *(MODELS if models else []), cwd=self.project, env=self.env)

    def git(self, folder, *args):
        """Run git in a folder with this test's environment; return its output."""
        env = {**os.environ, **self.env}
        return subprocess.run(["git", "-C", folder, *args], capture_output=True, text=True, env=env, check=False).stdout

    def test_status_of_a_fresh_folder_lists_what_a_run_makes_and_asks_once(self):
        code, out, _ = run_script("onboard.py", "status", cwd=self.project, env=self.env)
        self.assertEqual(code, 1, out)
        self.assertIn("setup needed", out)
        self.assertIn(os.path.join("proj", ".engineering-loop"), out)
        self.assertIn("ask together, once", out)
        self.assertIn("80 agent runs, a cap of 5000000 tokens)", out)  # what `run --first-run` writes
        self.assertNotIn("no token limit", out)
        self.assertEqual(os.listdir(self.project), [])

    def test_an_empty_folder_gets_a_repo_a_specs_repo_inside_a_complete_settings_file_and_a_first_commit(self):
        code, out, err = self.onboard("run", "--remote", "local", "--git-init")
        self.assertEqual(code, 0, out + err)
        specs = os.path.join(self.project, ".engineering-loop")
        settings = os.path.join(specs, "proj", "engineering-loop.md")
        self.assertTrue(os.path.isdir(os.path.join(self.project, ".git")))
        self.assertIn("settings and project claim", self.git(specs, "log", "--format=%s"))
        self.assertEqual(self.git(specs, "status", "--porcelain").strip(), "")
        code, out, err = run_script("check_settings.py", "check", "--file", settings, env=self.env)
        self.assertEqual(code, 0, out + err)
        with open(settings, encoding="utf-8") as handle:
            self.assertIn("explore [small-x] · write [mid-y] · review [big-z] · lead [big-w]", handle.read())
        code, out, _ = run_script("onboard.py", "status", cwd=self.project, env=self.env)
        self.assertEqual(code, 0, out)

    def test_a_repo_with_no_commit_and_a_repo_with_code_both_work_and_keep_their_own_files(self):
        self.git(self.project, "init", "-q")
        with open(os.path.join(self.project, "pyproject.toml"), "w", encoding="utf-8") as handle:
            handle.write("[project]\nname = \"p\"\n")
        code, out, err = self.onboard("run", "--remote", "local")
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(self.project, ".gitignore"), encoding="utf-8") as handle:
            self.assertIn("__pycache__/", handle.read())
        self.assertEqual(self.git(self.project, "log", "--format=%s").strip(), "")
        helpers.rmtree(os.path.join(self.project, ".engineering-loop"))
        helpers.rmtree(os.path.join(self.top, "loop-home"))
        self.git(self.project, "add", "-A")
        self.git(self.project, "commit", "-q", "-m", "first")
        code, out, err = self.onboard("run", "--remote", "local")
        self.assertEqual(code, 0, out + err)

    def test_a_folder_that_is_not_a_repo_is_not_made_one_unasked(self):
        code, _, err = self.onboard("run", "--remote", "local")
        self.assertEqual(code, 1)
        self.assertIn("--git-init", err)
        self.assertFalse(os.path.exists(os.path.join(self.project, ".git")))
        self.assertFalse(os.path.exists(os.path.join(self.project, ".engineering-loop")))

    def test_a_missing_model_stops_before_anything_is_made(self):
        code, _, err = run_script("onboard.py", "run", "--git-init", "--model-explore", "small-x", "--model-write",
                                  "mid-y", "--model-review", "inherit", cwd=self.project, env=self.env)
        self.assertEqual(code, 1)
        self.assertIn("review, lead", err)
        self.assertFalse(os.path.exists(os.path.join(self.project, ".git")))

    def test_an_identity_failure_removes_everything_the_run_made(self):
        empty = os.path.join(self.top, "empty")
        os.mkdir(empty)
        self.env.update(GIT_CONFIG_GLOBAL=os.path.join(empty, "none"), HOME=empty, USERPROFILE=empty)
        code, _, err = self.onboard("run", "--remote", "local", "--git-init")
        self.assertEqual(code, 1)
        self.assertIn("git identity: REFUSED", err)
        self.assertEqual(sorted(os.listdir(self.top)), sorted(["empty", "home", "proj"]))
        self.assertEqual(os.listdir(self.project), [])

    def test_a_failure_leaves_a_project_gitignore_and_saved_links_as_they_were(self):
        self.git(self.project, "init", "-q")
        ignore = os.path.join(self.project, ".gitignore")
        with open(ignore, "w", encoding="utf-8") as handle:
            handle.write("mine/\n")
        with open(os.path.join(self.project, "a.py"), "w", encoding="utf-8") as handle:
            handle.write("x = 1\n")
        with mock.patch.dict(os.environ, self.env), mock.patch.object(onboard_make, "settings_file",
                                                                      side_effect=onboard_make.StepFailed("boom")):
            self.assertEqual(onboard.main(["run", "--repo", self.project, "--remote", "local", *MODELS]), 1)
        with open(ignore, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "mine/\n")
        self.assertFalse(os.path.exists(os.path.join(self.project, ".engineering-loop")))
        self.assertFalse(os.path.exists(os.path.join(self.top, "loop-home", "repos.json")))

    def test_each_late_step_that_fails_takes_back_every_earlier_one(self):
        for step in ("identity", "settings_file", "commit", "git_hooks"):
            with self.subTest(step=step):
                shutil.rmtree(self.project)
                os.mkdir(self.project)
                helpers.rmtree(os.path.join(self.project, ".engineering-loop"))
                with mock.patch.dict(os.environ, self.env), \
                        mock.patch.object(onboard_make, step, side_effect=onboard_make.StepFailed("boom")):
                    code = onboard.main(["run", "--repo", self.project, "--remote", "local", "--git-init", "--git-hooks", "yes", *MODELS])
                self.assertEqual(code, 1)
                self.assertEqual(os.listdir(self.project), [])
                self.assertFalse(os.path.exists(os.path.join(self.project, ".engineering-loop")))
                self.assertFalse(os.path.exists(os.path.join(self.top, "loop-home", "repos.json")))

    def test_in_an_existing_specs_repo_a_failure_removes_only_the_project_folder_made(self):
        specs = os.path.join(self.top, "mine-specs")
        os.mkdir(specs)
        self.git(specs, "init", "-q")
        with open(os.path.join(specs, "keep.md"), "w", encoding="utf-8") as handle:
            handle.write("keep\n")
        self.git(self.project, "init", "-q")
        with mock.patch.dict(os.environ, self.env), \
                mock.patch.object(onboard_make, "commit", side_effect=onboard_make.StepFailed("boom")):
            code = onboard.main(["run", "--repo", self.project, "--specs", specs, *MODELS])
        self.assertEqual(code, 1)
        self.assertEqual(sorted(os.listdir(specs)), [".git", "keep.md"])

    def test_a_foreign_git_hook_fails_the_run_and_is_left_alone(self):
        self.git(self.project, "init", "-q")
        hook = os.path.join(self.project, ".git", "hooks", "pre-push")
        with open(hook, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\nexit 0\n")
        code, _, err = self.onboard("run", "--remote", "local", "--git-hooks", "yes")
        self.assertEqual(code, 1, err)
        self.assertIn("--git-hooks no", err)
        with open(hook, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "#!/bin/sh\nexit 0\n")
        self.assertFalse(os.path.exists(os.path.join(self.project, ".engineering-loop")))

    def test_git_hooks_yes_installs_them_and_they_stay_when_the_run_works(self):
        code, out, err = self.onboard("run", "--remote", "local", "--git-init", "--git-hooks", "yes")
        self.assertEqual(code, 0, out + err)
        self.assertTrue(os.path.exists(os.path.join(self.project, ".git", "hooks", "pre-push")))

    def test_an_existing_settings_file_is_never_overwritten(self):
        self.assertEqual(self.onboard("run", "--remote", "local", "--git-init")[0], 0)
        settings = os.path.join(self.project, ".engineering-loop", "proj", "engineering-loop.md")
        with open(settings, "a", encoding="utf-8") as handle:
            handle.write("- Mine: kept\n")
        code, _, err = self.onboard("run", "--remote", "local")
        self.assertEqual(code, 1)
        self.assertIn("already exists", err)
        with open(settings, encoding="utf-8") as handle:
            self.assertIn("- Mine: kept", handle.read())

    def test_a_specs_folder_inside_the_project_or_not_empty_is_refused_before_anything_is_made(self):
        self.git(self.project, "init", "-q")
        code, _, err = self.onboard("run", "--remote", "local", "--specs", os.path.join(self.project, "specs"))
        self.assertEqual(code, 1)
        self.assertIn("inside the project folder", err)
        full = os.path.join(self.top, "full")
        os.mkdir(full)
        open(os.path.join(full, "x"), "w", encoding="utf-8").close()
        code, _, err = self.onboard("run", "--remote", "local", "--specs", full)
        self.assertEqual(code, 1)
        self.assertIn("not a git repository", err)


class Remote(Onboard):
    """Where the specs go is never defaulted; GitHub (through a fake gh) and an existing clone's remote both work."""

    def fake_gh(self, signed_in=True):
        """Put a fake gh on PATH that answers the three calls onboarding makes; return the bare repo it hands out."""
        bare = os.path.join(self.top, "remote.git")
        subprocess.run(["git", "init", "-q", "--bare", bare], check=True, env={**os.environ, **self.env})
        helpers.allow_remote(bare, home=self.env["ENGINEERING_LOOP_HOME"])
        folder = os.path.join(self.top, "bin")
        os.makedirs(folder, exist_ok=True)
        helpers.answering_gh(folder, [("api user", "octo" if signed_in else None), ("api repos/", None),
                                      ("api -X POST user/repos", bare)])
        self.env["PATH"] = folder + os.pathsep + os.environ["PATH"]
        return bare

    def test_no_answer_about_where_the_specs_go_puts_them_inside_the_project(self):
        code, out, err = run_script("onboard.py", "run", "--git-init", *MODELS, cwd=self.project, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.assertIn("specs remote: none", out)
        self.assertTrue(os.path.isdir(os.path.join(self.project, ".engineering-loop", ".git")))
        self.assertEqual(self.git(self.project, "status", "--porcelain", "--untracked-files=all").strip(), "")
        self.assertFalse(os.path.exists(os.path.join(self.top, "proj-specs")))

    def test_remote_github_makes_the_repo_pushes_the_settings_and_says_so(self):
        bare = self.fake_gh()
        code, out, err = self.onboard("run", "--git-init", "--remote", "github")
        self.assertEqual(code, 0, out + err)
        self.assertIn("pushed to origin", out)
        self.assertIn("settings and project claim", self.git(bare, "log", "--format=%s", "-1", "HEAD"))

    def test_remote_github_without_a_gh_login_stops_before_anything_is_made(self):
        self.fake_gh(signed_in=False)
        code, _, err = self.onboard("run", "--git-init", "--remote", "github")
        self.assertEqual(code, 1)
        self.assertIn("gh is not signed in", err)
        self.assertEqual(os.listdir(self.project), [])

    def test_status_recommends_github_when_gh_is_signed_in_and_says_why_not_otherwise(self):
        self.fake_gh()
        out = run_script("onboard.py", "status", cwd=self.project, env=self.env)[1]
        self.assertIn("octo/proj-specs", out)
        self.fake_gh(signed_in=False)
        out = run_script("onboard.py", "status", cwd=self.project, env=self.env)[1]
        self.assertIn("gh is not signed in", out)
        self.assertIn("the notes stay on this machine", out)

    def test_a_clone_whose_remote_cannot_be_read_stops_with_the_one_fix_and_leaves_the_clone_alone(self):
        specs = os.path.join(self.top, "mine")
        os.mkdir(specs)
        self.git(specs, "init", "-q")
        self.git(specs, "remote", "add", "origin", os.path.join(self.top, "nowhere.git"))
        self.git(self.project, "init", "-q")
        code, _, err = self.onboard("run", "--specs", specs)
        self.assertEqual(code, 1)
        self.assertIn("--remote local", err)  # ES-8 F-2: a path remote's fix is the offline choice, or ssh
        self.assertIn("ssh", err)
        self.assertNotIn("gh auth setup-git", err)
        self.assertEqual(sorted(os.listdir(specs)), [".git"])


class Platform(unittest.TestCase):
    """The platform check runs first and names WSL, before anything is created."""

    def test_where_the_snapshot_cannot_run_nothing_is_made_and_one_line_names_wsl(self):
        top = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, top, True)
        with mock.patch.object(onboard.loop_paths_notice, "need_dir_fd", side_effect=loop_paths.NotSet("no")):
            for command in (["status", "--repo", top], ["run", "--repo", top, "--git-init", *MODELS]):
                self.assertEqual(onboard.main(command), 2)
        self.assertEqual(os.listdir(top), [])
        self.assertIn("wsl", onboard.WSL)

    def test_the_stop_is_off_where_the_snapshot_runs(self):
        self.assertIsNone(onboard.platform_stop() if os.name != "nt" else None)


class GhLookup(unittest.TestCase):
    """F-EL-WINGATE: onboarding runs the gh that PATH finds, so a gh installed as a .cmd launcher is found on Windows."""

    def test_the_program_path_finds_is_the_one_run(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        launcher = helpers.answering_gh(folder, [("api user", "octo")])
        with mock.patch.object(onboard_remote.interpreter, "tool", return_value=launcher):
            self.assertEqual(onboard_remote.gh("api", "user"), (0, "octo", ""))
            self.assertEqual(onboard_remote.gh("api", "other")[0], 1)

    def test_no_gh_on_path_is_still_exit_127_never_a_crash(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        with mock.patch.dict(os.environ, {"PATH": folder}):
            self.assertEqual(onboard_remote.gh("api", "user"), (127, "", "gh did not answer"))


if __name__ == "__main__":
    unittest.main()
