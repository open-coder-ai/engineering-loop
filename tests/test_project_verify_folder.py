"""FM-4g1: the final record of a folder-mode project (a plain folder, no git). The record stamps the staging snapshot the
chain is at, and the check reads the chain, the merged items' manifests and staging, not branch commits.

The fixture is test_folder_mode_deliver's DeliverBase after one delivery, with an approved project folder beside it. The
git-mode record is unchanged: test_project_final's test_a_current_record_passes_and_the_stamp_names_the_head_the_approval_and_the_lock
asserts its stamp text, and it passes unchanged.
"""
import json
import os
import sys
import unittest

from unittest import mock

from helpers import SCRIPTS, write
from test_folder_mode_deliver import DeliverBase
from test_project_final import FinalRepo
from test_project_run import preflight

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import loop_paths  # noqa: E402
import project_verify  # noqa: E402
import project_verify_base  # noqa: E402
import project_verify_folder  # noqa: E402

RECORD = project_verify.RECORD
SUITE = "python3 check.py"
BRIEF = "# Brief\n\n## Goals\n| ID | Goal | Milestone |\n| --- | --- | --- |\n| G1 | It exports | M1 |\n"
RULES = ("# Rules\n| ID | Rule | Enforced by | Rule test (path) | From item |\n| --- | --- | --- | --- | --- |\n"
         "| P1 | Exports stay CSV | test | tests/test_p1.py | W001 |\n\n## Sensitive paths\nnone\n")
HUMAN = "# Human checks\n| ID | Check | Why only a person | Items | When |\n| --- | --- | --- | --- | --- |\n" \
        "| H1 | Open the export | taste | W001 | before the final merge |\n"
BACKLOG = "# Backlog\n\n## M1: one\n\n### W001: Export\n- After: none\n- Goals: G1 · Rules: P1\n"
STAMP = "- Snapshot verified: "


class FolderProject(DeliverBase):
    """A folder project whose one item (W001) was delivered, its approved documents, and its drafted record."""

    def setUp(self):
        """Deliver the item, write status.json under the approved project folder, and draft the record."""
        super().setUp()
        self.project = os.path.join(self.specs, "project")
        files = {"brief.md": BRIEF, "rules.md": RULES, "human-checks.md": HUMAN, "backlog.md": BACKLOG,
                 "preflight.md": preflight(**{"Unit tests": f"`{SUITE}`"})}
        for name, body in files.items():
            write(self.project, name, body)
        approval = {"approved_by": "a person", "files": {n: check_backlog.sha256(os.path.join(self.project, n))
                                                         for n in files}}
        write(self.project, "approval.json", json.dumps(approval))
        self.approval = project_verify.sha256(os.path.join(self.project, "approval.json"))
        self.edit_work()
        self.stamp()
        self.assertIsNone(self.deliver())
        self.status["items"]["W001"] = self.status["items"].pop("alpha")  # the backlog names the item W001
        self.status["items"]["W001"]["state"] = "merged"  # the driver marks a delivered item merged after it
        self.status.update({"project": "demo", "approval": self.approval})
        self.save_status()
        self.draft()

    def save_status(self):
        """Write the in-memory status to the project folder's status.json, as the driver saves it."""
        write(self.project, "status.json", json.dumps(self.status, indent=2))

    def draft(self):
        """Write the record the driver would write now, its verifier's rows judged."""
        text = project_verify.build(self.specs, self.folder, [(SUITE, "exit 0")])
        write(self.specs, RECORD, text)

    def record(self):
        """Return the record's text."""
        with open(os.path.join(self.specs, RECORD), encoding="utf-8") as handle:
            return handle.read()

    def rewrite(self, old, new):
        """Replace one line of the record on disk: old must be in it."""
        text = self.record()
        self.assertIn(old, text)
        write(self.specs, RECORD, text.replace(old, new))

    def findings(self, **named):
        """Return the record check's findings for this project, with the stubs and the git-only checks left out."""
        return project_verify.findings(self.specs, self.folder, **{"stubs": False, **named})

    def stamped(self):
        """Return the snapshot hash the record's stamp names."""
        return self.record().split(STAMP)[1].split()[0]


class Record(FolderProject):
    """A record written after one delivery stands, and each way it or the folder falls out of step is found."""

    def test_a_folder_project_after_one_delivery_has_a_record_that_stands(self):
        """The stamp names the chain's newest snapshot, says it is a local run, and no finding is raised."""
        text = self.record()
        self.assertEqual(self.stamped(), project_folder_tip(self.state))
        self.assertIn("- Local run, not CI: no forge checked this record.", text)
        self.assertNotIn("- Commit verified", text)
        self.assertEqual(self.findings(saved=False), [])
        self.assertEqual(self.findings(), [], "saved=True: no git here, so the committed-file checks do not run")

    def test_a_stamp_behind_the_chain_is_found(self):
        """A snapshot taken after the record: the stamp is no longer the chain's newest, so verify again."""
        self.snapshot(self.state, self.folder, "later")
        found = self.findings(saved=False)
        self.assertTrue(any("the record verified" in one and "staging chain is at" in one for one in found), found)
        self.assertTrue(any("project_run.py accept" in one for one in found), found)

    def test_a_stamp_that_is_not_the_last_delivery_is_found(self):
        """The record stamps the chain's newest entry, but status.json names an older tip as the last delivery."""
        self.status["delivered_tip"] = self.base
        self.save_status()
        found = self.findings(saved=False)
        self.assertTrue(any("the last delivery is" in one for one in found), found)

    def test_a_stamp_naming_another_snapshot_is_found(self):
        """A stamp that names a snapshot the chain does not hold is found, not passed."""
        self.rewrite(self.stamped(), "f" * 64)
        self.assertTrue(any("the record verified ffffffffffff" in one for one in self.findings(saved=False)))

    def test_a_stamp_that_is_not_a_64_hex_hash_is_found(self):
        """'Snapshot verified:' followed by something other than a 64-character hash is found."""
        self.rewrite(self.stamped(), "not-a-hash")
        self.assertTrue(any("64-character hash" in one for one in self.findings(saved=False)))

    def test_a_record_without_the_local_run_line_is_found(self):
        """The record says no forge checked it: a record without that line is found."""
        self.rewrite("- Local run, not CI: no forge checked this record.\n", "")
        self.assertTrue(any("Local run, not CI" in one for one in self.findings(saved=False)))


