"""Tests for the driver's recoverable states: a merged item whose lock update failed, a refused first push, finish."""
import copy
import io
import json
import os
import shutil
import stat
import sys
from contextlib import redirect_stdout
from unittest import mock

from helpers import PY, SCRIPTS, run_script, write
from test_project_deliver import DeliverCase
from test_project_item import BASE
from test_project_run import ProjectHarness

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
from helpers import person_only  # noqa: E402

FAIL = "import sys\nsys.exit(1)\n"


class LockPending(DeliverCase):
    """An item whose tests are locked, delivered while the project lock update fails."""

    def setUp(self):
        """Lock the item's test and verify it again."""
        super().setUp()
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--task", "T01", "--also",
                                    "tests/test_export.py", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.verify_again()
        self.entry = self.status["items"]["W001"]
        self.ctx["backlog"] = []
        self.status["streak"] = 0
        self.quiet = mock.patch.multiple(project_run, save=mock.DEFAULT, settle=mock.DEFAULT, publish=mock.DEFAULT)
        self.quiet.start()
        self.addCleanup(self.quiet.stop)

    def deliver_failing(self):
        """Deliver W001 with a project-add that fails; return the error."""
        failing = write(self.repo, "locker_fails.py", FAIL)
        result = {"item": "W001", "state": "merged", "commit": self.tip, "reason": None}
        with mock.patch.object(project_run, "LOCKER", failing), redirect_stdout(io.StringIO()):
            with self.assertRaises(project_run.Refused) as caught:
                project_run.deliver_item(self.ctx, self.status, "W001", self.entry, result, self.spec)
        return caught.exception

    def lock_tasks(self):
        """Return the task keys of the project lock, [] when it is not written."""
        path = os.path.join(self.folder, "project", "tests-lock.json")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as handle:
            return sorted(json.load(handle)["tasks"])

    def test_a_failed_lock_update_after_the_branch_moved_is_merged_with_the_lock_pending(self):
        self.deliver_failing()
        self.assertEqual(self.project_head(), self.tip)
        self.assertEqual(self.entry["state"], "merged")
        self.assertTrue(self.entry["lock_pending"])
        self.assertIn("tests lock update is pending", self.entry["reason"])
        self.assertNotIn("not delivered", self.entry["reason"])
        self.assertEqual(self.lock_tasks(), [])

    def test_resume_retries_the_lock_update_and_a_second_retry_changes_nothing(self):
        self.deliver_failing()
        with redirect_stdout(io.StringIO()):
            project_run.retry_locks(self.ctx, self.status)
        self.assertEqual(self.lock_tasks(), ["W001:T01"])
        self.assertNotIn("lock_pending", self.entry)
        self.assertIsNone(self.entry["reason"])
        self.assertEqual(self.git("status", "--porcelain", "--", "project/tests-lock.json", repo=self.folder), "")
        self.entry["lock_pending"] = True
        before = self.git("rev-parse", "HEAD", repo=self.specs)
        with redirect_stdout(io.StringIO()):
            project_run.retry_locks(self.ctx, self.status)
        self.assertEqual(self.git("rev-parse", "HEAD", repo=self.specs), before)
        self.assertEqual(self.lock_tasks(), ["W001:T01"])

    def test_a_kill_right_after_the_push_leaves_a_state_resume_reconciles(self):
        saved = []
        self.ctx["status"] = "set"
        result = {"item": "W001", "state": "merged", "commit": self.tip, "reason": None}
        with mock.patch.object(project_run, "save", side_effect=lambda c, st, **k: saved.append(copy.deepcopy(st))), \
                mock.patch.object(project_run, "add_to_project_lock", side_effect=SystemExit("killed")):
            with self.assertRaises(SystemExit):
                project_run.deliver(self.ctx, self.status, "W001", result, self.spec)
        self.assertEqual(self.project_head(), self.tip)
        self.assertEqual(self.lock_tasks(), [])
        revived = saved[-1]
        self.assertEqual(revived["items"]["W001"]["delivering"], self.tip)
        with redirect_stdout(io.StringIO()):
            project_run.reconcile_delivery(self.ctx, revived)
            project_run.retry_locks(self.ctx, revived)
        self.assertEqual(revived["items"]["W001"]["state"], "merged")
        self.assertNotIn("lock_pending", revived["items"]["W001"])
        self.assertEqual(self.lock_tasks(), ["W001:T01"])

    def test_resume_finishes_a_reconciled_item_like_a_normal_delivery(self):
        result = {"item": "W001", "state": "merged", "commit": self.tip, "reason": None}
        write(self.spec, "result.json", json.dumps(result))
        write(self.spec, ".run/run-log.jsonl", '{"kind": "agent"}\n{"kind": "agent"}\n{"kind": "tool"}\n')
        self.status["streak"] = 2
        self.ctx["status"] = os.path.join(self.folder, "project", "status.json")
        saved = []
        with mock.patch.object(project_run, "save", side_effect=lambda c, st, **k: saved.append(copy.deepcopy(st))), \
                mock.patch.object(project_run, "add_to_project_lock", side_effect=SystemExit("killed")):
            with self.assertRaises(SystemExit):
                project_run.deliver(self.ctx, self.status, "W001", result, self.spec)
        revived = saved[-1]
        published = []
        with mock.patch.object(project_run, "publish", side_effect=lambda c, m, extra=(): published.append(extra)), \
                redirect_stdout(io.StringIO()):
            project_run.reconcile_delivery(self.ctx, revived)
        entry = revived["items"]["W001"]
        self.assertEqual((entry["state"], entry["agent_runs"], entry["spec"]), ("merged", 2, os.path.basename(self.spec)))
        self.assertTrue(entry["lock_pending"])
        self.assertEqual(revived["streak"], 0)
        files = [os.path.join(self.spec, name) for name in ("result.json", "run-summary.md")]
        self.assertEqual(published, [files])
        self.assertTrue(all(os.path.isfile(path) for path in files))

    def test_a_reconciled_item_whose_spec_folder_is_gone_keeps_its_name_for_the_refusal(self):
        result = {"item": "W001", "state": "merged", "commit": self.tip, "reason": None}
        saved = []
        self.ctx["status"] = "set"
        with mock.patch.object(project_run, "save", side_effect=lambda c, st, **k: saved.append(copy.deepcopy(st))), \
                mock.patch.object(project_run, "add_to_project_lock", side_effect=SystemExit("killed")):
            with self.assertRaises(SystemExit):
                project_run.deliver(self.ctx, self.status, "W001", result, self.spec)
        shutil.rmtree(self.spec)
        revived = saved[-1]
        with redirect_stdout(io.StringIO()):
            project_run.reconcile_delivery(self.ctx, revived)
            with self.assertRaises(project_run.Refused) as caught:
                project_run.retry_locks(self.ctx, revived)
        for part in (os.path.basename(self.spec), "restore the folder", "delete `lock_pending`", "`resume`"):
            self.assertIn(part, str(caught.exception))

    def test_a_delivery_cut_off_before_the_push_is_simply_redone(self):
        self.entry["delivering"] = self.tip
        self.status["branch"] = BASE
        self.git("update-ref", f"refs/remotes/origin/{BASE}", self.project_tip)
        with mock.patch.object(project_run, "project_tip", return_value=self.project_tip):
            project_run.reconcile_delivery(self.ctx, self.status)
        self.assertEqual(self.entry["state"], "running")
        self.assertNotIn("delivering", self.entry)

    def test_a_missing_spec_folder_is_refused_with_the_way_forward(self):
        self.entry.update(lock_pending=True, spec="999-gone")
        with self.assertRaises(project_run.Refused) as caught:
            project_run.retry_locks(self.ctx, self.status)
        text = str(caught.exception)
        for part in ("999-gone", "restore the folder", "delete `lock_pending` from items.W001", "`accept`", "`resume`"):
            self.assertIn(part, text)

    def test_an_error_before_the_branch_moved_is_still_parked_as_not_delivered(self):
        result = {"item": "W001", "state": "merged", "commit": self.tip, "reason": None}
        with mock.patch.object(project_run, "deliver", side_effect=project_run.Refused("boom")), \
                redirect_stdout(io.StringIO()):
            with self.assertRaises(project_run.Refused):
                project_run.deliver_item(self.ctx, self.status, "W001", self.entry, result, self.spec)
        self.assertEqual(self.entry["state"], "parked")
        self.assertIn("it was not delivered: boom", self.entry["reason"])
        self.assertNotIn("lock_pending", self.entry)


