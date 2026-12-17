"""Tests for A3 phase 2: the driver trusts no tip, record, status, plugin file or process an item session can change."""
import glob
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, write, allow_remote
from test_project_deliver import DeliverCase
from test_project_run import ProjectHarness

sys.path.insert(0, SCRIPTS)
import project_guard  # noqa: E402
import project_run  # noqa: E402
import project_verify  # noqa: E402
from helpers import person_only  # noqa: E402


def trust():
    """Return the driver's trust helpers (imported here, so the other tests run where they do not exist)."""
    import project_trust  # noqa: PLC0415
    return project_trust


class ProjectBranchPush(DeliverCase):
    """RC2: an item session that pushes its loop branch onto the project branch does not get past the driver."""

    def test_an_item_tip_already_on_the_project_branch_is_parked_not_delivered(self):
        self.git("push", "-q", "origin", f"{self.tip}:refs/heads/{self.status['branch']}")
        outcome = self.deliver()
        self.assertEqual(outcome[0], "parked", outcome)
        self.assertIn("without the driver", outcome[1])

    def test_an_item_commit_pushed_past_a_recorded_tip_is_parked_and_the_range_is_kept(self):
        self.status["delivered_tip"] = self.project_tip
        self.git("push", "-q", "origin", f"{self.tip}:refs/heads/{self.status['branch']}")
        self.assertIn("without the driver", self.deliver()[1])
        self.assertEqual(self.status["outside"], [{"from": self.project_tip, "to": self.tip}])

    def test_the_tip_the_driver_delivered_is_recorded_for_the_next_check(self):
        self.assertIsNone(self.deliver())
        self.assertEqual(self.status["delivered_tip"], self.tip)


class EmptyRange(RepoCase):
    """RC2: a guard scan over no commits is never a pass in enforce mode."""

    def test_an_empty_range_parks_in_enforce_and_is_not_run_in_report(self):
        head = self.git("rev-parse", "HEAD")
        for mode, parks in (("enforce", True), ("report", False)):
            entry = {}
            refused = project_guard.at_merge({"guard_scan": mode}, "W001", entry, self.repo, head, head, None)
            self.assertEqual(entry["guard_scan"]["outcome"], "not_run", mode)
            self.assertEqual(bool(refused), parks, (mode, refused))


class FinalRecordTip(RepoCase):
    """RC2: the final record finds a project tip that is not the last commit the driver delivered."""

    def setUp(self):
        """Deliver one commit onto project/demo, then put an extra commit on top of it."""
        super().setUp()
        self.git("checkout", "-q", "-b", "project/demo")
        write(self.repo, "a.txt", "a\n")
        self.delivered = self.commit("item")
        self.status = {"branch": "project/demo", "delivered_tip": self.delivered,
                       "items": {"W001": {"state": "merged", "commit": self.delivered}}}

    def test_the_delivered_tip_stands_and_an_extra_commit_on_top_is_found(self):
        self.assertEqual(project_verify.delivery_problems(self.status, self.repo), [])
        write(self.repo, "b.txt", "pushed past the driver\n")
        self.commit("extra")
        found = project_verify.delivery_problems(self.status, self.repo)
        self.assertTrue(any("last commit the driver delivered" in line for line in found), found)
        self.status["delivered_tip"] = self.git("rev-parse", "HEAD")  # the driver saw it and kept the range
        self.status["outside"] = [{"from": self.delivered, "to": self.status["delivered_tip"]}]
        found = project_verify.delivery_problems(self.status, self.repo)
        self.assertTrue(any("commits no item delivered" in line for line in found), found)


