"""Tests of the scripts that render the run summary, progress.md and task extracts from the records."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "run_render")


def git(repo, *args):
    """Run git in a repo and return its text."""
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, check=True, text=True).stdout.strip()


class Rendered(unittest.TestCase):
    """The recorded run: every rendered fact comes from the log, git, plan.md or verify.md."""

    def setUp(self):
        """Copy the fixtures into a spec folder and make a repo with one task commit (code and test lines)."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        self.repo, self.spec = os.path.join(self.root, "repo"), os.path.join(self.root, "spec")
        os.makedirs(os.path.join(self.repo, "src"))
        os.makedirs(os.path.join(self.repo, "tests"))
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.email", "a@example.invalid")
        git(self.repo, "config", "user.name", "a")
        with open(os.path.join(self.repo, "src", "export.py"), "w", encoding="utf-8") as handle:
            handle.write("a\nb\nc\n")
        with open(os.path.join(self.repo, "tests", "test_export.py"), "w", encoding="utf-8") as handle:
            handle.write("t\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "x")
        self.commit = git(self.repo, "rev-parse", "--short=7", "HEAD")
        os.makedirs(os.path.join(self.spec, ".run", "handoff"))
        shutil.copy(os.path.join(FIXTURES, "plan.md"), self.spec)
        with open(os.path.join(FIXTURES, "verify.md"), encoding="utf-8") as handle:
            record = handle.read().replace("a" * 40, git(self.repo, "rev-parse", "HEAD"))  # verified where it stands
        with open(os.path.join(self.spec, "verify.md"), "w", encoding="utf-8") as handle:
            handle.write(record)
        with open(os.path.join(self.spec, "spec.md"), "w", encoding="utf-8") as handle:
            handle.write("# Spec 001: Export\n")
        for name in ("findings-a.md", "findings-b.md"):
            shutil.copy(os.path.join(FIXTURES, name), os.path.join(self.spec, ".run", "handoff"))
        with open(os.path.join(FIXTURES, "run-log.jsonl"), encoding="utf-8") as handle:
            log = handle.read().replace("COMMIT1", self.commit)
        with open(os.path.join(self.spec, ".run", "run-log.jsonl"), "w", encoding="utf-8") as handle:
            handle.write(log)

    def summary(self):
        """Write the summary with the script and return its text."""
        code, out, err = run_script("collect_run_summary.py", "write", self.spec, "--repo", self.repo,
                                    "--ci-state", "unknown")
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(self.spec, "run-summary.md"), encoding="utf-8") as handle:
            return handle.read()

    def test_summary_renders_tasks_refusals_duplicates_tests_and_verdict(self):
        text = self.summary()
        self.assertIn(f"| T01 | small | 2 / 2 | +3 / -0 | +1 / -0 | 1 | {self.commit} |", text)
        self.assertIn("| no-secrets | 2 | implementer-agent | commit | 3 | yes (1) |", text)
        self.assertIn("  - src/export.py:12: reviewer-agent + security-reviewer-agent", text)
        self.assertNotIn("src/other.py:3", text)
        self.assertIn("- Tests: 1 locked test(s) with a recorded red run", text)
        counts = f"1 pass, 0 fail, 0 cannot tell · commit {self.commit}"
        self.assertIn(f"- Verify: not passed (2 open blocking finding(s)) · {counts}", text)

    def test_writing_twice_gives_the_same_text(self):
        self.assertEqual(self.summary(), self.summary())

    def test_missing_records_print_unknown(self):
        os.remove(os.path.join(self.spec, "verify.md"))
        os.remove(os.path.join(self.spec, ".run", "handoff", "findings-a.md"))
        loop_paths.rmtree(self.repo)  # git's objects are read-only on Windows
        os.makedirs(self.repo)
        text = self.summary()
        self.assertIn("| T01 | small | 2 / 2 | unknown | unknown | 1 |", text)
        self.assertIn("- Verify: unknown (no verify.md)", text)
        self.assertIn("- Duplicate findings: none", text)

    def test_no_red_run_and_no_task_event(self):
        path = os.path.join(self.spec, ".run", "run-log.jsonl")
        with open(path, encoding="utf-8") as handle:
            kept = [line for line in handle if '"red"' not in line and '"task": "T01", "path"' not in line]
        with open(path, "w", encoding="utf-8") as handle:
            handle.writelines(kept)
        text = self.summary()
        self.assertIn("- Tests: unknown (no red run recorded)", text)
        self.assertNotIn("| T01 |", text)

    def progress(self, *args):
        """Render progress.md and return its text."""
        code, out, err = run_script("collect_run_summary.py", "progress", self.spec, "--repo", self.repo,
                                    "--render", *args)
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(self.spec, ".run", "progress.md"), encoding="utf-8") as handle:
            return handle.read()

    def test_progress_is_rendered_from_the_log_and_plan(self):
        text = self.progress("--set-state", "running", "--set-pull-request", "none")
        self.assertIn(f"| T01 | none | small | done | {self.commit} | 1 | |", text)
        self.assertIn("| T02 | T01 | full | not-started |  |  | |", text)
        self.assertIn("- Stage: verify · State: running · Build↔verify cycle: 1 of 2", text)
        self.assertIn("Merge policy: unknown", text)
        self.assertIn("Branch: ", text)
        self.assertTrue(text.rstrip().endswith("Ruled out:\nnone"))
        self.assertEqual(self.progress("--set-state", "running", "--set-pull-request", "none"), text)

    def test_progress_keeps_ruled_out_and_older_status(self):
        self.progress("--set-state", "running")
        code, out, err = run_script("collect_run_summary.py", "progress", self.spec, "--repo", self.repo,
                                    "--task", "T02", "--ruled-out", "buffering, too slow")
        self.assertEqual(code, 0, out + err)
        text = self.progress()
        self.assertIn("State: running", text)
        self.assertIn("buffering, too slow", text)

    def test_progress_with_no_plan_or_log_says_unknown(self):
        os.remove(os.path.join(self.spec, "plan.md"))
        os.remove(os.path.join(self.spec, ".run", "run-log.jsonl"))
        text = self.progress()
        self.assertIn("- Stage: unknown · State: unknown · Build↔verify cycle: unknown", text)
        self.assertNotIn("| T0", text)


