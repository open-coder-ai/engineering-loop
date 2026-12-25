"""ONBOARD-FIX-2 and LOCAL-EARLY: a rerun finishes the pushes, a failed commit unstages, status tells the truth, and a
person who chose local remotes learns at once that a project run needs remotes on both repositories."""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, allow_remote, run_script, write
from test_check6_cause import PRE, Project
from test_easy_start_intake import Folder
from test_onboard_all_or_nothing import Base

sys.path.insert(0, SCRIPTS)
import interpreter  # noqa: E402
import onboard_make  # noqa: E402
import onboard_remote  # noqa: E402
import preflight_commands  # noqa: E402
import specs_remote  # noqa: E402

BOTH = ("--git-init", "--remote", "github", "--project-remote", "github")
SKILLS = os.path.join(SCRIPTS, "..", "skills")


def skill(name):
    """Return a skill's text with its whitespace made single."""
    with open(os.path.join(SKILLS, name, "SKILL.md"), encoding="utf-8") as handle:
        return re.sub(r"\s+", " ", handle.read())


class RerunFinishesThePushes(Base):
    """H-ONB-9.1: a run that stopped at "committed, not pushed" is finished by running setup again."""

    def heads(self, bare):
        """Return the commit a bare repository's HEAD names, or "" when it has none."""
        return self.git(bare, "rev-parse", "-q", "--verify", "HEAD").strip()

    def test_a_rerun_pushes_the_specs_and_the_project_that_failed(self):
        specs, project = self.fake_gh()
        code, said = self.main(*BOTH, fail_push=[os.path.join(self.top, "proj-specs"), self.project])
        self.assertEqual(code, 1, said)
        self.assertEqual((self.heads(specs), self.heads(project)), ("", ""))
        code, said = self.main(*BOTH)
        self.assertEqual(code, 0, said)
        self.assertNotEqual(self.heads(specs), "")
        self.assertNotEqual(self.heads(project), "")
        self.assertIn("settings and project claim", self.git(specs, "log", "--format=%s", "-1", "HEAD"))

    def test_a_rerun_after_only_the_specs_push_failed_pushes_the_specs(self):
        specs, project = self.fake_gh()
        code, said = self.main(*BOTH, fail_push=[os.path.join(self.top, "proj-specs")])
        self.assertEqual((code, self.heads(specs) == "", self.heads(project) != ""), (1, True, True), said)
        code, said = self.main(*BOTH)
        self.assertEqual(code, 0, said)
        self.assertNotEqual(self.heads(specs), "")

    def test_a_rerun_whose_push_fails_again_says_the_push_to_finish(self):
        self.fake_gh()
        specs = os.path.join(self.top, "proj-specs")
        self.main(*BOTH, fail_push=[specs])
        code, said = self.main(*BOTH, fail_push=[specs])
        self.assertEqual(code, 1, said)
        self.assertIn(f"git -C {interpreter.path_word(specs)} push -u origin HEAD", said)

    def test_a_finished_setup_is_still_refused_and_changes_nothing(self):
        """The correct case: nothing waits for a push, so the rerun is the old refusal, not a second setup."""
        specs, project = self.fake_gh()
        self.assertEqual(self.main(*BOTH)[0], 0)
        before = (self.heads(specs), self.heads(project))
        code, said = self.main(*BOTH)
        self.assertEqual(code, 1, said)
        self.assertIn("already exists", said)
        self.assertEqual((self.heads(specs), self.heads(project)), before)

    def test_a_local_only_setup_has_no_push_to_finish(self):
        code, out, err = self.onboard("run", "--remote", "local", "--git-init")
        self.assertEqual(code, 0, out + err)
        code, said = self.main("--remote", "local")
        self.assertEqual(code, 1, said)
        self.assertIn("already exists", said)

    def test_the_setup_skill_says_a_rerun_finishes_the_push(self):
        text = skill("setup")
        self.assertNotIn("so do not run it again", text)
        self.assertIn("run it again with the same answers and it finishes the push", text)


class FailedCommitUnstages(Base):
    """H-ONB-9.2: a commit that fails in an existing specs clone leaves nothing staged."""

    def staged(self, specs):
        """Return the paths staged in the specs repo."""
        return self.git(specs, "diff", "--cached", "--name-only").split()

    def prepare(self):
        """Make a finished local setup, then remove its settings file as a person starting again does."""
        code, out, err = self.onboard("run", "--remote", "local", "--git-init")
        self.assertEqual(code, 0, out + err)
        specs = os.path.join(self.project, ".engineering-loop")
        os.remove(os.path.join(specs, "proj", "engineering-loop.md"))
        self.git(specs, "commit", "-q", "-am", "remove the settings file")
        return specs

    def test_a_failed_commit_leaves_no_path_staged(self):
        specs = self.prepare()
        real = onboard_make.loop_paths.run_git

        def run_git(folder, *args):
            """Fail only the commit."""
            return (1, "", "boom") if args[:1] == ("commit",) else real(folder, *args)
        with mock.patch.object(onboard_make.loop_paths, "run_git", run_git):
            code, said = self.main("--remote", "local")
        self.assertEqual(code, 1, said)
        self.assertEqual(self.staged(specs), [])

    def test_a_commit_that_works_still_commits_the_settings_file(self):
        specs = self.prepare()
        code, said = self.main("--remote", "local")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.staged(specs), [])
        self.assertIn("settings", self.git(specs, "log", "--format=%s", "-1"))