class RecordAndStatus(ProjectHarness):
    """RC3: a deleted or rewritten hash record, a forged status, a moved tip or a reused pid stops resume."""

    def started(self):
        """Run a whole project and return the path of the driver's hash record."""
        code, out, err = self.driver("start")
        self.assertEqual(code, 0, out + err)
        return glob.glob(os.path.join(self.tmp, "home", "project-run", "*.state.json"))[0]

    def status_file(self):
        """Return the path of status.json."""
        return os.path.join(self.project, "status.json")

    @person_only
    def test_a_deleted_hash_record_stops_resume_until_a_person_accepts(self):
        os.remove(self.started())
        code, out, err = self.driver("resume")
        self.assertEqual(code, 1, out + err)
        self.assertIn("hash record", out)
        self.assertEqual(self.driver("accept")[0], 0)
        self.assertEqual(self.driver("resume")[0], 0)

    def test_a_status_forged_together_with_its_hash_in_the_record_stops_resume(self):
        state = self.started()
        status = self.status()
        status["totals"].update(usd=0.0, sessions=0)
        status["approval"] = "b" * 64
        text = json.dumps(status, indent=2) + "\n"
        with open(self.status_file(), "w", encoding="utf-8") as handle:
            handle.write(text)
        with open(state, encoding="utf-8") as handle:
            record = json.load(handle)
        record["files"]["status.json"] = [project_run.sha256(self.status_file())]
        with open(state, "w", encoding="utf-8") as handle:
            json.dump(record, handle)
        code, out, err = self.driver("resume")
        self.assertEqual(code, 1, out + err)
        self.assertIn("does not match the driver's record", out)

    def test_a_commit_pushed_onto_the_project_branch_is_kept_and_the_final_record_names_it(self):
        self.started()
        delivered = self.status()["delivered_tip"]
        self.run_git(self.prod, "fetch", "-q", "origin")
        self.run_git(self.prod, "checkout", "-q", "-B", "extra", "origin/project/demo")
        write(self.prod, "extra.txt", "not delivered by the driver\n")
        self.run_git(self.prod, "add", "-A")
        self.run_git(self.prod, "commit", "-q", "-m", "extra")
        self.run_git(self.prod, "push", "-q", "origin", "extra:refs/heads/project/demo")
        extra = self.run_git(self.prod, "rev-parse", "HEAD")
        code, out, err = self.driver("finish")
        self.assertIn("moved outside the driver", out + err)
        self.assertEqual(self.status()["outside"], [{"from": delivered, "to": extra}])
        allow_remote(self.origin)  # findings runs in this process, whose loop home is not the driver's
        found = project_verify.findings(self.folder, self.prod, stubs=False)
        self.assertTrue(any("commits no item delivered" in line for line in found), found)

    @person_only
    def test_a_reused_session_pid_with_another_start_time_does_not_block_resume(self):
        self.started()
        status = self.status()
        status["session"] = {"pid": os.getpid(), "start": "not-this-process", "session_id": "s"}
        with open(self.status_file(), "w", encoding="utf-8") as handle:
            handle.write(json.dumps(status, indent=2) + "\n")
        self.assertEqual(self.driver("accept")[0], 0)
        code, out, err = self.driver("resume")
        self.assertNotIn("still running", out + err)
        self.assertEqual(code, 0, out + err)