class Extract(unittest.TestCase):
    """The task extract is the plan's entry word for word, from a sealed plan only."""

    def setUp(self):
        """Make a spec folder with plan.md and a review sealed for it."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.spec = os.path.realpath(folder.name)
        os.makedirs(os.path.join(self.spec, ".run"))
        shutil.copy(os.path.join(FIXTURES, "plan.md"), self.spec)
        with open(os.path.join(self.spec, "plan.md"), encoding="utf-8") as handle:
            self.plan = handle.read()

    def seal(self, text):
        """Write a plan review sealed for the given plan text."""
        review = {"tasks": [{"id": "T01"}, {"id": "T02"}], "findings": [], "verdict": "ok",
                  "plan_sha256": hashlib.sha256(text.encode()).hexdigest()}
        with open(os.path.join(self.spec, ".run", "plan-review.json"), "w", encoding="utf-8") as handle:
            json.dump(review, handle)

    def extract(self, task):
        """Run the script for a task; return (exit code, output)."""
        code, out, err = run_script("render_task_extract.py", self.spec, "--task", task)
        return code, out + err

    def test_the_entry_is_copied_word_for_word(self):
        self.seal(self.plan)
        self.assertEqual(self.extract("T02")[0], 0)
        with open(os.path.join(self.spec, ".run", "task-T02.md"), encoding="utf-8") as handle:
            got = handle.read()
        entry = "".join(self.plan.partition("### T02")[1:]).rstrip()
        self.assertTrue(got.startswith(entry + "\n"))
        self.assertIn("### 2.1 Rows\nStream the rows.\n\n#### 2.1.1 Header\nFixed.\n", got)
        self.assertNotIn("Unrelated", got)
        self.assertIn("| R1 | export.py | unit: normal |", got)
        self.assertTrue(got.endswith("## Missing\nApproach section 9.9\ncoverage row R2\n"))

    def test_an_unsealed_or_changed_plan_is_refused(self):
        code, out = self.extract("T01")
        self.assertEqual(code, 1, out)
        self.seal(self.plan)
        with open(os.path.join(self.spec, "plan.md"), "a", encoding="utf-8") as handle:
            handle.write("changed\n")
        code, out = self.extract("T01")
        self.assertEqual(code, 1)
        self.assertIn("changed after it was sealed", out)
        self.assertFalse(os.path.exists(os.path.join(self.spec, ".run", "task-T01.md")))

    def test_a_task_the_plan_lacks_is_refused(self):
        self.seal(self.plan)
        code, out = self.extract("T09")
        self.assertEqual(code, 1)
        self.assertIn("unknown", out)


if __name__ == "__main__":
    unittest.main()
