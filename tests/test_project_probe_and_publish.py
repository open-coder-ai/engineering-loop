"""Tests that the preflight's probe is capped and always counted, and that a failed git step in the specs repo stops."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import test_preflight
from helpers import PY, SCRIPTS, script_command, stand_in, write
from test_project_lock import ProjectCase

sys.path.insert(0, SCRIPTS)
import preflight  # noqa: E402
import project_run  # noqa: E402

BUDGET = "per item [80] agent runs · project [80] sessions · [none] tokens · [none] hours · [0.01] usd"
REPORT = json.dumps({"usage": {"input_tokens": 7, "output_tokens": 3}, "total_cost_usd": 0.42})


class ProbeCap(test_preflight.Case):
    """Check 11's probe gets an item session's dollar cap: what is left of the project's (finding 3)."""

    def probe_usd(self, env=None):
        """Build the default probe command, starting nothing; return (the usd limit it carried, the check's result)."""
        with mock.patch.dict(os.environ, env or {}), \
                mock.patch.object(project_run, "session_argv", wraps=project_run.session_argv) as built, \
                mock.patch("shutil.which", return_value=None):
            found = self.status(preflight.check_agent)
        return (built.call_args[0][4]["usd"] if built.called else None), found

    def test_the_project_usd_cap_rides_on_the_probe_and_the_driver_can_only_narrow_it(self):
        self.set_preflight(Budget=BUDGET)
        self.assertEqual(self.probe_usd()[0], 0.01)
        self.assertEqual(self.probe_usd({project_run.PROBE_USD: "5"})[0], 0.01)
        self.set_preflight(Budget=BUDGET, **{"Per session": "[none] turns · [0.002] usd"})
        self.assertEqual(self.probe_usd()[0], 0.002)
        self.set_preflight(Budget=BUDGET.replace("[0.01]", "[1]"), **{"Per session": "[none] turns · [0.5] usd"})
        self.assertEqual(self.probe_usd()[0], 0.5)
        self.assertEqual(self.probe_usd({project_run.PROBE_USD: "0.04"})[0], 0.04)  # the driver narrows it
        self.assertEqual(self.probe_usd({project_run.PROBE_USD: "5"})[0], 0.5)

    def test_a_remaining_amount_that_is_not_a_positive_number_fails_the_check(self):
        self.set_preflight(Budget=BUDGET)
        for bad in ("x", "0", "-1", "nan"):
            status, message = self.probe_usd({project_run.PROBE_USD: bad})[1]
            self.assertEqual(status, "fail", bad)
            self.assertIn(project_run.PROBE_USD, message)

    def test_the_driver_passes_what_is_left_of_the_project_dollars_at_start_and_on_resume(self):
        seen = []
        cfg = {"suite": [], "usd_cap": 1.0, "session_limits": {"turns": None, "usd": None}}
        ctx = {"sessions_dir": self.tools, "preflight": ["x"], "cfg": cfg}
        status = {"totals": {"sessions": 2, "sessions_costed": 2, "usd": 0.75}}
        with mock.patch.object(project_run, "check_run", side_effect=lambda *a: seen.append(a[4])):
            project_run.run_preflight(ctx)
            project_run.run_preflight(ctx, status=status)
        self.assertEqual([env.get(project_run.PROBE_USD) for env in seen], ["1.0", "0.25"])

    def test_four_failed_starts_use_the_cap_up_and_the_fifth_says_so_plainly(self):
        """D-1: leftover probe records stay against the cap; at the end the check says the dollars are spent."""
        seen = []
        cfg = {"suite": [], "usd_cap": 1.0, "session_limits": {"turns": None, "usd": 2.0}}
        ctx = {"sessions_dir": self.tools, "preflight": ["x"], "cfg": cfg}
        report = '{"usage": {"input_tokens": 7, "output_tokens": 3}, "total_cost_usd": 0.27}'

        def refused(*args):
            """Record what the probe is allowed, then leave a record the refused start never counts."""
            seen.append(args[4].get(project_run.PROBE_USD))
            write(self.tools, f"preflight-probe-{len(seen)}.out", report)

        with mock.patch.object(project_run, "check_run", side_effect=refused):
            for _ in range(5):
                project_run.run_preflight(ctx)
        self.assertEqual(seen, ["1.0", "0.73", "0.46", "0.19", "0.000001"])
        self.set_preflight(Budget=BUDGET.replace("[0.01]", "[1]"))
        status, message = self.probe_usd({project_run.PROBE_USD: "0.000001"})[1]
        self.assertEqual(status, "fail")
        self.assertIn("the project's dollars are spent (0.999999 of 1 usd used by earlier sessions and probes)", message)
        self.assertNotIn("hook", message)

    def test_a_project_cap_too_small_for_one_probe_says_so_and_never_blames_the_hook(self):
        self.set_preflight(Budget=BUDGET)
        status, message = self.probe_usd({project_run.PROBE_USD: "0.000001"})[1]
        self.assertEqual(status, "fail")
        self.assertIn("dollars", message)
        self.assertNotIn("hook", message)