class Publication(ProjectHarness):
    """The first push of the project branch, refused by the origin and then allowed."""

    def hook(self, refuse):
        """Make the bare origin refuse every push to project/demo, or allow it."""
        path = os.path.join(self.origin, "hooks", "pre-receive")
        write(self.origin, "hooks/pre-receive", "#!/bin/sh\n" + (
            'while read old new ref; do [ "$ref" = refs/heads/project/demo ] && exit 1; done\nexit 0\n'
            if refuse else "exit 0\n"))
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)

    def test_a_refused_first_push_leaves_a_status_and_resume_publishes_the_branch(self):
        self.hook(refuse=True)
        code, out, err = self.driver("start")
        self.assertEqual(code, 2, out + err)
        self.assertIn("resume", err)
        self.assertTrue(os.path.exists(os.path.join(self.project, "status.json")))
        self.assertEqual(self.run_git(self.prod, "branch", "--list", "project/demo").split()[-1], "project/demo")
        self.assertEqual(self.run_git(self.origin, "branch", "--list", "project/demo"), "")
        code, out, err = self.driver("start")
        self.assertEqual(code, 2)
        self.assertIn("use resume", err)
        self.hook(refuse=False)
        code, out, err = self.driver("resume")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("publish_base", self.status())
        self.assertEqual(set(self.states().values()), {"merged"})
        self.assertNotEqual(self.run_git(self.origin, "branch", "--list", "project/demo"), "")

    def test_a_branch_that_was_there_before_start_is_refused_and_never_deleted(self):
        self.run_git(self.prod, "branch", "project/demo")
        code, out, err = self.driver("start")
        self.assertEqual(code, 2, out + err)
        self.assertIn("already exists", err)
        self.assertEqual(self.run_git(self.prod, "branch", "--list", "project/demo").split()[-1], "project/demo")
        self.assertFalse(os.path.exists(os.path.join(self.project, "status.json")))

    def test_resume_refuses_a_local_branch_that_is_not_at_the_recorded_start(self):
        self.hook(refuse=True)
        self.driver("start")
        self.run_git(self.prod, "checkout", "-q", "project/demo")
        write(self.prod, "other.txt", "x\n")
        self.run_git(self.prod, "add", "-A")
        self.run_git(self.prod, "commit", "-q", "-m", "someone else")
        self.hook(refuse=False)
        code, out, err = self.driver("resume")
        self.assertEqual(code, 2, out + err)
        self.assertIn("not at the start commit", err)


