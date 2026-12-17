"""Tests for Grok's findings 1 to 3: a process name of any bytes is swept, and the anchor holds the pin and items."""
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_trust  # noqa: E402
import project_trust_sweep  # noqa: E402

NAMED = "import ctypes, time; ctypes.CDLL(None).prctl(15, b'\\xffx', 0, 0, 0); time.sleep(60)"


@unittest.skipUnless(sys.platform.startswith("linux") and os.path.isdir("/proc"), "reads /proc")
class OddName(unittest.TestCase):
    """G1: a process named with a non-UTF-8 byte is read, and swept."""

    def start(self):
        """Start a child that names itself b'\\xffx'; return it once /proc shows the name."""
        child = subprocess.Popen([sys.executable, "-c", NAMED], start_new_session=True)
        self.addCleanup(lambda: child.poll() is None and child.kill())
        for _ in range(200):
            with open(f"/proc/{child.pid}/comm", "rb") as handle:
                if handle.read().startswith(b"\xff"):
                    return child
            time.sleep(0.01)
        self.skipTest("the process name could not be set")

    def test_its_start_time_and_table_row_are_read(self):
        child = self.start()
        self.assertIsNotNone(project_trust.proc_start(child.pid))
        self.assertIsNotNone(project_trust.start_time(child.pid))
        self.assertIn(child.pid, project_trust.processes())
        self.assertTrue(project_trust.same_process(child.pid, project_trust.start_time(child.pid), lambda _: True))

    def test_the_sweep_ends_it(self):
        child = self.start()
        project_trust.adopt_orphans()
        self.addCleanup(project_trust.release_orphans)
        if not project_trust.ADOPTED["on"]:
            self.skipTest("cannot become the child subreaper here")
        self.assertTrue(project_trust.sweep_orphans())
        for _ in range(200):
            if child.poll() is not None:
                break
            time.sleep(0.01)
        self.assertIsNotNone(child.poll(), "the oddly named process survived the sweep")

    def test_a_stat_that_cannot_be_parsed_keeps_the_sweep_unsettled_and_is_not_killed(self):
        table = {os.getpid(): (1, os.getpgrp(), "R"), 999999: (project_trust.UNPARSED, project_trust.UNPARSED, "?")}
        with mock.patch.object(project_trust_sweep, "processes", return_value=table), \
                mock.patch.object(project_trust.os, "kill") as kill:
            self.assertTrue(project_trust.kill_round(set(), {os.getpgrp()}))
        kill.assert_not_called()
        with mock.patch.object(project_trust_sweep, "stat_fields", return_value=[]), \
                mock.patch.object(project_trust.os, "listdir", return_value=["999999"]):
            self.assertEqual(project_trust.processes()[999999][0], project_trust.UNPARSED)

    def hidden(self, owner):
        """Patch /proc so one more pid, 999999, has a stat that cannot be read and is owned by `owner` (a uid)."""
        real_stat_fields, real_listdir, real_stat = (project_trust_sweep.stat_fields, os.listdir, os.stat)

        def stat_fields(pid):
            """Return [] (unreadable, as EACCES gives) for the hidden pid, the real fields for any other."""
            return [] if str(pid) == "999999" else real_stat_fields(pid)

        def listdir(path):
            """List /proc with the hidden pid added."""
            return real_listdir(path) + ["999999"] if path == "/proc" else real_listdir(path)

        def stat(path, *args, **options):
            """Say the hidden pid's /proc entry belongs to `owner`."""
            if path == "/proc/999999":
                return types.SimpleNamespace(st_uid=owner)
            return real_stat(path, *args, **options)
        return (mock.patch.object(project_trust_sweep, "stat_fields", stat_fields),
                mock.patch.object(project_trust_sweep.os, "listdir", listdir),
                mock.patch.object(project_trust_sweep.os, "stat", stat))

    def test_a_process_of_another_user_with_an_unreadable_stat_is_ignored_and_the_sweep_settles(self):
        first, second, third = self.hidden(os.getuid() + 1)
        with first, second, third:
            self.assertNotIn(999999, project_trust.processes())
            self.assertFalse(project_trust.kill_round(set(), {os.getpgrp(), os.getsid(0)}))
            with mock.patch.dict(project_trust.ADOPTED, {"on": True}), contextlib.redirect_stderr(io.StringIO()):
                begun = time.monotonic()
                self.assertTrue(project_trust.sweep_orphans())
                self.assertLess(time.monotonic() - begun, project_trust_sweep.SETTLE / 2)
            self.assertNotIn("unsettled", project_trust.ADOPTED)

    def test_an_unreadable_stat_of_the_drivers_own_user_still_keeps_the_sweep_unsettled(self):
        first, second, third = self.hidden(os.getuid())
        with first, second, third:
            self.assertEqual(project_trust.processes()[999999][0], project_trust.UNPARSED)
            self.assertTrue(project_trust.kill_round(set(), {os.getpgrp(), os.getsid(0)}))

    def children_file(self, text):
        """Return a patch that makes every process's child list read `text`."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, "children")
        with open(path, "w", encoding="ascii") as handle:
            handle.write(text)
        return mock.patch.object(project_trust_sweep.glob, "glob", return_value=[path])

    def test_the_skipped_process_is_reported_when_it_is_in_no_child_list_of_the_driver(self):
        first, second, third = self.hidden(os.getuid() + 1)
        with first, second, third, self.children_file("1234 5678"):
            self.assertNotIn(999999, project_trust.processes())
            self.assertEqual(project_trust.ADOPTED["skipped"], [999999])

    def test_without_the_kernels_child_lists_a_foreign_process_cannot_be_judged_and_is_counted(self):
        """CONFIG_PROC_CHILDREN off: no children file exists, so the tree cannot be read and nothing is skipped."""
        first, second, third = self.hidden(os.getuid() + 1)
        with first, second, third, mock.patch.object(project_trust_sweep.glob, "glob", return_value=[]):
            self.assertEqual(project_trust.processes()[999999][0], project_trust.UNPARSED)
            self.assertEqual(project_trust.ADOPTED["skipped"], [])

    def test_a_process_in_the_drivers_own_tree_that_became_another_user_is_still_counted(self):
        first, second, third = self.hidden(os.getuid() + 1)
        with first, second, third, self.children_file("1234 999999"):
            self.assertEqual(project_trust.processes()[999999][0], project_trust.UNPARSED)
            self.assertEqual(project_trust.ADOPTED["skipped"], [])
            self.assertTrue(project_trust.kill_round(set(), {os.getpgrp(), os.getsid(0)}))


    def child_lists(self, driver, child, other):
        """Patch glob so /proc/<pid>/task/*/children reads `driver` for this process, `child` for the pid in a list
        item `[pid]` that is a real child of this process, and `other` for any other process: they are told apart."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        paths = {}
        for name, text in (("driver", driver), ("child", child), ("other", other)):
            paths[name] = os.path.join(folder.name, name)
            with open(paths[name], "w", encoding="ascii") as handle:
                handle.write(text)
        mine = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(mine.wait)
        self.addCleanup(mine.kill)

        def fake(pattern):
            """Return the child list of the process the pattern names: three different files for three processes."""
            pid = int(pattern.split("/")[2])
            return [paths["driver"] if pid == os.getpid() else paths["child"] if pid == mine.pid else paths["other"]]
        return mock.patch.object(project_trust_sweep.glob, "glob", side_effect=fake)

    def test_a_foreign_process_under_a_foreign_parent_is_skipped_though_a_foreign_list_names_it(self):
        """H-LF2-4.4: only the driver's child lists and those of the processes under it count, not any other."""
        first, second, third = self.hidden(os.getuid() + 1)
        with first, second, third, self.child_lists("1234", "5678", "999999"):
            self.assertNotIn(999999, project_trust.processes())
            self.assertEqual(project_trust.ADOPTED["skipped"], [999999])

    def test_a_foreign_process_under_a_child_of_the_driver_is_counted_as_alive(self):
        """The control of the test above: the same process, named in a list of a process under the driver."""
        first, second, third = self.hidden(os.getuid() + 1)
        with first, second, third, self.child_lists("1234", "999999", ""):
            self.assertEqual(project_trust.processes()[999999][0], project_trust.UNPARSED)
            self.assertEqual(project_trust.ADOPTED["skipped"], [])

    def test_the_sweep_names_the_processes_it_left_alone_on_stderr(self):
        """H-LF2-9.3: a skipped process is in the sweep's report, with its pid."""
        first, second, third = self.hidden(os.getuid() + 1)
        said = io.StringIO()
        with first, second, third, self.children_file("1234 5678"), contextlib.redirect_stderr(said):
            with mock.patch.dict(project_trust.ADOPTED, {"on": True}):
                self.assertTrue(project_trust.sweep_orphans())
        self.assertIn("sweep: left 1 process(es) of another user alone", said.getvalue())
        self.assertIn("pid 999999", said.getvalue())

    def test_the_sweep_says_nothing_when_it_left_nothing_alone(self):
        said = io.StringIO()
        with mock.patch.dict(project_trust.ADOPTED, {"on": True}), contextlib.redirect_stderr(said):
            self.assertTrue(project_trust.sweep_orphans())
            skipped = project_trust.ADOPTED["skipped"]
        self.assertEqual((skipped, said.getvalue()), ([], ""))


class Anchor(unittest.TestCase):
    """G2 and G3: a status read back must hold the pin, items, delivered tip and outside ranges the record holds."""

    def setUp(self):
        """Save a status as the driver does, then read it as a fresh process would."""
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        self.ctx = {"status": os.path.join(root, "p", "status.json"), "status_md": os.path.join(root, "p", "status.md"),
                    "state": os.path.join(root, "home", "x.state.json"), "sessions_dir": os.path.join(root, "s")}
        os.makedirs(os.path.dirname(self.ctx["status"]))
        self.status = {"project": "demo", "branch": "project/demo", "approval": "a",
                       "items": {"W001": project_run.new_item(), "W002": project_run.new_item()},
                       "totals": {"agent_runs": 0, "tokens": None, "started_at": "t", "sessions": 1},
                       "stopped": None, "session": None, "incomplete": False, "final_pr": None, "streak": 0,
                       "repair": None, "plugin_sha256": "p" * 64, "delivered_tip": "1" * 40}
        project_run.save(self.ctx, self.status)

    def fresh(self):
        """Return a context with nothing held in memory, as a new driver process has."""
        return {name: self.ctx[name] for name in ("status", "status_md", "state", "sessions_dir")}

    def rewrite(self, change, anchor=None):
        """Change status.json and rewrite only the record's status.json hash (and the anchor when given)."""
        with open(self.ctx["status"], encoding="utf-8") as handle:
            status = json.load(handle)
        change(status)
        text = json.dumps(status, indent=2) + "\n"
        with open(self.ctx["status"], "w", encoding="utf-8") as handle:
            handle.write(text)
        with open(self.ctx["state"], encoding="utf-8") as handle:
            record = json.load(handle)
        record["files"]["status.json"] = [hashlib.sha256(text.encode("utf-8")).hexdigest()]
        if anchor is not None:
            record["anchor"] = anchor(record.get("anchor"))
        with open(self.ctx["state"], "w", encoding="utf-8") as handle:
            json.dump(record, handle)

    def test_an_ordinary_read_back_passes(self):
        self.assertEqual(project_run.load_status(self.fresh())["project"], "demo")

    def test_a_removed_pin_is_refused_with_or_without_the_anchor_rewritten(self):
        self.rewrite(lambda status: status.pop("plugin_sha256"))
        with self.assertRaisesRegex(project_run.StateChanged, "no plugin pin"):
            project_run.load_status(self.fresh())
        self.rewrite(lambda status: None, anchor=lambda old: {**old, "plugin_sha256": None})
        with self.assertRaisesRegex(project_run.StateChanged, "no plugin pin"):
            project_run.load_status(self.fresh())

    def test_a_forged_item_or_delivered_tip_or_outside_is_refused(self):
        def forge(status):
            """Mark an item merged at a commit and move the delivered tip, as a forger would."""
            status["items"]["W002"].update(state="merged", commit="2" * 40)
            status["delivered_tip"] = "2" * 40
        self.rewrite(forge)
        with self.assertRaisesRegex(project_run.StateChanged, "delivered_tip, items"):
            project_run.load_status(self.fresh())
        self.rewrite(lambda status: status.update(outside=[]) or status.update(delivered_tip="1" * 40)
                     or status["items"]["W002"].update(state="waiting", commit=None))
        self.assertEqual(project_run.load_status(self.fresh())["project"], "demo")
        self.rewrite(lambda status: status.update(outside=[{"from": "1" * 40, "to": "3" * 40}]))
        with self.assertRaisesRegex(project_run.StateChanged, "outside"):
            project_run.load_status(self.fresh())

    def test_a_record_with_no_anchor_is_refused(self):
        self.rewrite(lambda status: None, anchor=lambda old: "gone")
        with self.assertRaisesRegex(project_run.StateChanged, "no anchor"):
            project_run.load_status(self.fresh())


if __name__ == "__main__":
    unittest.main()
