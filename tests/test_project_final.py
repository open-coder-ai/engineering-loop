"""Tests for the project-level checks: the gate's rule 1 over the project lock, rule 7, and project_verify.py."""
import json
import os
import sys
import tempfile

import test_project_deliver
from helpers import SCRIPTS, run_script, write
from test_project_item import BASE, ItemRepo
from test_project_run import BACKLOG, preflight

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import project_run  # noqa: E402
import project_verify  # noqa: E402
from helpers import person_only  # noqa: E402
from seal_helpers import approve_change  # noqa: E402

RECORD = project_verify.RECORD
BRIEF = "# Brief\n\n## Goals\n| ID | Goal | Milestone |\n| --- | --- | --- |\n| G1 | It exports | M1 |\n"
RULES = ("# Rules\n| ID | Rule | Enforced by | Rule test (path) | From item |\n| --- | --- | --- | --- | --- |\n"
         "| P1 | Exports stay CSV | test | tests/test_p1.py | W001 |\n\n## Sensitive paths\nnone\n")
HUMAN = "# Human checks\n| ID | Check | Why only a person | Items | When |\n| --- | --- | --- | --- | --- |\n" \
        "| H1 | Open the export | taste | W001 | before the final merge |\n"
BACKLOG_TWO = "\n### W002: Second\n- After: W001\n- Goals: G1 · Rules: P1\n"
BACKLOG_ONE = "# Backlog\n\n## M1: one\n\n### W001: Export\n- After: none\n- Goals: G1 · Rules: P1\n"
SUITE = "python check.py"
FILES = {"brief.md": BRIEF, "rules.md": RULES, "human-checks.md": HUMAN, "backlog.md": BACKLOG_ONE}


class FinalRepo(ItemRepo):
    """A project branch with one delivered item, an approved project folder, its status and a drafted record."""

    def setUp(self):
        """Commit an item on the project branch, approve the folder, write status.json and the record."""
        super().setUp()
        self.link()
        self.git("checkout", "-q", BASE)
        write(self.repo, "src/w1.py", "x = 1\n")
        self.tip = self.commit("W001")
        self.git("push", "-q", "origin", BASE)
        self.project_dir = os.path.join(self.folder, "project")
        self.text = preflight(**{"Unit tests": f"`{SUITE}`"})
        for name, body in {**FILES, "preflight.md": self.text}.items():
            write(self.project_dir, name, body)
        self.approval_hash = self.approve_all()
        self.set_status()
        self.draft()

    def approve_all(self):
        """Write approval.json with the hash of every project file; return its sha256."""
        files = {name: check_backlog.sha256(os.path.join(self.project_dir, name)) for name in (*FILES, "preflight.md")}
        write(self.project_dir, "approval.json", json.dumps({"approved_by": "a person", "files": files}))
        return project_verify.sha256(os.path.join(self.project_dir, "approval.json"))

    def set_status(self, **items):
        """Write status.json: W001 merged at the project branch tip, unless an item's entry is replaced."""
        entries = {"W001": {"state": "merged", "commit": self.tip, "reason": None}, **items}
        write(self.project_dir, "status.json", json.dumps({"project": "demo", "branch": BASE,
                                                           "approval": self.approval_hash, "items": entries}))

    def draft(self, commands=((SUITE, "ok"),), stub=False):
        """Write the record the driver would write now, and commit the specs repo."""
        text = project_verify.build(self.folder, self.repo, list(commands))
        write(self.folder, RECORD, text if stub else self.judged(text))
        self.save()

    @staticmethod
    def judged(text):
        """Return a drafted record with the verifier's judgement filled in over every stub row."""
        text = text.replace(f"| cannot tell | {project_verify.NOT_YET} |", "| pass | checked |")
        text = text.replace("| tests/test_p1.py |  | cannot tell |",
                            "| tests/test_p1.py | Ran 3 tests in 0.1s OK | pass |")
        return text.replace("not yet checked", "none")

    def save(self):
        """Commit everything in the specs repo."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "change", "--allow-empty", repo=self.specs)

    def record(self):
        """Return the record's text."""
        with open(os.path.join(self.folder, RECORD), encoding="utf-8") as handle:
            return handle.read()

    def check(self):
        """Run project_verify.py check; return (exit code, output)."""
        code, out, err = run_script("project_verify.py", "check", self.folder, "--repo", self.repo, env=self.env)
        return code, out + err

    def refused(self, text):
        """Assert that the check refuses with a line holding the text."""
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn(text, out)

    def final(self, *extra):
        """Run the gate's pull request check from the project branch, into the default branch."""
        return run_script("loop_gate.py", "check", "pr", "--repo", self.repo, "--base", "main", *extra, env=self.env)


