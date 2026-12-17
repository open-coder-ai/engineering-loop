"""Tests for testing a blocking finding before routing it: collect_run_summary.py recheck and finding-check."""
import contextlib
import glob
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script, write
from test_check_coverage import PLAN, SPEC

sys.path.insert(0, SCRIPTS)
import collect_run_summary  # noqa: E402

ORIGINAL = ("blocking: src/a.py:3 loop never ends, breaks plan T01 row 2\n"
            "blocking: src/b.py:9 off by one, breaks plan T01 row 3\n"
            "findings: 2 blocking, 0 non-blocking\n")


class FindingCheck(unittest.TestCase):
    """A reviewer's withdrawal is the only way a blocking finding leaves; the orchestrator drops none."""

    def setUp(self):
        """Create a spec folder with an original findings file."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.spec_dir = os.path.join(folder.name, "001-export")
        write(self.spec_dir, "spec.md", SPEC)
        write(folder.name, "engineering-loop.md", "- Budget per run: [none] agent runs · [none] tokens\n")
        write(self.spec_dir, "plan.md", PLAN)
        self.handoff = os.path.join(self.spec_dir, ".run", "handoff", "T01")
        write(self.handoff, "findings-review.md", ORIGINAL)
        write(self.handoff, "findings-security.md",
              "blocking: src/c.py:1 token leaks\nfindings: 1 blocking, 0 non-blocking\n")

    def reply(self, text, name="findings-review-recheck.md"):
        """Write a reply file and return its path."""
        write(self.handoff, name, text)
        return os.path.join(self.handoff, name)

    def script(self, *args, stdin=None):
        """Run collect_run_summary.py on the spec folder and return (code, output)."""
        code, out, err = run_script("collect_run_summary.py", args[0], self.spec_dir, *args[1:], stdin=stdin)
        return code, out + err

    def run_reviewer(self, name="findings-review-recheck.md", agent="reviewer-agent", sent=(1,), findings="findings-review.md",
                     send=True):
        """Record the send-back, then a begin and end of a reviewer run that saved the named reply file."""
        if send:
            for row in sent:
                self.script("send-back", "--task", "T01", "--findings", os.path.join(self.handoff, findings), "--row", str(row))
        path = os.path.join(self.handoff, name)
        self.script("begin", "--stage", "build", "--agent", agent, "--task", "T01", "--findings-file", path)

    def end(self, name="findings-review-recheck.md", agent="reviewer-agent"):
        """Record the end of the reviewer run, with its saved reply."""
        return self.script("end", "--stage", "build", "--agent", agent, "--task", "T01",
                           "--findings-file", os.path.join(self.handoff, name))

    def answered(self, text, name="findings-review-recheck.md", sent=(1, 2)):
        """Send findings back, run the reviewer, save its reply and end the run; return the reply path."""
        self.run_reviewer(name, sent=sent)
        reply = self.reply(text, name)
        self.assertEqual(self.end(name)[0], 0)
        return reply

    def recheck(self, reply, findings="findings-review.md"):
        """Run recheck and return its code and output."""
        return self.script("recheck", "--task", "T01", "--findings", os.path.join(self.handoff, findings), "--reply", reply)

    def events(self):
        """Return the run log's events."""
        with open(os.path.join(self.spec_dir, ".run", "run-log.jsonl"), encoding="utf-8") as handle:
            return [json.loads(line) for line in handle]

    def rechecks(self):
        """Return the recheck events, none when there is no log."""
        if not os.path.exists(os.path.join(self.spec_dir, ".run", "run-log.jsonl")):
            return []
        return [event for event in self.events() if event["kind"] == "recheck"]

    def test_withdrawn_and_stood_are_recorded(self):
        reply = self.answered("withdrawn: blocking: src/a.py:3 loop never ends, breaks plan T01 row 2\n"
                              "blocking: src/b.py:9 off by one, breaks plan T01 row 3 || evidence: test_b fails\n"
                              "findings: 1 blocking, 0 non-blocking\n")
        code, out = self.recheck(reply)
        self.assertEqual(code, 0, out)
        event = self.rechecks()[-1]
        self.assertEqual((event["withdrawn"], event["stood"], event["sent_back"]), (1, 1, 2))

    def test_a_reply_saved_with_backticks_on_its_count_line_is_read_with_them_off(self):
        text = ("withdrawn: blocking: src/a.py:3 loop never ends, breaks plan T01 row 2\n"
                "blocking: src/b.py:9 off by one, breaks plan T01 row 3 || evidence: test_b fails\n")
        reply = self.answered(text + "findings: 1 blocking, 0 non-blocking\n")
        write(self.handoff, "findings-review-recheck.md", text + "`findings: 1 blocking, 0 non-blocking`\n")
        code, out = self.recheck(reply)
        self.assertEqual(code, 0, out)
        self.assertEqual((self.rechecks()[-1]["withdrawn"], self.rechecks()[-1]["stood"]), (1, 1))

    def test_orchestrator_cannot_drop_a_finding_with_a_made_up_reply(self):
        reply = self.answered("withdrawn: blocking: src/zzz.py:1 never raised\nfindings: 0 blocking, 0 non-blocking\n")
        code, out = self.recheck(reply)
        self.assertEqual(code, 1, out)
        self.assertIn("REFUSED", out)
        self.assertEqual(self.rechecks(), [])

    def test_withdrawal_without_a_reviewer_run_is_refused(self):
        reply = self.reply("withdrawn: blocking: src/a.py:3 loop never ends, breaks plan T01 row 2\n"
                           "findings: 0 blocking, 0 non-blocking\n")
        code, out = self.recheck(reply)
        self.assertEqual(code, 1, out)
        self.assertIn("no begin and end", out)
        self.assertEqual(self.rechecks(), [])

    def test_withdrawal_by_another_agent_kind_is_refused(self):
        self.run_reviewer(agent="builder-agent")
        reply = self.reply("withdrawn: blocking: src/a.py:3 loop never ends, breaks plan T01 row 2\n"
                           "findings: 0 blocking, 0 non-blocking\n")
        self.end(agent="builder-agent")
        code, out = self.recheck(reply)
        self.assertEqual(code, 1, out)
        self.assertIn("no begin and end", out)

    def test_withdrawal_with_a_reviewer_run_for_another_file_is_refused(self):
        self.run_reviewer("findings-review-recheck-round2.md")
        self.reply("findings: 0 blocking, 0 non-blocking\n", "findings-review-recheck-round2.md")
        self.end("findings-review-recheck-round2.md")
        reply = self.reply("withdrawn: blocking: src/a.py:3 loop never ends, breaks plan T01 row 2\n"
                           "findings: 0 blocking, 0 non-blocking\n")
        code, out = self.recheck(reply)
        self.assertEqual(code, 1, out)
        self.assertIn("no begin and end", out)

    def test_reviewer_run_ended_before_the_send_back_is_refused(self):
        self.run_reviewer(send=False)
        reply = self.reply("withdrawn: blocking: src/a.py:3 loop never ends, breaks plan T01 row 2\n"
                           "findings: 0 blocking, 0 non-blocking\n")
        self.end()
        self.script("send-back", "--task", "T01", "--findings", os.path.join(self.handoff, "findings-review.md"),
                    "--row", "1")
        code, out = self.recheck(reply)
        self.assertEqual(code, 1, out)
        self.assertIn("no send-back recorded before", out)

    def test_withdrawal_from_a_file_outside_the_allowlist_is_refused(self):
        write(self.handoff, "findings-notes.md", "blocking: path traversal in x.py:3\nfindings: 1 blocking, 0 non-blocking\n")
        reply = self.reply("withdrawn: blocking: path traversal in x.py:3\nfindings: 0 blocking, 0 non-blocking\n")
        code, out = self.recheck(reply, "findings-notes.md")
        self.assertEqual(code, 1, out)
        self.assertIn("not a general reviewer findings file", out)
        self.assertEqual(self.rechecks(), [])

    def test_security_reviewer_file_is_never_withdrawn(self):
        reply = self.reply("withdrawn: blocking: src/c.py:1 token leaks\nfindings: 0 blocking, 0 non-blocking\n")
        code, out = self.recheck(reply, "findings-security.md")
        self.assertEqual(code, 1, out)
        self.assertIn("not a general reviewer findings file", out)

    def test_security_reply_file_is_refused(self):
        reply = self.reply("withdrawn: blocking: src/a.py:3 loop never ends, breaks plan T01 row 2\n"
                           "findings: 0 blocking, 0 non-blocking\n", "findings-security-recheck.md")
        code, out = self.recheck(reply)
        self.assertEqual(code, 1, out)
        self.assertIn("not a general reviewer findings file", out)

    def test_security_finding_cannot_be_sent_back(self):
        write(self.handoff, "findings-review-round2.md", "blocking: security hole in x.py:3\n"
              "findings: 1 blocking, 0 non-blocking\n")
        code, out = self.script("send-back", "--task", "T01", "--findings",
                                os.path.join(self.handoff, "findings-review-round2.md"), "--row", "1")
        self.assertEqual(code, 1, out)

    def test_a_bulleted_blocking_row_that_save_findings_accepts_can_be_sent_back(self):
        write(self.handoff, "findings-review.md", "- blocking: src/a.py:3 loop\n* **blocking:** src/b.py:9 off\n"
              "- non-blocking: src/c.py:1 name\nfindings: 2 blocking, 1 non-blocking\n")
        for row in ("1", "2"):
            code, out = self.script("send-back", "--task", "T01", "--findings",
                                    os.path.join(self.handoff, "findings-review.md"), "--row", row)
            self.assertEqual(code, 0, out)
        code, out = self.script("send-back", "--task", "T01", "--findings",
                                os.path.join(self.handoff, "findings-review.md"), "--row", "3")
        self.assertEqual(code, 1, out)
        self.assertIn("has 2 blocking row(s)", out)

    def test_exact_line_match_not_prefix(self):
        write(self.handoff, "findings-review.md", "blocking: a\nblocking: a b\nfindings: 2 blocking, 0 non-blocking\n")
        reply = self.answered("blocking: a b || evidence: seen\nwithdrawn: blocking: a\n"
                              "findings: 1 blocking, 0 non-blocking\n")
        code, out = self.recheck(reply)
        self.assertEqual(code, 0, out)
        self.assertEqual((self.rechecks()[-1]["withdrawn"], self.rechecks()[-1]["stood"]), (1, 1))

    def test_prefix_of_an_original_line_is_refused(self):
        write(self.handoff, "findings-review.md", "blocking: a b\nfindings: 1 blocking, 0 non-blocking\n")
        reply = self.answered("withdrawn: blocking: a\nfindings: 0 blocking, 0 non-blocking\n", sent=(1,))
        code, out = self.recheck(reply)
        self.assertEqual(code, 1, out)

    def test_stood_reply_without_evidence_is_refused(self):
        reply = self.answered("blocking: src/b.py:9 off by one, breaks plan T01 row 3\n"
                              "findings: 1 blocking, 0 non-blocking\n")
        code, out = self.recheck(reply)
        self.assertEqual(code, 1, out)
        self.assertIn("evidence", out)

    def test_second_send_back_of_the_same_finding_is_refused(self):
        reply = self.answered("withdrawn: blocking: src/a.py:3 loop never ends, breaks plan T01 row 2\n"
                              "findings: 0 blocking, 0 non-blocking\n", sent=(1,))
        self.assertEqual(self.recheck(reply)[0], 0)
        code, out = self.script("send-back", "--task", "T01", "--findings",
                                os.path.join(self.handoff, "findings-review.md"), "--row", "1")
        self.assertEqual(code, 1, out)

    def test_same_reply_answered_twice_is_refused(self):
        reply = self.answered("withdrawn: blocking: src/a.py:3 loop never ends, breaks plan T01 row 2\n"
                              "findings: 0 blocking, 0 non-blocking\n", sent=(1,))
        self.assertEqual(self.recheck(reply)[0], 0)
        code, out = self.recheck(reply)
        self.assertEqual(code, 1, out)
        self.assertIn("already answered", out)

    def test_save_findings_refuses_a_security_withdrawal(self):
        code, out, err = run_script("collect_run_summary.py", "findings", os.path.join(
            self.handoff, self.reply("withdrawn: blocking: src/c.py:1 token leaks\n"
                                     "findings: 0 blocking, 0 non-blocking\n", "findings-security-recheck.md")))
        self.assertEqual(code, 1, out + err)

    def end_review(self, blocking, agent="reviewer-agent"):
        """Record a reviewer's return with a blocking count and no file."""
        self.script("begin", "--stage", "build", "--agent", agent, "--task", "T01")
        return self.script("end", "--stage", "build", "--agent", agent, "--task", "T01", "--blocking", str(blocking),
                           "--non-blocking", "0")

    def test_summary_counts_send_back_from_its_own_record(self):
        self.end_review(3)
        self.end_review(1, agent="security-reviewer-agent")
        code, out = self.script("record", "finding-check", "--task", "T01", "--reproduced", "1",
                                "--security-routed", "1", "--sent-back", "2")
        self.assertEqual(code, 0, out)
        self.script("send-back", "--task", "T01", "--findings", os.path.join(self.handoff, "findings-review.md"),
                    "--row", "1", "--row", "2")
        self.script("record", "stage", "--stage", "build")
        code, out = self.script("write")
        self.assertEqual(code, 0, out)

    STOOD = ("blocking: src/a.py:3 loop never ends, breaks plan T01 row 2 || evidence: test_a fails\n"
             "blocking: src/b.py:9 off by one, breaks plan T01 row 3 || evidence: test_b fails\n"
             "findings: 2 blocking, 0 non-blocking\n")

    def test_stood_rows_of_a_recheck_are_not_counted_as_new_blocking_findings(self):
        for name in ("findings-review-recheck.md", "findings-review-round2.md"):
            with self.subTest(reply=name):
                self.setUp()
                self.end_review(2)
                self.assertEqual(self.script("record", "finding-check", "--task", "T01", "--reproduced", "0",
                                             "--security-routed", "0", "--sent-back", "2")[0], 0)
                reply = self.answered(self.STOOD, name)
                self.assertEqual(self.recheck(reply)[0], 0)
                self.end_review(1)
                code, out = self.script("record", "finding-check", "--task", "T01", "--reproduced", "1",
                                        "--security-routed", "0", "--sent-back", "0")
                self.assertEqual(code, 0, out)

    def test_a_reviewer_run_named_like_a_recheck_but_never_sent_back_is_still_counted(self):
        path = os.path.join(self.handoff, "findings-review-recheck.md")
        self.script("begin", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--findings-file", path)
        self.reply(self.STOOD)
        self.assertEqual(self.end()[0], 0)
        code, out = self.script("record", "finding-check", "--task", "T01", "--reproduced", "0",
                                "--security-routed", "0", "--sent-back", "0")
        self.assertEqual(code, 2, out)
        self.assertIn("not yet tested", out)

    def test_finding_check_refuses_negative_counts(self):
        self.end_review(1)
        code, out = self.script("record", "finding-check", "--task", "T01", "--reproduced", "2",
                                "--security-routed", "0", "--sent-back", "-1")
        self.assertEqual(code, 2, out)
        self.assertIn("negative", out)

    def test_finding_check_refuses_counts_that_do_not_add_up(self):
        self.end_review(3)
        code, out = self.script("record", "finding-check", "--task", "T01", "--reproduced", "1",
                                "--security-routed", "0", "--sent-back", "1")
        self.assertEqual(code, 2, out)
        self.assertIn("not yet tested", out)

    def test_finding_check_refuses_when_no_reviewer_return_is_recorded(self):
        code, out = self.script("record", "finding-check", "--task", "T01", "--reproduced", "1",
                                "--security-routed", "0", "--sent-back", "0")
        self.assertEqual(code, 2, out)
        self.assertIn("cannot be checked", out)

    def test_finding_check_needs_its_counts(self):
        code, out = self.script("record", "finding-check", "--task", "T01")
        self.assertNotEqual(code, 0, out)

    def test_a_finding_check_records_its_pack_items_and_an_old_log_without_them_still_loads(self):
        self.end_review(2)
        code, out = self.script("record", "finding-check", "--task", "T01", "--reproduced", "1",
                                "--security-routed", "0", "--sent-back", "1", "--pack-item", "tests: pin the old path",
                                "--pack-item", "error handling")
        self.assertEqual(code, 0, out)
        check = [event for event in self.events() if event["kind"] == "finding-check"][-1]
        self.assertEqual(check["pack_item"], ["tests: pin the old path", "error handling"])
        self.assertTrue(all("pack_item" not in event for event in self.events() if event["kind"] != "finding-check"))
        code, out = self.script("record", "stage", "--stage", "build")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.script("write")[0], 0)

    def test_the_pack_item_is_optional_and_a_bad_one_or_a_wrong_kind_is_refused(self):
        self.end_review(1)
        code, out = self.script("record", "finding-check", "--task", "T01", "--reproduced", "1",
                                "--security-routed", "0", "--sent-back", "0")
        self.assertEqual(code, 0, out)
        self.assertNotIn("pack_item", [event for event in self.events() if event["kind"] == "finding-check"][-1])
        for bad in ("", "x" * 81, "line\nbreak", "-leading", "a|b"):
            code, out = self.script("record", "finding-check", "--task", "T01", "--reproduced", "0",
                                    "--security-routed", "0", "--sent-back", "0", f"--pack-item={bad}")
            self.assertEqual(code, 2, (bad, out))
            self.assertIn("not a check-pack item name", out)
        code, out = self.script("record", "stage", "--stage", "build", "--pack-item", "tests")
        self.assertEqual(code, 2, out)
        self.assertIn("only for finding-check", out)
        self.assertEqual(len([event for event in self.events() if event["kind"] == "finding-check"]), 1)

    def test_a_recheck_records_the_pack_item_of_what_it_withdrew(self):
        reply = self.answered("withdrawn: blocking: src/a.py:3 loop never ends, breaks plan T01 row 2\n"
                              "blocking: src/b.py:9 off by one, breaks plan T01 row 3 || evidence: test_b fails\n"
                              "findings: 1 blocking, 0 non-blocking\n")
        code, out = self.script("recheck", "--task", "T01", "--findings", os.path.join(self.handoff, "findings-review.md"),
                                "--reply", reply, "--pack-item", "bad|item")
        self.assertEqual(code, 1, out)
        self.assertEqual(self.rechecks(), [])
        code, out = self.script("recheck", "--task", "T01", "--findings", os.path.join(self.handoff, "findings-review.md"),
                                "--reply", reply, "--pack-item", "error handling")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.rechecks()[-1]["pack_item"], ["error handling"])


BEHAVIOUR = ("blocking: [behaviour] src/a.py:3 loop never ends on an empty list, breaks plan T01 row 2\n"
             "blocking: [other] src/a.py:1 the module name does not match the plan\n"
             "findings: 2 blocking, 0 non-blocking\n")
ROW = "blocking: [behaviour] src/a.py:3 loop never ends on an empty list, breaks plan T01 row 2"
OTHER_ROW = "blocking: [behaviour] src/b.py:9 off by one on the last page"
CLEAN = "none: src/a.py does what task T01 says, proven by the test run\nfindings: 0 blocking, 0 non-blocking\n"
RED = ("--task", "T01", "--test", "tests/test_a.py::test_empty_list_ends",
       "--output", "FAILED tests/test_a.py::test_empty_list_ends - AssertionError: loop did not end")
TASK = ("--task", "T01", "--path", "small", "--declared", "2", "--actual", "2", "--commit", "a1b2c3d")


if __name__ == "__main__":
    unittest.main()