class InProcess(unittest.TestCase):
    """RC3: within one driver process the hashes it wrote are kept in memory, so a rewritten record is no cover."""

    def setUp(self):
        """Give the driver a status folder and a record folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = folder.name
        self.ctx = {"status": os.path.join(root, "p", "status.json"), "status_md": os.path.join(root, "p", "status.md"),
                    "state": os.path.join(root, "h", "x.state.json"), "sessions_dir": os.path.join(root, "s")}
        os.makedirs(os.path.join(root, "p"))
        self.status = {"project": "demo", "branch": "project/demo", "approval": "a" * 64,
                       "items": {"W001": project_run.new_item()}, "stopped": None, "session": None, "streak": 0,
                       "totals": {"agent_runs": 0, "tokens": None, "started_at": "t", "sessions": 2, "usd": 1.0},
                       "incomplete": False, "final_pr": None, "repair": None}

    def test_a_status_and_record_rewritten_together_are_found_in_the_same_run(self):
        project_run.save(self.ctx, self.status)
        with open(self.ctx["status"], "a", encoding="utf-8") as handle:
            handle.write(" ")
        with open(self.ctx["state"], encoding="utf-8") as handle:
            record = json.load(handle)
        record["files"]["status.json"] = [project_run.sha256(self.ctx["status"])]
        with open(self.ctx["state"], "w", encoding="utf-8") as handle:
            json.dump(record, handle)
        with self.assertRaises(project_run.StateChanged):
            project_run.check_state(self.ctx)

    def test_a_deleted_record_is_found_in_the_same_run(self):
        project_run.save(self.ctx, self.status)
        os.remove(self.ctx["state"])
        with self.assertRaises(project_run.StateChanged) as caught:
            project_run.check_state(self.ctx)
        self.assertIn("hash record", caught.exception.reason)


class Plugin(unittest.TestCase):
    """RC3: the plugin the driver runs is hashed when the project starts, and a change stops the driver."""

    def test_a_changed_pack_index_or_script_is_found(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, "guardrails/packs.json", '{"packs": []}\n')
            write(root, "scripts/loop_gate.py", "print('gate')\n")
            write(root, "scripts/__pycache__/x.pyc", "cache\n")
            status = {"plugin_sha256": trust().plugin_digest(root)}
            self.assertIsNone(trust().plugin_problem(status, root))
            write(root, "scripts/__pycache__/x.pyc", "other cache\n")
            self.assertIsNone(trust().plugin_problem(status, root))
            write(root, "guardrails/packs.json", '{"packs": [], "x": 1}\n')
            self.assertIn("plugin changed", trust().plugin_problem(status, root))
            with mock.patch.object(trust(), "PLUGIN", root), self.assertRaises(project_run.Stopped):
                project_run.check_plugin(status)


class Processes(unittest.TestCase):
    """RC3 and W2: a child that leaves its session group is ended, and a reused pid is not a live driver."""

    @unittest.skipUnless(sys.platform.startswith("linux"), "the orphan sweep needs Linux's child subreaper")
    def test_a_setsid_grandchild_is_ended_with_its_session(self):
        script = textwrap.dedent("""
            import os, subprocess, sys, time
            sys.path.insert(0, sys.argv[1])
            import project_run, project_trust
            project_trust.adopt_orphans()
            child = "import os, time\\nif os.fork() == 0:\\n    os.setsid(); print(os.getpid(), flush=True)\\n" \\
                    "    time.sleep(60)\\n"
            process = subprocess.Popen([sys.executable, "-c", child], stdout=subprocess.PIPE, text=True,
                                       start_new_session=True)
            pid = int(process.stdout.readline())
            project_run.wait_leader(process, 30)
            project_run.end_group(process, grace=False)
            time.sleep(0.2)
            print("alive" if project_run.alive(pid) else "ended")
        """)
        done = subprocess.run([sys.executable, "-c", script, SCRIPTS], capture_output=True, text=True, timeout=60,
                              check=False)
        self.assertEqual(done.stdout.strip().splitlines()[-1:], ["ended"], done.stdout + done.stderr)

    def test_a_start_time_is_read_where_there_is_no_proc(self):
        with mock.patch.object(trust(), "proc_start", return_value=None):
            self.assertTrue(trust().start_time(os.getpid()))
            self.assertFalse(project_run.holder_alive({"pid": os.getpid(), "start": "not-this-process"}))

    def test_a_live_holder_refusal_says_how_to_clear_a_stale_lock(self):
        with tempfile.TemporaryDirectory() as root:
            ctx = {"lock": os.path.join(root, "x.lock")}
            write(root, "x.lock", json.dumps({"pid": os.getpid(), "start": None}))
            with self.assertRaises(project_run.Refused) as caught:
                project_run.take_lock(ctx)
            self.assertIn(ctx["lock"], str(caught.exception))


if __name__ == "__main__":
    unittest.main()
