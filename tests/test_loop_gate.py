"""Tests for loop_gate.py: the loop's own four rules, as a check and as a pre-tool hook."""
import hashlib
import json
import os
import shutil
import tempfile
import unittest

from helpers import RepoCase, fake_gh, run_script, write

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
| R1 | When a user clicks Export, the system returns a CSV | tests/test_export.py | 1 passed | src/export.py | pass | |
| R2 | When the report is empty, the system returns a header row only | tests/test_export.py | 1 passed | src/export.py | pass | |
"""
R2 = "| R2 | When the report is empty, the system returns a header row only | tests/test_export.py | 1 passed | src/export.py | pass | |"


class LoopGate(RepoCase):
    """A repository on a loop/ branch, taken through a small task."""

    def setUp(self):
        """Branch from main for spec 001, with a specs repo outside the production repo."""
        super().setUp()
        self.git("checkout", "-q", "-b", "loop/001-export")
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-export")
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = home.name
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home}
        fake_gh(self, self.env)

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
            self.git("push", "-q", "origin", "main")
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
        self.assertIsNone(self.hook("git commit -m 'no spec here'"))
        self.env["FAKE_GH_HEAD"] = "feature"
        self.assertIsNone(self.hook("gh pr merge 12 --squash"))

    def test_a_pull_request_or_merge_check_off_a_loop_branch_says_nothing_was_checked(self):
        self.git("checkout", "-q", "main")
        for event in ("pr", "merge"):
            code, out, err = self.gate(event)
            self.assertEqual(code, 2, out)
            self.assertIn("not on a loop branch: nothing was checked", err)
        self.git("checkout", "-q", "--detach")
        self.assertEqual(self.gate("merge")[0], 2)

    def test_the_hook_refuses_a_pull_request_command_for_a_loop_branch_run_from_another_branch(self):
        self.small_task()
        self.finish()
        self.git("checkout", "-q", "main")
        for command in ("gh pr merge loop/001-export --squash", "gh pr create --head loop/001-export --fill"):
            self.assertIn("Run it from the branch", self.hook(command)["permissionDecisionReason"])
        self.git("checkout", "-q", "loop/001-export")
        self.assertIsNone(self.hook("gh pr merge loop/001-export --squash"))

    def test_the_hook_reads_the_folder_and_the_event_however_the_command_spells_them(self):
        write(self.repo, "src/export.py", "def export(): return 1\n")
        elsewhere, name = os.path.dirname(self.repo), os.path.basename(self.repo)
        commands = (
            f"cd {name} && git commit -am wip",
            f"cd {name}; git commit -am wip",
            f"git --git-dir={name}/.git --work-tree={name} commit -am wip",
            f"git --git-dir {name}/.git commit -am wip",
            f"git -C . -C {name} commit -am wip",
        )
        for command in commands:
            answer = self.hook(command, cwd=elsewhere)
            self.assertIsNotNone(answer, command)
            self.assertIn("spec first", answer["permissionDecisionReason"])
        self.spec_and_plan()
        self.commit("[001] T01: export")
        for command in ("gh pr --repo o/r merge 5", "gh api -X PUT repos/o/r/pulls/5/merge", "gh pr -R o/r create"):
            self.assertIn("no verify.md", self.hook(command)["permissionDecisionReason"], command)

    def test_the_hook_reads_through_a_shell_c_and_shell_keywords_and_prefixes(self):
        write(self.repo, "src/export.py", "def export(): return 1\n")
        elsewhere, name = os.path.dirname(self.repo), os.path.basename(self.repo)
        commands = (
            'bash -c "git commit -am wip"',
            "sh -c 'git add -A && git commit -m wip'",
            "bash -lc 'git commit -am wip'",
            "eval 'git commit -am wip'",
            "if true; then git commit -am wip; fi",
            "while false; do :; done; git commit -am wip",
            "{ git commit -am wip; }",
            "! git commit -am wip",
            "time git commit -am wip",
            "exec git commit -am wip",
            "env GIT_AUTHOR_NAME=x git commit -am wip",
            "sudo -E git commit -am wip",
            "command git commit -am wip",
            "A=1 B=2 git commit -am wip",
        )
        for command in commands:
            answer = self.hook(command)
            self.assertIsNotNone(answer, command)
            self.assertIn("spec first", answer["permissionDecisionReason"])
        answer = self.hook(f"bash -c 'cd {name} && git commit -am wip'", cwd=elsewhere)
        self.assertIn("spec first", answer["permissionDecisionReason"])
        for command in ('bash -c "git status"', "if true; then git status; fi", "{ ls; }", "bash script.sh commit"):
            self.assertIsNone(self.hook(command), command)

    def test_a_heredoc_body_is_data_and_never_a_command(self):
        write(self.repo, "src/export.py", "def export(): return 1\n")
        for mark in ("EOF", "'EOF'", '"EOF"', "-EOF"):
            body = f"cat <<{mark} > notes.txt\ngit commit -am wip\ngh pr merge 5\nEOF\ngit status"
            self.assertIsNone(self.hook(body), mark)
        self.assertIsNone(self.hook("python - <<'PY'\nprint('git commit')\nPY"))
        answer = self.hook("cat <<EOF > notes.txt\nhello\nEOF\ngit commit -am wip")
        self.assertIn("spec first", answer["permissionDecisionReason"])

    def test_ordinary_commands_stay_silent_on_a_loop_branch_in_good_standing(self):
        self.small_task()
        self.finish()
        body = "## Goal\nExport.\n\nNot proven by the loop: none. A person may merge; commit history is clean. " * 20
        commands = (
            "git add -A",
            "git status --short",
            "git log --oneline -5",
            "git push -u origin loop/001-export",
            "git diff --stat",
            "gh pr view --json number",
            "gh pr checks --watch",
            "gh pr list --head loop/001-export",
            f'gh pr create --title "[001] Export" --body "{body}"',
            "gh pr create --title '[001] Export' --body-file - <<'EOF'\nmerge this; then commit\nEOF",
            "git commit --allow-empty -F - <<'EOF'\n[001] T02: export; merge && commit (again)\nEOF",
            'git commit --allow-empty -m "$(cat <<\'EOF\'\n[001] T02: say \"merge\"; done\nEOF\n)"',
            'bash -c "git status && gh pr view"',
        )
        for command in commands:
            self.assertIsNone(self.hook(command), command)

    def test_a_command_built_from_a_variable_the_command_sets_is_judged_as_written_out(self):
        write(self.repo, "src/export.py", "def export(): return 1\n")
        answer = self.hook("g=git; $g commit -am wip")
        self.assertIn("spec first", answer["permissionDecisionReason"])

    def test_a_merge_named_by_number_from_another_branch_is_judged_by_the_branch_it_is_for(self):
        self.small_task()
        self.git("checkout", "-q", "main")
        self.env["FAKE_GH_HEAD"] = "feature"
        self.assertIsNone(self.hook("gh pr merge 5 --squash"))
        self.assertIsNone(self.hook("gh pr merge"))
        self.env["FAKE_GH_HEAD"] = "loop/001-export"
        self.assertIn("Run it from the branch", self.hook("gh pr merge 5 --squash")["permissionDecisionReason"])

    def test_the_hook_follows_a_subshell_a_pushd_and_a_variable_that_is_set(self):
        write(self.repo, "src/export.py", "def export(): return 1\n")
        elsewhere, name = os.path.dirname(self.repo), os.path.basename(self.repo)
        self.env["WORK"] = elsewhere
        commands = (
            f"( cd {name}; git commit -am wip )",
            f"(cd {name} && git commit -am wip)",
            f"pushd {name}; git commit -am wip",
            f"cd $WORK/{name} && git commit -am wip",
            f"cd ${{WORK}}/{name} && git commit -am wip",
            f"sudo git -C {name} commit -am wip",
        )
        for command in commands:
            answer = self.hook(command, cwd=elsewhere)
            self.assertIsNotNone(answer, command)
            self.assertIn("spec first", answer["permissionDecisionReason"])
        self.assertIsNone(self.hook(f"( cd {name}; ls ); git status", cwd=elsewhere))
        self.assertIsNone(self.hook(f"cd $NOT_SET_ANYWHERE/{name} && git commit -am wip", cwd=elsewhere))

    def test_the_hook_judges_a_command_by_its_subcommand_and_never_by_a_word_in_its_text(self):
        write(self.repo, "src/export.py", "def export(): return 1\n")
        silent = (
            'gh pr list --search "merge conflict"',
            "gh pr view 5",
            "gh pr checks --watch",
            'gh pr comment 5 --body "do not merge; create a follow-up"',
            "gh api repos/o/r/pulls/5/merge",
            'echo "git commit -am wip"',
            "git log --grep commit",
            "git show HEAD -- commit.txt",
            'git status; echo "then: git commit && gh pr merge"',
        )
        for command in silent:
            self.assertIsNone(self.hook(command), command)
        self.assertIsNotNone(self.hook('git commit -am "ok; gh pr list && done"'))

    def test_opening_a_pull_request_whose_text_says_merge_is_a_pull_request_and_not_a_merge(self):
        self.small_task()
        self.finish(VERIFY.replace(R2, R2.replace("| pass | |", "| cannot tell | prod only |")))
        self.push()
        create = 'gh pr create --title "[001] x" --body "Not proven by the loop: R2. A person decides whether to merge."'
        self.assertIsNone(self.hook(create))
        self.assertIn("may not merge", self.hook("gh pr merge --squash")["permissionDecisionReason"])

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

    def test_working_files_in_a_run_folder_of_the_production_repo_are_refused(self):
        self.spec_and_plan()
        write(self.repo, ".run/handoff/T01/impl-notes.md", "notes\n")
        write(self.repo, ".run/progress.md", "progress\n")
        write(self.repo, ".run/handoff/T01/findings-review.md", "findings\n")
        code, out, _ = self.gate("commit")
        self.assertEqual(code, 1)
        for name in (".run/handoff/T01/impl-notes.md", ".run/progress.md", ".run/handoff/T01/findings-review.md"):
            self.assertIn(name, out)
        self.commit("[001] notes in the wrong repo")
        self.assertIn("loop files", self.gate("pr")[1])

    def test_ide_run_configurations_in_a_run_folder_are_allowed(self):
        self.spec_and_plan()
        write(self.repo, ".run/App.run.xml", "<x/>\n")
        write(self.repo, ".run/Server.run.xml", "<x/>\n")
        self.assertEqual(self.gate("commit")[0], 0)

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

    def test_working_files_still_in_the_spec_folder_do_not_stop_a_merge(self):
        self.small_task()
        self.verify()
        self.push()
        self.record("001 verify")
        write(self.spec, ".run/progress.md", "pull request 7 open, waiting for CI\n")
        code, out, err = self.gate("merge")
        self.assertEqual(code, 0, out + err)

    def lock(self, *args):
        """Run check_tests_locked.py lock for the spec folder."""
        return run_script("check_tests_locked.py", "lock", self.spec, "--repo", self.repo, *args, env=self.env)

    def full_task(self):
        """Hand over a test, a fixture and a runner configuration, lock them, then commit them with the code."""
        self.spec_and_plan()
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        write(self.repo, "tests/fixtures/report.json", "{\"rows\": 1}\n")
        write(self.repo, "pytest.ini", "[pytest]\naddopts = -q\n")
        manifest = os.path.join(self.spec, ".run", "handoff", "T01", "tests-lock.json")
        code, out, err = run_script("check_tests_locked.py", "record", "--manifest", manifest, "--repo", self.repo,
                                    "tests/test_export.py")
        self.assertEqual(code, 0, out + err)
        code, out, err = self.lock("--task", "T01", "--manifest", manifest, "--also", "tests/fixtures/report.json",
                                   "pytest.ini")
        self.assertEqual(code, 0, out + err)
        write(self.repo, "src/export.py", "def export(): return 1\n")
        self.commit("[001] T01: export")

    def test_a_late_change_to_a_locked_full_task_test_is_refused_at_pull_request_and_merge(self):
        self.full_task()
        self.finish()
        self.assertEqual(self.gate("merge")[0], 0)
        write(self.repo, "tests/test_export.py", "assert True\n")
        self.refused("commit", "tests locked: tests/test_export.py")
        self.commit("[001] T01: fix CI")
        self.verify()
        self.push()
        self.record("001 verify again")
        self.refused("pr", "tests locked: tests/test_export.py")
        self.refused("merge", "tests locked: tests/test_export.py")

    def test_a_change_to_a_locked_fixture_or_runner_configuration_is_refused(self):
        self.full_task()
        write(self.repo, "tests/fixtures/report.json", "{\"rows\": 0}\n")
        self.refused("commit", "tests locked: tests/fixtures/report.json")
        self.git("checkout", "-q", "--", "tests/fixtures/report.json")
        write(self.repo, "pytest.ini", "[pytest]\naddopts = -q --deselect tests/test_export.py\n")
        self.commit("[001] T01: quieter run")
        self.finish()
        self.refused("merge", "tests locked: pytest.ini")

    def test_a_committed_tests_lock_cannot_be_removed_or_emptied(self):
        self.full_task()
        self.record("001 lock")
        lock = os.path.join(self.spec, "tests-lock.json")
        with open(lock, encoding="utf-8") as handle:
            kept = handle.read()
        os.remove(lock)
        write(self.repo, "tests/test_export.py", "assert True\n")
        self.refused("commit", "was committed in the specs repo and is gone")
        write(self.spec, "tests-lock.json", '{"changes": [], "tasks": {}}\n')
        self.record("001 emptied lock")
        self.commit("[001] T01: weaker test")
        self.finish()
        for event in ("pr", "merge"):
            self.refused(event, "T01 no longer locks tests/test_export.py")
        write(self.spec, "tests-lock.json", kept)
        self.refused("merge", "tests locked: tests/test_export.py differs from the tests lock")

    def test_a_locked_hash_edited_by_hand_is_refused(self):
        self.full_task()
        self.record("001 lock")
        write(self.repo, "tests/test_export.py", "assert True\n")
        head = self.commit("[001] T01: weaker test")
        lock = os.path.join(self.spec, "tests-lock.json")
        with open(lock, encoding="utf-8") as handle:
            data = json.load(handle)
        new = hashlib.sha256(b"assert True\n").hexdigest()
        self.assertNotEqual(data["tasks"]["T01"]["files"]["tests/test_export.py"], new)
        data["tasks"]["T01"]["files"]["tests/test_export.py"] = new
        write(self.spec, "tests-lock.json", json.dumps(data) + "\n")
        self.finish()
        self.assertTrue(head)
        for event in ("commit", "pr", "merge"):
            self.refused(event, "tests/test_export.py has had another hash in the lock than the one first committed")

    def test_a_tests_commit_subject_does_not_authorise_a_changed_locked_test(self):
        self.full_task()
        write(self.repo, "tests/test_export.py", "assert export() in (1, 2)\n")
        self.assertIsNotNone(self.hook('git commit -am "[001] T02 tests: export again"'))
        code, out, _ = run_script("loop_gate.py", "check", "commit", "--tests", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 1, out)
        self.commit("[001] T02 tests: export again")
        self.finish()
        self.refused("merge", "tests locked: tests/test_export.py")

    def test_an_approved_change_to_a_locked_test_passes_and_makes_the_old_verification_stale(self):
        self.full_task()
        self.finish()
        write(self.repo, "tests/test_export.py", "assert export() == 1\nassert export() != 2\n")
        head = self.commit("[001] T02 tests: export again")
        self.assertEqual(self.lock("--task", "T02", "--commit", head)[0], 1)
        code, out, err = self.lock("--task", "T02", "--commit", head, "--reason", "R2 had no negative case",
                                   "--approved-by", "reviewer-agent")
        self.assertEqual(code, 0, out + err)
        self.push()
        self.record("001 lock changed")
        self.refused("merge", "tests-lock.json is not the one that was verified")
        self.verify()
        self.record("001 verify again")
        self.assertEqual(self.gate("merge")[0], 0)

    def test_a_default_branch_that_moved_is_refused_at_merge(self):
        self.small_task()
        self.finish()
        self.assertEqual(self.gate("merge")[0], 0)
        self.git("checkout", "-q", "main")
        write(self.repo, "other.txt", "someone else's change\n")
        self.commit("someone else's change")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "loop/001-export")
        self.refused("merge", "base: origin/main has moved past this branch")
        self.git("merge", "-q", "--no-edit", "origin/main")
        self.verify()
        self.push()
        self.record("001 verify again")
        self.assertEqual(self.gate("merge")[0], 0)

    def test_a_default_branch_never_fetched_is_refused_at_merge(self):
        self.small_task()
        self.finish()
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        self.refused("merge", "base: the default branch has no remote-tracking ref")

    def test_the_hook_notes_that_it_ran_in_the_home_folder_and_never_under_the_working_files(self):
        marker = os.path.join(self.home, "hook-seen.json")
        self.spec_and_plan()
        self.assertIsNone(self.hook("ls"))
        self.assertIsNone(self.hook("git status"))
        with open(marker, encoding="utf-8") as handle:
            seen = json.load(handle)["repos"][self.repo]
        self.assertEqual(seen["calls"], 2)
        self.assertRegex(seen["seen"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(os.listdir(os.path.join(self.spec, ".run")), ["progress.md"])
        self.git("checkout", "-q", "main")
        self.assertIsNone(self.hook("ls"))
        with open(marker, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["repos"][self.repo]["calls"], 2)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("status", "--porcelain", repo=self.specs), "")

    def test_working_files_removed_are_not_brought_back_by_the_hook(self):
        self.spec_and_plan()
        shutil.rmtree(os.path.join(self.spec, ".run"))
        self.assertIsNone(self.hook("ls"))
        self.assertFalse(os.path.exists(os.path.join(self.spec, ".run")))

    def test_a_tests_lock_that_is_not_one_cannot_be_checked(self):
        self.small_task()
        write(self.spec, "tests-lock.json", "{}\n")
        code, _, err = self.gate("commit")
        self.assertEqual(code, 2)
        self.assertIn("not a tests lock", err)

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
        write(self.spec, "tests-lock.json", '{"changes": [], "tasks": {}}\n')
        self.record("001 lock")
        self.refused("merge", "tests-lock.json is not the one that was verified")

    def test_an_unpushed_branch_is_refused_at_merge(self):
        self.small_task()
        self.verify()
        shutil.rmtree(os.path.join(self.spec, ".run"))
        self.record("001 verify")
        for event in ("pr", "merge"):
            self.refused(event, "Push the branch first")

    def test_a_branch_that_differs_from_its_remote_is_refused_at_merge(self):
        self.small_task()
        self.push()
        write(self.repo, "src/export.py", "def export(): return 1  # local only\n")
        self.commit("[001] T01: local only")
        self.verify()
        shutil.rmtree(os.path.join(self.spec, ".run"))
        self.record("001 verify")
        for event in ("pr", "merge"):
            self.refused(event, "local and remote differ")

    def test_malformed_or_incomplete_evidence_is_refused(self):
        cases = (
            (R2.replace("| pass |", "|  |"), "result is ''"),
            (R2.replace("| pass |", "| passed with notes |"), "must be exactly pass, fail or cannot tell"),
            (R2 + "\n" + R2, "R2 has more than one row"),
            (R2 + "\n" + R2.replace("R2", "R7"), "R7 is not a requirement in the spec"),
            (R2.replace("| tests/test_export.py | 1 passed |", "| the unit tests | 1 passed |"), "names no file"),
            (R2.replace("| 1 passed |", "| no |"), "'Ran and passed' says 'no'"),
            (R2.replace("| 1 passed |", "| 0 passed, 3 failed |"), "'Ran and passed' says '0 passed, 3 failed'"),
            (R2.replace("| 1 passed |", "| skipped |"), "'Ran and passed' says 'skipped'"),
            (R2.replace("| 1 passed |", "| . |"), "'Ran and passed' says '.'"),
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
        self.refused("pr", "R1 is 'fail'")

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


    def dry_run(self):
        """Mark the repository as a dry run whose sandbox holds a local origin, and return the sandbox."""
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        sandbox = os.path.realpath(holder.name)
        origin = os.path.join(sandbox, "origin.git")
        self.git("init", "-q", "--bare", origin)
        self.git("remote", "add", "origin", origin)
        self.git("remote", "add", "real", "https://github.com/example/app.git")
        self.git("config", "engineeringloop.dryrun", "true")
        self.git("config", "engineeringloop.sandbox", sandbox)
        return sandbox

    def test_a_dry_run_refuses_everything_that_would_leave_the_machine(self):
        self.dry_run()
        for command in ("git push real loop/001-export", "git push https://github.com/example/app.git HEAD",
                        "git push git@github.com:example/app.git HEAD",
                        "git remote add other https://example.com/x.git",
                        "git remote set-url origin https://example.com/x.git", "gh pr create --fill", "gh pr merge 3",
                        "gh api -X POST repos/example/app/pulls -f title=x",
                        "gh api --method PUT repos/example/app/pulls/3/merge",
                        "git config --unset engineeringloop.dryrun", "git config engineeringloop.sandbox /",
                        "git status && git push real HEAD", f"git -C {self.repo} push real HEAD"):
            answer = self.hook(command)
            self.assertIsNotNone(answer, command)
            self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny", command)
            self.assertIn("This is a dry run; nothing leaves this machine.", answer["permissionDecisionReason"])

    def test_a_dry_run_allows_the_sandboxs_own_origin_and_ordinary_commands(self):
        self.dry_run()
        self.git("checkout", "-q", "-b", "feature")
        for command in ("git push -u origin feature", "git status", "git log --oneline", "git remote -v",
                        "git config --get engineeringloop.dryrun", "gh pr view", "gh api repos/example/app/pulls",
                        "python -m unittest"):
            self.assertIsNone(self.hook(command), command)

    def test_a_repository_that_is_not_marked_is_not_held_to_the_dry_run_rules(self):
        self.git("remote", "add", "real", "https://github.com/example/app.git")
        self.git("checkout", "-q", "-b", "feature")
        for command in ("git push real feature", "git remote add other https://example.com/x.git",
                        "gh pr create --fill",
                        "gh api -X POST repos/example/app/pulls -f title=x"):
            self.assertIsNone(self.hook(command), command)

    DRY_RUN_REFUSED = ("git push real loop/001-export", "git push https://github.com/example/app.git HEAD",
                       "git remote add other https://example.com/x.git", "gh pr create --fill", "gh pr merge 3",
                       "gh api -X POST repos/example/app/pulls -f title=x",
                       "git config --unset engineeringloop.dryrun", "git status && git push real HEAD")
    REDIRECTIONS = (" 2>&1", " > out.txt", " >out.txt 2>&1", " 2>/dev/null", " &> out.txt", " >> log 2>&1",
                    " 2>&1 | tail -3", " |& tee out.txt", " < /dev/null")

    def test_a_redirection_or_pipe_is_not_read_as_an_argument_of_a_push(self):
        self.dry_run()
        self.git("checkout", "-q", "-b", "feature")
        for command in ("git push", "git push origin feature", "git push -u origin feature"):
            for tail in self.REDIRECTIONS:
                self.assertIsNone(self.hook(command + tail), command + tail)
        self.assertIsNone(self.hook("git push origin feature 2>&1 | tee push.log && git status"))
        self.assertIsNone(self.hook("2>&1 git push origin feature"))

    def test_every_dry_run_refusal_still_fires_with_a_redirection_appended(self):
        self.dry_run()
        for command in self.DRY_RUN_REFUSED:
            for tail in self.REDIRECTIONS:
                answer = self.hook(command + tail)
                self.assertIsNotNone(answer, command + tail)
                self.assertIn("This is a dry run", answer["permissionDecisionReason"])
        self.assertIsNotNone(self.hook("git push origin feature 2>&1; git push real HEAD 2>&1"))
        self.assertIsNotNone(self.hook("git push origin feature | git push real HEAD"))

    def test_every_loop_refusal_still_fires_with_a_redirection_appended(self):
        write(self.repo, "src/export.py", "def export(): return 1\n")
        for tail in self.REDIRECTIONS:
            answer = self.hook("git commit -am wip" + tail)
            self.assertIn("spec first", answer["permissionDecisionReason"], tail)
        self.spec_and_plan()
        self.commit("[001] T01: export")
        for command in ("gh pr merge 5", "gh pr create --fill", "gh api -X PUT repos/o/r/pulls/5/merge"):
            for tail in self.REDIRECTIONS:
                self.assertIn("no verify.md", self.hook(command + tail)["permissionDecisionReason"], command + tail)
        self.git("checkout", "-q", "main")
        answer = self.hook("gh pr merge loop/001-export --squash 2>&1")
        self.assertIn("Run it from the branch", answer["permissionDecisionReason"])

    def test_a_redirection_target_that_names_a_command_is_data_and_a_quoted_arrow_is_text(self):
        write(self.repo, "src/export.py", "def export(): return 1\n")
        self.assertIsNone(self.hook("echo hi > 'git commit -am wip'"))
        self.assertIsNotNone(self.hook('git commit -m "a > b; c" 2>&1'))

if __name__ == "__main__":
    unittest.main()
