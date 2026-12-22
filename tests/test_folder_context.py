"""H1 (FM-1b, FM-4a): setup and the driver on a recorded folder-mode project; git mode is unchanged.

A folder-mode command either works on the folder or says in one line that a git-only guard is absent, exit 0. It never
reports such a guard as passed, and `Item merges: auto` is refused there.
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)
import folder_context
import preflight
import project_step


def make(case):
    """Record a plain folder with its specs folder in a fresh loop home; return (project folder, specs folder, env)."""
    top = tempfile.TemporaryDirectory()
    case.addCleanup(top.cleanup)
    base = os.path.realpath(top.name)
    project, specs = os.path.join(base, "proj"), os.path.join(base, "specs")
    os.makedirs(project)
    os.makedirs(specs)
    env = {"ENGINEERING_LOOP_HOME": os.path.join(base, "home"), "GIT_CEILING_DIRECTORIES": base}
    code, _, error = run_script("loop_paths.py", "set", "--folder", project, "--specs-folder", specs, env=env)
    case.assertEqual(code, 0, error)
    return project, specs, env


class SetupCommands(unittest.TestCase):
    """loop_paths.py and loop_gate.py in a recorded folder: work, or one absence line, exit 0."""

    def setUp(self):
        """Record a folder."""
        self.project, self.specs, self.env = make(self)

    def test_show_works_on_the_folder_and_keeps_the_specs_outside_it(self):
        code, out, error = run_script("loop_paths.py", "show", cwd=self.project, env=self.env)
        self.assertEqual(code, 0, error)
        self.assertIn(f"specs repo: {self.specs} (recorded for this folder)", out)
        self.assertIn(f"project folder: {os.path.join(self.specs, 'proj')}", out)

    def test_show_refuses_a_specs_folder_inside_the_project_folder(self):
        inside = os.path.join(self.project, "specs")
        os.makedirs(inside)
        code, _, error = run_script("loop_paths.py", "show", "--specs", inside, cwd=self.project, env=self.env)
        self.assertEqual(code, 2)
        self.assertIn("is inside the project folder", error)

    def test_a_folder_that_was_never_recorded_is_still_refused(self):
        other = os.path.join(os.path.dirname(self.project), "other")
        os.makedirs(other)
        code, _, error = run_script("loop_paths.py", "show", cwd=other, env=self.env)
        self.assertEqual(code, 2)
        self.assertIn("is not inside a git repository", error)
        self.assertIn("folder mode is not set", error)

    def test_identity_says_it_checked_nothing_and_never_passes(self):
        code, out, _ = run_script("loop_paths.py", "identity", cwd=self.project, env=self.env)
        self.assertEqual((code, out.strip()), (0, folder_context.NO_IDENTITY))
        self.assertNotIn("pass", out)

    def test_set_specs_says_it_saved_nothing(self):
        code, out, _ = run_script("loop_paths.py", "set", "--specs", self.specs, cwd=self.project, env=self.env)
        self.assertEqual((code, out.strip()), (0, folder_context.NO_SPECS.format(step=folder_context.set_hint())))
        self.assertNotIn("saved:", out)

    def test_set_specs_in_an_unrecorded_folder_is_refused(self):
        other = os.path.join(os.path.dirname(self.project), "other")
        os.makedirs(other)
        code, _, error = run_script("loop_paths.py", "set", "--specs", self.specs, cwd=other, env=self.env)
        self.assertEqual(code, 2)
        self.assertIn("is not inside a git repository", error)

    def test_git_hooks_status_and_install_say_there_are_no_hooks_and_install_nothing(self):
        for action in ("status", "install"):
            code, out, error = run_script("loop_gate.py", "git-hooks", action, "--repo", self.project, env=self.env)
            self.assertEqual((code, out.strip(), error), (0, folder_context.NO_HOOKS, ""), action)
            self.assertNotIn("installed", out.replace("nothing installed", ""))
        self.assertEqual(os.listdir(self.project), [])

    def test_git_hooks_in_a_git_repo_still_work(self):
        repo = os.path.join(os.path.dirname(self.project), "repo")
        subprocess.run(["git", "init", "-q", repo], check=True)
        code, out, _ = run_script("loop_gate.py", "git-hooks", "status", "--repo", repo, env=self.env)
        self.assertEqual(code, 0)
        self.assertIn("not installed", out)
        self.assertNotIn("folder mode", out)

    def test_check_never_passes_in_a_recorded_folder_and_keeps_its_exit_codes(self):
        for event, expected in (("commit", 0), ("push", 0), ("pr", 2), ("merge", 2)):
            code, out, _ = run_script("loop_gate.py", "check", event, "--repo", self.project, env=self.env)
            line = f"loop rules: not applicable in folder mode (no git): nothing checked before {event}\n"
            self.assertEqual((code, out), (expected, line), event)
            self.assertNotIn("pass", out)

    def test_check_in_an_unrecorded_folder_is_as_before(self):
        other = os.path.join(os.path.dirname(self.project), "other")
        os.makedirs(other)
        code, out, _ = run_script("loop_gate.py", "check", "commit", "--repo", other, env=self.env)
        self.assertEqual((code, out), (0, "loop rules: pass before commit\n"))
        code, out, error = run_script("loop_gate.py", "check", "pr", "--repo", other, env=self.env)
        self.assertEqual((code, out, error), (2, "", "error: not on a loop branch: nothing was checked\n"))

    def test_start_gets_past_context_and_names_the_first_missing_piece(self):
        code, out, error = run_script("project_step.py", "start", cwd=self.project, env=self.env)
        self.assertNotIn("is not inside a git repository", out + error)
        self.assertNotIn("origin", out + error)
        self.assertNotEqual(code, 0)
        self.assertIn("backlog.md", out + error)

    def test_a_split_starts_without_an_origin_in_folder_mode_only(self):
        ctx = {"production": "x", "folder_mode": True}
        with mock.patch.object(project_step.run, "layout2", return_value=True), \
                mock.patch.object(project_step.run, "run_git", return_value=(1, "", "")), \
                mock.patch.object(project_step.run, "synced", contextlib.nullcontext), \
                mock.patch.object(project_step.run, "open_project", return_value={"branch": "project/demo"}):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(project_step.start(ctx, None, None), 0)
            self.assertIn("started: project branch project/demo", out.getvalue())
            with self.assertRaises(project_step.run.Refused) as refused:
                project_step.start({"production": "x"}, None, None)
            self.assertIn("has no origin", str(refused.exception))


PREFLIGHT = "- Production repo: o/demo\n- Default branch: main\n- Project branch: project/demo\n"


class PreflightChecks(unittest.TestCase):
    """Checks 2, 4, 5 and 10 in a folder; check 4 refuses `Item merges: auto`."""

    def run_checks(self, text):
        """Run checks 2, 4, 5 and 10 on a folder-mode context; return the printed lines as (status, line) pairs."""
        ctx = {"folder_mode": True, "pre": text, "root": "/nowhere", "repo_only": False}
        out = io.StringIO()
        original = preflight.CHECKS
        preflight.CHECKS = tuple(c for c in original if c[0] in (2, 4, 5, 10))
        try:
            found = preflight.run_checks(ctx, out)
        finally:
            preflight.CHECKS = original
        return list(zip(found, out.getvalue().splitlines()))

    def test_checks_2_4_5_and_10_are_not_applicable_without_git(self):
        rows = self.run_checks(PREFLIGHT)
        self.assertEqual([line.split()[1] for _, line in rows if "not applicable" in line], ["2", "4", "5", "10"])
        self.assertTrue(all(status == "skipped" for status, line in rows if "not applicable" in line), rows)

    def test_item_merges_auto_is_refused_on_its_own_line_in_a_folder(self):
        rows = self.run_checks(PREFLIGHT + "- Item merges: auto\n")
        refused = [line for status, line in rows if status == "fail"]
        self.assertEqual(len(refused), 1, rows)
        self.assertIn("Item merges: 'auto'", refused[0])
        self.assertTrue(refused[0].split()[1] == "4", refused)

    def test_item_merges_in_a_code_span_is_refused_and_a_folder_without_auto_passes_the_line(self):
        self.assertIn("fail", [s for s, _ in self.run_checks(PREFLIGHT + "- Item merges: `auto`\n")])
        for text in (PREFLIGHT, PREFLIGHT + "- Item merges: pr-only\n"):
            rows = self.run_checks(text)
            self.assertEqual([s for s, _ in rows].count("pass"), 1, rows)
            self.assertNotIn("fail", [s for s, _ in rows])

    def test_the_report_only_lines_say_no_git_instead_of_asking_github(self):
        lines = folder_context.report({"folder_mode": True, "repo_only": True}, None, None, None)
        self.assertEqual(lines, [f"GitHub rules and token rights: {folder_context.NO_GIT}"])

    def test_preflight_runs_end_to_end_in_a_recorded_folder(self):
        project, specs, env = make(self)
        folder = os.path.join(specs, "proj", "project")
        os.makedirs(folder)
        with open(os.path.join(folder, "preflight.md"), "w", encoding="utf-8") as handle:
            handle.write(PREFLIGHT + "- Item merges: auto\n")
        _, out, error = run_script("preflight.py", "check", cwd=project, env=env)
        self.assertNotIn("is not inside a git repository", out + error)
        rows = [line for line in out.splitlines() if line.split()[:1] in (["skipped"], ["fail"], ["pass"])]
        by = {number: [line for line in rows if line.split()[1] == number] for number in ("2", "4", "5", "10")}
        for number in ("2", "4", "5", "10"):
            self.assertTrue(by[number][0].startswith("skipped") and "not applicable: no git" in by[number][0], by)
        self.assertTrue(by["4"][1].startswith("fail") and "Item merges: 'auto'" in by["4"][1], by)
        self.assertNotIn("GitHub requires", out)


if __name__ == "__main__":
    unittest.main()
