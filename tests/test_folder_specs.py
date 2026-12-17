"""FM-4d: the driver's specs writes and reads on a plain (non-git) specs folder; a git specs folder keeps its path."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script, write

sys.path.insert(0, SCRIPTS)
import approval_chain  # noqa: E402
import check_tests_locked  # noqa: E402
import folder_backend  # noqa: E402
import folder_specs  # noqa: E402
import loop_paths  # noqa: E402
import project_run  # noqa: E402
import project_step_clone  # noqa: E402
import project_verify_base  # noqa: E402
import project_verify_judged  # noqa: E402

SPLIT_FILES = {"split.md": "a" * 64}


def sha(text):
    """Return the sha256 of a text."""
    return hashlib.sha256(text.encode()).hexdigest()


def git(repo, *args):
    """Run git in a folder, with no global config, and return its output."""
    done = subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                          capture_output=True, text=True, check=True)
    return done.stdout.strip()


def status_of(approval):
    """Return a status as `start` writes it, approved with the given content."""
    return {"project": "proj", "branch": "project/x", "approval": approval, "items": {},
            "totals": {"agent_runs": 0, "tokens": None, "cache_read_tokens": 0, "sessions": 0, "sessions_measured": 0,
                       "sessions_costed": 0, "usd": 0.0, "started_at": "2026-12-12T00:00:00Z"},
            "stopped": None, "streak": 0, "repair": None, "session": None, "incomplete": False, "final_pr": None,
            "publish_base": "b" * 40, "delivered_tip": "b" * 40, "plugin_sha256": "c" * 64}


class SpecsCase(unittest.TestCase):
    """A recorded plain project folder and a plain specs folder, with the driver's context for them."""

    GIT_SPECS = False

    def setUp(self):
        """Record the folders (folder mode) and build the driver context; specs is a git repo when GIT_SPECS."""
        self.base = os.path.realpath(tempfile.mkdtemp(prefix="el-fs-"))
        self.addCleanup(shutil.rmtree, self.base, True)
        self.proj, self.specs = os.path.join(self.base, "proj"), os.path.join(self.base, "specs")
        self.home = os.path.join(self.base, "home")
        self.env = {"ENGINEERING_LOOP_HOME": self.home, "GIT_CEILING_DIRECTORIES": self.base,
                    **{f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER")
                       for what, value in (("NAME", "t"), ("EMAIL", "t@example.invalid"))}}
        patch = mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)
        os.makedirs(self.proj)
        os.makedirs(self.specs)
        if self.GIT_SPECS:
            git(self.specs, "init", "-q", "-b", "main")
            write(self.specs, "README.md", "specs\n")
            git(self.specs, "add", "-A")
            git(self.specs, "commit", "-q", "-m", "start")
        code, _, error = run_script("loop_paths.py", "set", "--folder", self.proj, "--specs-folder", self.specs,
                                    "--state", os.path.join(self.base, "state"), env=self.env)
        self.assertEqual(code, 0, error)
        args = argparse.Namespace(repo=self.proj, specs=None, split=None, agent="claude", agent_command=None, gh="gh",
                                  backlog_check=None, preflight=None, gate_check=None)
        self.ctx = project_run.context(args)
        self.folder = self.ctx["folder"]
        os.makedirs(self.ctx["project_dir"])

    def head_state(self):
        """Return the chain entries (hash, entry) of the specs store, [] when it holds none."""
        state = folder_specs.store_of(self.specs)
        return folder_backend.chain(state) if os.path.exists(os.path.join(state, "log.jsonl")) else []

    def start(self):
        """Do what `start` does to the specs folder: save the status, then publish it."""
        self.status = status_of("d" * 64)
        project_run.save(self.ctx, self.status)
        project_run.publish(self.ctx, "started")


class Switch(SpecsCase):
    """Which specs folders take the snapshot path."""

    def test_a_plain_specs_folder_is_answered_from_a_store_and_a_stranger_is_not(self):
        self.assertEqual(folder_specs.specs_root(self.folder), self.specs)
        self.assertIsNone(folder_specs.specs_root(self.base))
        self.assertIsNone(folder_specs.specs_root(self.proj))

    def test_the_store_lies_outside_the_specs_folder_and_the_project_folder(self):
        store = folder_specs.store_of(self.specs)
        for top in (self.specs, self.proj):
            self.assertFalse(loop_paths.inside(store, top), store)
        self.assertTrue(loop_paths.inside(store, self.home))


