"""Tests for `project_run.py amend --cancel --split S`: a person's step that closes an open amendment (design G-6).

The sandbox is G-3's: a started split with alpha merged, the real `check_backlog.py verify-approval`, and the commands
a person runs in their own terminal.
"""
import argparse
import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from test_project_amend_layout2 import Amending, FILLED, fields

sys.path.insert(0, SCRIPTS)
import person_step  # noqa: E402
import project_run  # noqa: E402
import project_trust  # noqa: E402
from helpers import person_only  # noqa: E402


class Cancelling(Amending):
    """Helpers: cancel as a person, read and write the record."""

    def cancel_it(self, env=None):
        """Run `amend --cancel` in a person's terminal (or the given shell); return (exit code, output, error text)."""
        return self.person_run("amend", "--cancel", env=env)

    def raw(self):
        """Return amendments.md's bytes, None when there is no file."""
        try:
            with open(os.path.join(self.folder, "amendments.md"), "rb") as handle:
                return handle.read()
        except FileNotFoundError:
            return None

    def put(self, data):
        """Write amendments.md's bytes."""
        with open(os.path.join(self.folder, "amendments.md"), "wb") as handle:
            handle.write(data)

    def refused_cancel(self, *words, **changes):
        """Cancel after the status changes; require exit 2 with every word, and nothing changed."""
        if changes:
            self.edit_status(**changes)
        before, record = self.status(), self.raw()
        code, out, err = self.cancel_it()
        self.assertEqual(code, 2, out + err)
        for word in words:
            self.assertIn(word, err)
        self.assertEqual((self.status(), self.raw()), (before, record))
        return err

    def open_amendment(self):
        """Begin, then amend; return the pin."""
        pin = self.begin()
        self.assertEqual(self.amend_it()[0], 0)
        return pin


