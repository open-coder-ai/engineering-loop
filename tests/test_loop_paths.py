"""Tests for loop_paths.py: where a production repo's specs live."""
import os
import tempfile

from helpers import RepoCase, run_script, write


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
        with open(os.path.join(first["spec folder"], ".run", "progress.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), f"Reserved: production repo {self.repo}, branch loop/001-csv-export\n")
        project = os.path.basename(self.project)
        self.assertEqual(self.git("log", "-2", "--format=%s", repo=self.specs).splitlines(),
                         [f"{project} 002: reserved", f"{project} 001: reserved"])
        self.assertEqual(self.git("status", "--porcelain", repo=self.specs), f"?? {project}/notes.md")

    def test_reserve_against_a_remote_where_another_clone_took_the_number_takes_the_next_and_both_are_pushed(self):
        remote = tempfile.TemporaryDirectory()
        self.addCleanup(remote.cleanup)
        self.git("init", "-q", "--bare", "-b", "main", repo=remote.name)
        self.git("remote", "add", "origin", remote.name, repo=self.specs)
        self.git("push", "-q", "-u", "origin", "main", repo=self.specs)
        clone = tempfile.TemporaryDirectory()
        self.addCleanup(clone.cleanup)
        self.git("clone", "-q", remote.name, clone.name, repo=self.specs)
        for repo in (self.specs, clone.name):
            self.identity(repo)
        self.paths("set", "--specs", self.specs)
        other = {"ENGINEERING_LOOP_SPECS": os.path.realpath(clone.name)}
        code, theirs, err = self.reserve("import", env=other)
        self.assertEqual(code, 0, err)
        code, mine, err = self.reserve("export")
        self.assertEqual(code, 0, err)
        self.assertEqual((theirs["spec number"], mine["spec number"]), ("001", "002"))
        self.assertEqual(mine["branch"], "loop/002-export")
        project = os.path.basename(self.project)
        pushed = self.git("ls-tree", "-r", "--name-only", "main", repo=remote.name).splitlines()
        self.assertIn(f"{project}/001-import/.run/progress.md", pushed)
        self.assertIn(f"{project}/002-export/.run/progress.md", pushed)
        self.assertNotIn(f"{project}/001-export/.run/progress.md", pushed)
        self.assertFalse(os.path.exists(os.path.join(self.project, "001-export")))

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
        hook = write(self.specs, ".git/hooks/pre-commit", "#!/bin/sh\necho refused by a hook >&2\nexit 1\n")
        os.chmod(hook, 0o755)
        code, _, err = self.reserve("export", env={"GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com",
                                                    "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com"})
        self.assertEqual(code, 2)
        self.assertIn("could not commit the reservation", err)
        self.assertIn("refused by a hook", err)


if __name__ == "__main__":
    import unittest

    unittest.main()