class GitSpecs(SpecsCase):
    """A specs folder that is a git repo keeps the git path, beside a plain project folder (Q1 option b)."""

    GIT_SPECS = True

    def test_it_is_not_answered_from_a_store(self):
        self.assertIsNone(folder_specs.specs_root(self.folder))

    def test_publish_commits_and_takes_no_snapshot(self):
        before = git(self.specs, "rev-list", "--count", "HEAD")
        self.start()
        self.assertEqual(int(git(self.specs, "rev-list", "--count", "HEAD")), int(before) + 1)
        self.assertEqual(self.head_state(), [])
        self.assertFalse(os.path.exists(folder_specs.store_of(self.specs)))

    def test_committed_text_reads_head(self):
        write(self.folder, "x/item.json", json.dumps({"item": "W001"}))
        self.assertIsNone(project_run.committed_text(self.ctx, os.path.join(self.folder, "x"), "item.json"))
        git(self.specs, "add", "-A")
        git(self.specs, "commit", "-q", "-m", "item")
        self.assertEqual(project_run.committed_item(self.ctx, "x"), "W001")


class Publish(SpecsCase):
    """start and run write the status files, then publish them: a snapshot where git commits."""

    def test_publish_takes_one_snapshot_labelled_as_a_commit_subject(self):
        self.start()
        found = self.head_state()
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0][1]["label"], loop_paths.subject("status", what="started"))

    def test_the_snapshot_holds_the_status_files(self):
        self.start()
        kept = folder_specs.kept_bytes(self.specs, os.path.relpath(self.ctx["status"], self.specs))
        with open(self.ctx["status"], "rb") as handle:
            self.assertEqual(kept, handle.read())

    def test_a_publish_with_nothing_new_takes_no_snapshot(self):
        self.start()
        project_run.publish(self.ctx, "again")
        self.assertEqual(len(self.head_state()), 1)

    def test_a_changed_status_takes_another_snapshot(self):
        self.start()
        self.status["totals"]["sessions"] = 1
        project_run.save(self.ctx, self.status)
        project_run.publish(self.ctx, "an item running")
        self.assertEqual(len(self.head_state()), 2)

    def test_a_specs_path_below_the_recorded_folder_still_takes_the_snapshot(self):
        """C-O-5: the names are taken under the recorded specs folder, not under the deeper path."""
        below = os.path.join(self.specs, "sub")
        os.makedirs(below)
        args = argparse.Namespace(repo=self.proj, specs=below, split=None, agent="claude", agent_command=None,
                                  gh="gh", backlog_check=None, preflight=None, gate_check=None)
        ctx = project_run.context(args)
        self.assertEqual(ctx["specs"], below)
        os.makedirs(ctx["project_dir"])
        project_run.save(ctx, status_of("d" * 64))
        project_run.publish(ctx, "started")
        self.assertEqual(len(self.head_state()), 1)
        kept = folder_specs.kept_bytes(self.specs, os.path.relpath(ctx["status"], self.specs))
        with open(ctx["status"], "rb") as handle:
            self.assertEqual(kept, handle.read())
        project_run.publish(ctx, "again")
        self.assertEqual(len(self.head_state()), 1)

    def test_an_extra_file_is_published_with_the_status(self):
        self.start()
        record = os.path.join(self.folder, "project", "record.md")
        write(os.path.dirname(record), "record.md", "final\n")
        project_run.publish(self.ctx, "final record", (record,))
        self.assertEqual(folder_specs.kept_bytes(self.specs, os.path.relpath(record, self.specs)), b"final\n")

    def test_a_store_that_cannot_be_read_is_a_refusal_never_a_pass(self):
        self.start()
        with open(os.path.join(folder_specs.store_of(self.specs), "log.jsonl"), "ab") as handle:
            handle.write(b"{not json")
        with self.assertRaises(project_run.Refused):
            project_run.publish(self.ctx, "again")


class Stage(SpecsCase):
    """stage says whether named files differ from the newest snapshot."""

    def test_a_new_file_differs_and_a_published_one_does_not(self):
        self.start()
        names = [os.path.relpath(self.ctx["status"], self.specs)]
        self.assertFalse(project_run.stage(self.specs, names, "status"))
        write(self.folder, "project/status.json", "{}\n")
        self.assertTrue(project_run.stage(self.specs, names, "status"))

    def test_a_file_absent_everywhere_does_not_differ(self):
        self.assertFalse(project_run.stage(self.specs, ["nothing.md"], "nothing"))

    def test_a_file_removed_since_the_snapshot_differs(self):
        self.start()
        os.remove(self.ctx["status_md"])
        self.assertTrue(project_run.stage(self.specs, [os.path.relpath(self.ctx["status_md"], self.specs)], "md"))


