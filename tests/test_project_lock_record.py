"""Tests that the driver records the hash of the project tests lock it commits and stops on a change made elsewhere."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import MODELS, GIT_IDENTITY, SCRIPTS
from test_project_lock import TEST_B, ProjectCase

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402


class LockRecord(ProjectCase):
    """add_to_project_lock records the lock it committed; check_state and the next add judge it like status.json."""

    def setUp(self):
        """Commit W001's lock in the specs repo and make a driver context with a state record outside it."""
        super().setUp()
        identity = mock.patch.dict(os.environ, GIT_IDENTITY)  # the driver commits as the person; a runner has no one
        identity.start()
        self.addCleanup(identity.stop)
        self.save("locks")
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.ctx = {"specs": self.specs, "folder": self.project, "status": os.path.join(self.project_dir, "status.json"),
                    "status_md": os.path.join(self.project_dir, "status.md"),
                    "state": os.path.join(home.name, "x.state.json"), "sessions_dir": os.path.join(home.name, "s"),
                    "models_named": MODELS}

    def recorded(self):
        """Return the driver's record of file hashes."""
        with open(self.ctx["state"], encoding="utf-8") as handle:
            return json.load(handle)["files"]

    def test_the_driver_records_the_hash_of_the_lock_it_committed(self):
        project_run.add_to_project_lock(self.ctx, self.first, "001-a")
        self.assertEqual(self.recorded()["tests-lock.json"], [project_run.sha256(self.lock_file)])
        self.assertEqual(self.git("status", "--porcelain", "--", self.lock_file, repo=self.specs), "")
        project_run.check_state(self.ctx)

    def test_a_lock_edited_outside_the_driver_stops_the_driver_and_the_copy_is_kept(self):
        project_run.add_to_project_lock(self.ctx, self.first, "001-a")
        with open(self.lock_file, "w", encoding="utf-8") as handle:
            handle.write('{"items": {}}\n')  # an item session drops every earlier item's locked tests
        with self.assertRaises(project_run.StateChanged) as caught:
            project_run.check_state(self.ctx)
        self.assertEqual(caught.exception.reason, "tests-lock.json changed outside the driver")
        self.assertTrue(os.path.isfile(os.path.join(self.ctx["sessions_dir"], "changed-tests-lock.json")))

    def test_the_next_add_refuses_to_commit_a_lock_changed_outside_the_driver(self):
        project_run.add_to_project_lock(self.ctx, self.first, "001-a")
        second = self.item("002-b", "W002", TEST_B)
        os.remove(self.lock_file)
        with self.assertRaises(project_run.StateChanged):
            project_run.add_to_project_lock(self.ctx, second, "002-b")
        self.assertFalse(os.path.exists(self.lock_file))

    def test_a_save_of_the_status_files_keeps_the_lock_record(self):
        project_run.add_to_project_lock(self.ctx, self.first, "001-a")
        status = {"project": "demo", "branch": "project/demo", "items": {"W001": project_run.new_item()},
                  "totals": {"agent_runs": 0, "tokens": None, "started_at": "t", "sessions": 0}, "stopped": None,
                  "session": None, "incomplete": False, "final_pr": None, "streak": 0, "repair": None}
        project_run.save(self.ctx, status)
        self.assertEqual(sorted(self.recorded()), ["status.json", "status.md", "tests-lock.json"])
        with open(self.lock_file, "a", encoding="utf-8") as handle:
            handle.write(" ")
        with self.assertRaises(project_run.StateChanged):
            project_run.save(self.ctx, status)

    def test_a_replacing_record_accepts_the_files_as_they_are(self):
        project_run.add_to_project_lock(self.ctx, self.first, "001-a")
        with open(self.lock_file, "a", encoding="utf-8") as handle:
            handle.write(" ")
        files = {name: [project_run.sha256(path)] for name, path in project_run.tracked(self.ctx)
                 if os.path.exists(path)}
        project_run.record_state(self.ctx, files, replace=True)
        project_run.check_state(self.ctx)

    def plant(self):
        """Write a project lock as an item session could, before the driver has committed one."""
        os.makedirs(self.project_dir, exist_ok=True)
        with open(self.lock_file, "w", encoding="utf-8") as handle:
            json.dump({"changes": [], "tasks": {"W777:T01": {"files": {"tests/test_z.py": "0" * 64}}}}, handle)

    def test_a_lock_planted_before_the_first_add_stops_the_driver(self):
        self.assertFalse(os.path.exists(self.lock_file))
        project_run.record_lock(self.ctx)  # as start does, before any session
        self.assertEqual(self.recorded()["tests-lock.json"], [None])
        project_run.check_state(self.ctx)
        self.plant()
        with self.assertRaises(project_run.StateChanged) as caught:
            project_run.add_to_project_lock(self.ctx, self.first, "001-a")
        self.assertEqual(caught.exception.reason, "tests-lock.json changed outside the driver")
        with open(self.lock_file, encoding="utf-8") as handle:
            self.assertEqual(list(json.load(handle)["tasks"]), ["W777:T01"])

    def test_start_records_the_lock_before_the_preflight_probe_session_runs(self):
        seen = []

        def preflight(ctx, reason=None):
            """Record what the hash record holds when the probe would start, then stop the start."""
            seen.append(self.recorded().get("tests-lock.json"))
            raise project_run.Stopped("stop", "here")

        with mock.patch.multiple(project_run, prepare=mock.Mock(return_value=(self.ctx, [])), take_lock=mock.DEFAULT,
                                 drop_lock=mock.DEFAULT, check_project=mock.DEFAULT, refuse_without_agent=mock.DEFAULT,
                                 run_preflight=preflight):
            with self.assertRaises(project_run.Refused):
                project_run.start(None)
        self.assertEqual(seen, [[None]])

    def test_resume_records_an_unrecorded_lock_but_never_overwrites_a_record(self):
        project_run.record_lock(self.ctx, only_if_unrecorded=True)
        self.assertEqual(self.recorded()["tests-lock.json"], [None])
        self.plant()
        project_run.record_lock(self.ctx, only_if_unrecorded=True)
        self.assertEqual(self.recorded()["tests-lock.json"], [None])
        with self.assertRaises(project_run.StateChanged):
            project_run.check_state(self.ctx)

    def test_a_crash_mid_update_says_the_driver_stopped_and_accept_clears_it(self):
        project_run.record_lock(self.ctx)
        real = project_run.run_git

        def crash(repo, *args):
            """Crash at the git add that follows project-add."""
            if args[:1] == ("add",):
                raise KeyboardInterrupt
            return real(repo, *args)

        with mock.patch.object(project_run, "run_git", crash), self.assertRaises(KeyboardInterrupt):
            project_run.add_to_project_lock(self.ctx, self.first, "001-a")
        with self.assertRaises(project_run.StateChanged) as caught:
            project_run.check_state(self.ctx)
        self.assertEqual(caught.exception.reason,
                         "the driver stopped while adding 001-a's tests to the project tests-lock.json")
        self.assertIn("project_run.py accept --repo PATH [--split SPLIT] and resume", caught.exception.needs)
        with open(self.ctx["status"], "w", encoding="utf-8") as handle:
            handle.write("{}\n")
        person = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}  # accept is a person's step
        self.ctx["lock"] = os.path.join(os.path.dirname(self.ctx["state"]), "x.lock")
        with mock.patch.object(project_run, "context", return_value=self.ctx), mock.patch.dict(os.environ, person):
            self.assertEqual(project_run.accept(None), 0)
        project_run.check_state(self.ctx)
        with open(self.ctx["state"], encoding="utf-8") as handle:
            self.assertIsNone(json.load(handle)["lock_update"])


if __name__ == "__main__":
    unittest.main()
