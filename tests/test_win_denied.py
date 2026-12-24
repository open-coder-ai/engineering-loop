"""Windows answers "access denied" for a file whose deletion is not finished, or that another program holds open: each
place that creates, renames or removes such a file waits it out. The refusal is played (only the waiting helper is told
it is on Windows); what Windows itself refuses, only a run there shows."""
import builtins
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import collect_run_summary_agent  # noqa: E402
import collect_run_summary_lock  # noqa: E402
import dry_run_home  # noqa: E402
import folder_backend  # noqa: E402
import gate_base_files  # noqa: E402
import gate_hook_write  # noqa: E402
import import_spec_publish_write  # noqa: E402
import keep_run_log  # noqa: E402
import loop_features  # noqa: E402
import project_folder  # noqa: E402
import project_rules_state  # noqa: E402
import ship_folder  # noqa: E402
from test_check_backlog_layout2 import Layout2  # noqa: E402
from test_loop_features import Features  # noqa: E402


class Os:
    """The os module as the waiting helper sees it on a given system; every call is the real module's."""

    def __init__(self, name):
        self.name = name

    def __getattr__(self, attribute):
        return getattr(os, attribute)


class Played:
    """Play "access denied" on the calls a test names, and count the refusals given."""

    def __init__(self, case):
        self.case, self.given = case, 0

    def refuse(self, owner, call, when, times=2):
        """Make owner.call raise PermissionError the first `times` calls whose arguments `when` accepts."""
        real, left = getattr(owner, call), [times]

        def held(*args, **kwargs):
            if left[0] and when(*args):
                left[0] -= 1
                self.given += 1
                raise PermissionError(13, "Access is denied")
            return real(*args, **kwargs)

        patch = mock.patch.object(owner, call, held, create=owner is builtins)
        patch.start()
        self.case.addCleanup(patch.stop)


def ends(*tail):
    """Return a test of a call's arguments: one of the first two is a path whose last part is one of `tail`."""
    return lambda *args: any(isinstance(arg, str) and os.path.basename(arg) in tail for arg in args[:2])


class OnWindows:
    """The setup each case shares: the waiting helper is on Windows and does not sleep."""

    def play(self):
        for patch in (mock.patch.object(gate_base_files, "os", Os("nt")),
                      mock.patch.object(gate_base_files, "REPLACE_WAIT", 0)):
            patch.start()
            self.addCleanup(patch.stop)
        return Played(self)


class Folder(OnWindows, unittest.TestCase):
    """A scratch folder for each case."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = os.path.realpath(folder.name)
        self.windows = self.play()

    def at(self, *parts):
        return os.path.join(self.tmp, *parts)

    def read(self, *parts):
        with open(self.at(*parts), encoding="utf-8") as handle:
            return handle.read()


class Helper(Folder):
    """denied_waiting: waits on Windows only, and not for ever."""

    def test_a_denial_that_stays_is_raised_after_every_try(self):
        self.windows.refuse(os, "remove", ends("x"), times=10 ** 6)
        with self.assertRaises(PermissionError):
            gate_base_files.remove_waiting(self.at("x"))
        self.assertEqual(self.windows.given, gate_base_files.REPLACE_TRIES)

    def test_off_windows_the_first_denial_is_raised(self):
        self.windows.refuse(os, "remove", ends("x"), times=10 ** 6)
        with mock.patch.object(gate_base_files, "os", Os("posix")), self.assertRaises(PermissionError):
            gate_base_files.remove_waiting(self.at("x"))
        self.assertEqual(self.windows.given, 1)

    def test_another_error_is_not_waited_for(self):
        with self.assertRaises(FileNotFoundError):
            gate_base_files.remove_waiting(self.at("x"))


class RunSummary(Folder):
    """collect_run_summary: the lock's release and the findings file."""

    def test_the_lock_is_removed_when_the_holder_is_done(self):
        lock = self.at("run.lock")
        self.windows.refuse(os, "remove", ends("run.lock"))
        with collect_run_summary_lock.hold(lock, 1, "test", "held"):
            self.assertTrue(os.path.exists(lock))
        self.assertEqual((os.path.exists(lock), self.windows.given), (False, 2))

    def test_the_findings_file_is_created(self):
        target = self.at("findings.md")
        args = mock.Mock(spec_dir=self.tmp, file=target)
        fixed = {"findings_target": target, "reply_text": "findings: 0 blocking, 0 non-blocking\n",
                 "tidy_findings": ("findings: 0 blocking, 0 non-blocking\n", []), "findings_rel": "findings.md",
                 "given_paths": ["findings.md"], "check_findings": ((0, 0), None), "close_saved": None}
        for name, value in fixed.items():
            patch = mock.patch.object(collect_run_summary_agent, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)
        self.windows.refuse(builtins, "open", lambda *a: a[:2] == (target, "x"))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(collect_run_summary_agent.save_findings(args), 0)
        self.assertEqual((self.read("findings.md").split(":")[0], self.windows.given), ("findings", 2))


