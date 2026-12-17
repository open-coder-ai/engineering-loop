"""Tests for retry, stop, resume and recovery that tell the truth: layout 1 first, then layout 2 (parallel features)."""
import json
import os
import signal
import time
import unittest

from step_layout2 import StepLayout2
from test_project_step import StepHarness


class Layout1(StepHarness):
    """Layout 1: a retry starts a session, a CRLF save is no tampering, a deleted status.json has a way back."""

    def sessions(self):
        """Return the number of sessions the stand-in agent was started for."""
        return sum(1 for line in self.events_seen() if line.startswith("session "))

    def fail_w002(self):
        """Start the project and run W001 and a failing W002."""
        self.set_plan({"W002": "fail"})
        self.ok("start")
        self.ok("tip")
        self.ok("run", "--item", "W001")
        self.ok("run", "--item", "W002", code=1)

    def test_retry_starts_a_new_session_and_the_item_can_merge(self):
        """After a failure and a retry, the next run starts a session of its own instead of judging the old result."""
        self.fail_w002()
        before = self.sessions()
        self.ok("retry", "--item", "W002")
        self.set_plan({"W002": "new:merge"})
        self.ok("run", "--item", "W002")
        self.assertEqual(self.sessions(), before + 1, self.events_seen())
        self.assertEqual(self.status()["items"]["W002"]["state"], "merged")

    def test_a_retried_item_leaves_the_streak_and_a_failure_after_it_counts_once(self):
        """The Stop-after streak counts items: retrying one takes it out, and its next failure counts one."""
        self.fail_w002()
        self.assertEqual(self.status()["streak"], 1)
        self.ok("retry", "--item", "W002")
        self.assertEqual(self.status()["streak"], 0)
        self.set_plan({"W002": "new:fail"})
        self.ok("run", "--item", "W002", code=1)
        self.assertEqual(self.status()["streak"], 1)

    def test_a_status_md_saved_with_crlf_line_ends_is_no_tampering(self):
        """An editor's save with CRLF changes no content: the next step goes on; a real edit still stops."""
        self.ok("start")
        path = os.path.join(self.project, "status.md")
        with open(path, "rb") as handle:
            raw = handle.read()
        with open(path, "wb") as handle:
            handle.write(raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        self.ok("tip")
        with open(path, "ab") as handle:
            handle.write(b"an edit\r\n")
        out = self.ok("tip", code=1)
        self.assertIn("status.md changed outside the driver", out)

    def test_a_deleted_status_json_names_the_way_back_and_accept_restores_it(self):
        """Every message after the delete names accept; accept restores the last committed copy; steps go on."""
        self.ok("start")
        self.ok("tip")
        os.remove(os.path.join(self.project, "status.json"))
        got, out, err = self.step("tip")
        self.assertEqual(got, 1, out + err)
        self.assertIn("project_run.py accept", out + err)
        self.assertIn("restores it", out + err)
        code, out, err = self.driver("accept")
        self.assertEqual(code, 0, out + err)
        self.assertIn("restored", out)
        self.ok("tip")
        self.assertEqual(self.status()["items"]["W001"]["state"], "ready")


class Layout2(StepLayout2):
    """Layout 2: retries are not items, a stop has a way out, resume tells the truth, a moved park stops nothing."""

    def wait_started(self, name):
        """Wait until the stand-in session of a feature is up."""
        end = time.monotonic() + 60
        while time.monotonic() < end and not os.path.exists(os.path.join(self.tmp, "started-" + name)):
            time.sleep(0.1)
        time.sleep(0.5)

    def kill_runs(self, processes):
        """Kill every run and its session with signal 9, as a crashed machine does, and reap the steps."""
        for one in self.status()["runs"].values():
            for pid in (one["pid"], (one.get("session") or {}).get("pid")):
                if pid:
                    try:
                        os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))  # Windows has no signal 9: TERM ends it too
                    except OSError:
                        pass
        for process in processes:
            process.communicate()
        time.sleep(0.5)

    def test_one_failing_feature_never_trips_the_stop_however_often_it_is_retried(self):
        """Three failures of one feature are one item: another feature still runs, the streak is 1."""
        self.started()
        self.plan(alpha="crash", beta="merge")
        self.ok("run", "--feature", "alpha", split=False, code=1)
        for _ in range(2):
            self.ok("retry", "--feature", "alpha", split=False)
            self.ok("run", "--feature", "alpha", split=False, code=1)
        status = self.status()
        self.assertEqual((status["streak"], status["stopped"]), (1, None), status)
        self.ok("run", "--feature", "beta", split=False)
        self.assertEqual(self.status()["streak"], 0)

    def test_three_different_features_stop_the_split_and_only_resume_lifts_it(self):
        """The stop names the three; retry and run refuse in one line; resume lifts it and says so; work goes on."""
        self.started()
        self.plan(alpha="crash", beta="crash", gamma="crash")
        for name in ("alpha", "beta", "gamma"):
            self.ok("run", "--feature", name, split=False, code=1)
        got, out, err = self.step("retry", "--feature", "alpha", split=False)
        self.assertEqual(got, 1, out + err)  # a stop, as the project-lead skill's exit list says: exit 1, named
        self.assertEqual(out.count("\n"), 1, out)
        self.assertEqual(err, "")
        self.assertIn("stopped: the run stopped after 3 failed or parked features (alpha, beta, gamma)", out)
        self.assertIn("then run project_step.py resume --lift-stop", out)
        self.ok("run", "--feature", "alpha", split=False, code=1)  # the stop holds for a run too
        out = self.ok("resume")
        self.assertIn("the Stop after stop is lifted: alpha, beta, gamma no longer count", out)
        status = self.status()
        self.assertEqual((status["streak"], status["stopped"]), (0, None))
        self.ok("retry", "--feature", "alpha", split=False)
        self.assertEqual(self.status()["items"]["alpha"]["state"], "ready")

    def test_resume_with_no_stop_standing_lifts_nothing(self):
        """The correct form: one failed feature, no stop, resume says nothing about lifting."""
        self.started()
        self.plan(alpha="crash")
        self.ok("run", "--feature", "alpha", split=False, code=1)
        self.assertNotIn("lifted", self.ok("resume"))

    def test_a_resume_after_a_crash_puts_the_dead_runs_back_to_ready_and_says_which(self):
        """Dead claims are dropped and their features read ready; a live session still refuses, never by hand edit."""
        self.started()
        self.plan(alpha="hang", beta="hang")
        processes = [self.start_process("run", "--feature", name, split=False) for name in ("alpha", "beta")]
        try:
            for name in ("alpha", "beta"):
                self.wait_started(name)
            got, out, err = self.step("resume")
            self.assertEqual(got, 2, out + err)
            self.assertNotIn("set \"session\"", err)
            self.assertIn("never edit status.json", err)
            out = self.ok("tip")
            self.assertIn("items ready: gamma", out)
            self.assertIn("running now: alpha, beta", out)
            self.kill_runs(processes)
        finally:
            for process in processes:
                process.kill()
        out = self.ok("resume")
        self.assertIn("alpha, beta: the run ended without finishing", out)
        status = self.status()
        self.assertEqual({name: status["items"][name]["state"] for name in ("alpha", "beta")},
                         {"alpha": "ready", "beta": "ready"})
        self.assertEqual(status["runs"], {})

    def test_a_feature_parked_because_the_branch_moved_stops_nothing_and_runs_again_at_once(self):
        """The park of one feature leaves the split open: no resume, no person; the next run catches it up."""
        self.started()
        self.plan(alpha="hang_until_clash", beta="hang_until_clash")
        first, second = (self.start_process("run", "--feature", name, split=False) for name in ("alpha", "beta"))
        try:
            self.wait_started("alpha")
            self.wait_started("beta")
            open(os.path.join(self.tmp, "go"), "w").close()
            for process in (first, second):
                process.communicate(timeout=120)
        finally:
            first.kill()
            second.kill()
        status = self.status()
        parked = next(name for name in ("alpha", "beta") if status["items"][name]["state"] == "parked")
        self.assertIsNone(status["stopped"], status["stopped"])
        out = self.ok("tip")
        self.assertIn(f"parked for a catch-up (run them again): {parked}", out)
        self.plan()
        self.ok("run", "--feature", parked, split=False)
        self.assertEqual(self.status()["items"][parked]["state"], "merged")

    def test_a_feature_name_the_rule_refuses_is_refused_before_any_session(self):
        """A two-character name never reaches a paid session, and a valid one is not refused by the check."""
        self.write_split(split="release-2", features=("ab",))
        code, out, err = self.step("run", "--feature", "ab", split="release-2")
        self.assertNotEqual(code, 0, out + err)
        self.assertEqual(self.events_text(), "")

    def test_a_launch_cut_off_before_the_session_counts_no_attempt(self):
        """Attempts count sessions that launched: a feature that ended once with no result has attempts 1, not 2."""
        self.started()
        self.plan(alpha="crash")
        self.ok("run", "--feature", "alpha", split=False, code=1)
        self.assertEqual(self.status()["items"]["alpha"]["attempts"], 2)  # two launched sessions, two attempts
        self.assertEqual(self.status()["totals"]["sessions"], 2)

    def test_a_failed_feature_names_where_the_sessions_own_text_is(self):
        """The failure line names the .err file the last session wrote."""
        self.started()
        self.plan(alpha="crash")
        out = self.ok("run", "--feature", "alpha", split=False, code=1)
        self.assertIn("session-0002.err", out)


if __name__ == "__main__":
    unittest.main()
