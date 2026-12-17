"""RH: a park stops the driver, so a person can unpark the item and resume delivers it from the same project tip."""
import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, write
import test_project_deliver
import test_project_unpark

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_trust  # noqa: E402

BACKLOG = [{"id": "W001", "after": []}, {"id": "W002", "after": ["W001"]}, {"id": "W003", "after": ["W001"]}]
LIMITS = {"sessions": None, "tokens": None, "hours": None}


class ParkStops(test_project_deliver.ProjectLock):
    """W001 is delivered and locked; W002 changes W001's locked test (approved by reviewer-agent); W003 is separate."""

    driver_ctx = test_project_unpark.Unpark.driver_ctx
    states = test_project_unpark.Unpark.states
    unpark = test_project_unpark.Unpark.unpark

    def setUp(self):
        """Build W002 with its approved lock and merged result; W003 has not run; save the driver's status."""
        super().setUp()
        self.ctx = self.loop_ctx()
        self.status.update(project="demo", approval="a" * 64, stopped=None, streak=0, repair=None, session=None,
                           incomplete=False, final_pr=None, plugin_sha256=project_trust.plugin_digest(),
                           delivered_tip=self.first_tip, totals={
                               "agent_runs": 0, "tokens": None, "cache_read_tokens": 0, "sessions": 0,
                               "sessions_measured": 0, "sessions_costed": 0, "usd": 0.0,
                               "started_at": project_run.now()})
        self.status["items"].update(
            W001={**project_run.new_item(), "state": "merged", "commit": self.first_tip},
            W002={**project_run.new_item(), "state": "ready", "base": self.first_tip, "floor": int(self.number) - 1},
            W003=project_run.new_item())
        project_run.save(self.ctx, self.status)
        self.correct_earlier_test("reviewer-agent")
        self.spec = self.second_spec
        self.verify_again()
        write(self.second_spec, "result.json", json.dumps({"item": "W002", "state": "merged", "commit": self.tip,
                                                           "reason": None}))
        self.commit_specs()
        self.sessions = []

    def loop_ctx(self):
        """Return a driver process's context with the loop's settings: stop after 3, no budget."""
        ctx = self.driver_ctx()
        return {**ctx, "backlog": BACKLOG, "cfg": {**ctx["cfg"], "stop_after": 3, "limits": LIMITS}}

    def session(self, ctx, status, prompt, entry=None, attempt=False):
        """Stand in for W003's agent session: build W003 on the project tip, lock its test, verify, write the result."""
        if attempt:
            entry["attempts"] += 1  # run_session counts the attempt as it launches
        self.assertIn("--item W003", prompt, "only W003 needs a session; W002's result is there")
        self.sessions.append(project_run.project_tip(ctx, status))
        spec = self.start("W003", "later")
        write(self.repo, "tests/test_later.py", "assert True  # W003\n")
        self.commit(f"[{self.number}] T01 tests: W003's test")
        write(self.repo, "src/later.py", "x = 3\n")
        self.commit(f"[{self.number}] T01: W003")
        self.lock(spec, "T01", "tests/test_later.py")
        self.spec = spec
        self.verify_again()
        write(spec, "result.json", json.dumps({"item": "W003", "state": "merged", "commit": self.tip, "reason": None}))
        self.commit_specs()

    def run_loop(self):
        """Run the driver's loop as start and resume do (the approval check and the final record are stood in for)."""
        out = io.StringIO()
        with mock.patch.object(project_run, "check_project"), \
                mock.patch.object(project_run, "run_session", side_effect=self.session), \
                mock.patch.object(project_run, "finish", return_value=0), contextlib.redirect_stdout(out):
            code = project_run.loop(self.ctx, self.status, BACKLOG)
        return code, out.getvalue()

    def resume(self):
        """Load the status as a new driver process does and run the loop."""
        self.ctx = self.loop_ctx()
        self.status = project_run.load_status(self.ctx)
        return self.run_loop()

    def test_a_park_stops_the_driver_and_unpark_then_resume_delivers_every_item(self):
        code, out = self.run_loop()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.states(), {"W001": "merged", "W002": "parked", "W003": "ready"}, out)
        self.assertEqual(self.sessions, [], "W003 must not start after W002 parks")
        self.assertEqual(self.project_head(), self.first_tip)
        stopped = self.status["stopped"]
        self.assertIn("W002 is parked: changes an earlier item's locked test tests/test_export.py", stopped["reason"])
        self.assertIn("a person to read the reason; once its change is approved, a person runs project_run.py unpark "
                      "--item W002 --repo PATH [--split SPLIT], then project_step.py resume (the lead) or project_run.py resume",
                      stopped["needs"])
        self.assertEqual(project_run.load_status(self.loop_ctx())["stopped"], stopped, "saved")
        code, said = self.unpark(test_project_unpark.PERSON)
        self.assertEqual(code, 0, said)
        code, out = self.resume()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.states(), {"W001": "merged", "W002": "merged", "W003": "merged"}, out)
        w002 = self.status["items"]["W002"]["commit"]
        self.assertEqual(self.sessions, [w002], "W003 starts from W002's delivered tip")
        self.assertEqual(self.project_head(), self.status["items"]["W003"]["commit"])
        self.assertTrue(project_run.is_ancestor(self.repo, w002, self.project_head()))
        self.assertIn("W003:T01", self.lock_file()["tasks"])

    def test_a_failed_item_keeps_todays_behaviour_the_driver_goes_on(self):
        lock = os.path.join(self.second_spec, "tests-lock.json")
        with open(lock, encoding="utf-8") as handle:
            data = json.load(handle)
        for change in data["changes"]:
            change["approved_by"] = "implementer"  # no approved correction: the project lock check fails the item
        write(self.second_spec, "tests-lock.json", json.dumps(data, indent=2, sort_keys=True) + "\n")
        self.commit_specs()
        code, out = self.run_loop()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.states(), {"W001": "merged", "W002": "failed", "W003": "merged"}, out)
        self.assertEqual(self.sessions, [self.first_tip])
        self.assertEqual(self.status["streak"], 0, "W003 merged after the failed W002")

    def test_a_park_that_is_not_a_tests_lock_park_stops_without_naming_unpark(self):
        self.status["items"]["W002"]["base"] = self.git("commit-tree", "HEAD^{tree}", "-m", "not on the branch")
        project_run.save(self.ctx, self.status)
        code, out = self.run_loop()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.states(), {"W001": "merged", "W002": "parked", "W003": "ready"}, out)
        self.assertEqual(self.status["stopped"], {"reason": "W002 is parked: project branch moved",
                                                  "needs": "the lead: project_step.py resume, then project_step.py retry --item W002"})
        self.assertEqual(self.sessions, [])


for _name in [name for name in dir(test_project_deliver.ProjectLock) if name.startswith("test_")]:
    setattr(ParkStops, _name, None)  # the fixture's own tests run in test_project_deliver; not callable, not collected


if __name__ == "__main__":
    unittest.main()
