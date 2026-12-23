"""ES-3: one command makes what the person made by hand (the project's GitHub repo, the specs repo), and `doctor`
reports what the machine needs before anything is made."""
import io
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

import helpers
from helpers import SCRIPTS, file_url, run_script
from test_onboard import MODELS, Onboard

sys.path.insert(0, SCRIPTS)
import interpreter
import onboard
import onboard_doctor
import onboard_make
import onboard_remote


class Doctor(unittest.TestCase):
    """`onboard.py doctor`: one line per check, each a pass or the one fix; nothing is made."""

    setUp, onboard, git = Onboard.setUp, Onboard.onboard, Onboard.git

    def fake_gh(self, signed_in=True, project=True):
        """Put a fake gh on PATH; it answers the sign-in and hands out one bare repo for the specs and one for the
        project. Return (the specs bare repo, the project bare repo)."""
        bares = [os.path.join(self.top, name) for name in ("specs.git", "project.git")]
        for bare in bares:
            subprocess.run(["git", "init", "-q", "--bare", bare], check=True, env={**os.environ, **self.env})
            helpers.allow_remote(bare, home=self.env["ENGINEERING_LOOP_HOME"])
        folder = os.path.join(self.top, "bin")
        os.makedirs(folder, exist_ok=True)
        helpers.answering_gh(folder, [
            ("api user", "octo" if signed_in else None), ("api repos/", None),
            ("api -X POST user/repos -f name=proj-specs", bares[0]),
            ("api -X POST user/repos -f name=proj ", bares[1])])
        self.env["PATH"] = folder + os.pathsep + os.environ["PATH"]
        return bares

    def doctor(self):
        """Run the doctor in the project folder; return (exit code, output)."""
        code, out, err = run_script("onboard.py", "doctor", cwd=self.project, env=self.env)
        return code, out + err

    def test_every_check_is_a_line_and_all_pass_on_a_ready_machine(self):
        self.fake_gh()
        code, said = self.doctor()
        self.assertEqual(code, 0, said)
        for name in ("platform", "interpreter", "git", "gh", "network", "plugin", "fetch"):
            self.assertIn(f"doctor: pass: {name}:", said)
        self.assertEqual(os.listdir(self.project), [])
        self.assertFalse(os.path.exists(os.path.join(self.top, "proj-specs")))

    def test_a_gh_that_is_not_signed_in_is_the_one_fix_line_for_it(self):
        self.fake_gh(signed_in=False)
        code, said = self.doctor()
        self.assertEqual(code, 1, said)
        self.assertIn("doctor: fix: gh: gh is not signed in", said)
        self.assertIn("gh auth login", said)

    def test_a_plugin_behind_the_marketplace_is_a_fix_line_that_does_not_stop_a_run(self):
        self.fake_gh()
        market = os.path.join(self.top, "market.json")
        with open(market, "w", encoding="utf-8") as handle:
            json.dump({"version": "99.0.0"}, handle)
        self.env["ENGINEERING_LOOP_MARKETPLACE_URL"] = file_url(market)
        code, said = self.doctor()
        self.assertEqual(code, 1, said)
        self.assertIn("doctor: fix: plugin: version", said)
        self.assertIn("/plugin menu", said)
        code, out, err = self.onboard("run", "--remote", "local", "--git-init")
        self.assertEqual(code, 0, out + err)
        self.assertIn("doctor: fix: plugin", out)

    def test_a_marketplace_that_cannot_be_read_is_skipped_not_failed(self):
        self.fake_gh()
        self.env["ENGINEERING_LOOP_MARKETPLACE_URL"] = file_url(os.path.join(self.top, "none.json"))
        code, said = self.doctor()
        self.assertEqual(code, 0, said)
        self.assertIn("doctor: skip: plugin:", said)

    def test_a_remote_the_loops_git_cannot_read_is_named_with_the_one_fix(self):
        self.fake_gh()
        self.git(self.project, "init", "-q")
        self.git(self.project, "remote", "add", "origin", os.path.join(self.top, "nowhere.git"))
        code, said = self.doctor()
        self.assertEqual(code, 1, said)
        self.assertIn("doctor: fix: fetch: the loop's own git cannot read the project's remote", said)
        self.assertIn("point origin at an https or ssh remote (`git remote set-url origin <address>`)", said)
        self.assertIn("take it off for a local run, which ends with the commits on your branch, without a pull request",
                      " ".join(said.split()))
        self.assertNotIn("--remote local", said)  # it refuses the same way, and a run with no origin cannot ship
        self.assertNotIn("gh auth setup-git", said)

    def test_a_check_of_the_machine_stops_a_run_before_anything_is_made(self):
        self.fake_gh()
        broken = [onboard_doctor.line("git", "fix", "git is not installed", onboard_doctor.ALWAYS)]
        with mock.patch.dict(os.environ, self.env), mock.patch.object(onboard_doctor, "checks", return_value=broken):
            self.assertEqual(onboard.main(["run", "--repo", self.project, "--remote", "local", "--git-init",
                                           *MODELS]), 1)
        self.assertEqual(os.listdir(self.project), [])
        self.assertFalse(os.path.exists(os.path.join(self.top, "proj-specs")))

    def test_a_github_fix_stops_only_a_run_that_uses_github(self):
        results = [onboard_doctor.line("gh", "fix", "gh is not signed in", onboard_doctor.GITHUB)]
        self.assertEqual(onboard_doctor.blocking(results, False), [])
        self.assertEqual(onboard_doctor.blocking(results, True), results)


