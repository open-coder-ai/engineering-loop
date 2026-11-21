"""Tests for loop_gate.py: the loop's own four rules, as a check and as a pre-tool hook."""
import json
import os
import subprocess
import sys
import unittest

from helpers import SCRIPTS, RepoCase, run_script, write

SPEC = """# Spec 001: Export

## Requirements
| ID | Requirement | How it is tested |
| --- | --- | --- |
| R1 | When a user clicks Export, the system returns a CSV | unit |
| R2 | When the report is empty, the system returns a header row only | unit |
"""
VERIFY = """# Verify 001: Export

## Every requirement
| ID | Wording (from the spec) | Tests | Ran and passed | Code | Result | Reason |
| --- | --- | --- | --- | --- | --- | --- |
| R1 | When a user clicks Export, the system returns a CSV | t | yes | e | pass | |
| R2 | When the report is empty, the system returns a header row only | t | yes | e | cannot tell | prod only |
"""


class LoopGate(RepoCase):
    """A repository on a loop/ branch, taken through a small task."""

    def setUp(self):
        """Branch from main for spec 001."""
        super().setUp()
        self.git("checkout", "-q", "-b", "loop/001-export")

    def gate(self, event):
        """Run the check for an event."""
        return run_script("loop_gate.py", "check", event, "--repo", self.repo)

    def hook(self, command, cwd=None):
        """Send a pre-tool hook event for a shell command and return the parsed answer, or None when silent."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                   "cwd": cwd or self.repo}
        result = subprocess.run([sys.executable, os.path.join(SCRIPTS, "loop_gate.py"), "hook"],
                                input=json.dumps(payload), capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else None

    def spec_and_plan(self):
        """Commit the spec and the plan."""
        write(self.repo, "specs/001-export/spec.md", SPEC)
        write(self.repo, "specs/001-export/plan.md", "# Plan 001: Export\n")
        write(self.repo, "specs/001-export/.run/progress.md", "progress\n")
        self.commit("[001] spec and plan")

    def small_task(self):
        """Commit a tests commit and then the code commit of one small task."""
        self.spec_and_plan()
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        self.commit("[001] T01 tests: export")
        write(self.repo, "src/export.py", "def export(): return 1\n")
        self.commit("[001] T01: export")

    def finish(self, verify=VERIFY):
        """Commit verify.md and remove the working files, as the ship stage does."""
        write(self.repo, "specs/001-export/verify.md", verify)
        self.git("rm", "-r", "-q", "specs/001-export/.run")
        self.commit("[001] verify and run summary")

    def test_a_finished_run_passes_every_event(self):
        self.small_task()
        self.finish()
        for event in ("commit", "pr", "merge"):
            code, out, err = self.gate(event)
            self.assertEqual(code, 0, out + err)

    def test_other_branches_are_never_judged(self):
        self.git("checkout", "-q", "main")
        write(self.repo, "src/anything.py", "x = 1\n")
        self.assertEqual(self.gate("commit")[0], 0)
        self.assertEqual(self.gate("merge")[0], 0)
        self.assertIsNone(self.hook("git commit -m 'no spec here'"))

    def test_setup_branch_with_only_the_settings_file_passes(self):
        self.git("checkout", "-q", "-b", "loop/000-setup", "main")
        write(self.repo, ".engineering-loop.md", "- Default branch: [main]\n")
        self.assertEqual(self.gate("commit")[0], 0)
        self.commit("Add engineering loop settings")
        self.assertEqual(self.gate("merge")[0], 0)

    def test_code_before_the_spec_is_refused_at_commit(self):
        write(self.repo, "src/export.py", "def export(): return 1\n")
        code, out, _ = self.gate("commit")
        self.assertEqual(code, 1)
        self.assertIn("spec first", out)

    def test_code_with_a_spec_but_no_plan_is_refused_at_commit(self):
        write(self.repo, "specs/001-export/spec.md", SPEC)
        self.commit("[001] spec")
        write(self.repo, "src/export.py", "def export(): return 1\n")
        code, out, _ = self.gate("commit")
        self.assertEqual(code, 1)
        self.assertIn("no plan.md", out)

    def test_committing_the_spec_alone_is_allowed(self):
        write(self.repo, "specs/001-export/spec.md", SPEC)
        self.assertEqual(self.gate("commit")[0], 0)

    def test_changed_test_is_refused_at_commit(self):
        self.spec_and_plan()
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        self.commit("[001] T01 tests: export")
        write(self.repo, "src/export.py", "def export(): return 2\n")
        write(self.repo, "tests/test_export.py", "assert export() == 2\n")
        code, out, _ = self.gate("commit")
        self.assertEqual(code, 1)
        self.assertIn("tests locked: tests/test_export.py", out)

    def test_changed_test_already_committed_is_refused_at_pull_request(self):
        self.small_task()
        write(self.repo, "tests/test_export.py", "assert True\n")
        self.commit("[001] T01: fix")
        self.finish()
        code, out, _ = self.gate("pr")
        self.assertEqual(code, 1)
        self.assertIn("tests locked", out)

    def test_a_later_tests_commit_may_change_a_test(self):
        self.small_task()
        write(self.repo, "tests/test_export.py", "assert export() == 1\nassert export() != 2\n")
        self.commit("[001] T02 tests: export again")
        self.finish()
        self.assertEqual(self.gate("merge")[0], 0)

    def test_the_hook_lets_a_tests_commit_change_a_locked_test(self):
        self.small_task()
        write(self.repo, "tests/test_export.py", "assert export() == 1\nassert export() != 2\n")
        self.assertIsNone(self.hook('git commit -am "[001] T02 tests: export again"'))
        self.assertIsNotNone(self.hook('git commit -am "[001] T02: export again"'))

    def test_working_files_are_refused_at_pull_request(self):
        self.small_task()
        code, out, _ = self.gate("pr")
        self.assertEqual(code, 1)
        self.assertIn("working files", out)

    def test_missing_verify_is_refused_at_merge_but_not_at_pull_request(self):
        self.small_task()
        self.git("rm", "-r", "-q", "specs/001-export/.run")
        self.commit("[001] remove working files")
        self.assertEqual(self.gate("pr")[0], 0)
        code, out, _ = self.gate("merge")
        self.assertEqual(code, 1)
        self.assertIn("no committed verify.md", out)

    def test_a_failed_requirement_is_refused_at_merge(self):
        self.small_task()
        self.finish(VERIFY.replace("| pass |", "| fail |"))
        code, out, _ = self.gate("merge")
        self.assertEqual(code, 1)
        self.assertIn("R1 is 'fail'", out)

    def test_a_requirement_missing_from_verify_is_refused_at_merge(self):
        self.small_task()
        self.finish("\n".join(line for line in VERIFY.splitlines() if not line.startswith("| R2")))
        code, out, _ = self.gate("merge")
        self.assertEqual(code, 1)
        self.assertIn("R2 has no row", out)

    def test_the_hook_refuses_in_the_form_the_agent_reads(self):
        write(self.repo, "src/export.py", "def export(): return 1\n")
        answer = self.hook("git add -A && git commit -m '[001] T01: export'")
        self.assertEqual(answer["hookSpecificOutput"]["hookEventName"], "PreToolUse")
        self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(answer["permissionDecision"], "deny")
        self.assertIn("spec first", answer["hookSpecificOutput"]["permissionDecisionReason"])

    def test_the_hook_is_silent_for_other_commands_and_allowed_work(self):
        write(self.repo, "src/other.py", "x = 1\n")
        self.assertIsNone(self.hook("ls -la"))
        self.assertIsNone(self.hook("git status"))
        self.small_task()
        self.finish()
        self.assertIsNone(self.hook("gh pr merge --squash --delete-branch"))

    def test_the_hook_is_silent_outside_a_repository_and_on_a_broken_event(self):
        self.assertIsNone(self.hook("git commit -m x", cwd=os.path.dirname(self.repo)))
        result = subprocess.run([sys.executable, os.path.join(SCRIPTS, "loop_gate.py"), "hook"],
                                input="not json", capture_output=True, text=True, check=False)
        self.assertEqual((result.returncode, result.stdout), (0, ""))

    def test_no_default_branch_to_compare_with_cannot_be_checked(self):
        self.git("branch", "-q", "-D", "main")
        code, _, err = self.gate("merge")
        self.assertEqual(code, 2)
        self.assertIn("default branch", err)
        self.assertIsNotNone(self.hook("gh pr merge"))


if __name__ == "__main__":
    unittest.main()
