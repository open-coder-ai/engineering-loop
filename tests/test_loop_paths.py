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


if __name__ == "__main__":
    import unittest

    unittest.main()