class ImportSpec(Folder):
    """import_spec_publish_write: the new folder's rename, and the lock of an existing folder."""

    def test_a_new_folder_is_published(self):
        out = self.at("specs")
        self.windows.refuse(os, "rename", lambda source, target: target == out)
        import_spec_publish_write.write_whole(out, {"brief.md": b"words\n"})
        self.assertEqual((self.read("specs", "brief.md"), self.windows.given), ("words\n", 2))

    def test_the_lock_is_taken_and_let_go(self):
        out, lock = self.at("specs"), import_spec_publish_write.LOCK
        os.mkdir(out)
        for call in ("open", "remove"):
            self.windows.refuse(os, call, ends(lock))
        import_spec_publish_write.write_into(out, {"brief.md": b"words\n"})
        self.assertEqual((sorted(os.listdir(out)), self.windows.given), (["brief.md"], 4))


class Renames(Folder):
    """The files written through a temporary file and renamed over the old one."""

    def test_folder_backend_writes_a_file(self):
        self.windows.refuse(os, "replace", ends("state.json"))
        folder_backend.write_whole(self.at("state.json"), b"new")
        self.assertEqual((self.read("state.json"), self.windows.given), ("new", 2))

    def test_folder_backend_stores_a_blob(self):
        write(self.tmp, "source", "content")
        os.mkdir(self.at("blobs"))
        self.windows.refuse(os, "replace", lambda source, target: os.path.dirname(target) == self.at("blobs"))
        limits = {"deadline": float("inf"), "file": 1000}
        name = folder_backend.hash_file(self.at("source"), "source", limits, self.at("blobs"))[0]
        self.assertEqual((os.listdir(self.at("blobs")), self.windows.given), ([name], 2))

    def test_the_rules_record_is_saved(self):
        self.windows.refuse(os, "replace", ends("record.json"))
        write(self.tmp, "record.json", "{}")
        project_rules_state.save(self.at("record.json"), {"a": 1})
        self.assertEqual((self.read("record.json"), self.windows.given), ('{"a": 1}', 2))

    def test_the_run_log_is_kept(self):
        self.windows.refuse(os, "replace", ends("run-log.jsonl"))
        with mock.patch.object(keep_run_log, "projected", return_value=["{}\n"]):
            self.assertEqual(keep_run_log.keep(self.tmp), 1)
        self.assertEqual((os.listdir(self.tmp), self.windows.given), (["run-log.jsonl"], 2))

    def test_the_last_sandbox_is_remembered(self):
        self.windows.refuse(os, "replace", ends("last"))
        with mock.patch.object(dry_run_home, "last_path", return_value=self.at("last")), \
                mock.patch.object(dry_run_home, "person_home", return_value=self.tmp):
            dry_run_home.remember("box")
        self.assertIn("box", self.read("last"))
        self.assertEqual(self.windows.given, 2)

    def test_a_git_hook_is_written(self):
        self.windows.refuse(os, "replace", ends("pre-push"))
        gate_hook_write.write_hook(self.tmp, "pre-push", "#!/bin/sh\n")
        self.assertEqual((os.listdir(self.tmp), self.windows.given), (["pre-push"], 2))


