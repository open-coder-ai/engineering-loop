"""Tests for collect_run_summary.py on a layout-2 split: run files filed in the feature's own folder, named by it."""
import os
import tempfile
import unittest

from helpers import RepoCase, run_script, write
from test_check_coverage import PLAN, SPEC
from test_collect_run_summary import PLAN_WITH_TASKS

ONE_RUN = "- Budget per run: [1] agent runs · [none] tokens\n"


class SplitFeatures(unittest.TestCase):
    """Two features of one split, each with its own folder, run log and summary."""

    def setUp(self):
        """Create a split of two features, and a project folder beside it with a settings file of its own."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = os.path.join(os.path.realpath(folder.name), "demo")
        self.split = os.path.join(self.project, "release-1")
        write(self.split, "split.md", "kind: project\n")
        write(self.split, "engineering-loop.md", ONE_RUN)
        write(self.project, "engineering-loop.md", "- Budget per run: [9] agent runs · [none] tokens\n")
        self.two_factor, self.sso = (os.path.join(self.split, name) for name in ("2-factor", "2-sso"))
        for path in (self.two_factor, self.sso):
            write(path, "feature.md", "# Feature\n")
            write(path, "spec.md", "What the feature does, with no title line.\n")
            write(path, "plan.md", PLAN.replace("| high | no |", "| low | no |"))

    def script(self, command, folder, *args):
        """Run collect_run_summary.py on a folder; return (exit code, output)."""
        code, out, err = run_script("collect_run_summary.py", command, folder, *args)
        return code, out + err

    def begin(self, folder):
        """Begin one agent run in a feature."""
        return self.script("begin", folder, "--stage", "build", "--agent", "builder-agent", "--task", "T01")

    def text(self, folder, name="run-summary.md"):
        """Return a file of a feature's folder."""
        with open(os.path.join(folder, name), encoding="utf-8") as handle:
            return handle.read()

    def test_each_feature_keeps_its_own_summary_named_by_the_feature_and_its_own_budget(self):
        write(self.sso, "spec.md", SPEC)  # a spec with its own title keeps it
        for folder in (self.two_factor, self.sso):
            self.assertEqual(self.begin(folder)[0], 0, folder)  # one run each: neither sees the other's run
            self.assertEqual(self.script("end", folder, "--stage", "build", "--agent", "builder-agent",
                                         "--task", "T01")[0], 0)
            self.assertEqual(self.script("write", folder)[0], 0)
        self.assertEqual(self.begin(self.sso)[0], 1)  # the split's limit of one run is each feature's own
        self.assertTrue(self.text(self.two_factor).startswith("# Run summary 2-factor\n"))
        self.assertNotIn("# Run summary 2-sso", self.text(self.sso))
        other = os.path.join(self.project, "release-2")  # a split with no settings file is never given the project's
        write(other, "split.md", "kind: project\n")
        code, out = self.begin(os.path.join(other, "gamma"))
        self.assertEqual(code, 2, out)
        self.assertIn(os.path.join(other, "engineering-loop.md"), out)
        self.assertFalse(os.path.exists(os.path.join(other, "gamma", ".run", "run-log.jsonl")))
        self.assertEqual(sorted(os.listdir(self.split)), ["2-factor", "2-sso", "engineering-loop.md", "split.md"])


class Progress(RepoCase):
    """progress.md of a feature is headed by the feature's name, never by a number its name starts with."""

    def setUp(self):
        """Create a production repo and a split with a feature named like a numbered spec."""
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.split = os.path.join(os.path.realpath(folder.name), "demo", "release-1")
        write(self.split, "split.md", "kind: project\n")
        self.spec_dir = os.path.join(self.split, "2-factor")
        write(self.spec_dir, "plan.md", PLAN_WITH_TASKS)
        self.git("checkout", "-q", "-b", "loop/2-factor")

    def test_the_heading_names_the_feature(self):
        code, out, err = run_script("collect_run_summary.py", "progress", self.spec_dir, "--repo", self.repo,
                                    "--stage", "plan")
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(self.spec_dir, ".run", "progress.md"), encoding="utf-8") as handle:
            first = handle.readline().strip()
        self.assertEqual(first, "# Progress 2-factor")


class LegacyAndUnnamed(RepoCase):
    """Outside a split a numbered folder keeps its number, and a folder with neither falls back to [feature]."""

    def progress_heading(self, name):
        """Run progress on a folder of the given name, in no split; return the first line of progress.md."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        spec_dir = os.path.join(os.path.realpath(folder.name), name)
        write(spec_dir, "plan.md", PLAN_WITH_TASKS)
        self.git("checkout", "-q", "-B", "loop/" + name)
        code, out, err = run_script("collect_run_summary.py", "progress", spec_dir, "--repo", self.repo,
                                    "--stage", "plan")
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(spec_dir, ".run", "progress.md"), encoding="utf-8") as handle:
            return handle.readline().strip()

    def test_a_legacy_numbered_folder_keeps_its_number(self):
        self.assertEqual(self.progress_heading("001-export"), "# Progress 001")

    def test_a_folder_with_no_number_and_no_split_falls_back_to_feature_not_nnn(self):
        self.assertEqual(self.progress_heading("export"), "# Progress [feature]")


if __name__ == "__main__":
    unittest.main()
