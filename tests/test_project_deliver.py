"""Tests for the driver's delivery of an item, run against the real loop_gate.py on a real item, with no stand-in."""
import json
import os
import sys
from unittest import mock

from helpers import PY, SCRIPTS, run_script, seal, write
from test_loop_gate import SPEC, VERIFY
from test_project_item import BASE, RULES, ItemRepo

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import project_run  # noqa: E402
from helpers import person_only  # noqa: E402
from seal_helpers import agent_call, approve_for  # noqa: E402


def shell_of(approver):
    """Return the shell markers a lock approved by this name is recorded with: a person's own terminal for 'person:'.

    check_tests_locked.py refuses a person's name from an agent's shell, so these tests write such a record as a
    person (or a hand edit) would, to show what delivery does with it.
    """
    person = approver.strip().lower().startswith("person:")
    return {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""} if person else {}


class DeliverCase(ItemRepo):
    """An item built and verified as a run builds it, handed to deliver() with the gate the driver really runs."""

    locks_tests = True  # the build skill locks the tests commit's files; False builds an item that never did

    def lock_tests(self):
        """Lock the files of the item's tests commit, as the build skill does, then verify again."""
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--task", "T01", "--commit",
                                    self.git("rev-parse", "HEAD~1"), "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.verify_again()

    def setUp(self):
        """Build a verified item on its branch and the context the driver would hold."""
        super().setUp()
        self.link()
        self.spec = self.item()
        self.build(self.spec, "export")
        if self.locks_tests:
            self.lock_tests()
        self.patch = mock.patch.dict(os.environ, self.env)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.ctx = {**loop_paths.resolve(self.repo, self.specs), "gate_check": project_run.GATE_CHECK,
                    "cfg": {"default": "main", "suite": [f"{PY} -c pass"], "hours": 1.0}}
        self.status = {"branch": BASE, "items": {"W001": {**project_run.new_item(), "state": "running",
                                                          "base": self.project_tip}}}
        self.tip = self.git("rev-parse", "HEAD")

    def deliver(self, commit=None):
        """Run deliver() for W001 and return its outcome."""
        result = {"item": "W001", "state": "merged", "commit": commit or self.tip, "reason": None}
        return project_run.deliver(self.ctx, self.status, "W001", result, self.spec)

    def project_head(self):
        """Return where the project branch is on the bare origin."""
        return self.git("ls-remote", "--heads", "origin", BASE).split()[0]

    def commit_specs(self):
        """Commit the spec folder in the specs repo."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "--allow-empty", "-m", "change", repo=self.specs)  # a lock again may change nothing

    def verify_again(self):
        """Stamp and write verify.md for the current head, push the branch, commit the record, as a run does."""
        code, stamp, err = run_script("verify_record.py", "stamp", self.spec, "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, err)
        agent_call(self, self.spec, self.repo, "verifier-agent", env=self.env,
                   work=lambda: write(self.spec, "verify.md", VERIFY.replace("__STAMP__", stamp.strip()) + RULES))
        seal(self.spec)
        self.git("push", "-q", "origin", "HEAD")
        self.commit_specs()
        self.tip = self.git("rev-parse", "HEAD")


class Deliver(DeliverCase):
    """deliver() on one item."""

    def test_a_correct_item_is_delivered_by_fast_forward(self):
        self.assertIsNone(self.deliver())
        self.assertEqual(self.project_head(), self.tip)

    def test_the_driver_records_the_commit_it_ran_green_and_a_red_suite_leaves_no_record(self):
        self.ctx["cfg"]["suite"] = [f"{PY} -c 'import sys; sys.exit(1)'"]
        self.assertEqual(self.deliver()[0], "failed")
        self.assertNotIn("suite_green", self.ctx)
        self.ctx["cfg"]["suite"] = [f"{PY} -c pass"]
        self.assertIsNone(self.deliver())
        self.assertEqual(self.ctx["suite_green"], (self.tip, (f"{PY} -c pass",)))

    def assertRefused(self, outcome, finding):
        """The gate refused the tip, and the driver's reason says which finding, not only that it refused."""
        self.assertEqual(outcome[0], "failed")
        self.assertTrue(outcome[1].startswith("loop_gate.py check merge refuses the item tip: "), outcome)
        self.assertIn(finding, outcome[1])

    def test_a_forged_verify_record_that_only_names_the_commit_is_refused(self):
        write(self.spec, "verify.md", f"Commit verified: {self.tip}\n")
        self.commit_specs()
        outcome = self.deliver()
        self.assertRefused(outcome, "verified: verify.md: R1 has no row")
        self.assertEqual(self.project_head(), self.project_tip)

    def test_an_item_that_edits_an_earlier_locked_test_is_refused(self):
        write(self.repo, "tests/test_export.py", "assert True  # loosened\n")
        self.commit(f"[{self.number}] T02: loosen the test")
        self.verify_again()
        outcome = self.deliver()
        self.assertRefused(outcome, "tests locked: tests/test_export.py differs from the tests lock")
        self.assertEqual(self.project_head(), self.project_tip)

    def test_a_commit_another_item_already_holds_is_refused(self):
        self.status["items"]["W000"] = {**project_run.new_item(), "state": "merged", "commit": self.tip}
        outcome = self.deliver()
        self.assertEqual(outcome[0], "failed")
        self.assertIn("is already held by W000", outcome[1])
        self.assertEqual(self.project_head(), self.project_tip)

    def test_an_item_branch_that_does_not_descend_from_the_project_tip_is_parked_when_no_base_was_kept(self):
        self.git("checkout", "-q", "--detach", f"origin/{BASE}")
        write(self.repo, "later.md", "another item merged\n")
        later = self.commit("another item")
        self.git("push", "-q", "origin", f"{later}:refs/heads/{BASE}")
        self.git("checkout", "-q", f"loop/{self.number}-export")
        self.status["items"]["W001"]["base"] = None
        self.assertEqual(self.deliver(), ("parked", "project branch moved"))
        self.assertEqual(self.project_head(), later)


