"""Tests for project_step.py on a layout-2 split: run --feature in a work checkout of its own, start, tip, finish."""
import contextlib
import os
import subprocess
import sys
import time
import unittest

from helpers import SCRIPTS, person_only
from step_layout2 import StepLayout2


class Basic(StepLayout2):
    """One feature through start, tip and run."""

    def test_a_feature_runs_in_its_own_checkout_and_is_delivered(self):
        """The session starts in <home>/work/<project>/<feature> with the feature's name in its environment."""
        self.started()
        out = self.ok("run", "--feature", "alpha", split=False)
        status = self.status()
        self.assertEqual(status["items"]["alpha"]["state"], "merged", out)
        work = os.path.realpath(os.path.join(self.home, "work", "demo", "alpha"))
        self.assertIn(f"session alpha catch=0 cwd={work} project_dir={work} feature_env=alpha", self.events_text())
        self.assertFalse(os.path.exists(work), "the delivered feature's checkout is removed")


class Commands(StepLayout2):
    """The commands take a split (or find it), and the person steps are the person's."""

    def test_tip_resume_and_finish_take_the_only_started_split_and_refuse_when_there_are_several(self):
        """No --split: one started split is the one; none or two refuse and name the choice."""
        self.ok("tip", split=False, code=2)
        self.ok("start")
        self.ok("tip", split=False)
        self.write_split("release-2", ("delta",))
        self.ok("start", split="release-2")
        got, out, err = self.step("tip", split=False)
        self.assertEqual(got, 2, out + err)
        self.assertIn("release-1, release-2", err)
        self.assertEqual(self.step("tip", split="release-2")[0], 0)

    def test_run_finds_the_split_from_the_feature_and_refuses_a_name_that_is_not_one(self):
        """The feature's name is unique in the project, so it names its split; --item is layout 1's flag."""
        self.started()
        got, out, err = self.step("run", "--feature", "nosuch", split=False)
        self.assertEqual(got, 2, out + err)
        self.assertIn("no feature", err)
        got, out, err = self.step("run", "--item", "W001", split=False)
        self.assertEqual(got, 2, out + err)
        self.assertIn("--feature", err)

    def test_start_refuses_without_an_origin_and_says_why(self):
        """OQ-8: a split's features run in checkouts cloned from the origin, so no origin, no start."""
        self.git("remote", "remove", "origin")
        got, out, err = self.step("start")
        self.assertEqual(got, 2, out + err)
        self.assertIn("origin", err)
        self.assertFalse(os.path.exists(os.path.join(self.project, self.SPLIT, "status.json")))

    def test_start_and_run_refuse_a_legacy_split(self):
        """A migrated, finished layout-1 project (legacy: yes in split.md) is never started or run."""
        with open(os.path.join(self.project, self.SPLIT, "split.md"), "a", encoding="utf-8") as handle:
            handle.write("legacy: yes\n")
        for command in (("start",), ("run", "--feature", "alpha")):
            got, out, err = self.step(*command, split=command[0] == "start")
            self.assertEqual(got, 2, out + err)
            self.assertIn("legacy", err)

    @person_only
    def test_reopen_is_a_persons_step_and_ship_is_too(self):
        """A person's shell reopens and ships; an agent's shell without the person's Allow is refused."""
        self.started()
        self.ok("run", "--feature", "alpha", split=False)
        self.ok("finish", code=1)  # incomplete: the other features never ran, the record is still written
        self.assertIn("closed", self.status())
        agent = {**self.env, "CLAUDECODE": "1"}
        for command in (self.argv("reopen"),
                        [sys.executable, os.path.join(SCRIPTS, "loop_features.py"), "ship", self.SPLIT, "--repo",
                         self.repo, "--specs", self.specs]):
            done = subprocess.run(command, capture_output=True, text=True, env=agent, check=False)
            self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
            self.assertIn("closed", self.status())
        self.ok("reopen")
        self.assertNotIn("closed", self.status())
        self.ok("finish", code=1)
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "loop_features.py"), "ship", self.SPLIT,
                               "--repo", self.repo, "--specs", self.specs], capture_output=True, text=True,
                              env=self.env, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(self.status()["shipped"])