class ProjectRepo(Doctor):
    """`--project-remote github`: the project's private repository, first commit and push, and the form of each remote."""

    def run_github(self, *extra):
        """Run the whole one-command start with both repositories on GitHub; return (code, out, err)."""
        return self.onboard("run", "--git-init", "--remote", "github", "--project-remote", "github", *extra)

    def test_an_empty_folder_gets_a_github_project_repo_a_first_commit_a_specs_repo_and_a_settings_file(self):
        specs, project = self.fake_gh()
        code, out, err = self.run_github()
        self.assertEqual(code, 0, out + err)
        self.assertIn("project repo: octo/proj (private, pushed over as given)", out)
        self.assertIn("pushed to origin over as given", out)
        self.assertEqual(self.git(project, "log", "--format=%s", "-1", "HEAD").strip(), "Initial commit")
        self.assertIn("settings and project claim", self.git(specs, "log", "--format=%s", "-1", "HEAD"))
        self.assertEqual(self.git(self.project, "remote", "get-url", "origin").strip(), project)
        code, out, _ = run_script("onboard.py", "status", cwd=self.project, env=self.env)
        self.assertEqual(code, 0, out)

    def test_a_folder_with_code_and_no_commit_pushes_its_files_with_the_first_commit(self):
        _, project = self.fake_gh()
        with open(os.path.join(self.project, "app.py"), "w", encoding="utf-8") as handle:
            handle.write("x = 1\n")
        self.git(self.project, "init", "-q")
        code, out, err = self.run_github()
        self.assertEqual(code, 0, out + err)
        self.assertIn("app.py", self.git(project, "ls-tree", "-r", "--name-only", "HEAD"))
        self.assertIn(".gitignore", self.git(project, "ls-tree", "-r", "--name-only", "HEAD"))

    def test_a_folder_with_commits_pushes_them_and_makes_no_commit_of_its_own(self):
        _, project = self.fake_gh()
        self.git(self.project, "init", "-q")
        with open(os.path.join(self.project, "a.py"), "w", encoding="utf-8") as handle:
            handle.write("x = 1\n")
        self.git(self.project, "add", "-A")
        self.git(self.project, "commit", "-q", "-m", "mine")
        code, out, err = self.run_github()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.git(project, "log", "--format=%s").strip(), "mine")

    def test_an_origin_the_folder_already_has_is_kept_and_nothing_is_made_on_github_for_it(self):
        _, project = self.fake_gh()
        self.git(self.project, "init", "-q")
        mine = os.path.join(self.top, "other", "proj.git")
        os.makedirs(os.path.dirname(mine))
        self.git(self.project, "remote", "add", "origin", mine)
        subprocess.run(["git", "init", "-q", "--bare", mine], check=True, env={**os.environ, **self.env})
        helpers.allow_remote(mine, home=self.env["ENGINEERING_LOOP_HOME"])
        code, out, err = self.run_github()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.git(self.project, "remote", "get-url", "origin").strip(), mine)
        self.assertNotIn("project repo:", out)
        self.assertEqual(self.git(project, "log", "--format=%s").strip(), "")

    def test_a_folder_holding_a_secret_file_is_refused_before_anything_is_made(self):
        self.fake_gh()
        with open(os.path.join(self.project, ".env"), "w", encoding="utf-8") as handle:
            handle.write("TOKEN=x\n")
        code, _, err = self.run_github()
        self.assertEqual(code, 1)
        self.assertIn(".env", err)
        self.assertIn(".gitignore", err)
        self.assertEqual(os.listdir(self.project), [".env"])
        self.assertFalse(os.path.exists(os.path.join(self.top, "proj-specs")))

    def test_a_secret_file_the_person_ignores_does_not_stop_it(self):
        _, project = self.fake_gh()
        with open(os.path.join(self.project, ".env"), "w", encoding="utf-8") as handle:
            handle.write("TOKEN=x\n")
        with open(os.path.join(self.project, ".gitignore"), "w", encoding="utf-8") as handle:
            handle.write(".env\n")
        code, out, err = self.run_github()
        self.assertEqual(code, 0, out + err)
        self.assertNotIn(".env", self.git(project, "ls-tree", "-r", "--name-only", "HEAD").split())

    def test_a_late_failure_removes_the_origin_and_everything_else_this_run_made(self):
        self.fake_gh()
        with mock.patch.dict(os.environ, self.env), \
                mock.patch.object(onboard_make, "settings_file", side_effect=onboard_make.StepFailed("boom")):
            code = onboard.main(["run", "--repo", self.project, "--git-init", "--remote", "github",
                                 "--project-remote", "github", *MODELS])
        self.assertEqual(code, 1)
        self.assertEqual(os.listdir(self.project), [])
        self.assertFalse(os.path.exists(os.path.join(self.top, "proj-specs")))

    def test_a_failed_push_says_the_project_is_committed_and_what_to_type(self):
        self.fake_gh()
        real = onboard_remote.loop_paths.run_git

        def failing(folder, *words):
            """Fail only the project's push."""
            if words[:1] == ("push",) and os.path.realpath(folder) == os.path.realpath(self.project):
                return 1, "", "denied"
            return real(folder, *words)
        with mock.patch.dict(os.environ, self.env), mock.patch.object(onboard_remote.loop_paths, "run_git", failing), \
                mock.patch("sys.stderr", io.StringIO()) as said:
            code = onboard.main(["run", "--repo", self.project, "--git-init", "--remote", "github",
                                 "--project-remote", "github", *MODELS])
        self.assertEqual(code, 1)
        self.assertIn("project is committed", said.getvalue())
        word = interpreter.path_word(self.project)  # as the message writes it
        self.assertIn(f"git -C {word} push -u origin HEAD", said.getvalue())
        self.assertTrue(os.path.isdir(os.path.join(self.top, "proj-specs")))
        self.assertIn("Initial commit", self.git(self.project, "log", "--format=%s"))

    def test_project_remote_github_without_a_gh_login_stops_before_anything_is_made(self):
        self.fake_gh(signed_in=False)
        code, _, err = self.onboard("run", "--git-init", "--remote", "local", "--project-remote", "github")
        self.assertEqual(code, 1)
        self.assertIn("gh is not signed in", err)
        self.assertEqual(os.listdir(self.project), [])

    def test_status_offers_the_project_repo_when_gh_is_signed_in(self):
        self.fake_gh()
        out = run_script("onboard.py", "status", cwd=self.project, env=self.env)[1]
        self.assertIn("project remote: github, a private octo/proj", out)

    def test_the_remote_form_is_https_when_the_loops_git_reads_it_else_ssh_else_none(self):
        https = "https://github.com/octo/proj.git"
        with mock.patch.object(onboard_remote, "readable", return_value=True):
            self.assertEqual(onboard_remote.form("x", https), (https, "https"))
        with mock.patch.object(onboard_remote, "readable", side_effect=lambda folder, address: address[0] == "g"):
            self.assertEqual(onboard_remote.form("x", https), ("git@github.com:octo/proj.git", "ssh"))
        with mock.patch.object(onboard_remote, "readable", return_value=False):
            self.assertEqual(onboard_remote.form("x", https), (https, None))
        self.assertEqual(onboard_remote.form("x", "/some/bare.git"), ("/some/bare.git", "as given"))