class ProjectVerify(FinalRepo):
    """project_verify.py: the record is checked against status.json, git, the approval and the lock."""

    def test_an_added_package_is_in_the_drafted_record_and_a_record_without_it_is_refused(self):
        self.set_status(W001={"state": "merged", "commit": self.tip, "reason": None,
                              "packages": [{"file": "requirements.txt", "what": "requests"}]})
        self.draft()
        self.assertIn(f"## {project_verify.PACKAGES}", self.record())
        self.assertIn("| W001 | requirements.txt | requests |", self.record())
        self.assertEqual(self.check()[0], 0)
        write(self.folder, RECORD, self.record().replace("requests", "other"))
        self.save()
        self.refused(project_verify.PACKAGES)

    def test_a_current_record_passes_and_the_stamp_names_the_head_the_approval_and_the_lock(self):
        code, out = self.check()
        self.assertEqual((code, out.strip()), (0, "project verify: pass"))
        stamp = run_script("project_verify.py", "stamp", self.folder, "--repo", self.repo, env=self.env)[1]
        self.assertIn(f"Commit verified: {self.tip} · Approval: sha256 {self.approval_hash} · Project lock: sha256 none",
                      stamp)
        self.assertIn("Items: 1 · Merged: 1 · Failed: 0 · Parked: 0 · Blocked: 0", stamp)

    def test_a_missing_record_is_refused(self):
        os.remove(os.path.join(self.folder, RECORD))
        self.save()
        self.refused("project-verify.md is missing")

    def test_a_record_that_is_not_committed_as_it_is_on_disk_is_refused(self):
        write(self.folder, RECORD, self.record() + "<!-- edited -->\n")
        self.refused("is not committed in the specs repo as it is on disk")

    def test_a_record_for_an_earlier_head_is_stale(self):
        write(self.repo, "src/w2.py", "x = 2\n")
        self.commit("later")
        self.git("push", "-q", "origin", BASE)
        self.refused("the record verified")

    def test_an_item_table_that_differs_from_status_json_is_refused_in_each_column(self):
        original = self.record()
        for old, new in ((f"| W001 | merged | {self.tip} |", f"| W001 | parked | {self.tip} |"),
                         (f"| W001 | merged | {self.tip} |", f"| W001 | merged | {'a' * 40} |"),
                         ("| W001 | merged |", "| W002 | merged |")):
            write(self.folder, RECORD, original.replace(old, new))
            self.save()
            self.refused("item table")
        write(self.folder, RECORD, original.replace("| W001 | merged", "| W001 | merged | x | y | z\n| W009 | merged"))
        self.save()
        self.refused("item table")

    def test_a_status_that_differs_from_the_record_is_refused_and_so_is_one_that_names_a_commit_git_lacks(self):
        self.set_status(W001={"state": "failed", "commit": None, "reason": "no"})
        self.save()
        self.refused("item table: the row of W001 differs from status.json")
        self.set_status(W001={"state": "merged", "commit": "c" * 40, "reason": None})
        self.draft()
        self.refused("its commit is not on project/demo in git")

    def test_the_counts_the_approval_the_lock_and_the_commands_are_each_checked(self):
        original = self.record()
        write(self.folder, RECORD, original.replace("Merged: 1", "Merged: 2"))
        self.save()
        self.refused("item counts differ")
        write(self.folder, RECORD, original)
        self.save()
        write(self.project_dir, "tests-lock.json", json.dumps({"tasks": {}, "changes": []}) + "\n")
        self.refused("not the project lock that was verified")
        os.remove(os.path.join(self.project_dir, "tests-lock.json"))
        self.draft(commands=())
        self.refused(f"`{SUITE}` is in preflight.md's suite but has no 'pass' row")
        self.draft(commands=((SUITE, "ok"), ("python other.py", "ok")))
        write(self.folder, RECORD, self.record().replace("| python other.py | pass", "| python other.py | fail"))
        self.save()
        self.refused("is 'fail', not pass")
        write(self.project_dir, "brief.md", BRIEF + "\nchanged\n")
        self.refused("project approval: brief.md was changed after approval")

    def test_every_goal_and_every_rule_needs_one_row_with_a_result(self):
        original = self.record()
        write(self.folder, RECORD, original.replace("| G1 | It exports", "| G7 | It exports"))
        self.save()
        self.refused("every goal: G1 has no row")
        write(self.folder, RECORD, original.replace("| pass | checked |", "| perhaps | checked |"))
        self.save()
        self.refused("every goal: G1 result is 'perhaps'")
        write(self.folder, RECORD, original.replace("| tests/test_p1.py | Ran 3 tests in 0.1s OK | pass |",
                                                     "| tests/test_p1.py | yes | pass |"))
        self.save()
        self.refused("every rule: P1 is a pass but names no rule test")

    def test_a_record_with_a_missing_section_is_refused(self):
        write(self.folder, RECORD, self.record().replace("## Scope", "## Elsewhere"))
        self.save()
        self.refused("the section '## Scope' is missing")

    def approve_two(self):
        """Approve a backlog of W001 and W002 and point status.json at the new approval."""
        write(self.project_dir, "backlog.md", BACKLOG_ONE + BACKLOG_TWO)
        self.approval_hash = self.approve_all()

    def test_an_item_dropped_from_status_and_the_record_is_refused_and_an_extra_one_is_too(self):
        self.approve_two()
        self.set_status(W002={"state": "failed", "commit": None, "reason": "no"})
        self.draft()
        self.assertEqual(self.check()[0], 0, self.check()[1])
        self.set_status()
        self.draft()
        self.refused("status.json: W002 is in the approved backlog but is not listed")
        self.refused("item table: W002 is in the approved backlog but is not listed")
        self.set_status(W002={"state": "failed", "commit": None, "reason": "no"},
                        W009={"state": "failed", "commit": None, "reason": "no"})
        self.draft()
        self.refused("W009 is not in the approved backlog and is not a repair item")

    def test_a_repair_item_beside_the_backlog_is_accepted(self):
        self.set_status(R001={"state": "failed", "commit": None, "reason": "no"})
        self.draft()
        code, out = self.check()
        self.assertEqual((code, out.strip()), (0, "project verify: pass"))

    def test_two_items_naming_one_commit_are_refused_and_so_are_commits_not_in_one_line(self):
        self.approve_two()
        self.set_status(W002={"state": "merged", "commit": self.tip, "reason": None})
        self.draft()
        self.refused("W002 and W001 name the same commit")
        self.git("checkout", "-q", "-b", "side", f"{self.tip}~1")
        write(self.repo, "src/side.py", "x = 3\n")
        side = self.commit("side")
        self.git("checkout", "-q", BASE)
        self.git("merge", "-q", "--no-edit", "side")
        self.git("push", "-q", "origin", BASE)
        self.set_status(W002={"state": "merged", "commit": side, "reason": None})
        self.draft()
        self.refused("are not in one line")

    def test_a_record_that_still_holds_stub_rows_is_refused(self):
        self.draft(stub=True)
        for text in ("every goal: G1 is still the driver's stub", "every rule: P1 is still the driver's stub",
                     "scope: the line is still the stub"):
            self.refused(text)
        write(self.folder, RECORD, self.record().replace("| W001 | merged |", "| [W001] | merged |"))
        self.save()
        self.refused("still holds the template's placeholder text")


