"""Carbon 6: a person unparks an item whose approved tests lock changes an earlier item's test; resume delivers it."""
import argparse
import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script, write
import test_project_deliver
from test_project_deliver import shell_of

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402
import project_run  # noqa: E402
import project_unpark  # noqa: E402
import project_trust  # noqa: E402
from helpers import person_only  # noqa: E402

PERSON = shell_of("person:alice")
AGENT = {**PERSON, "CLAUDECODE": "1"}
BACKLOG = [{"id": "W001", "after": []}, {"id": "W002", "after": ["W001"]}, {"id": "W003", "after": ["W002"]}]


class Unpark(test_project_deliver.ProjectLock):
    """W001 is delivered and locked; W002 adds a test to W001's locked file with a person-approved lock."""

    def setUp(self):
        """Build W002 with its approved lock and result, give the driver its status and record, and park it."""
        super().setUp()
        self.ctx = self.driver_ctx()
        entry = {**project_run.new_item(), "state": "ready", "base": self.first_tip,
                 "floor": int(self.number) - 1}
        self.status.update(project="demo", approval="a" * 64, stopped=None, streak=0, repair=None, session=None,
                           incomplete=False, final_pr=None, plugin_sha256=project_trust.plugin_digest(),
                           delivered_tip=self.first_tip, totals={
                               "agent_runs": 0, "tokens": None, "cache_read_tokens": 0, "sessions": 0,
                               "sessions_measured": 0, "sessions_costed": 0, "usd": 0.0,
                               "started_at": project_run.now()})
        self.status["items"].update(W001={**project_run.new_item(), "state": "merged", "commit": self.first_tip},
                                    W002=entry, W003=project_run.new_item())
        project_run.save(self.ctx, self.status)
        write(self.repo, "tests/test_export.py", "assert True  # export\nassert 2 == 2  # W002's case\n")
        self.commit(f"[{self.number}] T01 tests: add W002's case to the export test")
        code, out, err = run_script("check_tests_locked.py", "lock", self.second_spec, "--task", "T01", "--also",
                                    "tests/test_export.py", "--repo", self.repo, "--reason", "W002 adds a case",
                                    "--approved-by", "person:alice", env={**self.env, **PERSON})
        self.assertEqual(code, 0, out + err)
        self.spec = self.second_spec
        self.verify_again()
        write(self.second_spec, "result.json", json.dumps({"item": "W002", "state": "merged", "commit": self.tip,
                                                           "reason": None}))
        self.commit_specs()
        self.drive()
        self.assertEqual(self.states(), {"W001": "merged", "W002": "parked", "W003": "blocked"})
        self.assertIn("changes an earlier item's locked test tests/test_export.py",
                      self.status["items"]["W002"]["reason"])
        self.assertEqual(self.project_head(), self.first_tip)

    def driver_ctx(self):
        """Return the context a driver process builds for this project, with the test's suite and backlog."""
        args = argparse.Namespace(repo=self.repo, specs=None, agent="claude", agent_command=None, gh="gh",
                                  backlog_check=None, preflight=None, gate_check=None)
        return {**project_run.context(args), "cfg": self.ctx["cfg"], "backlog": BACKLOG}

    def drive(self):
        """Run the driver's step for W002 as resume does (the approval check is the only stand-in)."""
        with mock.patch.object(project_run, "check_project"), contextlib.redirect_stdout(io.StringIO()):
            project_run.drive_item(self.ctx, self.status, "W002", "unused: the result is there")

    def states(self):
        """Return {item: state}."""
        return {name: entry["state"] for name, entry in self.status["items"].items()}

    def unpark(self, env):
        """Run project_run.py unpark --item W002 in this shell; return (exit code, output)."""
        out = io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = project_run.main(["unpark", "--item", "W002", "--repo", self.repo])
        return code, out.getvalue()

    def resume(self):
        """Load the status as a new driver process does, settle it, and run W002 when it is ready."""
        self.ctx = self.driver_ctx()
        self.status = project_run.load_status(self.ctx)
        project_run.settle(self.status, BACKLOG)
        if self.status["items"]["W002"]["state"] in ("ready", "running"):
            self.drive()
            project_run.settle(self.status, BACKLOG)

    @person_only
    def test_unparked_by_a_person_the_item_is_delivered_on_resume(self):
        code, out = self.unpark(PERSON)
        self.assertEqual(code, 0, out)
        self.assertIn("tests/test_export.py", out)
        self.assertIn("approved by person:alice: W002 adds a case", out)
        self.assertIn("next: project_step.py resume (the lead session), or project_run.py resume", out)  # C-S, S-L3
        self.resume()
        self.assertEqual(self.states(), {"W001": "merged", "W002": "merged", "W003": "ready"},
                         self.status["items"]["W002"]["reason"])
        self.assertEqual(self.project_head(), self.tip)
        self.assertIn("W002:T01", self.lock_file()["tasks"])

    @person_only
    def test_without_unpark_the_item_stays_parked(self):
        self.resume()
        self.assertEqual(self.states(), {"W001": "merged", "W002": "parked", "W003": "blocked"})
        self.assertEqual(self.project_head(), self.first_tip)

    @person_only
    def test_unpark_in_an_agents_shell_is_refused_and_changes_nothing(self):
        with open(self.ctx["state"], encoding="utf-8") as handle:
            record = handle.read()
        code, out = self.unpark(AGENT)
        self.assertEqual(code, 2, out)
        self.assertIn("unpark is for a person's own terminal", out)
        with open(self.ctx["state"], encoding="utf-8") as handle:
            self.assertEqual(handle.read(), record)
        self.resume()
        self.assertEqual(self.states()["W002"], "parked")

    @person_only
    def test_an_acceptance_holds_only_for_the_lock_the_person_saw(self):
        self.assertEqual(self.unpark(PERSON)[0], 0)
        path = os.path.join(self.second_spec, "tests-lock.json")
        with open(path, encoding="utf-8") as handle:
            lock = json.load(handle)
        lock["changes"][0]["reason"] = "rewritten after the person looked"
        write(self.second_spec, "tests-lock.json", json.dumps(lock, indent=2, sort_keys=True) + "\n")
        self.commit_specs()
        self.resume()
        self.assertEqual(self.states()["W002"], "parked")
        self.assertEqual(self.project_head(), self.first_tip)

    @person_only
    def test_the_gate_takes_the_acceptance_at_merge_for_the_accepted_commit_only_never_at_commit(self):
        def edits(unparked):
            found = loop_gate.rule_project_lock(self.repo, self.second_spec, int(self.number),
                                                ["tests/test_export.py"], None, unparked=unparked)
            return [line for line in found if "this change edits it" in line]
        self.assertTrue(edits(True))
        self.assertEqual(self.unpark(PERSON)[0], 0)
        self.assertEqual(edits(True), [])
        self.assertTrue(edits(False), "a commit in an item session is still refused")
        write(self.repo, "src/later.py", "x = 1\n")
        self.commit(f"[{self.number}] T01: a commit after the person looked")
        self.assertTrue(edits(True), "another head commit is not the one accepted")

    def hand_accept(self):
        """Set W002's tests_accepted and state in status.json by hand, as an agent would, without the driver."""
        path = os.path.join(self.folder, "project", "status.json")
        with open(path, encoding="utf-8") as handle:
            status = json.load(handle)
        status["items"]["W002"].update(tests_accepted=project_unpark.lock_digest(self.second_spec), state="running")
        write(self.folder, "project/status.json", json.dumps(status, indent=2) + "\n")

    @person_only
    def test_a_hand_edited_acceptance_unparks_nothing_in_the_driver_or_the_gate(self):
        self.hand_accept()
        self.assertFalse(project_unpark.accepted(self.second_spec, self.tip, self.ctx["state"]))
        found = loop_gate.rule_project_lock(self.repo, self.second_spec, int(self.number), ["tests/test_export.py"],
                                            None, unparked=True)
        self.assertTrue([line for line in found if "this change edits it" in line])
        with self.assertRaises(project_run.StateChanged):
            self.resume()
        self.assertEqual(self.project_head(), self.first_tip)

    @person_only
    def test_an_acceptance_counts_only_while_the_record_holds_that_status(self):
        self.assertEqual(self.unpark(PERSON)[0], 0)
        self.assertTrue(project_unpark.accepted(self.second_spec, self.tip, self.ctx["state"]))
        with open(self.ctx["state"], encoding="utf-8") as handle:
            record = json.load(handle)
        record["files"]["status.json"] = ["0" * 64]
        write(os.path.dirname(self.ctx["state"]), os.path.basename(self.ctx["state"]), json.dumps(record))
        self.assertFalse(project_unpark.accepted(self.second_spec, self.tip, self.ctx["state"]))
        self.assertFalse(project_unpark.accepted(self.second_spec, self.first_tip, None), "another commit")

    @person_only
    def test_an_acceptance_excuses_only_the_files_the_accepted_lock_approves_a_change_to(self):
        """C9: it used to excuse any earlier item's locked test the item's range changes, whatever the lock said."""
        self.assertEqual(self.unpark(PERSON)[0], 0)
        other = os.path.join("tests", "test_other.py")
        self.assertEqual(project_unpark.uncovered(self.second_spec, self.tip, ["tests/test_export.py"], self.repo), [])
        self.assertEqual(project_unpark.uncovered(self.second_spec, self.tip, [other], self.repo), [other])
        self.assertEqual(project_unpark.uncovered(self.second_spec, self.first_tip, ["tests/test_export.py"],
                                                  self.repo), ["tests/test_export.py"], "not the content approved")
        held = {"tests/test_export.py": "0" * 64, other: "0" * 64}
        diff = (0, f"{other}\0tests/test_export.py")
        with mock.patch.object(project_run.check_tests_locked, "locked_files", return_value=held), \
                mock.patch.object(project_run, "run_git", return_value=diff):
            self.assertEqual(project_run.locked_test_changed(self.ctx, self.second_spec, self.first_tip, self.tip),
                             other)
        with mock.patch.object(project_run.check_tests_locked, "locked_files", return_value={"tests/test_export.py": "0"}):
            self.assertIsNone(project_run.locked_test_changed(self.ctx, self.second_spec, self.first_tip, self.tip))
        gate = loop_gate.rule_project_lock(self.repo, self.second_spec, int(self.number),
                                           ["tests/test_export.py"], None, unparked=True)
        self.assertEqual([line for line in gate if "this change edits it" in line], [])

    @person_only
    def test_only_a_parked_item_with_a_committed_lock_is_unparked(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, PERSON), contextlib.redirect_stderr(out):
            self.assertEqual(project_run.main(["unpark", "--item", "W001", "--repo", self.repo]), 2)
        self.assertIn("W001 is not a parked item of this project (merged)", out.getvalue())
        write(self.second_spec, "tests-lock.json", "{}\n")
        code, said = self.unpark(PERSON)
        self.assertEqual(code, 2, said)
        self.assertIn("not committed in the specs repo as it is on disk", said)


for _name in [name for name in dir(test_project_deliver.ProjectLock) if name.startswith("test_")]:
    setattr(Unpark, _name, None)  # the fixture's own tests run in test_project_deliver; not callable, not collected


if __name__ == "__main__":
    unittest.main()