class ProjectLock(DeliverCase):
    """An item delivered after an earlier one, with the real gate and the real project lock check."""

    def setUp(self):
        """Lock and deliver W001, then start W002 from the project branch."""
        super().setUp()
        self.lock(self.spec, "T01", "tests/test_export.py")
        self.verify_again()
        self.assertIsNone(self.deliver())
        self.first_tip = self.tip
        self.second_spec = self.start("W002", "more")

    def lock(self, spec, task, *files):
        """Lock files in an item's spec folder, as the build skill does."""
        code, out, err = run_script("check_tests_locked.py", "lock", spec, "--task", task, "--also", *files,
                                    "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)

    def start(self, item, slug):
        """Reserve an item on the project branch as it now stands; return its spec folder."""
        spec = self.item(slug, item)
        write(spec, "spec.md", SPEC)
        write(spec, "plan.md", "# Plan\n")
        return spec

    def finish(self, spec, item="W002"):
        """Verify and push the second item, commit its records, and return deliver()'s outcome for it."""
        self.spec = spec
        self.verify_again()
        result = {"item": item, "state": "merged", "commit": self.tip, "reason": None}
        self.status["items"][item] = {**project_run.new_item(), "state": "running", "base": self.first_tip}
        return project_run.deliver(self.ctx, self.status, item, result, spec)

    def lock_file(self):
        """Return the project lock as written."""
        with open(os.path.join(self.folder, "project", "tests-lock.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_an_item_that_edits_an_earlier_items_locked_test_under_a_tests_subject_is_refused(self):
        write(self.repo, "tests/test_export.py", "assert True  # loosened\n")
        self.commit(f"[{self.number}] T01 tests: relabelled")
        outcome = self.finish(self.second_spec)
        self.assertEqual(outcome[0], "failed")
        self.assertIn("project tests lock", outcome[1])
        self.assertIn("tests/test_export.py", outcome[1])
        self.assertEqual(self.project_head(), self.first_tip)

    def test_an_item_that_deletes_an_earlier_items_locked_test_is_refused(self):
        self.git("rm", "-q", "tests/test_export.py")
        self.commit(f"[{self.number}] T01 tests: relabelled")
        found = project_run.lock_refusal(self.ctx, self.second_spec, self.git("rev-parse", "HEAD"))
        self.assertIn("no longer a regular file", found)
        outcome = self.finish(self.second_spec)
        self.assertEqual(outcome[0], "failed")
        self.assertEqual(self.project_head(), self.first_tip)

    def correct_earlier_test(self, approver):
        """Edit the earlier locked test and record a correction approved by the given name."""
        write(self.repo, "tests/test_export.py", "assert True  # corrected\n")
        self.commit(f"[{self.number}] T01 tests: corrected")
        approve_for(self, self.second_spec, self.repo, ["--approved-by", approver], env=self.env)
        code, out, err = run_script("check_tests_locked.py", "lock", self.second_spec, "--task", "T01", "--also",
                                    "tests/test_export.py", "--repo", self.repo, "--reason", "the test was wrong",
                                    "--approved-by", approver, env={**self.env, **shell_of(approver)})
        self.assertEqual(code, 0, out + err)

    def test_an_edit_with_a_recorded_approved_correction_is_parked(self):
        self.correct_earlier_test("reviewer-agent")
        outcome = self.finish(self.second_spec)
        self.assertEqual(outcome[0], "parked")
        self.assertIn("a person must approve the correction", outcome[1])
        self.assertIn("tests/test_export.py", outcome[1])
        self.assertEqual(self.project_head(), self.first_tip)

    @person_only
    def test_a_self_recorded_owner_approval_is_parked(self):
        self.correct_earlier_test("person:owner")
        outcome = self.finish(self.second_spec)
        self.assertEqual(outcome[0], "parked")
        self.assertIn("changes an earlier item's locked test tests/test_export.py", outcome[1])
        self.assertEqual(self.project_head(), self.first_tip)

    def test_an_item_that_edits_an_earlier_items_source_is_delivered(self):
        write(self.repo, "src/export.py", "def export(): return 'changed by W002'\n")
        self.commit(f"[{self.number}] T01: change the earlier code")
        self.assertIsNone(self.finish(self.second_spec))
        self.assertEqual(self.project_head(), self.tip)

    def test_delivery_adds_the_items_entries_to_the_project_lock_and_commits_them(self):
        self.assertEqual(sorted(self.lock_file()["tasks"]), ["W001:T01"])
        write(self.repo, "tests/test_more.py", "assert True  # more\n")
        self.commit(f"[{self.number}] T01 tests: more")
        self.lock(self.second_spec, "T01", "tests/test_more.py")
        self.assertIsNone(self.finish(self.second_spec))
        self.assertEqual(sorted(self.lock_file()["tasks"]), ["W001:T01", "W002:T01"])
        self.assertEqual(self.git("status", "--porcelain", "--", "project/tests-lock.json", repo=self.folder), "")


class EarlierItemLeftOutOfTheProjectLock(DeliverCase):
    """C1: an earlier merged item that the project lock never received."""

    def test_the_drivers_own_lock_check_names_it(self):
        """The driver's check passed no spec number, so only the gate saw an item left out."""
        ProjectLock.lock(self, self.spec, "T01", "tests/test_export.py")
        self.verify_again()
        with mock.patch.object(project_run, "add_to_project_lock"):
            self.assertIsNone(self.deliver())
        second = ProjectLock.start(self, "W002", "more")
        found = project_run.lock_refusal(self.ctx, second, self.git("rev-parse", "HEAD"))
        self.assertIn("W001 (001-export) is merged but its tests are not in the project lock", found or "")