class FinalPullRequest(FinalRepo):
    """Rule 7: a pull request from the project branch into the default branch."""

    COMMAND = f"gh pr create --base main --head {BASE} --fill"

    def test_a_current_record_lets_the_pull_request_through_at_the_check_and_the_hook(self):
        self.assertEqual(self.final()[0], 0)
        self.assertIsNone(self.hook(self.COMMAND))
        self.assertIsNone(self.hook("gh pr create --fill"))

    def test_a_missing_or_stale_or_unequal_record_refuses_it_at_the_check_and_the_hook(self):
        write(self.repo, "src/w2.py", "x = 2\n")
        self.commit("later")
        self.git("push", "-q", "origin", BASE)
        code, out, _ = self.final()
        self.assertEqual(code, 1)
        self.assertIn("final pull request: the record verified", out)
        for command in (self.COMMAND, "gh pr create --fill", f"gh pr create --base=main --head {BASE}"):
            self.assertIn("final pull request:", self.hook(command)["permissionDecisionReason"], command)
        os.remove(os.path.join(self.folder, RECORD))
        self.save()
        self.assertIn("is missing", self.final()[1])
        self.draft()
        self.git("checkout", "-q", "--detach", f"origin/{BASE}~1")
        self.git("checkout", "-q", BASE)
        write(self.folder, RECORD, self.record().replace("| W001 | merged", "| W001 | failed"))
        self.save()
        self.assertEqual(self.final()[0], 1)

    def test_a_gh_api_pull_request_create_is_judged_like_gh_pr_create(self):
        os.remove(os.path.join(self.folder, RECORD))
        self.save()
        post = f"gh api repos/o/r/pulls -f title=t -f head={BASE}"
        for command in (f"{post} -f base=main",
                        f"gh api -X POST repos/o/r/pulls -F base=main -f head={BASE} -f title=t",
                        f"gh api --method=POST repos/o/r/pulls?x=1 --raw-field base=main -f title=t"):
            self.assertIn("final pull request:", self.hook(command)["permissionDecisionReason"], command)
        self.assertIsNone(self.hook(f"{post} -f base=release"))
        self.assertIsNone(self.hook("gh api repos/o/r/pulls"))
        write(self.repo, ".git/info/exclude", "pr.json\n")
        write(self.repo, "pr.json", json.dumps({"title": "t", "head": BASE, "base": "main"}))
        refused = self.hook("gh api repos/o/r/pulls --input pr.json")
        self.assertIn("final pull request:", refused["permissionDecisionReason"])
        self.draft()
        self.assertIsNone(self.hook(f"{post} -f base=main"))

    def test_a_pull_request_into_another_branch_is_not_judged(self):
        os.remove(os.path.join(self.folder, RECORD))
        self.save()
        self.assertEqual(self.final("--base", "main")[0], 1)
        code, out, err = run_script("loop_gate.py", "check", "pr", "--repo", self.repo, "--base", "release", env=self.env)
        self.assertEqual(code, 0, out + err)
        self.assertIsNone(self.hook(f"gh pr create --base release --head {BASE} --fill"))

    def test_a_head_that_is_not_checked_out_is_asked_to_be_run_from_its_branch(self):
        self.git("checkout", "-q", "main")
        refused = self.hook(f"gh pr create --base main --head {BASE} --fill")
        self.assertIn("is not the branch checked out here", refused["permissionDecisionReason"])

    def test_a_merge_of_the_project_branch_into_the_default_branch_is_refused_whatever_the_record_says(self):
        for command in ("gh pr merge 5 --squash", "gh api -X PUT repos/o/r/pulls/5/merge"):
            refused = self.hook(command, FAKE_GH_HEAD=BASE, FAKE_GH_BASE="main")
            self.assertIn("default-merge", refused["permissionDecisionReason"], command)

    def test_a_repo_the_loop_does_not_know_is_not_judged(self):
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        plain = os.path.realpath(elsewhere.name)
        self.git("init", "-q", "-b", "project/x", repo=plain)
        write(plain, "a.txt", "a\n")
        self.git("add", "-A", repo=plain)
        self.git("commit", "-q", "-m", "a", repo=plain)
        env = {"ENGINEERING_LOOP_HOME": home.name, "ENGINEERING_LOOP_SPECS": ""}
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": self.COMMAND},
                   "cwd": plain}
        code, out, err = run_script("loop_gate.py", "hook", env=env, stdin=json.dumps(payload))
        self.assertEqual((code, out.strip()), (0, ""), err)