class Finish(ProjectHarness):
    """The finish command starts no session and refuses while a lock update is pending."""

    def test_finish_runs_the_preflight_with_the_probe_skipped_and_counts_no_session(self):
        self.assertEqual(self.driver("start")[0], 0)
        seen = os.path.join(self.tmp, "preflight-env")
        script = write(self.tmp, "env.py", "import os, sys\nopen(sys.argv[1], 'w').write("
                       f"os.environ.get({project_run.NO_PROBE!r}, 'unset'))\n")
        sessions = self.status()["totals"]["sessions"]
        os.remove(os.path.join(self.folder, "project-verify.md"))
        code, out, err = self.driver("finish", "--preflight", f"{PY} {script} {seen}")
        self.assertEqual(code, 0, out + err)
        with open(seen, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "finish starts no session")
        self.assertEqual(self.status()["totals"]["sessions"], sessions)

    @person_only
    def test_finish_refuses_while_an_items_lock_update_is_pending(self):
        self.assertEqual(self.driver("start")[0], 0)
        status = self.status()
        status["items"]["W001"]["lock_pending"] = True
        write(self.project, "status.json", json.dumps(status))
        self.assertEqual(self.driver("accept")[0], 0)
        code, out, err = self.driver("finish")
        self.assertEqual(code, 2, out + err)
        self.assertIn("run resume before finish", err)