class TwoSessions(StepLayout2):
    """Design 4.2: whether run_session accepts two live sessions in one split."""

    def wait_for(self, names, limit=60):
        """Wait until the stand-in agent of each named feature has started."""
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if all(os.path.exists(os.path.join(self.tmp, "started-" + name)) for name in names):
                return
            time.sleep(0.1)
        self.fail("the sessions did not both start")

    def test_two_features_of_one_split_have_two_live_sessions_at_once_and_both_deliver(self):
        """Both sessions are on record while both live, each in its own checkout; both are counted and merged."""
        self.started()
        self.plan(alpha="hang_until", beta="hang_until")
        first, second = (self.start_process("run", "--feature", name, split=False) for name in ("alpha", "beta"))
        try:
            self.wait_for(("alpha", "beta"))
            status = self.status()
            for _ in range(100):  # the second session is on record a moment after its process started
                if len([one for one in (status.get("runs") or {}).values() if one.get("session")]) == 2:
                    break
                time.sleep(0.1)
                status = self.status()
            self.assertEqual(sorted(name for name, one in status["runs"].items() if one.get("session")),
                             ["alpha", "beta"], status)
            self.assertEqual(len({one["session"]["pid"] for one in status["runs"].values()}), 2)
            with open(os.path.join(self.project, self.SPLIT, "status.md"), encoding="utf-8") as handle:
                shown = handle.read()  # status.md shows each live session, with its process and its feature
            self.assertEqual(shown.count("Session running"), 2, shown)
            for name, one in status["runs"].items():
                self.assertIn(f"({name}): process {one['session']['pid']} since", shown)
            self.assertEqual(status["totals"]["sessions"], 2)
            self.assertEqual(len(os.listdir(os.path.join(self.home, "work", "demo"))), 2)
            open(os.path.join(self.tmp, "go"), "w").close()
            outputs = [process.communicate(timeout=120) for process in (first, second)]
        finally:
            for process in (first, second):
                process.kill()
        # alpha delivered first; beta was cut from the branch before that, so its delivery finds the branch moved: the
        # driver merges it in itself (the two share no file), so both end merged, with no catch-up session
        self.assertEqual([first.returncode, second.returncode], [0, 0], outputs)
        status = self.status()
        states = {name: (status["items"][name]["state"], status["items"][name]["reason"]) for name in ("alpha", "beta")}
        self.assertEqual(sorted(states.values(), key=str), [("merged", None), ("merged", None)])
        self.assertEqual(status["totals"]["sessions"], 2)
        self.assertIsNone(status["session"])
        self.assertEqual(status["runs"], {})

    def test_a_feature_parked_because_the_branch_moved_runs_a_catch_up_session_and_is_delivered(self):
        """When git cannot merge the branch in (both features edit one file), run --feature on the parked feature
        starts a session that merges it; every delivery check runs on the new tip."""
        self.started()
        self.plan(alpha="hang_until_clash", beta="hang_until_clash")
        first, second = (self.start_process("run", "--feature", name, split=False) for name in ("alpha", "beta"))
        self.wait_for(("alpha", "beta"))
        open(os.path.join(self.tmp, "go"), "w").close()
        for process in (first, second):
            process.communicate(timeout=120)
        parked = next(name for name in ("alpha", "beta") if self.status()["items"][name]["state"] == "parked")
        self.plan()
        self.ok("resume")
        self.ok("tip")
        out = self.ok("run", "--feature", parked, split=False)
        status = self.status()
        self.assertEqual(status["items"][parked]["state"], "merged", out)
        self.assertEqual(status["totals"]["sessions"], 3)
        self.assertIn(f"session {parked} catch=1", self.events_text())
        self.assertNotIn("catch_up", status["items"][parked])