class Refusals(Cancelling):
    """Each refusal, with its words, and nothing changed."""

    @person_only
    def test_1_no_amendment_is_open(self):
        self.begin()
        self.refused_cancel("no amendment is open")

    @person_only
    def test_2_a_live_driver_refuses(self):
        self.open_amendment()
        context = project_run.context(argparse.Namespace(
            repo=self.repo, specs=self.specs, split=self.SPLIT, agent="claude", agent_command=None, gh="gh",
            backlog_check=None, preflight=None, gate_check=None))
        write(os.path.dirname(context["lock"]), os.path.basename(context["lock"]), json.dumps(
            {"pid": os.getpid(), "start": project_trust.start_time(os.getpid()), "at": "now"}))
        self.addCleanup(lambda: os.path.exists(context["lock"]) and os.remove(context["lock"]))
        self.refused_cancel("holds the lock for this project")

    @person_only
    def test_2_a_live_run_refuses(self):
        self.open_amendment()
        me = {"pid": os.getpid(), "start": project_trust.start_time(os.getpid())}
        self.refused_cancel("items are still running (beta)", runs={"beta": {**me, "session": None}})

    @person_only
    def test_2_a_live_session_refuses(self):
        self.open_amendment()
        self.refused_cancel("is still running: cancel once it has ended",
                            session={"pid": os.getpid(), "start": project_trust.start_time(os.getpid())})

    @person_only
    def test_3_a_closed_split_refuses(self):
        self.open_amendment()
        self.refused_cancel("the split is closed at abc", closed={"head": "abcdef0123456789", "at": "then"})

    @person_only
    def test_3_a_shipped_split_refuses(self):
        self.open_amendment()
        self.refused_cancel("the split is shipped", shipped={"head": "abcdef0123456789", "at": "then"})

    @person_only
    def test_4_a_re_approval_refuses_and_names_resume_with_the_hash(self):
        self.open_amendment()
        write(self.folder, "brief.md", "A brief.\nA second goal.\n")
        self.approve_split("person:bob", "later", features=("beta", "gamma"))
        err = self.refused_cancel("approved again", "project_run.py resume --approval " + self.content()[:12])
        self.assertNotIn(self.status()["approval"][:12], err.split("resume --approval")[1])

    @person_only
    def test_4_an_approval_with_no_files_map_refuses(self):
        self.open_amendment()
        write(self.folder, "approval.json", json.dumps({"approved_by": "x"}))
        self.refused_cancel("holds no files map", "resume --approval HASH")

    @person_only
    def test_5_a_last_block_that_is_not_the_one_amend_wrote_refuses(self):
        pin = self.open_amendment()
        cases = {"another number": FILLED.format(previous=pin, changed="beta").replace("A1", "A2"),
                 "another pin": FILLED.format(previous="a" * 64, changed="beta"), "no block": "just notes\n"}
        for name, text in cases.items():
            with self.subTest(name):
                before = self.raw()
                self.put(text.encode())
                err = self.refused_cancel("is not A1 naming the pin", "will not remove it")
                self.assertIn(pin[:12], err)
                self.put(before)

    @person_only
    def test_5_no_file_refuses(self):
        self.open_amendment()
        os.remove(os.path.join(self.folder, "amendments.md"))
        self.refused_cancel("will not remove it")

    @person_only
    def test_6_an_edited_document_refuses_and_names_the_file(self):
        self.open_amendment()
        write(self.folder, "brief.md", "A brief.\nA second goal.\n")
        err = self.refused_cancel("not what the pin approved", "brief.md was changed after approval",
                                  "Restore those files (for example from git)")
        self.assertNotIn("amendments.md", err.split("approved:")[1])

    @person_only
    def test_6_an_edited_feature_document_refuses_and_names_the_feature_and_file(self):
        self.open_amendment()
        write(self.folder, "beta/feature.md", "# Beta\n\nChanged after the amendment opened.\n")
        self.refused_cancel("feature beta: feature.md was changed after approval")

    @person_only
    def test_6_a_feature_document_edited_then_restored_cancels_and_resume_goes_on(self):
        self.open_amendment()
        path = os.path.join(self.folder, "beta", "feature.md")
        with open(path, "rb") as handle:
            original = handle.read()
        write(self.folder, "beta/feature.md", "changed\n")
        self.assertEqual(self.cancel_it()[0], 2)
        with open(path, "wb") as handle:
            handle.write(original)
        self.assertEqual(self.cancel_it()[0], 0)
        self.ok("resume")

    @person_only
    def test_6_a_merged_features_edited_block_refuses(self):
        self.open_amendment()
        with open(os.path.join(self.folder, "alpha", "feature.md"), "a", encoding="utf-8") as handle:
            handle.write("\nan edit after merge\n")
        self.refused_cancel("feature alpha:")

    @person_only
    def test_6_an_added_and_a_removed_file_refuse(self):
        self.open_amendment()
        write(self.folder, "extra.md", "new\n")
        os.remove(os.path.join(self.folder, "brief.md"))
        self.refused_cancel("extra.md was added after approval", "brief.md was approved and is now missing")

    @person_only
    def test_6_text_before_the_block_that_the_pin_did_not_hold_refuses(self):
        self.open_amendment()
        self.put(b"stray notes\n\n" + self.raw())
        self.refused_cancel("amendments.md cannot be restored to what the pin approved")

    @person_only
    def test_an_agents_shell_with_no_grant_cannot_cancel(self):
        self.open_amendment()
        before, record = self.status(), self.raw()
        code, out, err = self.cancel_it(env=self.agent_env())
        self.assertEqual(code, 2, out + err)
        self.assertIn("no grant", err)
        self.assertIn("amend is for a person's own terminal", err)
        self.assertEqual((self.status(), self.raw()), (before, record))


