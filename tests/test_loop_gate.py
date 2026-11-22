"""Tests for loop_gate.py: the loop's own four rules, as a check and as a pre-tool hook."""
import json
import os
import shutil
import tempfile
import unittest

from helpers import RepoCase, run_script, write

SPEC = """# Spec 001: Export

## Requirements
| ID | Requirement | How it is tested |
| --- | --- | --- |
| R1 | When a user clicks Export, the system returns a CSV | unit |
| R2 | When the report is empty, the system returns a header row only | unit |
"""
VERIFY = """# Verify 001: Export

__STAMP__

## Every requirement
| ID | Wording (from the spec) | Tests | Ran and passed | Code | Result | Reason |
| --- | --- | --- | --- | --- | --- | --- |
| R1 | When a user clicks Export, the system returns a CSV | t | yes | e | pass | |
| R2 | When the report is empty, the system returns a header row only | t | yes | e | pass | |
"""
R2 = "| R2 | When the report is empty, the system returns a header row only | t | yes | e | pass | |"


class LoopGate(RepoCase):
    """A repository on a loop/ branch, taken through a small task."""

    def setUp(self):
        """Branch from main for spec 001, with a specs repo outside the production repo."""
        super().setUp()
        self.git("checkout", "-q", "-b", "loop/001-export")
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-export")
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": os.path.join(self.specs, ".none")}

    def gate(self, event):
        """Run the check for an event."""
        return run_script("loop_gate.py", "check", event, "--repo", self.repo, env=self.env)

    def hook(self, command, cwd=None):
        """Send a pre-tool hook event for a shell command and return the parsed answer, or None when silent."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                   "cwd": cwd or self.repo}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out) if out.strip() else None

    def record(self, message):
        """Commit the specs repo, as the orchestrator agent does after each stage."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", message, repo=self.specs)

    def spec_and_plan(self):
        """Write and commit the spec and the plan in the specs repo."""
        write(self.spec, "spec.md", SPEC)
        write(self.spec, "plan.md", "# Plan 001: Export\n")
        write(self.spec, ".run/progress.md", "progress\n")
        self.record("001 spec and plan")

    def small_task(self):
        """Commit a tests commit and then the code commit of one small task."""
        self.spec_and_plan()
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        self.commit("[001] T01 tests: export")
        write(self.repo, "src/export.py", "def export(): return 1\n")
        self.commit("[001] T01: export")

    def verify(self, text=VERIFY):
        """Write verify.md for the current commit, spec and tests, as a fresh verifier agent does."""
        code, stamp, err = run_script("verify_record.py", "stamp", self.spec, "--repo", self.repo)
        self.assertEqual(code, 0, err)
        write(self.spec, "verify.md", text.replace("__STAMP__", stamp.strip()))

    def push(self):
        """Push the branch to a remote, creating the remote on first use."""
        if "origin" not in self.git("remote").split():
            remote = tempfile.TemporaryDirectory()
            self.addCleanup(remote.cleanup)
            bare = os.path.join(remote.name, os.path.basename(self.repo))
            os.mkdir(bare)
            self.git("init", "-q", "--bare", repo=bare)
            self.git("remote", "add", "origin", bare)
        self.git("push", "-q", "-u", "origin", "HEAD")

    def finish(self, verify=VERIFY):
        """Verify, push, remove the working files and commit the specs repo, as the ship stage does."""
        self.verify(verify)
        self.push()
        shutil.rmtree(os.path.join(self.spec, ".run"))
        self.record("001 verify and run summary")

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

    def test_nothing_of_the_loop_is_needed_in_the_production_repo(self):
        self.small_task()
        self.finish()
        tracked = self.git("ls-files").splitlines()
        self.assertEqual(sorted(tracked), ["README.md", "src/export.py", "tests/test_export.py"])

    def test_loop_files_in_the_production_repo_are_refused(self):
        self.spec_and_plan()
        write(self.repo, "specs/001-export/spec.md", SPEC)
        code, out, _ = self.gate("commit")
        self.assertEqual(code, 1)
        self.assertIn("loop files: specs/001-export/spec.md", out)
        self.commit("[001] spec in the wrong repo")
        self.assertIn("loop files", self.gate("pr")[1])

    def test_a_settings_file_in_the_production_repo_is_refused(self):
        self.spec_and_plan()
        write(self.repo, ".engineering-loop.md", "- Default branch: [main]\n")
        code, out, _ = self.gate("commit")
        self.assertEqual(code, 1)
        self.assertIn(".engineering-loop.md", out)

    def test_an_unrelated_specs_folder_in_the_production_repo_is_allowed(self):
        self.spec_and_plan()
        write(self.repo, "specs/openapi.yaml", "openapi: 3.1.0\n")
        self.assertEqual(self.gate("commit")[0], 0)

    def test_code_before_the_spec_is_refused_at_commit(self):
        write(self.repo, "src/export.py", "def export(): return 1\n")
        code, out, _ = self.gate("commit")
        self.assertEqual(code, 1)
        self.assertIn("spec first", out)

    def test_code_with_a_spec_but_no_plan_is_refused_at_commit(self):
        write(self.spec, "spec.md", SPEC)
        self.record("001 spec")
        write(self.repo, "src/export.py", "def export(): return 1\n")
        code, out, _ = self.gate("commit")
        self.assertEqual(code, 1)
        self.assertIn("no plan.md", out)

    def test_a_commit_in_the_specs_repo_is_not_judged(self):
        write(self.repo, "src/export.py", "def export(): return 1\n")
        write(self.spec, "spec.md", SPEC)
        self.assertIsNone(self.hook(f'git -C "{self.specs}" commit -am "001 spec"'))
        self.assertIsNone(self.hook("git commit -am spec", cwd=self.specs))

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

    def test_the_check_lets_a_tests_commit_change_a_locked_test_when_told_it_is_one(self):
        self.small_task()
        write(self.repo, "tests/test_export.py", "assert export() == 1\nassert export() != 2\n")
        self.assertEqual(self.gate("commit")[0], 1)
        code, out, err = run_script("loop_gate.py", "check", "commit", "--tests", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)

    def test_the_hook_lets_a_tests_commit_change_a_locked_test(self):
        self.small_task()
        write(self.repo, "tests/test_export.py", "assert export() == 1\nassert export() != 2\n")
        self.assertIsNone(self.hook('git commit -am "[001] T02 tests: export again"'))
        self.assertIsNotNone(self.hook('git commit -am "[001] T02: export again"'))

    def test_working_files_left_in_the_specs_repo_are_refused_at_merge(self):
        self.small_task()
        self.verify()
        self.push()
        self.record("001 verify")
        self.assertEqual(self.gate("pr")[0], 0)
        code, out, _ = self.gate("merge")
        self.assertEqual(code, 1)
        self.assertIn("working files", out)

    def test_an_uncommitted_record_is_refused_at_merge(self):
        self.small_task()
        self.finish()
        write(self.spec, "run-summary.md", "# Run summary\n")
        code, out, _ = self.gate("merge")
        self.assertEqual(code, 1)
        self.assertIn("not committed", out)

    def test_missing_verify_is_refused_at_pull_request_and_at_merge(self):
        self.small_task()
        shutil.rmtree(os.path.join(self.spec, ".run"))
        self.record("001 remove working files")
        for event in ("pr", "merge"):
            code, out, _ = self.gate(event)
            self.assertEqual(code, 1)
            self.assertIn("no verify.md", out)

    def refused(self, event, says):
        """Assert the gate refuses the event and names the problem."""
        code, out, err = self.gate(event)
        self.assertEqual(code, 1, out + err)
        self.assertIn(says, out)

    def test_a_commit_after_verification_is_refused_until_verified_again(self):
        self.small_task()
        self.finish()
        write(self.repo, "src/export.py", "def export(): return 1  # CI fix\n")
        self.commit("[001] T01: fix CI")
        self.push()
        self.refused("pr", "verified commit")
        self.refused("merge", "Verify again with a fresh verifier agent")
        self.verify()
        self.record("001 verify again")
        self.assertEqual(self.gate("merge")[0], 0)

    def test_a_spec_edited_after_verification_is_refused(self):
        self.small_task()
        self.finish()
        write(self.spec, "spec.md", SPEC.replace("returns a CSV", "returns a CSV within 2 s"))
        self.record("001 spec edited")
        self.refused("merge", "spec.md has changed since it was verified")

    def test_a_tests_lock_added_after_verification_is_refused(self):
        self.small_task()
        self.finish()
        write(self.spec, "tests-lock.json", "{}\n")
        self.record("001 lock")
        self.refused("merge", "tests-lock.json is not the one that was verified")

    def test_an_unpushed_branch_is_refused_at_merge(self):
        self.small_task()
        self.verify()
        shutil.rmtree(os.path.join(self.spec, ".run"))
        self.record("001 verify")
        self.assertEqual(self.gate("pr")[0], 0)
        self.refused("merge", "Push the branch first")

    def test_a_branch_that_differs_from_its_remote_is_refused_at_merge(self):
        self.small_task()
        self.push()
        write(self.repo, "src/export.py", "def export(): return 1  # local only\n")
        self.commit("[001] T01: local only")
        self.verify()
        shutil.rmtree(os.path.join(self.spec, ".run"))
        self.record("001 verify")
        self.refused("merge", "local and remote differ")

    def test_malformed_or_incomplete_evidence_is_refused(self):
        cases = (
            (R2.replace("| pass |", "|  |"), "result is ''"),
            (R2.replace("| pass |", "| passed with notes |"), "must be exactly pass, fail or cannot tell"),
            (R2 + "\n" + R2, "R2 has more than one row"),
            (R2 + "\n" + R2.replace("R2", "R7"), "R7 is not a requirement in the spec"),
            (R2.replace("| t | yes |", "|  | yes |"), "nothing under 'Tests that prove it'"),
            (R2.replace("| t | yes |", "| t | no |"), "'Ran and passed' says 'no'"),
            (R2.replace("| pass | |", "| fail | |"), "'fail' with no reason"),
        )
        self.small_task()
        self.finish()
        for row, says in cases:
            self.verify(VERIFY.replace(R2, row))
            self.record("001 verify")
            for event in ("pr", "merge"):
                self.refused(event, says)

    def test_a_record_without_its_header_is_refused(self):
        self.small_task()
        self.finish(VERIFY.replace("__STAMP__", "- Commit verified: abc1234"))
        self.refused("merge", "full 40-character commit hash")
        self.refused("merge", "64-character hash of spec.md")

    def test_a_spec_with_no_parsed_requirements_is_refused(self):
        self.small_task()
        write(self.spec, "spec.md", "# Spec 001: Export\n\nR1 the system exports\n")
        self.finish()
        self.refused("merge", "spec.md has no requirement rows")

    def test_cannot_tell_may_open_a_pull_request_but_not_merge(self):
        self.small_task()
        self.finish(VERIFY.replace(R2, R2.replace("| pass | |", "| cannot tell | prod only |")))
        self.assertEqual(self.gate("pr")[0], 0)
        self.refused("merge", "leave the pull request open for a person")

    def test_a_failing_git_status_in_the_specs_repo_is_not_read_as_clean(self):
        self.small_task()
        self.finish()
        os.rename(os.path.join(self.specs, ".git"), os.path.join(self.specs, ".git-gone"))
        code, _, err = self.gate("merge")
        self.assertEqual(code, 2, err)
        self.assertIn("git status", err)

    def test_a_failed_requirement_is_refused_at_merge(self):
        self.small_task()
        self.finish(VERIFY.replace("| pass | |", "| fail | export returns nothing |", 1))
        code, out, _ = self.gate("merge")
        self.assertEqual(code, 1)
        self.assertIn("R1 is 'fail'", out)
        self.assertEqual(self.gate("pr")[0], 0)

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
        code, out, _ = run_script("loop_gate.py", "hook", env=self.env, stdin="not json")
        self.assertEqual((code, out), (0, ""))

    def test_no_specs_repo_set_cannot_be_checked(self):
        self.env = {"ENGINEERING_LOOP_SPECS": "", "ENGINEERING_LOOP_HOME": os.path.join(self.specs, ".none")}
        code, _, err = self.gate("commit")
        self.assertEqual(code, 2)
        self.assertIn("no specs repo is set", err)
        self.assertIn("no specs repo is set", self.hook("git commit -m x")["permissionDecisionReason"])

    def test_no_default_branch_to_compare_with_cannot_be_checked(self):
        self.git("branch", "-q", "-D", "main")
        code, _, err = self.gate("merge")
        self.assertEqual(code, 2)
        self.assertIn("default branch", err)
        self.assertIsNotNone(self.hook("gh pr merge"))


if __name__ == "__main__":
    unittest.main()