class CommittedReads(SpecsCase):
    """committed_text, committed_item, spec_for and write_item (item.json is snapshotted before the session)."""

    def item(self, name="001-a"):
        """Write an item folder's item.json and publish it; return the folder."""
        spec = os.path.join(self.folder, name)
        path = write(spec, "item.json", json.dumps({"item": "W001"}))
        self.start()
        project_run.publish(self.ctx, "item", (path,))
        return spec

    def test_committed_text_is_the_snapshot_not_the_disk(self):
        spec = self.item()
        write(spec, "item.json", json.dumps({"item": "W999"}))
        self.assertEqual(json.loads(project_run.committed_text(self.ctx, spec, "item.json")), {"item": "W001"})

    def test_committed_text_of_an_unsnapshotted_file_is_none(self):
        self.start()
        write(self.folder, "002-b/item.json", "{}")
        self.assertIsNone(project_run.committed_text(self.ctx, os.path.join(self.folder, "002-b"), "item.json"))

    def test_committed_item_and_spec_for_follow_the_snapshot(self):
        self.item()
        self.assertEqual(project_run.committed_item(self.ctx, "001-a"), "W001")
        self.assertEqual(project_run.spec_for(self.ctx, "W001", 0), os.path.join(self.folder, "001-a"))
        self.assertIsNone(project_run.spec_for(self.ctx, "W002", 0))

    def test_write_item_writes_and_snapshots_item_json(self):
        feature = os.path.join(self.folder, "feat")
        write(feature, "approval.json", json.dumps({"files": {"feature.md": "e" * 64}}))
        self.start()
        status = {"branch": "project/x", "approval": "d" * 64}
        project_step_clone.write_item(self.ctx, status, "feat")
        found = json.loads(project_run.committed_text(self.ctx, feature, "item.json"))
        self.assertEqual((found["feature"], found["base"], found["split_content"]), ("feat", "project/x", "d" * 64))
        count = len(self.head_state())
        project_step_clone.write_item(self.ctx, status, "feat")
        self.assertEqual(len(self.head_state()), count)  # nothing changed: nothing snapshotted

    def test_write_item_without_an_approval_content_is_the_drivers_own_refusal(self):
        write(os.path.join(self.folder, "feat"), "approval.json", "not json")
        with self.assertRaises(project_run.Refused):
            project_step_clone.write_item(self.ctx, {"branch": "b", "approval": "d" * 64}, "feat")


class CommittedLock(SpecsCase):
    """committed_lock_bytes: a plain specs folder keeps no commit, so a lock reads as the file the folder holds."""

    def test_a_lock_in_a_plain_specs_folder_is_read_not_taken_for_none(self):
        spec = os.path.join(self.folder, "001-a")
        write(spec, "tests-lock.json", "{}\n")
        self.assertEqual(check_tests_locked.committed_lock_bytes(self.folder, "001-a"), b"{}\n")

    def test_no_lock_is_none(self):
        os.makedirs(os.path.join(self.folder, "001-a"))
        self.assertIsNone(check_tests_locked.committed_lock_bytes(self.folder, "001-a"))

    def test_a_folder_that_is_not_recorded_still_reads_none(self):
        other = os.path.join(self.base, "other")
        write(other, "001-a/tests-lock.json", "{}\n")
        self.assertIsNone(check_tests_locked.committed_lock_bytes(other, "001-a"))