class ProbeRecord(test_preflight.Case):
    """The probe records its attempt before it runs, and the driver counts it whether the preflight passes or not."""

    def ctx_for(self):
        """Return a driver context whose sessions folder is new."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        return {"sessions_dir": folder, "preflight": ["x"], "cfg": {"suite": []}}

    def status_now(self):
        """Return a status with nothing counted."""
        return {"totals": {"sessions": 0, "sessions_measured": 0, "sessions_costed": 0, "usd": 0.0, "tokens": None}}

    def test_the_attempt_is_on_disk_when_the_agent_starts_and_kept_when_it_is_cut_off(self):
        out = os.path.join(self.tools, "probe.out")
        log = os.path.join(self.tools, "saw")
        slow = stand_in(self.tools, "slow", "#!{python}\nimport os, time\nopen(%r, 'w').write(str(os.path.exists("
                        "os.environ[%r])))\ntime.sleep(30)\n" % (log, project_run.PROBE_OUT))
        with mock.patch.dict(os.environ, {project_run.PROBE_OUT: out}):
            status, _ = self.status(preflight.check_agent, agent_command=f"{script_command(slow)} __PROMPT__ __MODE__",
                                    timeout=2)
        self.assertEqual(status, "fail")
        with open(log, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "True")
        with open(out, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "")

    def test_a_probe_whose_preflight_fails_is_counted_with_its_cost(self):
        ctx, status = self.ctx_for(), self.status_now()

        def ran_then_failed(*args):
            """Write the probe's report, as preflight.py does, then fail the preflight."""
            write(os.path.dirname(args[4][project_run.PROBE_OUT]), os.path.basename(args[4][project_run.PROBE_OUT]),
                  REPORT)
            raise project_run.Stopped("preflight no longer passes", "a person")
        with mock.patch.object(project_run, "check_run", side_effect=ran_then_failed):
            with self.assertRaises(project_run.Stopped):
                project_run.run_preflight(ctx, status=status)
            with self.assertRaises(project_run.Stopped):
                project_run.run_preflight(ctx, status=status)  # a retry neither deletes nor recounts the first
        totals = status["totals"]
        self.assertEqual((totals["probe_sessions"], totals["tokens"]), (2, 20))
        self.assertEqual((totals["sessions"], totals["sessions_costed"]), (0, 0))  # probes are not item sessions
        self.assertAlmostEqual(totals["usd"], 0.84)

    def test_a_cut_off_probe_is_counted_as_a_probe_of_unknown_cost(self):
        ctx, status = self.ctx_for(), self.status_now()

        def cut_off(*args):
            """Leave only the attempt record, as a probe killed mid-run does."""
            write(os.path.dirname(args[4][project_run.PROBE_OUT]), os.path.basename(args[4][project_run.PROBE_OUT]),
                  "")
            raise project_run.Refused("preflight could not run")
        with mock.patch.object(project_run, "check_run", side_effect=cut_off), \
                self.assertRaises(project_run.Refused):
            project_run.run_preflight(ctx, status=status)
        totals = status["totals"]
        self.assertEqual((totals["probe_sessions"], totals["sessions"], totals["sessions_costed"],
                          totals["sessions_measured"]), (1, 0, 0, 0))

    def test_a_probe_from_a_start_that_failed_is_counted_by_the_next_start_once(self):
        ctx = self.ctx_for()

        def ran_then_failed(*args):
            """Write the probe's report, then fail the preflight."""
            path = args[4][project_run.PROBE_OUT]
            write(os.path.dirname(path), os.path.basename(path), REPORT)
            raise project_run.Stopped("preflight no longer passes", "a person")
        with mock.patch.object(project_run, "check_run", side_effect=ran_then_failed), \
                self.assertRaises(project_run.Stopped):
            project_run.run_preflight(ctx)  # start: no status yet
        status = self.status_now()
        project_run.count_probes(ctx, status)
        project_run.count_probes(ctx, status)
        self.assertEqual((status["totals"]["probe_sessions"], status["totals"]["usd"]), (1, 0.42))
        self.assertEqual(status["totals"]["sessions"], 0)


