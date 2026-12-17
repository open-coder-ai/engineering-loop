"""Tests for loop_paths.py: where a production repo's specs live."""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, SYMLINKS, RepoCase, run_script, write, allow_remote

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import loop_paths_below as below  # noqa: E402

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402


class LoopPaths(RepoCase):
    """A production repo, a specs repo outside it, and the person's own settings folder."""

    def setUp(self):
        """Create the specs repo and an empty settings folder."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {"ENGINEERING_LOOP_HOME": home.name, "ENGINEERING_LOOP_SPECS": ""}

    def paths(self, *args, env=None):
        """Run loop_paths.py for the production repo."""
        return run_script("loop_paths.py", *args, "--repo", self.repo, env={**self.env, **(env or {})})

    def shown(self, out):
        """Return the printed lines as a dict."""
        return dict(line.split(": ", 1) for line in out.splitlines())

    def test_nothing_set_is_reported_and_not_guessed(self):
        code, _, err = self.paths("show")
        self.assertEqual(code, 2)
        self.assertIn("no specs repo is set", err)

    def test_set_then_show_files_specs_under_the_project_name(self):
        self.assertEqual(self.paths("set", "--specs", self.specs)[0], 0)
        code, out, _ = self.paths("show")
        self.assertEqual(code, 0)
        shown = self.shown(out)
        self.assertEqual(shown["project folder"], self.project)
        self.assertEqual(shown["settings file"], os.path.join(self.project, "engineering-loop.md"))
        self.assertEqual(shown["next spec number"], "001")

    def test_project_is_named_after_the_origin_remote(self):
        self.git("remote", "add", "origin", "git@github.com:Some-Owner/Billing-Api.git")
        self.paths("set", "--specs", self.specs)
        self.assertEqual(self.shown(self.paths("show")[1])["project"], "billing-api")

    def test_a_repo_set_before_it_had_a_remote_keeps_its_folder_when_one_is_added(self):
        self.paths("set", "--specs", self.specs)
        write(self.project, "001-export/spec.md", "x\n")
        write(self.project, "engineering-loop.md", f"- Production repo: {self.repo}\n")
        self.git("remote", "add", "origin", "git@github.com:Some-Owner/Billing-Api.git")
        code, out, err = self.paths("show")
        self.assertEqual(code, 0, err)
        shown = self.shown(out)
        self.assertEqual(shown["project folder"], self.project)
        self.assertEqual(shown["production key"], "github.com/some-owner/billing-api")
        self.assertEqual(shown["specs so far"], "1")

    def test_setting_again_after_a_remote_is_added_keeps_the_name_and_one_entry(self):
        self.paths("set", "--specs", self.specs)
        self.git("remote", "add", "origin", "git@github.com:Some-Owner/Billing-Api.git")
        self.assertEqual(self.paths("set", "--specs", self.specs)[0], 0)
        self.assertEqual(self.shown(self.paths("show")[1])["project folder"], self.project)
        with open(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "repos.json"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().count('"root"'), 1)

    def test_a_repo_never_set_resolves_from_the_default_as_before(self):
        self.paths("set", "--specs", self.specs, "--default")
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        self.git("init", "-q", repo=other.name)
        self.git("remote", "add", "origin", "https://github.com/o/reports.git", repo=other.name)
        code, out, _ = run_script("loop_paths.py", "show", "--repo", other.name, env=self.env)
        self.assertEqual(code, 0)
        self.assertEqual(self.shown(out)["project"], "reports")

    def test_a_name_can_be_chosen(self):
        self.paths("set", "--specs", self.specs, "--name", "billing")
        self.assertEqual(self.shown(self.paths("show")[1])["project folder"], os.path.join(self.specs, "billing"))

    NO_IDENTITY = {"GIT_CONFIG_NOSYSTEM": "1"}  # the account's config is a temporary HOME's .gitconfig (git in a specs
    # repo takes no GIT_CONFIG_* from the environment), with user.useConfigOnly so that nothing is guessed

    def check_identity(self, production=None, specs=None, global_config="", env=None):
        """Set the specs repo, give each clone the repo config given, and run the identity check with no guessing."""
        self.paths("set", "--specs", self.specs)
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        write(home.name, ".gitconfig", "[user]\n\tuseConfigOnly = true\n"
              + global_config.replace("__REPO__", self.repo.replace("\\", "/")).replace("__SPECS__", self.specs.replace("\\", "/")))
        for folder, keys in ((self.repo, production or {}), (self.specs, specs or {})):
            for key, value in keys.items():
                subprocess.run(["git", "-C", folder, "config", key, value], check=True)
        return self.paths("identity", env={**self.NO_IDENTITY, "HOME": home.name, "XDG_CONFIG_HOME": home.name,
                                                  "GIT_CONFIG_GLOBAL": os.path.join(home.name, ".gitconfig"),
                                                  **(env or {})})

    BOTH = {"user.name": "A", "user.email": "a@example.com"}

    def test_identity_passes_when_both_clones_have_a_name_and_an_email(self):
        code, out, _ = self.check_identity(self.BOTH, self.BOTH)
        self.assertEqual(code, 0, out)
        self.assertIn("git identity: pass", out)

    def test_identity_refuses_when_the_production_clone_has_no_email_and_names_the_clone(self):
        code, out, _ = self.check_identity({"user.name": "A"}, self.BOTH)
        self.assertEqual(code, 1, out)
        self.assertIn("production clone", out)
        self.assertIn("git config user.email", out)
        self.assertNotIn("specs clone", out)

    def test_identity_refuses_when_the_specs_clone_has_none(self):
        code, out, _ = self.check_identity(self.BOTH, {})
        self.assertEqual(code, 1, out)
        self.assertIn("specs clone", out)

    def test_identity_accepts_one_set_in_the_global_config(self):
        code, out, _ = self.check_identity(global_config="[user]\n\tname = G\n\temail = g@example.com\n")
        self.assertEqual(code, 0, out)

    def test_identity_accepts_one_set_by_an_includeif_for_each_clone(self):
        write(os.path.dirname(self.repo), "included-config", "[user]\n\tname = I\n\temail = i@example.com\n")
        include = os.path.join(os.path.dirname(self.repo), "included-config").replace("\\", "/")  # \ escapes in config
        config = "".join(f'[includeIf "gitdir:__{name}__/"]\n\tpath = {include}\n' for name in ("REPO", "SPECS"))
        code, out, _ = self.check_identity(global_config=config)
        self.assertEqual(code, 0, out)

    def test_identity_accepts_one_set_by_the_git_author_and_committer_variables(self):
        env = {"GIT_AUTHOR_NAME": "E", "GIT_AUTHOR_EMAIL": "e@example.com", "GIT_COMMITTER_NAME": "E",
               "GIT_COMMITTER_EMAIL": "e@example.com"}
        code, out, _ = self.check_identity(env=env)
        self.assertEqual(code, 0, out)

    def test_identity_refuses_an_author_with_no_committer(self):
        env = {"GIT_AUTHOR_NAME": "E", "GIT_AUTHOR_EMAIL": "e@example.com"}
        code, out, _ = self.check_identity(env=env)
        self.assertEqual(code, 1, out)
        self.assertIn("committer", out)

    def test_next_spec_number_follows_the_highest(self):
        self.paths("set", "--specs", self.specs)
        write(self.project, "001-export/spec.md", "x\n")
        write(self.project, "007-import/spec.md", "x\n")
        shown = self.shown(self.paths("show")[1])
        self.assertEqual((shown["specs so far"], shown["next spec number"]), ("2", "008"))

    def test_the_flag_and_the_environment_win_over_what_is_saved(self):
        self.paths("set", "--specs", self.specs)
        other, _ = self.specs_repo()
        self.assertIn(other, self.shown(self.paths("show", env={"ENGINEERING_LOOP_SPECS": other})[1])["specs repo"])
        self.assertIn("(--specs)", self.shown(self.paths("show", "--specs", other)[1])["specs repo"])

    def test_a_saved_default_serves_a_repo_with_none_of_its_own(self):
        self.paths("set", "--specs", self.specs, "--default")
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        self.git("init", "-q", repo=other.name)
        code, out, _ = run_script("loop_paths.py", "show", "--repo", other.name, env=self.env)
        self.assertEqual(code, 0)
        self.assertIn("saved default", out)

    def test_a_specs_repo_inside_the_production_repo_is_refused(self):
        inside = os.path.join(self.repo, "specs")
        self.git("init", "-q", inside)
        code, _, err = self.paths("set", "--specs", inside)
        self.assertEqual(code, 2)
        self.assertIn("outside the production repo", err)
        self.assertEqual(self.paths("show", "--specs", inside)[0], 2)

    def test_the_loops_own_folder_and_its_record_folder_are_refused_as_a_specs_repo(self):
        """A repo with no project has no folder claim to stop it, and a specs repo there would hold the records."""
        home = os.path.realpath(self.env["ENGINEERING_LOOP_HOME"])
        records = os.path.join(home, "project-run")
        os.makedirs(os.path.join(records, "old"))
        for folder in (home, records, os.path.join(records, "old")):
            self.git("init", "-q", folder)
            code, _, err = self.paths("set", "--specs", folder)
            self.assertEqual(code, 2, folder)
            self.assertIn("loop's own folder", err)
            self.assertFalse(os.path.exists(os.path.join(home, "repos.json")), "nothing was saved")
            code, _, err = self.paths("show", "--specs", folder)
            self.assertEqual(code, 2, folder)
            self.assertIn("driver records", err)
            self.assertEqual(self.paths("show", env={"ENGINEERING_LOOP_SPECS": folder})[0], 2)

    def test_a_folder_beside_the_records_is_still_a_specs_repo(self):
        home = os.path.realpath(self.env["ENGINEERING_LOOP_HOME"])
        beside = os.path.join(home, "specs")
        self.git("init", "-q", beside)
        self.assertEqual(self.paths("set", "--specs", beside)[0], 0)

    def test_a_folder_that_is_not_a_repository_is_refused_unless_init_is_asked(self):
        folder = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "specs")
        self.assertEqual(self.paths("set", "--specs", folder)[0], 2)
        self.assertEqual(self.paths("set", "--specs", folder, "--init")[0], 0)
        self.assertTrue(os.path.isdir(os.path.join(folder, ".git")))

    def other_repo(self, origin):
        """Create a second production repo whose folder has this one's name, with the given origin."""
        parent = tempfile.TemporaryDirectory()
        self.addCleanup(parent.cleanup)
        other = os.path.join(os.path.realpath(parent.name), os.path.basename(self.repo))
        os.mkdir(other)
        self.git("init", "-q", "-b", "main", repo=other)
        self.git("remote", "add", "origin", origin, repo=other)
        return other

    def test_show_prints_the_production_key(self):
        self.git("remote", "add", "origin", "https://github.com/Some-Owner/Billing-Api.git")
        self.paths("set", "--specs", self.specs)
        self.assertEqual(self.shown(self.paths("show")[1])["production key"], "github.com/some-owner/billing-api")

    def test_two_repos_with_one_name_do_not_share_a_folder(self):
        name = os.path.basename(self.repo)
        self.git("remote", "add", "origin", f"git@github.com:first/{name}.git")
        self.paths("set", "--specs", self.specs)
        key = self.shown(self.paths("show")[1])["production key"]
        write(self.project, "engineering-loop.md", f"- Production repo: {key}\n- Default branch: [main]\n")
        self.assertEqual(self.paths("show")[0], 0)
        other = self.other_repo(f"git@github.com:second/{name}.git")
        code, _, err = run_script("loop_paths.py", "show", "--specs", self.specs, "--repo", other, env=self.env)
        self.assertEqual(code, 2)
        self.assertIn(f"belongs to the production repo {key}", err)
        self.assertIn("--name", err)
        run_script("loop_paths.py", "set", "--specs", self.specs, "--name", "second", "--repo", other, env=self.env)
        code, out, _ = run_script("loop_paths.py", "show", "--repo", other, env=self.env)
        self.assertEqual(code, 0)
        self.assertEqual(self.shown(out)["project folder"], os.path.join(self.specs, "second"))

    def test_a_settings_file_naming_owner_and_name_only_is_this_repo(self):
        self.git("remote", "add", "origin", "git@github.com:first/billing.git")
        self.paths("set", "--specs", self.specs)
        write(os.path.join(self.specs, "billing"), "engineering-loop.md", "- Production repo: first/billing\n")
        self.assertEqual(self.paths("show")[0], 0)

    def test_the_template_placeholder_or_no_line_is_not_a_conflict(self):
        self.paths("set", "--specs", self.specs)
        write(self.project, "engineering-loop.md", "- Production repo: [owner/name, or its folder]\n")
        self.assertEqual(self.paths("show")[0], 0)
        write(self.project, "engineering-loop.md", "- Default branch: [main]\n")
        self.assertEqual(self.paths("show")[0], 0)
        write(self.project, "engineering-loop.md", "- Production repo: the billing service\n")
        self.assertEqual(self.paths("show")[0], 0)

    def test_two_spec_folders_with_one_number_fail_naming_both(self):
        self.paths("set", "--specs", self.specs)
        write(self.project, "003-export/spec.md", "x\n")
        write(self.project, "003-import/spec.md", "x\n")
        code, _, err = self.paths("show")
        self.assertEqual(code, 2)
        self.assertIn("003-export and 003-import", err)

    def reserve(self, slug, repo=None, env=None):
        """Reserve a spec number and return (exit code, printed lines as a dict, error text)."""
        code, out, err = run_script("loop_paths.py", "reserve", "--slug", slug, "--repo", repo or self.repo,
                                    env={**self.env, **(env or {})})
        return code, self.shown(out), err

    def identity(self, repo):
        """Give a repo the git identity a commit needs."""
        self.git("config", "user.name", "Test", repo=repo)
        self.git("config", "user.email", "test@example.com", repo=repo)

    def test_reserve_twice_in_a_local_specs_repo_gives_001_and_002_and_commits_only_its_file(self):
        self.paths("set", "--specs", self.specs)
        self.identity(self.specs)
        write(self.project, "notes.md", "not part of a reservation\n")
        code, first, err = self.reserve("csv-export")
        self.assertEqual(code, 0, err)
        code, second, err = self.reserve("csv-import")
        self.assertEqual(code, 0, err)
        self.assertEqual((first["spec number"], second["spec number"]), ("001", "002"))
        self.assertEqual(first["branch"], "loop/001-csv-export")
        self.assertEqual(first["spec folder"], os.path.join(self.project, "001-csv-export"))
        with open(os.path.join(first["spec folder"], "claim"), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        self.assertEqual(lines[0], f"Reserved: production repo {self.repo}, branch loop/001-csv-export")
        self.assertRegex(lines[1], r"^Reservation: [0-9a-f]{32}$")
        project = os.path.basename(self.project)
        self.assertEqual(self.git("log", "-2", "--format=%s", repo=self.specs).splitlines(),
                         [f"chore(loop): {project} 002: reserved", f"chore(loop): {project} 001: reserved"])
        self.assertEqual(self.git("status", "--porcelain", repo=self.specs), f"?? {project}/notes.md")
        self.assertEqual(self.git("show", "--format=", "--name-only", "HEAD~1", repo=self.specs).splitlines(),
                         [".gitignore", f"{project}/.production-key", f"{project}/001-csv-export/claim"])

    def remote_and_clone(self):
        """Give the specs repo a bare remote and return a second clone of it, both able to commit."""
        remote = tempfile.TemporaryDirectory()
        self.addCleanup(remote.cleanup)
        self.git("init", "-q", "--bare", "-b", "main", repo=remote.name)
        allow_remote(remote.name, self.env["ENGINEERING_LOOP_HOME"])
        self.git("remote", "add", "origin", remote.name, repo=self.specs)
        self.git("push", "-q", "-u", "origin", "main", repo=self.specs)
        clone = tempfile.TemporaryDirectory()
        self.addCleanup(clone.cleanup)
        self.git("clone", "-q", remote.name, clone.name, repo=self.specs)
        for repo in (self.specs, clone.name):
            self.identity(repo)
        return remote.name, os.path.realpath(clone.name)

    def test_two_clones_reserving_the_same_slug_get_different_numbers(self):
        remote, clone = self.remote_and_clone()
        self.paths("set", "--specs", self.specs)
        code, theirs, err = self.reserve("same", env={"ENGINEERING_LOOP_SPECS": clone})
        self.assertEqual(code, 0, err)
        code, mine, err = self.reserve("same")
        self.assertEqual(code, 0, err)
        self.assertEqual((theirs["spec number"], mine["spec number"]), ("001", "002"))
        project = os.path.basename(self.project)
        pushed = self.git("ls-tree", "-r", "--name-only", "main", repo=remote).splitlines()
        self.assertIn(f"{project}/001-same/claim", pushed)
        self.assertIn(f"{project}/002-same/claim", pushed)
        tokens = [self.git("show", f"main:{project}/{name}/claim", repo=remote).splitlines()[1]
                  for name in ("001-same", "002-same")]
        self.assertNotEqual(tokens[0], tokens[1])
        with open(os.path.join(self.project, "001-same", "claim"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().splitlines()[1], tokens[0])

    def test_reserves_run_at_the_same_time_all_succeed_with_different_numbers(self):
        self.paths("set", "--specs", self.specs)
        self.identity(self.specs)
        command = [sys.executable, os.path.join(SCRIPTS, "loop_paths.py"), "reserve", "--repo", self.repo, "--slug"]
        runs = [subprocess.Popen([*command, f"task-{n}"], env={**os.environ, **self.env}, text=True,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE) for n in range(8)]
        results = [(run.communicate(), run.returncode) for run in runs]
        self.assertEqual([code for _, code in results], [0] * 8, [err for (_, err), _ in results])
        numbers = sorted(self.shown(out)["spec number"] for (out, _), _ in results)
        self.assertEqual(numbers, [f"{n:03d}" for n in range(1, 9)])
        self.assertEqual(self.git("status", "--porcelain", repo=self.specs), "")
        self.assertEqual(len([name for name in os.listdir(self.project) if name[:3].isdigit()]), 8)

    def key_of(self, url):
        """Return the production key `show` prints for an origin URL."""
        self.git("remote", "set-url", "origin", url)
        self.paths("set", "--specs", self.specs)
        return self.shown(self.paths("show")[1])["production key"]

    def test_an_at_sign_in_the_query_or_fragment_of_an_origin_without_userinfo_leaves_no_secret_in_the_key(self):
        self.git("remote", "add", "origin", "https://github.com/o/r")
        self.identity(self.specs)
        for url in ("https://github.com/o/r?token=SE@CRET", "https://github.com/o/r#frag@x",
                    "https://u:p@github.com/o/r?a=b@c", "https://github.com/o/r.git?token=SE@CRET#a@b",
                    "https://user:pa/ss@github.com/o/r", "https://u:p?x/y@github.com/o/r",
                    "https://u:p#x/y@github.com/o/r", "https://u:pa/ss?q@github.com/o/r"):
            with self.subTest(url=url):
                key = self.key_of(url)
                self.assertEqual(key, "github.com/o/r")
                for secret in ("cret", "frag", "token", "pa/ss", "user", "u:p", "x/y", "ss", "q@"):
                    self.assertNotIn(secret, key)

    def test_an_origin_that_reads_two_ways_or_none_has_no_key_so_the_local_path_is_used(self):
        sys.path.insert(0, SCRIPTS)
        self.addCleanup(sys.path.remove, SCRIPTS)
        import loop_paths
        for url in ("https://h/o/r?t=SE@CR/ET", "https://u:1?x/y@h/o/r", "https://@@"):
            with self.subTest(url=url):
                self.assertIsNone(loop_paths.origin_key(url))
        for url, key in (("https://X-Access-Token:abc@GitHub.com/O/R.git/", "github.com/o/r"), ("file:///srv/git/r.git", "srv/git/r"),
                         ("/srv/git/r", "srv/git/r"), ("ssh://git@h:22/o/r", "h:22/o/r"), ("git@h:o/r.git", "h/o/r")):
            with self.subTest(url=url):
                self.assertEqual(loop_paths.origin_key(url), key)

    def test_ssh_and_scp_origins_keep_their_keys(self):
        self.git("remote", "add", "origin", "https://github.com/o/r")
        self.identity(self.specs)
        for url, key in (("ssh://git@github.com:22/o/r", "github.com:22/o/r"),
                         ("git@github.com:o/r.git", "github.com/o/r")):
            with self.subTest(url=url):
                self.assertEqual(self.key_of(url), key)

    def test_no_form_of_origin_url_puts_a_credential_in_the_key_or_a_committed_file(self):
        self.git("remote", "add", "origin", "https://github.com/o/r")
        self.identity(self.specs)
        for url in ("https://user:s3cr3tpass@github.com/o/r.git", "https://x-access-token:ghp_s3cr3tpass@github.com/o/r",
                    "gcrypt::https://user:s3cr3tpass@github.com/o/r", "hg::https://user:s3cr3tpass@github.com/o/r",
                    "persistent-https://user:s3cr3tpass@github.com/o/r.git", "git+ssh://user:s3cr3tpass@github.com/o/r",
                    "user:s3cr3tpass@github.com:o/r.git", "https://github.com/o/r.git?token=s3cr3tpass",
                    "https://user:s3cr3t@pass@github.com/o/r", "https://user:s3cr3t#pass@github.com/o/r",
                    "https://user:s3cr3t?pass@github.com/o/r", "https://user:s3?cr#3t@github.com/o/r?x=1#y"):
            with self.subTest(url=url):
                self.git("remote", "set-url", "origin", url)
                self.paths("set", "--specs", self.specs)
                shown = self.shown(self.paths("show")[1])
                self.assertEqual(shown["production key"], "github.com/o/r")
                code, _, err = self.reserve("run")
                self.assertEqual(code, 0, err)
        with open(os.path.join(self.specs, "r", ".production-key"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "github.com/o/r\n")
        self.assertNotIn("s3cr3t", self.git("log", "-p", "--all", repo=self.specs))

    def test_reserve_stages_a_production_key_that_set_left_untracked(self):
        self.git("remote", "add", "origin", "git@github.com:alice/keyed.git")
        write(self.specs, "keyed/001-export/spec.md", "x\n")
        self.paths("set", "--specs", self.specs)
        self.identity(self.specs)
        self.assertTrue(os.path.exists(os.path.join(self.specs, "keyed", ".production-key")))
        self.assertEqual(self.reserve("first")[0], 0)
        self.assertIn("keyed/.production-key", self.git("ls-files", repo=self.specs))
        self.assertEqual(self.git("status", "--porcelain", "--", "keyed/.production-key", repo=self.specs), "")

    def test_a_project_folder_is_claimed_on_first_use_whatever_the_settings_file_says(self):
        name = os.path.basename(self.repo)
        self.git("remote", "add", "origin", f"git@github.com:alice/{name}.git")
        self.paths("set", "--specs", self.specs)
        self.identity(self.specs)
        self.assertEqual(self.reserve("first")[0], 0)
        with open(os.path.join(self.project, ".production-key"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), f"github.com/alice/{name}\n")
        other = self.other_repo(f"git@github.com:bob/{name}.git")
        code, _, err = run_script("loop_paths.py", "reserve", "--slug", "second", "--specs", self.specs,
                                  "--repo", other, env=self.env)
        self.assertEqual(code, 2)
        self.assertIn(f"belongs to the production repo github.com/alice/{name}", err)
        self.assertEqual([entry for entry in os.listdir(self.project) if entry[:3].isdigit()], ["001-first"])
        write(self.project, "engineering-loop.md", f"- Production repo: github.com/bob/{name}\n")
        self.assertEqual(run_script("loop_paths.py", "show", "--specs", self.specs, "--repo", other, env=self.env)[0], 2)

    def test_a_claim_cut_before_the_rename_leaves_no_key_and_the_rightful_repo_is_not_refused(self):
        paths = {"folder": self.project, "key": "github.com/example-owner/example-production"}
        with mock.patch("os.replace", side_effect=SystemExit("killed between write and rename")):
            with self.assertRaises(SystemExit):
                loop_paths.claim_folder(paths)
        self.assertFalse(os.path.exists(os.path.join(self.project, ".production-key")))
        self.assertIsNone(loop_paths.folder_claim(self.project))
        self.assertEqual(self.paths("set", "--specs", self.specs)[0], 0)
        self.assertEqual(self.paths("show")[0], 0)

    def test_a_claim_is_written_whole_by_one_rename(self):
        paths = {"folder": self.project, "key": "github.com/example-owner/example-production"}
        self.assertEqual(loop_paths.claim_folder(paths), os.path.join(self.project, ".production-key"))
        self.assertEqual(loop_paths.folder_claim(self.project), paths["key"])
        self.assertEqual(sorted(entry for entry in os.listdir(self.project) if entry.endswith(".tmp")), [])

    def test_a_truncated_key_is_refused_in_one_line_and_never_taken_as_an_owner(self):
        whole = "github.com/example-owner/example-production\n"
        for cut in (7, 36, len(whole) - 1):
            with self.subTest(cut=cut):
                os.makedirs(self.project, exist_ok=True)
                with open(os.path.join(self.project, ".production-key"), "w", encoding="utf-8", newline="") as handle:
                    handle.write(whole[:cut])
                self.paths("set", "--specs", self.specs)
                with self.assertRaises(loop_paths.NotSet):
                    loop_paths.folder_claim(self.project)
                code, out, err = self.paths("show")
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(len(err.strip().splitlines()), 1)
                self.assertIn("cut short", err)

    def test_an_empty_key_file_still_reads_as_unclaimed(self):
        write(self.project, ".production-key", "")
        self.assertIsNone(loop_paths.folder_claim(self.project))

    def test_set_claims_a_folder_that_already_exists_and_a_remote_added_later_keeps_it(self):
        write(self.project, "001-export/spec.md", "x\n")
        self.paths("set", "--specs", self.specs)
        with open(os.path.join(self.project, ".production-key"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), self.repo + "\n")
        self.git("remote", "add", "origin", "git@github.com:some-owner/renamed.git")
        code, out, err = self.paths("show")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.shown(out)["project folder"], self.project)

    def test_reserve_against_a_remote_where_another_clone_took_the_number_takes_the_next_and_both_are_pushed(self):
        remote, clone = self.remote_and_clone()
        self.paths("set", "--specs", self.specs)
        other = {"ENGINEERING_LOOP_SPECS": clone}
        code, theirs, err = self.reserve("import", env=other)
        self.assertEqual(code, 0, err)
        code, mine, err = self.reserve("export")
        self.assertEqual(code, 0, err)
        self.assertEqual((theirs["spec number"], mine["spec number"]), ("001", "002"))
        self.assertEqual(mine["branch"], "loop/002-export")
        project = os.path.basename(self.project)
        pushed = self.git("ls-tree", "-r", "--name-only", "main", repo=remote).splitlines()
        self.assertIn(f"{project}/001-import/claim", pushed)
        self.assertIn(f"{project}/002-export/claim", pushed)
        self.assertNotIn(f"{project}/001-export/claim", pushed)
        self.assertFalse(os.path.exists(os.path.join(self.project, "001-export")))

    def test_working_files_are_ignored_by_the_specs_repo_and_never_committed_by_a_reservation(self):
        self.paths("set", "--specs", self.specs)
        self.identity(self.specs)
        self.assertEqual(self.reserve("csv-export")[0], 0)
        self.assertEqual(self.reserve("csv-import")[0], 0)
        with open(os.path.join(self.specs, ".gitignore"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().splitlines().count(".run/"), 1)
        write(self.project, "001-csv-export/.run/progress.md", "local only\n")
        self.git("add", "-A", repo=self.specs)
        self.assertNotIn(".run", self.git("diff", "--cached", "--name-only", repo=self.specs))
        self.assertEqual(self.git("status", "--porcelain", "--ignored", repo=self.specs).count("!! "), 1)

    def test_reserve_keeps_what_the_specs_gitignore_already_holds_and_adds_the_line_once(self):
        write(self.specs, ".gitignore", "*.log")
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "ignore", repo=self.specs)
        self.paths("set", "--specs", self.specs)
        self.identity(self.specs)
        for slug in ("one", "two"):
            self.assertEqual(self.reserve(slug)[0], 0)
        with open(os.path.join(self.specs, ".gitignore"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "*.log\n.run/\n")
        self.assertEqual(self.git("status", "--porcelain", repo=self.specs), "")

    def test_set_init_writes_the_gitignore_line_and_a_second_set_leaves_it_alone(self):
        fresh = tempfile.TemporaryDirectory()
        self.addCleanup(fresh.cleanup)
        folder = os.path.join(os.path.realpath(fresh.name), "specs")
        self.assertEqual(self.paths("set", "--specs", folder, "--init")[0], 0)
        self.assertEqual(self.paths("set", "--specs", folder, "--init")[0], 0)
        with open(os.path.join(folder, ".gitignore"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), ".run/\n")

    def test_the_reservation_token_is_in_the_committed_claim_and_a_local_progress_file_is_not_needed(self):
        self.paths("set", "--specs", self.specs)
        self.identity(self.specs)
        code, first, err = self.reserve("csv-export")
        self.assertEqual(code, 0, err)
        self.assertFalse(os.path.exists(os.path.join(first["spec folder"], ".run")))
        self.assertIn("Reservation: ", self.git("show", f"HEAD:{os.path.basename(self.project)}/001-csv-export/claim",
                                                repo=self.specs))

    def test_a_local_run_folder_moves_with_a_renumbered_reservation_and_is_never_pushed(self):
        remote, clone = self.remote_and_clone()
        self.paths("set", "--specs", self.specs)
        self.assertEqual(self.reserve("same", env={"ENGINEERING_LOOP_SPECS": clone})[0], 0)
        write(self.project, "001-same/.run/progress.md", "mine, local\n")
        code, mine, err = self.reserve("same")
        self.assertEqual(code, 0, err)
        self.assertEqual(mine["spec number"], "002")
        project = os.path.basename(self.project)
        self.assertNotIn(".run", self.git("ls-tree", "-r", "--name-only", "main", repo=remote))
        self.assertTrue(project)

    def test_rmtree_removes_a_tree_with_read_only_files_and_folders(self):
        sys.path.insert(0, SCRIPTS)
        import loop_paths
        folder = tempfile.mkdtemp()
        write(folder, "objects/11/0e62", "x\n")
        os.chmod(os.path.join(folder, "objects/11/0e62"), 0o444)
        os.chmod(os.path.join(folder, "objects/11"), 0o555)
        loop_paths.rmtree(folder)
        self.assertFalse(os.path.exists(folder))

    def busy_tree(self):
        """A folder, and a shutil.rmtree stand-in that reports its file as busy to the retry, as a refilling writer does."""
        sys.path.insert(0, SCRIPTS)
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        write(folder, "busy", "x\n")

        def refuse(_path):
            raise OSError("busy")

        def fake(path, **handlers):
            (handlers.get("onexc") or handlers["onerror"])(refuse, os.path.join(path, "busy"), OSError("busy"))
        return folder, fake

    def test_rmtree_waits_no_more_once_its_time_is_up(self):
        import loop_paths
        folder, fake = self.busy_tree()
        began = time.monotonic()
        with mock.patch.object(loop_paths.shutil, "rmtree", fake):
            loop_paths.rmtree(folder, ignore_errors=True, until=time.monotonic() - 1)
        self.assertLess(time.monotonic() - began, loop_paths.RETRY_WAIT)

    def test_rmtree_with_no_time_limit_still_retries_a_busy_file_and_then_raises(self):
        import loop_paths
        folder, fake = self.busy_tree()
        slept = []
        with mock.patch.object(loop_paths.shutil, "rmtree", fake), mock.patch.object(loop_paths.time, "sleep", slept.append):
            with self.assertRaises(OSError):
                loop_paths.rmtree(folder)
        self.assertEqual(slept, [loop_paths.RETRY_WAIT] * (loop_paths.RETRIES - 1))

    def test_remove_private_holds_its_own_bound_when_every_removal_is_busy(self):
        import loop_paths
        folder, fake = self.busy_tree()
        began = time.monotonic()
        with mock.patch.object(loop_paths.shutil, "rmtree", fake), mock.patch.object(loop_paths, "REMOVE_SECONDS", 0.5):
            with mock.patch.object(sys, "stderr", io.StringIO()) as seen:
                loop_paths.remove_private(folder)
        self.assertLess(time.monotonic() - began, 0.5 + loop_paths.RETRY_WAIT)
        self.assertIn(folder, seen.getvalue())

    def test_repos_json_is_written_whole_and_leaves_no_temporary_file(self):
        self.paths("set", "--specs", self.specs)
        names = os.listdir(self.env["ENGINEERING_LOOP_HOME"])
        self.assertEqual(names, ["repos.json"])

    def test_a_bad_slug_is_refused(self):
        self.paths("set", "--specs", self.specs)
        for slug in ("CSV Export", "export_", "export-", "a/b"):
            code, _, err = self.reserve(slug)
            self.assertEqual(code, 2, slug)
            self.assertIn("lowercase letters, digits and hyphens", err)
        self.assertFalse(os.path.exists(self.project))

    def test_reserve_with_no_specs_repo_set_is_an_error(self):
        self.assertEqual(self.reserve("export")[0], 2)

    def test_a_commit_that_fails_is_reported_and_not_passed_over(self):
        self.paths("set", "--specs", self.specs)
        code, _, err = self.reserve("export", env={"GIT_AUTHOR_NAME": "", "GIT_AUTHOR_EMAIL": "t@example.com",
                                                    "GIT_COMMITTER_NAME": "", "GIT_COMMITTER_EMAIL": "t@example.com"})
        self.assertEqual(code, 2)  # an empty identity fails the commit: no hook can, and the config is not the place
        self.assertIn("could not commit the reservation", err)
        self.assertIn("empty ident name", err)
        self.assertEqual([entry for entry in os.listdir(self.project) if entry[:3].isdigit()], [])
        self.assertNotIn("001-export", self.git("status", "--porcelain", repo=self.specs))


class Layout2Names(RepoCase):
    """Layout 2 in loop_paths: the marker, the name grammar, the folders, the run key and the approved content."""

    def setUp(self):
        """A project folder in a temporary specs repo."""
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = os.path.join(os.path.realpath(folder.name), "demo")
        self.paths = {"project": "demo", "folder": self.folder, "specs": os.path.dirname(self.folder)}

    def test_the_marker_makes_layout_2_and_legacy_folders_make_layout_1(self):
        self.assertIsNone(loop_paths.layout_of(self.folder))
        os.makedirs(self.folder)
        self.assertIsNone(loop_paths.layout_of(self.folder))
        write(self.folder, ".layout", "specs-layout: 2\n")
        self.assertEqual(loop_paths.layout_of(self.folder), 2)
        for legacy in ("project", "003-csv-export"):
            other = os.path.join(os.path.dirname(self.folder), legacy.split("-")[0])
            os.makedirs(os.path.join(other, legacy))
            self.assertEqual(loop_paths.layout_of(other), 1, legacy)

    def test_a_marker_with_other_words_or_beside_legacy_folders_is_refused_not_guessed(self):
        os.makedirs(os.path.join(self.folder, "001-old"))
        self.assertEqual(loop_paths.layout_of(self.folder), 1)
        write(self.folder, ".layout", "specs-layout: 2\n")
        with self.assertRaises(loop_paths.NotSet) as mixed:
            loop_paths.layout_of(self.folder)
        self.assertIn("mixed", str(mixed.exception))
        for text in ("", "specs-layout: 3\n", "yes"):
            other = os.path.join(os.path.dirname(self.folder), "other")
            write(other, ".layout", text)
            with self.assertRaises(loop_paths.NotSet):
                loop_paths.layout_of(other)

    def test_locate_reports_the_layout_and_layout_1_still_resolves(self):
        specs, project = self.specs_repo()
        env = {"ENGINEERING_LOOP_HOME": tempfile.mkdtemp(), "ENGINEERING_LOOP_SPECS": ""}
        self.addCleanup(shutil.rmtree, env["ENGINEERING_LOOP_HOME"], True)
        with mock.patch.dict(os.environ, env):
            self.assertIsNone(loop_paths.locate(self.repo, specs)["layout"])
            write(project, "001-old/spec.md", "x\n")
            self.assertEqual(loop_paths.locate(self.repo, specs)["layout"], 1)
            self.assertEqual(loop_paths.resolve(self.repo, specs)["folder"], project)

    def test_feature_names_take_the_slug_grammar_of_3_to_48_characters(self):
        for good in ("csv-export", "abc", "a1b", "003-csv-export", "x" * 48, "bug-12"):
            self.assertTrue(loop_paths.FEATURE_NAME.match(good), good)
        for bad in ("ab", "x" * 49, "-abc", "abc-", "a--b", "Abc", "a_b", "a b", "a.b", "a/b", "é-ab", "abc\n", ""):
            self.assertFalse(loop_paths.FEATURE_NAME.match(bad), repr(bad))

    def test_the_feature_branch_is_loop_slash_a_feature_name_and_yields_the_name(self):
        for name in ("csv-export", "003-csv-export", "abc"):
            self.assertEqual(loop_paths.FEATURE_BRANCH.match(f"loop/{name}").group(1), name)
        for bad in ("loop/", "loop/.x", "loop/-x", "loop/a/b", "loop/abc\n", "feature/abc", "loop/ABC",
                    "refs/heads/loop/abc"):
            self.assertIsNone(loop_paths.FEATURE_BRANCH.match(bad), repr(bad))

    def test_the_branch_takes_every_legacy_branch_the_old_slug_took_whatever_its_length(self):
        long_legacy = "loop/003-" + "-".join(["segment"] * 12)
        self.assertGreater(len(long_legacy), 60)
        self.assertEqual(loop_paths.FEATURE_BRANCH.match(long_legacy).group(1), long_legacy[5:])
        self.assertIsNone(loop_paths.FEATURE_NAME.match(long_legacy[5:]))  # the cap is for new names only

    def test_a_split_named_like_a_layout_1_spec_folder_is_not_a_valid_split_name(self):
        for bad in ("2025-h1", "003-old", "1-x"):
            self.assertFalse(loop_paths.valid_split_name(bad), bad)
        for good in ("release-1", "h1-2025", "r2025"):
            self.assertTrue(loop_paths.valid_split_name(good), good)

    def test_a_folder_holding_split_md_is_never_a_layout_1_spec_folder(self):
        write(self.folder, ".layout", "specs-layout: 2\n")
        write(self.folder, "2025-h1/split.md", "kind: project\n")
        self.assertEqual(loop_paths.layout_of(self.folder), 2)
        os.remove(os.path.join(self.folder, ".layout"))
        self.assertIsNone(loop_paths.layout_of(self.folder))
        write(self.folder, "003-old/spec.md", "x\n")
        self.assertEqual(loop_paths.layout_of(self.folder), 1)

    def test_split_names_and_reserved_names(self):
        for good in ("release-1", "r", "x" * 40, "bugs-2027-01"):
            self.assertTrue(loop_paths.SPLIT_NAME.match(good), good)
        for bad in ("x" * 41, "", "Release", "a--b", "a_b"):
            self.assertFalse(loop_paths.SPLIT_NAME.match(bad), bad)
        for name in ("checks", "design", "ref", "project", "features", "shared", "repair-1", "repair-x", "con", "prn",
                     "aux", "nul", "com1", "com9", "lpt1", "lpt9"):
            self.assertTrue(loop_paths.reserved_name(name), name)
        for name in ("release-1", "com10", "repairs", "console"):
            self.assertFalse(loop_paths.reserved_name(name), name)

    def lay(self):
        """Make two splits, one with two features, and a stray folder, a dot folder and a symlink."""
        for split in ("release-1", "release-2"):
            write(self.folder, f"{split}/split.md", "kind: project\n")
        write(self.folder, "release-1/csv-export/feature.md", "x\n")
        write(self.folder, "release-1/dark-mode/feature.md", "x\n")
        write(self.folder, "release-2/bug-fix/feature.md", "x\n")
        write(self.folder, "release-1/notes/readme.md", "x\n")
        write(self.folder, "notes/split.md.txt", "x\n")
        write(self.folder, ".hidden/split.md", "x\n")

    def test_splits_and_features_are_found_by_their_marker_files(self):
        self.lay()
        self.assertEqual(sorted(loop_paths.split_dirs(self.paths)), ["release-1", "release-2"])
        found = loop_paths.feature_dirs(self.paths)
        self.assertEqual([(name, split) for name, split, _ in found],
                         [("csv-export", "release-1"), ("dark-mode", "release-1"), ("bug-fix", "release-2")])
        self.assertEqual(loop_paths.feature_dir(self.paths, "bug-fix"), os.path.join(self.folder, "release-2", "bug-fix"))
        self.assertIsNone(loop_paths.feature_dir(self.paths, "nothing"))
        self.assertIsNone(loop_paths.feature_dir(self.paths, "notes"))

    @unittest.skipIf(os.name == "nt", "symlinks need rights on Windows")
    def test_a_symlinked_folder_is_not_a_split_or_a_feature(self):
        self.lay()
        os.symlink(os.path.join(self.folder, "release-1"), os.path.join(self.folder, "linked"))
        os.symlink(os.path.join(self.folder, "release-1", "csv-export"), os.path.join(self.folder, "release-2", "ln-it"))
        self.assertEqual(sorted(loop_paths.split_dirs(self.paths)), ["release-1", "release-2"])
        self.assertNotIn("ln-it", [name for name, _, _ in loop_paths.feature_dirs(self.paths)])

    def test_one_name_in_two_splits_raises_ambiguous_naming_both_folders(self):
        self.lay()
        write(self.folder, "release-2/csv-export/feature.md", "x\n")
        with self.assertRaises(loop_paths.Ambiguous) as caught:
            loop_paths.feature_dir(self.paths, "csv-export")
        self.assertIsInstance(caught.exception, loop_paths.NotSet)
        for split in ("release-1", "release-2"):
            self.assertIn(os.path.join(self.folder, split, "csv-export"), str(caught.exception))
        self.assertEqual(loop_paths.feature_dir(self.paths, "dark-mode"),
                         os.path.join(self.folder, "release-1", "dark-mode"))

    def test_the_name_in_ambiguous_is_escaped_apart_from_the_folders(self):
        """A hostile duplicate name is escaped in the message even when the folders print clean."""
        for form in ("\x1b[2J", "\x07", "\x85", "\u202e", "\u200b", "\nforged: keep one"):
            name = f"x{form}y"
            found = [(name, "a", "/plain/a"), (name, "b", "/plain/b")]
            with mock.patch.object(loop_paths, "feature_dirs", return_value=found):
                with self.assertRaises(loop_paths.Ambiguous) as caught:
                    loop_paths.feature_dir(self.paths, name)
            text = str(caught.exception)
            self.assertNotIn(form, text, repr(form))
            self.assertNotIn("\n", text, repr(form))
            self.assertIn("/plain/a, /plain/b", text)

    def test_the_split_kind_is_read_from_split_md(self):
        write(self.folder, "a/split.md", "kind: single\n")
        write(self.folder, "b/split.md", "kind: project  \n")
        write(self.folder, "c/split.md", "kind: other\n")
        self.assertEqual(loop_paths.split_kind(os.path.join(self.folder, "a")), "single")
        self.assertEqual(loop_paths.split_kind(os.path.join(self.folder, "b")), "project")
        for bad in ("c", "missing"):
            with self.assertRaises(loop_paths.NotSet):
                loop_paths.split_kind(os.path.join(self.folder, bad))

    def test_the_run_key_is_the_project_the_split_and_a_tag_of_the_split_folder(self):
        key = loop_paths.run_key(self.paths, "release-1")
        tag = hashlib.sha256(os.path.join(self.folder, "release-1").encode("utf-8")).hexdigest()[:10]
        self.assertEqual(key, f"demo-release-1-{tag}")
        self.assertEqual(key, loop_paths.run_key(self.paths, "release-1"))
        self.assertNotEqual(key, loop_paths.run_key(self.paths, "release-2"))
        other = {**self.paths, "folder": os.path.join(os.path.dirname(self.folder), "elsewhere", "demo")}
        self.assertNotEqual(key, loop_paths.run_key(other, "release-1"))
        for bad in ("", "../x", "Release", "a/b"):
            with self.assertRaises(loop_paths.NotSet):
                loop_paths.run_key(self.paths, bad)

    def approval(self, files, **more):
        """Write an approval.json and return its path."""
        return write(self.folder, "approval.json", json.dumps({"files": files, **more}))

    def test_approved_content_is_the_files_map_and_not_who_or_when(self):
        files = {"brief.md": "a" * 64, "rules.md": "b" * 64}
        first = loop_paths.approved_content(self.approval(files, by="x", at="1"))
        self.assertRegex(first, r"^[0-9a-f]{64}$")
        self.assertEqual(first, loop_paths.approved_content(self.approval(files, by="y", at="2", note="z")))
        self.assertEqual(first, loop_paths.approved_content(self.approval(dict(reversed(list(files.items()))))))
        self.assertNotEqual(first, loop_paths.approved_content(self.approval({**files, "rules.md": "c" * 64})))
        self.assertNotEqual(first, loop_paths.approved_content(self.approval({**files, "extra.md": "c" * 64})))
        canonical = json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf-8")
        self.assertEqual(first, hashlib.sha256(canonical).hexdigest())

    def test_approved_content_is_none_when_there_is_no_file_and_refuses_a_malformed_one(self):
        self.assertIsNone(loop_paths.approved_content(os.path.join(self.folder, "approval.json")))
        os.makedirs(self.folder, exist_ok=True)
        for text in ("{", "[]", "{}", '{"files": []}', '{"files": {"a": "short"}}', '{"files": {"a": 5}}', "null"):
            path = write(self.folder, "approval.json", text)
            with self.assertRaises(loop_paths.NotSet, msg=text):
                loop_paths.approved_content(path)

    def test_the_layout_1_names_are_unchanged(self):
        self.assertTrue(loop_paths.ITEM_ID.match("W012") and loop_paths.ITEM_ID.match("R001"))
        self.assertFalse(loop_paths.ITEM_ID.match("csv-export"))
        self.assertEqual(loop_paths.SPEC_FOLDER.match("003-csv-export").group(1), "003")
        self.assertIsNone(loop_paths.SPEC_FOLDER.match("csv-export"))
        for name in ("reserve", "numbered", "spec_folders", "spec_dir", "claim", "renumber", "read_item", "item_of"):
            self.assertTrue(callable(getattr(loop_paths, name)), name)


class SharedIndexAndSparse(RepoCase):
    """The snapshot carries the shared index of a split index and lets a sparse-checkout setting through, and nothing
    else of the git folder or of config.worktree gets through."""

    def setUp(self):
        """Make a specs repo with a few tracked files and name it (and an empty loop home) in the environment."""
        super().setUp()
        self.specs, _ = self.specs_repo()
        os.makedirs(os.path.join(self.specs, "sub"))
        for name in ("one.txt", "sub/two.txt"):
            write(self.specs, name, "x\n")
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "files", repo=self.specs)
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": home.name,
                                             "HOME": home.name, "XDG_CONFIG_HOME": os.path.join(home.name, ".config")})
        patch.start()
        self.addCleanup(patch.stop)
        loop_paths.ANCHORS.clear()
        self.addCleanup(loop_paths.ANCHORS.clear)
        self.folder = os.path.join(self.specs, ".git")

    def run_git(self, *args):
        """Run git in the specs repo through loop_paths.run_in; return the finished process."""
        return loop_paths.run_in(self.specs, list(args), capture_output=True, text=True, check=False)

    def shared(self):
        """Return the shared index names in the real git folder."""
        return sorted(name for name in os.listdir(self.folder) if name.startswith("sharedindex."))

    def split(self):
        """Split the real index (git itself, outside the loop); return the name of the one shared index it made."""
        self.git("update-index", "--split-index", repo=self.specs)
        return self.shared()[0]

    def worktree_config(self, text):
        """Turn on a per-worktree config file and write text in it, before the loop's first look at the repository."""
        self.git("config", "extensions.worktreeConfig", "true", repo=self.specs)
        write(self.folder, "config.worktree", text)

    def test_a_split_index_is_read_and_written_back_through_the_snapshot(self):
        name = self.split()
        done = self.run_git("status", "--porcelain")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        write(self.specs, "one.txt", "changed\n")
        self.assertEqual(self.run_git("add", "one.txt").returncode, 0)
        self.assertEqual(self.git("status", "--porcelain", repo=self.specs), "M  one.txt")  # real git reads it too
        self.assertIn(name, self.shared())

    def test_a_shared_index_git_makes_in_the_snapshot_reaches_the_real_git_folder(self):
        self.assertEqual(self.shared(), [])
        done = self.run_git("update-index", "--split-index")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(self.shared()), 1)
        self.assertEqual(self.git("status", "--porcelain", repo=self.specs), "")  # the real index finds its base
        self.assertEqual(self.git("fsck", "--no-dangling", repo=self.specs), "")

    def test_a_shared_index_the_command_dropped_is_left_in_the_real_folder(self):
        name = self.split()
        real = os.path.join(self.folder, name)
        with open(real, "rb") as handle:
            before = handle.read()
        made = set(loop_paths.SNAPSHOTS)
        loop_paths.harden(["git", "-C", self.specs, "status"], None, None, snapshot=True)
        snap = next(loop_paths.SNAPSHOTS[key] for key in set(loop_paths.SNAPSHOTS) - made)
        try:
            os.remove(os.path.join(snap.folder, name))
            real_fd, common_fd = below.open_dir(snap.real), below.open_dir(snap.common)
            try:
                self.assertNotIn(name, [rel for rel, _, _ in snap.changes(real_fd, common_fd)])
            finally:
                below.close(real_fd)
                below.close(common_fd)
        finally:
            loop_paths.ender(made)(False)
        with open(real, "rb") as handle:
            self.assertEqual(handle.read(), before)

    def refused(self, name, text):
        """Assert that git does not run, naming the shared index, and that nothing in the real folder changed."""
        index = os.path.join(self.folder, "index")
        with open(index, "rb") as handle:
            before = handle.read()
        with self.assertRaises(loop_paths.NotSet) as caught:
            self.run_git("status", "--porcelain")
        self.assertIn(name, str(caught.exception))
        self.assertIn(text, str(caught.exception))
        with open(index, "rb") as handle:
            self.assertEqual(handle.read(), before)
        self.assertEqual(loop_paths.SNAPSHOTS, {})

    @SYMLINKS
    def test_a_shared_index_that_is_a_link_is_refused(self):
        name = self.split()
        outside = os.path.join(self.specs, "..", "outside-base")
        os.replace(os.path.join(self.folder, name), outside)
        self.addCleanup(lambda: os.path.exists(outside) and os.remove(outside))
        os.symlink(outside, os.path.join(self.folder, name))
        self.refused(name, "link or not a regular file")

    def test_a_shared_index_that_is_a_pipe_is_refused_and_nothing_waits_on_it(self):
        if os.name == "nt":
            self.skipTest("no named pipes")
        name = self.split()
        os.remove(os.path.join(self.folder, name))
        os.mkfifo(os.path.join(self.folder, name))
        self.refused(name, "not a regular file")

    def test_a_shared_index_that_is_a_folder_is_refused(self):
        name = self.split()
        os.remove(os.path.join(self.folder, name))
        os.mkdir(os.path.join(self.folder, name))
        self.refused(name, "not a regular file")

    def test_an_oversize_shared_index_is_refused(self):
        name = self.split()
        # The cap sits above every other file of the git folder (the index, the reflog, the refs), so only the shared
        # index can cross it. A reflog longer than the index is refused first otherwise (CI, WIN-F).
        biggest = max(os.lstat(os.path.join(root, file)).st_size
                      for root, _, files in os.walk(self.folder) for file in files if file != name)
        limit = biggest + 1
        with open(os.path.join(self.folder, name), "ab") as handle:
            handle.write(b"\0" * (limit + 1))  # a shared index over the cap
        with mock.patch.object(loop_paths, "COPY_LIMIT", limit):
            self.refused(name, f"is larger than {limit} bytes")

    def test_more_shared_indexes_than_the_limit_are_refused(self):
        self.split()
        for number in range(loop_paths.SHARED_LIMIT):
            write(self.folder, f"sharedindex.{number:040x}", "x")
        self.refused(".git", "shared indexes")

    def test_only_a_name_git_gives_a_shared_index_is_copied(self):
        name = self.split()
        for other in (f"sharedindex.{'A' * 40}", f"sharedindex.{'a' * 41}", "sharedindex.evil", f"{name}.lock",
                      f"sharedindex.{'a' * 40}.old", "SHAREDINDEX." + "a" * 40):
            write(self.folder, other, "x")
        os.symlink("/nonexistent", os.path.join(self.folder, "sharedindex." + "b" * 40 + ".link"))
        made = set(loop_paths.SNAPSHOTS)
        loop_paths.harden(["git", "-C", self.specs, "status"], None, None, snapshot=True)
        folder = next(loop_paths.SNAPSHOTS[key] for key in set(loop_paths.SNAPSHOTS) - made).folder
        try:
            self.assertEqual([item for item in os.listdir(folder) if item.lower().startswith("sharedindex")], [name])
        finally:
            loop_paths.ender(made)(False)

    def test_a_sparse_checkout_setting_in_config_worktree_is_let_through(self):
        self.worktree_config("[core]\n\tsparseCheckout = true\n\tsparseCheckoutCone = true\n")
        done = self.run_git("status", "--porcelain")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        self.assertIsNone(loop_paths.config_refusal(self.specs))

    def test_a_sparse_checkout_setting_in_config_is_let_through_and_a_sparse_checkout_runs(self):
        self.git("config", "core.sparseCheckout", "true", repo=self.specs)
        write(self.folder, "info/sparse-checkout", "/*\n!/sub/\n")
        done = self.run_git("status", "--porcelain")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_nothing_but_the_two_sparse_flags_gets_through_of_config_worktree(self):
        self.git("config", "extensions.worktreeConfig", "true", repo=self.specs)
        for key in ("core.fsmonitor", "core.hooksPath", "core.sshCommand", "core.editor", "core.pager",
                    "core.attributesFile", "core.excludesFile", "core.worktree", "core.untrackedCache",
                    "core.sparseCheckoutPattern", "core.sparseCheckoutCones", "core.sparsecheckout.x",
                    "index.sparse", "index.threads", "filter.x.clean", "diff.x.textconv", "alias.status",
                    "include.path", "includeIf.gitdir:/.path", "credential.helper", "url.x.insteadOf",
                    "sparse.x", "pager.status"):
            with self.subTest(key=key):
                write(self.folder, "config.worktree", "[core]\n\tsparseCheckout = true\n")
                self.git("config", "--file", os.path.join(self.folder, "config.worktree"), key, "x", repo=self.specs)
                refusal = loop_paths.config_refusal(self.specs)
                self.assertIsNotNone(refusal, key)
                self.assertIn(key.split(".", 1)[0].lower(), refusal.lower())
                loop_paths.ANCHORS.clear()
                with self.assertRaises(loop_paths.NotSet) as caught:
                    self.run_git("status", "--porcelain")
                self.assertIn("config.worktree", str(caught.exception))

    def test_a_sparse_flag_beside_a_program_setting_in_config_worktree_is_still_refused(self):
        self.worktree_config("[core]\n\tsparseCheckout = true\n\tfsmonitor = /bin/true\n")
        with self.assertRaises(loop_paths.NotSet) as caught:
            self.run_git("status", "--porcelain")
        self.assertIn("core.fsmonitor", str(caught.exception))

    def test_the_sparse_flags_do_not_open_the_rest_of_the_allow_list(self):
        for key in ("core.sparsecheckout", "core.sparseCheckoutCone", "CORE.SPARSECHECKOUT"):
            self.assertTrue(loop_paths.ALLOWED_KEYS.match(key), key)
        for key in ("core.sparsecheckouts", "xcore.sparsecheckout", "core.sparsecheckout.x", "core.sparse",
                    "core.sparsecheckoutcones", "index.sparse", "core.fsmonitor"):
            self.assertFalse(loop_paths.ALLOWED_KEYS.match(key), key)


if __name__ == "__main__":
    import unittest

    unittest.main()