class DriverForm(unittest.TestCase):
    """The form is tested the way the driver reads it later: with the hardened git, not the person's whole config."""

    def probe(self, config):
        """Run readable() in a new repo under a HOME whose git config is `config`; return (argv, env) of the git run."""
        import tempfile
        with tempfile.TemporaryDirectory() as top:
            home, repo = os.path.join(top, "home"), os.path.join(top, "repo")
            os.makedirs(home)
            os.makedirs(repo)
            with open(os.path.join(home, ".gitconfig"), "w", encoding="utf-8") as handle:
                handle.write(config)
            subprocess.run(["git", "init", "-q", repo], check=True, env={**os.environ, "HOME": home})
            seen = {}

            def fake(argv, **kwargs):
                """Record the call; answer that the address is read."""
                seen.update(argv=list(argv), env=kwargs["env"])
                return subprocess.CompletedProcess(argv, 0, "", "")
            with mock.patch.dict(os.environ, {"HOME": home}), \
                    mock.patch.object(onboard_remote.subprocess, "run", side_effect=fake):
                self.assertTrue(onboard_remote.readable(repo, "https://github.com/octo/proj.git"))
        return seen["argv"], seen["env"]

    def test_a_helper_that_is_a_program_is_not_passed_on_so_it_is_not_what_decides_the_form(self):
        """The fresh run's cause: a path helper (a Git Credential Manager on WSL) reads https for the person, and the
        driver drops it; the probe must drop it too."""
        argv, env = self.probe("[credential]\n\thelper = /mnt/c/tools/git-credential-manager.exe\n")
        self.assertFalse([word for word in argv if "credential" in word], argv)
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], os.devnull)
        self.assertEqual(argv[-2:], ["ls-remote", "https://github.com/octo/proj.git"])

    def test_a_built_in_helper_is_passed_on_as_it_is_to_the_driver(self):
        argv, _ = self.probe("[credential]\n\thelper = store\n")
        self.assertIn("credential.helper=store", argv)

    def test_a_probe_never_asks_for_a_password(self):
        _, env = self.probe("")
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        self.assertIn("BatchMode=yes", env["GIT_SSH_COMMAND"])


if __name__ == "__main__":
    unittest.main()