class SpecsCommit(ProjectCase):
    """publish() and add_to_project_lock() stop on a failed git step in the specs repo (finding 5)."""

    def setUp(self):
        """Hold a driver context whose state record is outside the specs repo, and lock the specs repo's index."""
        super().setUp()
        home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        self.ctx = {"specs": self.specs, "folder": self.project, "status": os.path.join(self.project_dir, "status.json"),
                    "status_md": os.path.join(self.project_dir, "status.md"),
                    "state": os.path.join(home, "x.state.json"), "sessions_dir": os.path.join(home, "s")}
        self.head = self.git("rev-parse", "HEAD", repo=self.specs)

    def lock_index(self):
        """Leave an index.lock in the specs repo, as a crashed or concurrent git does."""
        index = os.path.join(self.git("rev-parse", "--absolute-git-dir", repo=self.specs), "index.lock")
        write(os.path.dirname(index), "index.lock", "")
        self.addCleanup(os.remove, index)

    def test_publish_stops_when_the_status_files_cannot_be_staged(self):
        write(self.project_dir, "status.json", "{}\n")
        write(self.project_dir, "status.md", "# status\n")
        self.lock_index()
        with self.assertRaisesRegex(project_run.Refused, "cannot stage the status files"):
            project_run.publish(self.ctx, "test")
        self.assertEqual(self.git("rev-parse", "HEAD", repo=self.specs), self.head)

    def test_the_lock_update_stays_pending_when_the_lock_cannot_be_staged(self):
        self.lock_index()
        with self.assertRaisesRegex(project_run.Refused, "cannot stage the project tests lock"):
            project_run.add_to_project_lock(self.ctx, self.first, "001-a")
        with open(self.ctx["state"], encoding="utf-8") as handle:
            state = json.load(handle)
        self.assertEqual(state["lock_update"], "001-a")
        self.assertNotIn("tests-lock.json", state.get("files") or {})

    def test_the_lock_update_stays_pending_when_the_commit_does_not_hold_the_lock_written(self):
        write(self.specs, ".gitignore", "tests-lock.json\n")  # git add of an ignored path fails: nothing committed
        with self.assertRaisesRegex(project_run.Refused, "cannot stage the project tests lock"):
            project_run.add_to_project_lock(self.ctx, self.first, "001-a")
        with mock.patch.object(project_run, "stage", return_value=False):
            with self.assertRaisesRegex(project_run.Refused, "last commit is not the one project-add wrote"):
                project_run.add_to_project_lock(self.ctx, self.first, "001-a")


if __name__ == "__main__":
    unittest.main()