class StatusIsTrue(Base):
    """C-S-n1 and C-S-n2: status in folder mode, and a ready settings file that still has commands to find."""

    def status(self):
        """Run onboard.py status in the project folder; return (exit code, output)."""
        code, out, err = run_script("onboard.py", "status", cwd=self.project, env=self.env)
        return code, out + err

    def test_folder_mode_is_not_asked_git_init_again(self):
        specs = os.path.join(self.top, "folder-specs")
        os.mkdir(specs)
        code, out, err = run_script("loop_paths.py", "set", "--folder", self.project, "--specs-folder", specs,
                                    cwd=self.project, env=self.env)
        self.assertEqual(code, 0, out + err)
        code, said = self.status()
        self.assertEqual(code, 0, said)
        self.assertIn("folder mode", said)
        self.assertNotIn("ask once: git init", said)

    def test_a_plain_folder_is_still_asked_about_git(self):
        code, said = self.status()
        self.assertEqual(code, 1, said)
        self.assertIn("ask once: git init", said)

    def test_the_setup_skill_gives_the_exits_the_scripts_give_in_folder_mode(self):
        code, out, err = run_script("loop_paths.py", "show", cwd=self.project, env=self.env)
        with open(os.path.join(SKILLS, "setup", "references", "folder-mode-setup.md"), encoding="utf-8") as handle:
            text = re.sub(r"\s+", " ", handle.read())
        self.assertNotIn("each stop with exit 2", text)
        self.assertIn("exit 0, \"not applicable in folder mode\"", text)

    def test_a_ready_settings_file_with_every_command_to_find_says_so(self):
        code, out, err = self.onboard("run", "--remote", "local", "--git-init")
        self.assertEqual(code, 0, out + err)
        code, said = self.status()
        self.assertEqual(code, 0, said)
        self.assertIn("ready", said)
        self.assertRegex(said, r"\d+ command lines? still \[to detect\]")

    def test_check_settings_notes_the_commands_still_to_find_and_passes(self):
        self.onboard("run", "--remote", "local", "--git-init")
        settings = os.path.join(self.project, ".engineering-loop", "proj", "engineering-loop.md")
        code, out, err = run_script("check_settings.py", "check", "--file", settings)
        self.assertEqual(code, 0, out + err)
        self.assertRegex(out, r"note: \d+ command lines? still \[to detect\]")

    def test_a_settings_file_with_every_command_found_has_no_note(self):
        self.onboard("run", "--remote", "local", "--git-init")
        settings = os.path.join(self.project, ".engineering-loop", "proj", "engineering-loop.md")
        with open(settings, encoding="utf-8") as handle:
            text = handle.read().replace("[to detect]", "`true`")
        write(os.path.dirname(settings), "filled.md", text)
        code, out, err = run_script("check_settings.py", "check", "--file", os.path.join(os.path.dirname(settings),
                                                                                         "filled.md"))
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("still [to detect]", out)
        code, said = self.status()
        self.assertRegex(said, r"command lines? still \[to detect\]")  # the committed file is unchanged


class RemotesAtOnce(Project):
    """LOCAL-EARLY: one line, before intake and in preflight, that a project run needs a remote on both repositories."""

    def run_remotes(self, specs=None, repo=None):
        """Run `preflight.py remotes` in the project; return (exit code, output)."""
        args = ["remotes", "--repo", repo or self.root] + (["--specs", specs] if specs else [])
        code, out, err = run_script("preflight.py", *args, env={"ENGINEERING_LOOP_HOME": os.path.join(self.home, "h")})
        return code, out + err

    def specs_repo(self, remote=None):
        """Make a specs repo (with a remote when asked); return its folder."""
        folder = os.path.join(self.top, "specs")
        subprocess.run(["git", "init", "-q", "-b", "main", folder], check=True, capture_output=True)
        if remote:
            subprocess.run(["git", "-C", folder, "remote", "add", "origin", remote], check=True, capture_output=True)
        return folder

    def test_no_remote_on_either_says_both_in_one_line_with_the_fix(self):
        code, said = self.run_remotes(specs=self.specs_repo())
        self.assertEqual(code, 1, said)
        self.assertEqual(len(said.strip().splitlines()), 1, said)
        for part in ("a project run needs", "production repo", "specs repo", "specs_remote.py add", "https or ssh"):
            self.assertIn(part, said)

    def test_a_local_path_origin_is_named_as_one_the_loops_git_cannot_read(self):
        subprocess.run(["git", "-C", self.root, "remote", "add", "origin", self.top + "/bare.git"], check=True,
                       capture_output=True)
        code, said = self.run_remotes(specs=self.specs_repo("https://github.com/o/s.git"))
        self.assertEqual(code, 1, said)
        self.assertIn("local path", said)

    def test_a_remote_on_both_passes(self):
        subprocess.run(["git", "-C", self.root, "remote", "add", "origin", "https://github.com/o/p.git"], check=True,
                       capture_output=True)
        code, said = self.run_remotes(specs=self.specs_repo("https://github.com/o/s.git"))
        self.assertEqual(code, 0, said)
        self.assertNotIn("needs", said)

    def test_the_intake_skill_runs_it_first(self):
        text = skill("idea-to-pr")
        self.assertIn("preflight.py\" remotes", text)
        self.assertLess(text.index("preflight.py\" remotes"), text.index("1. **The idea.**"))
        with open(os.path.join(SKILLS, "idea-to-pr", "references", "repository-features.md"), encoding="utf-8") as handle:
            self.assertIn("preflight.py repo", handle.read())