class Staging(FolderProject):
    """Staging edited outside the driver is found, with its paths and the command that accepts it."""

    def test_staging_edited_by_hand_is_found_with_its_path_and_accept(self):
        """A file in the production folder changed after the last delivery: named, with accept, and not passed."""
        write(self.folder, "a.txt", "edited by hand\n")
        found = self.findings(saved=False)
        staged = [one for one in found if "staging holds edits no item delivered" in one]
        self.assertEqual(len(staged), 1, found)
        self.assertIn("a.txt", staged[0])
        self.assertIn("project_run.py accept --repo PATH", staged[0])

    def test_more_than_ten_staging_paths_name_ten_and_the_rest_by_count(self):
        """Up to ten paths are named, and the count of the rest says how many more there are."""
        for number in range(12):
            write(self.folder, f"extra-{number:02d}.txt", "x\n")
        (finding,) = [one for one in self.findings(saved=False) if "staging holds edits" in one]
        self.assertIn("extra-09.txt", finding)
        self.assertNotIn("extra-10.txt", finding)
        self.assertIn("and 2 more", finding)


class Deliveries(FolderProject):
    """Each merged item names a snapshot of its own, and the merged commit is a manifest."""

    def test_two_merged_items_with_one_snapshot_are_found(self):
        """W002 names the snapshot W001 delivered: each item is delivered at a snapshot of its own."""
        self.status["items"]["W002"] = dict(self.status["items"]["W001"])
        self.save_status()
        self.assertTrue(any("name the same snapshot" in one for one in self.findings(saved=False)))

    def test_a_merged_item_whose_commit_is_not_a_snapshot_hash_is_found(self):
        """A merged item's commit is a 40-character git hash, not a snapshot manifest: found."""
        self.status["items"]["W001"]["commit"] = "a" * 40
        self.save_status()
        self.assertTrue(any("not a 64-character snapshot hash" in one for one in self.findings(saved=False)))


class Mode(unittest.TestCase):
    """The folder-mode test: a git repository is not a folder project, so the git record keeps its own checks."""

    def test_a_git_repository_is_not_folder_mode(self):
        """folder_mode is False for a folder no loop_paths record names."""
        import tempfile
        with tempfile.TemporaryDirectory() as holder:
            self.assertFalse(project_verify_base.folder_mode(holder))


def project_folder_tip(state):
    """Return the chain's newest entry hash, read the way the record reads it."""
    import project_folder
    return project_folder.tip_of(state)[0]


if __name__ == "__main__":
    unittest.main()


class StagingOnce(FolderProject):
    """A staging edit is named once: by the outside record a parked delivery wrote, not also by the staging check."""

    def edit_staging(self):
        """Edit a.txt in the production folder by hand, so staging differs from the last delivery."""
        with open(os.path.join(self.folder, "a.txt"), "w", encoding="utf-8") as handle:
            handle.write("edited by hand\n")

    def test_without_an_outside_record_the_staging_check_names_the_edit(self):
        """No outside record: the staging check is the one finding that names the edit."""
        self.edit_staging()
        problems = project_verify_folder.delivery_problems(self.status, self.folder)
        self.assertEqual(len([one for one in problems if "staging holds edits" in one]), 1)

    def test_with_an_outside_record_the_edit_is_named_once(self):
        """A live outside record names the edit; the staging check adds no second finding for it."""
        self.edit_staging()
        self.status["outside"] = [{"from": self.status["delivered_tip"], "to": "live", "paths": ["a.txt"]}]
        problems = project_verify_folder.delivery_problems(self.status, self.folder)
        self.assertEqual([one for one in problems if "staging holds edits" in one], [])
        self.assertEqual(len([one for one in problems if "holds staging edits no item delivered" in one]), 1)


class GitRecordCorruptRecords(FinalRepo):
    """A git project's record check does not read the folder-mode records file: a corrupt one cannot break it."""

    def test_a_corrupt_folder_mode_records_file_does_not_break_a_git_record_check(self):
        """The findings of a git project are the same with a corrupt records file as without one."""
        home = self.env["ENGINEERING_LOOP_HOME"]
        with mock.patch.dict(os.environ, self.env):
            clean = project_verify.findings(self.folder, self.repo)
            write(home, loop_paths.FOLDER_MODE, "{not json")
            self.assertEqual(project_verify.findings(self.folder, self.repo), clean)
        self.assertEqual(clean, [])
        self.assertEqual(self.check()[0], 0)