class Succeeding(Cancelling):
    """A correct cancel is never refused, and leaves the run as it was before amend."""

    @person_only
    def test_straight_after_amend_the_file_amend_made_is_removed_and_the_status_is_as_before(self):
        self.begin()
        before = self.status()
        self.amend_it()
        code, out, err = self.cancel_it()
        self.assertEqual(code, 0, out + err)
        self.assertIsNone(self.raw())
        self.assertEqual(self.status(), before)
        self.assertIn("cancelled: amendment A1", out)
        self.assertIn("next: project_step.py resume", out)
        self.assertIn("project status: amendment A1 cancelled", self.git("log", "-1", "--format=%s", repo=self.specs))

    def existing(self, notes):
        """Approve a split whose amendments.md already holds notes, start, amend and cancel; require the same bytes."""
        self.put(notes)
        self.approve_split("person:alice", "then")
        self.begin()
        self.amend_it()
        self.assertNotEqual(self.raw(), notes)
        code, out, err = self.cancel_it()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.raw(), notes)
        self.assertNotIn("amending", self.status())

    @person_only
    def test_an_existing_file_is_restored_to_its_bytes(self):
        self.existing(b"earlier notes\n")

    @person_only
    def test_an_existing_file_with_no_final_newline_is_restored_to_its_bytes(self):
        self.existing(b"no final newline")

    @person_only
    def test_a_crlf_file_round_trips_byte_for_byte_through_amend_and_cancel(self):
        notes = b"earlier notes\r\nsecond line\r\n"
        self.put(notes)
        self.approve_split("person:alice", "then")
        self.begin()
        self.amend_it()
        self.assertTrue(self.raw().startswith(notes), self.raw())  # amend kept the earlier bytes
        self.assertEqual(self.cancel_it()[0], 0)
        self.assertEqual(self.raw(), notes)

    @person_only
    def test_a_crlf_file_with_no_final_line_ending_round_trips_too(self):
        self.existing(b"notes\r\nlast line")

    @person_only
    def test_an_existing_file_ending_in_blank_lines_is_restored_to_its_bytes(self):
        self.existing(b"two blank lines\n\n")

    @person_only
    def test_after_an_edit_then_a_restore_it_succeeds(self):
        self.begin()
        with open(os.path.join(self.folder, "brief.md"), "rb") as handle:
            original = handle.read()
        self.amend_it()
        write(self.folder, "brief.md", "A brief.\nA second goal.\n")
        self.assertEqual(self.cancel_it()[0], 2)
        with open(os.path.join(self.folder, "brief.md"), "wb") as handle:
            handle.write(original)
        code, out, err = self.cancel_it()
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("amending", self.status())

    @person_only
    def test_a_block_the_person_filled_in_is_still_cancelled(self):
        pin = self.open_amendment()
        self.put(FILLED.format(previous=pin, changed="beta").encode())
        self.assertEqual(self.cancel_it()[0], 0)
        self.assertIsNone(self.raw())

    @person_only
    def test_plain_resume_and_the_next_item_work_after_cancel(self):
        self.open_amendment()
        self.assertEqual(self.cancel_it()[0], 0)
        self.assertNotIn("an amendment is open", self.ok("resume"))
        self.ok("run", "--feature", "beta", split=False)
        self.assertEqual(self.status()["items"]["beta"]["state"], "merged")
        self.assertEqual(self.status()["approval"], self.status()["approvals"][0]["hash"])

    @person_only
    def test_a_second_amend_after_cancel_is_numbered_a1_again(self):
        self.open_amendment()
        self.cancel_it()
        self.assertEqual(self.amend_it()[0], 0)
        self.assertTrue(self.record().startswith("## A1: <title>\n"))
        self.assertEqual(fields(self.record())["Previous approval"], self.status()["approval"])
        self.assertEqual(self.status()["amending"]["n"], 1)