class CheckAndDraftSayIt(Folder):
    """LOCAL-EARLY: preflight.py check and draft print the line before their summary when a remote is local."""

    def test_a_local_path_remote_is_said_before_the_summary(self):
        os.remove(os.path.join(self.folder, "approval.json"))
        code, out, err = self.preflight("draft", self.folder)
        lines = out.strip().splitlines()
        self.assertTrue(lines[-1].startswith("preflight: ") and "pass" in lines[-1], out + err)
        self.assertTrue(lines[-2].startswith("preflight: needs: a project run needs"), out + err)
        self.assertIn("local path", lines[-2])

    def test_a_remote_over_https_on_both_is_not_said(self):
        for repo, address in ((self.repo, "https://github.com/o/demo.git"), (self.specs, "https://github.com/o/s.git")):
            subprocess.run(["git", "-C", repo, "remote", "set-url", "origin", address], check=True,
                           capture_output=True)
        os.remove(os.path.join(self.folder, "approval.json"))
        code, out, err = self.preflight("draft", self.folder)
        self.assertNotIn("needs:", out + err)


class SpecsRemoteAddSaysWhy(unittest.TestCase):
    """LOCAL-EARLY: a local bare path is refused by name, with the reason, not as a malformed address."""

    def test_a_path_and_a_file_address_get_the_plain_reason(self):
        for address in ("/srv/git/specs.git", "../specs.git", "file:///srv/git/specs.git"):
            with self.subTest(address):
                said = specs_remote.url_problem(address)
                self.assertIn("local path", said)
                self.assertIn("https or ssh", said)

    def test_a_malformed_https_address_keeps_the_old_reason(self):
        self.assertIn("is not an https:// or ssh:// address", specs_remote.url_problem("https://x"))
        self.assertNotIn("local path", specs_remote.url_problem("https://x"))

    def test_a_good_address_is_taken(self):
        self.assertIsNone(specs_remote.url_problem("https://github.com/o/s.git"))
        self.assertIsNone(specs_remote.url_problem("git@github.com:o/s.git"))


class RepoModeAgreesWithCheckMode(Project):
    """S8: with a local-path origin the loop's git cannot read, check 6 says the same in repo mode and check mode."""

    def setUp(self):
        super().setUp()
        bare = os.path.join(self.top, "bare.git")
        subprocess.run(["git", "clone", "-q", "--bare", self.root, bare], check=True, capture_output=True)
        subprocess.run(["git", "-C", self.root, "remote", "add", "origin", bare], check=True, capture_output=True)
        self.bare = bare

    def both(self):
        """Return check 6's status in check mode and in repo mode."""
        found = []
        for repo_only in (False, True):
            ctx = {"root": self.root, "pre": PRE + "- Unit tests: `python3 -m unittest discover -s tests -q`\n",
                   "timeout": 120, "repo_only": repo_only, "gh": ["gh"]}
            found.append(preflight_commands.check_commands(ctx))
        return found

    def test_repo_mode_does_not_fail_where_check_mode_passes(self):
        check_mode, repo_mode = self.both()
        self.assertEqual(check_mode[0], "pass", check_mode)
        self.assertEqual(repo_mode[0], "pass", repo_mode)

    def test_the_compare_still_runs_when_the_origin_can_be_read(self):
        """The correct case: a readable origin that is behind HEAD still fails in repo mode."""
        allow_remote(self.bare)  # the driver's record of a local remote
        write(self.root, "more.txt", "x\n")
        for step in (["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@x.y", "commit", "-qm", "more"]):
            subprocess.run(["git", *step], cwd=self.root, check=True, capture_output=True)
        ctx = {"root": self.root, "pre": PRE + "- Unit tests: `python3 -m unittest discover -s tests -q`\n",
               "timeout": 120, "repo_only": True, "gh": ["gh"]}
        status, text = preflight_commands.check_commands(ctx)
        self.assertEqual(status, "fail", text)
        self.assertIn("not origin's", text)


if __name__ == "__main__":
    unittest.main()