class Ship(Folder):
    """ship_folder: the old handoff set aside, the new one moved in, and a crash's leftover put back."""

    def test_a_handoff_replaces_the_earlier_one(self):
        target = self.at(ship_folder.NAME)
        ship_folder.write(self.tmp, "first", {})
        self.windows.refuse(os, "replace", lambda source, to: source == target)
        self.windows.refuse(os, "replace", lambda source, to: to == target)
        ship_folder.write(self.tmp, "second", {})
        self.assertEqual((self.read(ship_folder.NAME, ship_folder.DIFF), self.windows.given), ("second", 4))

    def test_a_refused_move_in_puts_the_earlier_one_back(self):
        target = self.at(ship_folder.NAME)
        ship_folder.write(self.tmp, "first", {})
        self.windows.refuse(os, "replace", lambda source, to: os.path.basename(source) == "new", times=10 ** 6)
        self.windows.refuse(os, "replace", lambda source, to: os.path.basename(source) == "old" and to == target)
        with self.assertRaises(ship_folder.on_verify_folder.Cannot):
            ship_folder.write(self.tmp, "second", {})
        self.assertEqual(self.read(ship_folder.NAME, ship_folder.DIFF), "first")

    def test_the_handoff_a_crash_set_aside_is_put_back(self):
        left = ship_folder.LEFT + "gone"
        write(self.tmp, f"{left}/{ship_folder.MARK}", "0 0\n")
        write(self.tmp, f"{left}/old/{ship_folder.DIFF}", "first")
        self.windows.refuse(os, "replace", lambda source, to: os.path.basename(source) == "old")
        with mock.patch.object(ship_folder, "running", return_value=False):
            ship_folder.clean(self.tmp)
        self.assertEqual((os.listdir(self.tmp), self.windows.given), ([ship_folder.NAME], 2))


class ProjectFolder(Folder):
    """project_folder: a file of a change set, and the staging folder swapped."""

    def test_a_file_of_a_change_set_is_put(self):
        write(self.tmp, "source", "new")
        info = {"sha256": folder_backend.sha(b"new"), "mode": 0o644}
        self.windows.refuse(os, "replace", lambda source, to: to == self.at("tree", "a"))
        project_folder.put_file(self.at("source"), self.at("tree", "a"), "a", info)
        self.assertEqual((os.listdir(self.at("tree")), self.windows.given), (["a"], 2))

    def test_the_staging_folder_is_swapped(self):
        tree, staging = self.at("tree"), self.at("staging")
        write(tree, "a", "new")
        write(staging, "a", "old")
        self.windows.refuse(os, "replace", lambda source, to: source == staging)
        self.windows.refuse(os, "replace", lambda source, to: source == tree)
        project_folder.swap(tree, staging)
        self.assertEqual((self.read("staging", "a"), self.windows.given), ("new", 4))


class Approval(OnWindows, Layout2):
    """check_backlog: the split's approval is moved in last."""

    def test_the_split_approval_is_written(self):
        windows = self.play()
        windows.refuse(os, "replace", lambda source, to: os.path.basename(source) == ".approval.json.new")
        with contextlib.redirect_stdout(io.StringIO()) as said:
            code = check_backlog.approve_split(self.split, "Pat", ["project-skeleton", "lock-key"])
        self.assertEqual((code, windows.given), (0, 2), said.getvalue())
        self.assertTrue(os.path.isfile(os.path.join(self.split, "approval.json")))


class Move(OnWindows, Features):
    """loop_features move in a specs folder that is not a git repository: one rename."""

    def test_a_feature_folder_is_moved(self):
        self.ok("split", "add")
        self.ok("add", "--name", "csv-export")
        self.ok("split", "add")
        source, target = self.where("release-1", "csv-export"), self.where("release-2", "csv-export")
        windows = self.play()
        windows.refuse(os, "rename", lambda a, b: a == source)
        with mock.patch.object(loop_features, "in_git", return_value=False):
            self.ok("move", "csv-export", "--to", "release-2")
        self.assertEqual((os.path.isdir(target), os.path.exists(source), windows.given), (True, False, 2))


if __name__ == "__main__":
    unittest.main()