class Rollback(Cancelling):
    """A save that fails leaves amendments.md as it was."""

    def cancel_with_failing_save(self):
        """Run cancel in this process, in a person's shell, with save raising."""
        argv = ["amend", "--cancel", "--repo", self.repo, "--specs", self.specs, "--split", self.SPLIT]
        with mock.patch.dict(os.environ, {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}), \
                mock.patch.object(project_run, "save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                project_run.main(argv)

    @person_only
    def test_a_failed_save_restores_the_block_and_the_status(self):
        self.open_amendment()
        record = self.raw()
        with open(os.path.join(self.folder, "status.json"), "rb") as handle:
            status = handle.read()
        self.cancel_with_failing_save()
        self.assertEqual(self.raw(), record)
        with open(os.path.join(self.folder, "status.json"), "rb") as handle:
            self.assertEqual(handle.read(), status)
        self.assertIn("amending", self.status())

    @person_only
    def test_a_failed_save_restores_a_file_that_held_text_before_the_block(self):
        self.put(b"earlier notes\n")
        self.approve_split("person:alice", "then")
        self.begin()
        self.amend_it()
        record = self.raw()
        self.cancel_with_failing_save()
        self.assertEqual(self.raw(), record)


    @person_only
    def test_a_failed_save_restores_a_crlf_file_byte_for_byte(self):
        notes = b"earlier notes\r\nsecond line\r\n"
        self.put(notes)
        self.approve_split("person:alice", "then")
        self.begin()
        self.amend_it()
        record = self.raw()
        self.cancel_with_failing_save()
        self.assertEqual(self.raw(), record)
        self.assertEqual(self.cancel_it()[0], 0)
        self.assertEqual(self.raw(), notes)

    @person_only
    def test_amends_own_failed_save_restores_a_crlf_file_byte_for_byte(self):
        notes = b"earlier notes\r\nsecond line\r\n"
        self.put(notes)
        self.approve_split("person:alice", "then")
        self.begin()
        argv = ["amend", "--repo", self.repo, "--specs", self.specs, "--split", self.SPLIT]
        with mock.patch.dict(os.environ, {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}), \
                mock.patch.object(project_run, "save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                project_run.main(argv)
        self.assertEqual(self.raw(), notes)

    @person_only
    def test_a_failed_publish_after_the_save_leaves_a_consistent_state_and_the_error_comes_out(self):
        pin = self.open_amendment()
        argv = ["amend", "--cancel", "--repo", self.repo, "--specs", self.specs, "--split", self.SPLIT]
        with mock.patch.dict(os.environ, {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}), \
                mock.patch.object(project_run, "publish", side_effect=project_run.Refused("cannot commit")), \
                contextlib.redirect_stderr(io.StringIO()) as said:
            code = project_run.main(argv)
        self.assertEqual(code, 2)
        self.assertIn("cannot commit", said.getvalue())
        self.assertIsNone(self.raw())  # the block is gone and the mark is cleared: both or neither
        self.assertNotIn("amending", self.status())
        self.assertEqual(self.status()["approval"], pin)
        self.assertFalse(os.path.exists(os.path.join(self.folder, ".lock")))  # the lock is dropped
        self.assertIn("no amendment is open", self.cancel_it()[2])


class GateRecognition(unittest.TestCase):
    """amend --cancel is a person's step by the command word, and the prompt says what it does."""

    def test_amend_cancel_is_a_person_step_in_any_word_order(self):
        for line in ("python3 project_run.py amend --cancel --split S --repo R",
                     "python3 project_run.py amend --split S --cancel --repo R",
                     "python3 project_run.py amend --repo R --split=S --cancel"):
            called = person_step.step_of(line.split())
            self.assertEqual((called[0], called[1][0]), ("project_run.py", "amend"), line)

    def test_the_prompt_says_cancel_not_open(self):
        said = person_step.ask_reason("project_run.py", "amend --cancel --split S --repo R".split())
        self.assertIn("cancel the open amendment of the approved split S in repo R", said)
        self.assertNotIn("open an amendment", said)
        self.assertIn("open an amendment", person_step.ask_reason("project_run.py", "amend --split S".split()))

    def test_the_headless_lead_has_no_cancel(self):
        self.assertIsNone(person_step.step_of("python3 project_step.py amend --cancel --split S".split()))


if __name__ == "__main__":
    unittest.main()