class ProjectLockRule(test_project_deliver.DeliverCase):
    """Rule 1 over the project lock: refused on an item, silent on a single run."""

    def setUp(self):
        """Lock and deliver W001's test, then start W002 from the project branch."""
        super().setUp()
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--task", "T01", "--also",
                                    "tests/test_export.py", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.verify_again()
        self.assertIsNone(self.deliver())
        self.second = self.item("more", "W002")
        write(self.second, "spec.md", "# Spec\n")

    def refused(self, event, *extra):
        """Assert that the gate's check of an event refuses with the project lock; return its output."""
        code, out, err = self.gate(event, *extra)
        self.assertEqual(code, 1, out + err)
        self.assertIn("tests/test_export.py", out)
        self.assertIn("project lock", out)
        return out

    def test_an_edit_of_an_earlier_locked_test_is_refused_at_commit_push_pr_and_merge(self):
        write(self.repo, "tests/test_export.py", "assert True  # loosened\n")
        self.refused("commit")
        self.commit(f"[{self.number}] T01 tests: relabelled")
        for event, extra in (("push", ()), ("pr", ("--base", BASE)), ("merge", ("--base", BASE))):
            self.refused(event, *extra)

    def test_a_deleted_locked_test_is_refused(self):
        self.git("rm", "-q", "tests/test_export.py")
        self.commit(f"[{self.number}] T01 tests: relabelled")
        self.refused("push")

    @person_only
    def test_a_correction_an_agent_recorded_is_never_accepted_whoever_it_names(self):
        write(self.repo, "tests/test_export.py", "assert True  # corrected\n")
        self.commit(f"[{self.number}] T01 tests: corrected")
        approve_change(self, self.second, self.repo, ["tests/test_export.py"], env=self.env)  # for reviewer-agent
        for approver in ("reviewer-agent", "person:owner", "person:Dev"):
            code, out, err = run_script("check_tests_locked.py", "lock", self.second, "--task", "T01", "--also",
                                        "tests/test_export.py", "--repo", self.repo, "--reason", "the test was wrong",
                                        "--approved-by", approver, env={**self.env, **test_project_deliver.shell_of(approver)})
            self.assertEqual(code, 0, out + err)
            self.refused("push")
            self.refused("merge", "--base", BASE)
            os.remove(os.path.join(self.second, "tests-lock.json"))

    def test_an_item_that_leaves_the_locked_tests_alone_is_not_refused_by_the_project_lock(self):
        write(self.repo, "tests/test_more.py", "assert True  # more\n")
        self.commit(f"[{self.number}] T01 tests: more")
        for event, extra in (("push", ()), ("pr", ("--base", BASE))):
            self.assertNotIn("project lock", self.gate(event, *extra)[1])
        write(self.repo, "src/export.py", "def export(): return 'changed'\n")
        self.assertNotIn("project lock", self.gate("commit")[1])

    def test_a_single_run_is_silent_whatever_it_does_to_the_same_files(self):
        code, shown, err = self.reserve("plain")
        self.assertEqual(code, 0, err)
        self.git("checkout", "-q", "--no-track", "-b", shown["branch"], "main")
        write(self.repo, "tests/test_export.py", "assert True  # single run\n")
        self.commit(f"[{shown['spec number']}] T01 tests: single")
        for event in ("push", "pr"):
            self.assertNotIn("project lock", self.gate(event)[1])
        self.assertNotIn("project lock", self.gate("commit")[1])

    def test_the_driver_and_the_gate_agree_on_the_same_edit(self):
        write(self.repo, "tests/test_export.py", "assert True  # loosened\n")
        self.commit(f"[{self.number}] T01 tests: relabelled")
        self.refused("push")
        self.assertIsNotNone(project_run.locked_test_changed(
            self.ctx, self.second, self.project_tip, self.git("rev-parse", "HEAD")))