class Races(StepLayout2):
    """A moved project branch is ordinary work: it catches up and carries on, however many features run beside."""

    def round(self, names):
        """Run the named features in parallel, both held until all have started; return their exit codes."""
        for name in names:
            for one in ("started-" + name, "go"):
                with contextlib.suppress(FileNotFoundError):
                    os.remove(os.path.join(self.tmp, one))
        processes = [self.start_process("run", "--feature", name, split=False) for name in names]
        end = time.monotonic() + 90
        while time.monotonic() < end and not all(
                os.path.exists(os.path.join(self.tmp, "started-" + name)) for name in names):
            time.sleep(0.1)
        open(os.path.join(self.tmp, "go"), "w").close()
        return [(process.communicate(timeout=200), process.returncode)[1] for process in processes]

    def test_a_feature_that_loses_the_delivery_race_twice_is_never_failed_and_still_delivers(self):
        """Three features at once: two park, both catch up at once, one parks again; its third run delivers."""
        self.started()
        self.plan(alpha="hang_until", beta="hang_until", gamma="hang_until")
        names = ["alpha", "beta", "gamma"]
        self.round(names)
        for _ in range(4):
            parked = [name for name in names if self.status()["items"][name]["state"] == "parked"]
            if not parked:
                break
            self.ok("resume")
            self.ok("tip")
            self.round(parked)
        status = self.status()
        self.assertEqual({name: status["items"][name]["state"] for name in names},
                         {"alpha": "merged", "beta": "merged", "gamma": "merged"}, status["items"])
        self.assertFalse([name for name in names if "ended twice" in str(status["items"][name].get("reason"))])
        self.assertTrue(all(status["items"][name]["attempts"] == 1 for name in names), status["items"])

    def test_a_session_cannot_make_its_own_park_a_catch_up_by_writing_the_text(self):
        """Only the driver's own finding of a moved branch earns the extra session."""
        self.started()
        self.plan(alpha="forge_moved")
        self.ok("run", "--feature", "alpha", split=False, code=1)
        entry = self.status()["items"]["alpha"]
        self.assertEqual((entry["state"], entry["reason"]), ("parked", "I say: project branch moved"))
        self.assertNotIn("moved", entry)
        self.plan()
        self.ok("resume")
        self.ok("tip")
        got, out, err = self.step("run", "--feature", "alpha", split=False)
        self.assertEqual(got, 2, out + err)
        self.assertIn("cannot run now", err)
        self.assertEqual(self.events_text().count("session alpha"), 1)


    def test_a_crash_then_a_moved_branch_is_caught_up_not_failed(self):
        """Review H1-a: session 1 ends with no result, session 2 delivers but the branch moved; the next run catches
        up (it is not a second ending without a result)."""
        self.started()
        self.plan(alpha="crash_then_moved")
        self.ok("run", "--feature", "alpha", split=False, code=1)
        entry = self.status()["items"]["alpha"]
        self.assertEqual((entry["state"], entry["reason"], entry["attempts"]), ("parked", "project branch moved", 1))
        self.ok("resume")
        self.ok("tip")
        self.ok("run", "--feature", "alpha", split=False)
        entry = self.status()["items"]["alpha"]
        self.assertEqual(entry["state"], "merged", entry)
        self.assertNotIn("ended twice", str(entry.get("reason")))

    def test_a_branch_that_moves_again_and_again_never_stops_the_split(self):
        """Review H1-b: moved parks count in no `Stop after` streak; after five of them another feature still runs."""
        self.started()
        self.plan(alpha="moved_always", beta="merge")
        for _ in range(5):
            self.ok("run", "--feature", "alpha", split=False, code=1)
            self.ok("resume")
            self.ok("tip")
            self.assertEqual(self.status()["streak"], 0)
        self.ok("run", "--feature", "beta", split=False)
        self.plan(alpha="merge")
        self.ok("tip")
        self.ok("run", "--feature", "alpha", split=False)
        status = self.status()
        self.assertEqual((status["items"]["alpha"]["state"], status["items"]["beta"]["state"]), ("merged", "merged"))
        self.assertEqual(status["streak"], 0)
        self.assertEqual([one for one in status.get("ended", []) if one["state"] != "merged"], [])

    def test_a_real_failure_still_counts_in_the_streak(self):
        """The moved exemption is only for moved parks: a failed feature is an ending."""
        self.started()
        self.plan(alpha="crash")
        self.ok("run", "--feature", "alpha", split=False, code=1)
        self.assertEqual(self.status()["streak"], 1)


if __name__ == "__main__":
    unittest.main()