class ApprovalProtections(SpecsCase):
    """Row 16 of the folder-mode record: each protection of an approval has its test in a plain specs folder."""

    def approve(self, text="split v1\n"):
        """Approve the split folder: split.md and an approval.json over it; return the approved content."""
        write(self.ctx["project_dir"], "split.md", text)
        approval = {"files": {"split.md": sha(text)}}
        write(self.ctx["project_dir"], "approval.json", json.dumps(approval))
        return approval_chain.content_of(json.dumps(approval))

    def test_the_run_time_hash_check_stands_without_git(self):
        content = self.approve()
        feature = os.path.join(self.ctx["project_dir"], "feat")
        write(feature, "feature.md", "feature\n")
        write(feature, "approval.json", json.dumps({"feature": "feat", "files": {"feature.md": sha("feature\n")},
                                                    "split_content": content}))
        ctx = {**self.ctx, "layout": 2}
        status = {"approval": content}
        project_run.check_feature(ctx, status, "feat")
        write(feature, "feature.md", "feature, edited\n")
        with self.assertRaises(project_run.Stopped) as caught:
            project_run.check_feature(ctx, status, "feat")
        self.assertIn("no longer stands", caught.exception.reason)

    def test_an_edited_status_json_is_found_by_check_state(self):
        self.start()
        project_run.check_state(self.ctx)
        self.status["totals"]["sessions"] = 7
        with open(self.ctx["status"], "w", encoding="utf-8") as handle:
            json.dump(self.status, handle)
        with self.assertRaises(project_run.StateChanged):
            project_run.check_state(self.ctx)

    def test_the_approval_in_status_json_is_the_one_the_drivers_record_holds(self):
        self.start()
        record = project_run.read_json(self.ctx["state"])
        self.assertEqual(record["anchor"]["approval"], "d" * 64)
        self.assertFalse(loop_paths.inside(self.ctx["state"], self.specs))  # a writer of the specs folder cannot reach it
        edited = {**self.status, "approval": "e" * 64}
        self.assertIn("approval hash", project_run.project_trust.anchor_problem(edited, record["anchor"]))

    def test_an_earlier_approval_no_snapshot_held_is_found(self):
        first = self.approve("split v1\n")
        self.start()  # a snapshot holds the first approval
        second = self.approve("split v2\n")
        project_run.publish(self.ctx, "amended", (os.path.join(self.ctx["project_dir"], "approval.json"),))
        chain = [{"n": 1, "hash": first}, {"n": 2, "hash": second}]
        self.assertEqual(project_verify_judged.folder_specs_verify.history_findings(self.ctx["project_dir"], chain), [])
        forged = [{"n": 1, "hash": "9" * 64}, {"n": 2, "hash": second}]
        found = project_verify_judged.folder_specs_verify.history_findings(self.ctx["project_dir"], forged)
        self.assertEqual(len(found), 1)
        self.assertIn("is no approval the split's history holds", found[0])

    def test_the_driver_check_reads_the_snapshots_for_an_amended_run(self):
        first = self.approve("split v1\n")
        self.start()
        second = self.approve("split v2\n")
        project_run.publish(self.ctx, "amended", (os.path.join(self.ctx["project_dir"], "approval.json"),))
        status = {**status_of(second), "approvals": [{"n": 1, "hash": first, "by": None, "at": None, "amendment": None},
                                                     {"n": 2, "hash": second, "by": None, "at": None, "amendment": None}]}
        self.assertEqual(project_verify_judged.history_problems(self.ctx["project_dir"], status), [])
        status["approvals"][0]["hash"] = "9" * 64
        self.assertEqual(len(project_verify_judged.history_problems(self.ctx["project_dir"], status)), 1)

    def test_a_store_that_cannot_be_read_cannot_check_the_chain(self):
        first = self.approve("split v1\n")
        self.start()
        second = self.approve("split v2\n")
        project_run.publish(self.ctx, "amended", (os.path.join(self.ctx["project_dir"], "approval.json"),))
        with open(os.path.join(folder_specs.store_of(self.specs), "log.jsonl"), "ab") as handle:
            handle.write(b"{not json")
        status = {**status_of(second), "approvals": [{"n": 1, "hash": first}, {"n": 2, "hash": second}]}
        with self.assertRaises(project_verify_base.CannotCheck):
            project_verify_judged.history_problems(self.ctx["project_dir"], status)

    def test_a_file_is_committed_when_it_is_the_snapshots_file(self):
        self.assertFalse(project_verify_base.is_committed(self.ctx["project_dir"], "status.json"))  # no snapshot yet
        self.start()
        self.assertTrue(project_verify_base.is_committed(self.ctx["project_dir"], "status.json"))
        write(self.ctx["project_dir"], "status.json", "{}\n")
        self.assertFalse(project_verify_base.is_committed(self.ctx["project_dir"], "status.json"))

    def test_a_missing_file_is_not_committed(self):
        self.start()
        self.assertFalse(project_verify_base.is_committed(self.ctx["project_dir"], "record.md"))


if __name__ == "__main__":
    unittest.main()
