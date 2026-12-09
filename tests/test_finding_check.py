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
        with open(os.path.join(self.spec_dir, "run-summary.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("1 reproduced, 1 security routed without reproduction, 2 sent back to their reviewer once, "
                      "0 withdrawn by their reviewer, 0 stood with evidence", text)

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


class BehaviourFindings(unittest.TestCase):
    """A blocking finding marked [behaviour] is reported until a new test is recorded red after its return."""

    reply = FindingCheck.reply
    script = FindingCheck.script
    run_reviewer = FindingCheck.run_reviewer
    end = FindingCheck.end
    recheck = FindingCheck.recheck
    events = FindingCheck.events

    def setUp(self):
        """Create a spec folder; the reviewers' findings are saved by review() through save-findings."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.spec_dir = os.path.join(folder.name, "001-export")
        write(self.spec_dir, "spec.md", SPEC)
        write(folder.name, "engineering-loop.md", "- Budget per run: [none] agent runs · [none] tokens\n")
        write(self.spec_dir, "plan.md", PLAN)
        self.handoff = os.path.join(self.spec_dir, ".run", "handoff", "T01")
        self.texts = {
            "findings-review.md": BEHAVIOUR,
            "findings-review-round2.md": f"{ROW}\nfindings: 1 blocking, 0 non-blocking\n",
            "findings-review-round3.md": f"{OTHER_ROW}\nfindings: 1 blocking, 0 non-blocking\n",
            "findings-review-round4.md": CLEAN,
            "findings-security-round2.md": CLEAN,
            "findings-security.md": "blocking: [behaviour] src/c.py:1 the token is written to the log\n"
                                    "findings: 1 blocking, 0 non-blocking\n"}

    def review(self, name="findings-review.md", agent="reviewer-agent", text=None):
        """Record a reviewer's begin, save its findings with save-findings, then end; return the end's result."""
        path = os.path.join(self.handoff, name)
        self.script("begin", "--stage", "build", "--agent", agent, "--task", "T01", "--findings-file", path)
        code, out = self.script("save-findings", path, stdin=text or self.texts[name])
        self.assertEqual(code, 0, out)
        return self.script("end", "--stage", "build", "--agent", agent, "--task", "T01", "--findings-file", path)

    def red(self, *extra):
        """Record the red run of the new test."""
        return self.script("record", "red", *RED, *extra)

    def task(self):
        """Record the task as committed; return the code and output."""
        return self.script("record", "task", *TASK)

    def kinds(self):
        """Return the recorded kinds, in order."""
        return [event["kind"] for event in self.events()]

    def enforced(self, command, *args):
        """Run the command in this process with the refusal switched on; return (exit code, output)."""
        out = io.StringIO()
        with mock.patch.object(collect_run_summary, "BEHAVIOUR_REFUSES", True), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(out):
            try:
                code = collect_run_summary.main([command, self.spec_dir, *args])
            except SystemExit as stopped:
                code = stopped.code
        return code, out.getvalue()

    def enforced_task(self):
        """Record the task with the refusal on."""
        return self.enforced("record", "task", *TASK)

    def overrule(self, row="1", why="a one-line comment fix, nothing runs differently", findings="findings-review.md"):
        """Run overrule on a row of a findings file."""
        return self.script("overrule", "--task", "T01", "--findings", os.path.join(self.handoff, findings),
                           "--row", row, "--why", why)

    def test_end_says_which_findings_need_a_test_and_keeps_their_hashes_and_text(self):
        code, out = self.review()
        self.assertEqual(code, 0, out)
        self.assertIn("1 behaviour finding(s): each needs a new test recorded red before T01 closes", out)
        agent = next(event for event in self.events() if event["kind"] == "agent")
        self.assertEqual((agent["blocking"], agent["behaviour"], len(agent["behaviour_lines"])), (2, 1, 1))
        self.assertEqual(agent["behaviour_text"], [ROW])

    def test_the_marks_with_spaces_and_bold_are_marked(self):
        for row, mark in (("blocking: [ behaviour ] a.py:1 x", "behaviour"),
                          ("blocking: **[behaviour]** a.py:1 x", "behaviour"),
                          ("- **blocking**: [behavior] a.py:1 x", "behaviour"), ("blocking: [ Other ] a.py:1 x", "other"),
                          ("blocking: a.py:1 x", ""), ("blocking: behaviour a.py:1 x", ""),
                          ("blocking: [T01] a.py:1 x", "")):
            self.assertEqual(collect_run_summary.mark_of(row), mark, row)

    def test_a_row_with_a_spaced_or_bold_mark_is_counted_by_end(self):
        text = ("blocking: [ behaviour ] a.py:1 x\nblocking: **[behaviour]** b.py:2 y\n"
                "findings: 2 blocking, 0 non-blocking\n")
        self.assertIn("2 behaviour finding(s)", self.review(text=text)[1])

    def test_a_task_with_an_open_behaviour_finding_is_recorded_and_the_finding_is_printed(self):
        self.review()
        code, out = self.task()
        self.assertEqual(code, 0, out)
        self.assertIn("task: open behaviour finding of T01 (reviewer-agent), no red record after its return: " + ROW,
                      out)
        self.assertIn("task", self.kinds())

    def test_a_task_with_a_red_record_after_the_return_prints_nothing(self):
        self.review()
        self.assertEqual(self.red()[0], 0)
        code, out = self.task()
        self.assertEqual((code, "behaviour finding" in out), (0, False), out)

    def test_the_summary_is_written_and_the_open_finding_is_printed(self):
        self.review()
        code, out = self.script("write")
        self.assertEqual(code, 0, out)
        self.assertIn("- open behaviour finding of T01 (reviewer-agent)", out)
        self.assertTrue(os.path.exists(os.path.join(self.spec_dir, "run-summary.md")))

    def test_an_other_row_and_an_unmarked_row_print_nothing(self):
        other = "blocking: [other] src/a.py:1 the name does not match the plan\nfindings: 1 blocking, 0 non-blocking\n"
        for text in (other, ORIGINAL):
            with self.subTest(text=text):
                self.setUp()
                self.assertEqual(self.review(text=text)[0], 0)
                self.assertNotIn("behaviour finding", self.task()[1])
                self.assertNotIn("behaviour finding", self.script("write")[1])

    def test_with_the_refusal_on_a_task_with_no_red_after_the_return_is_not_recorded(self):
        self.review()
        code, out = self.enforced_task()
        self.assertEqual(code, 2, out)
        self.assertIn("1 behaviour finding(s) of T01 have no red record after the reviewer's return", out)
        self.assertNotIn("task", self.kinds())

    def test_with_the_refusal_on_a_red_record_after_the_return_lets_the_task_close(self):
        self.review()
        self.red()
        code, out = self.enforced_task()
        self.assertEqual(code, 0, out)
        self.assertIn("task", self.kinds())

    def test_with_the_refusal_on_a_red_record_from_before_the_return_or_of_another_task_does_not_count(self):
        self.red()
        self.script("record", "red", "--task", "T02", *RED[2:])
        self.review()
        self.assertEqual(self.enforced_task()[0], 2)

    def test_with_the_refusal_on_the_summary_is_refused_but_an_aborted_run_is_written(self):
        self.review()
        code, out = self.enforced("write")
        self.assertEqual(code, 1, out)
        self.assertIn("REFUSED (1 behaviour finding(s) with no red test after the return)", out)
        self.assertFalse(os.path.exists(os.path.join(self.spec_dir, "run-summary.md")))
        for result in ("blocked: the plan has a gap", "stopped: budget reached"):
            self.assertEqual(self.enforced("write", "--result", result)[0], 0, result)
        self.red()
        self.assertEqual(self.enforced("write")[0], 0)

    def test_with_the_refusal_on_a_second_round_with_a_new_row_needs_its_own_red_record(self):
        self.review()
        self.red()
        self.review("findings-review-round3.md")
        self.assertEqual(self.enforced_task()[0], 2)
        self.red()
        self.assertEqual(self.enforced_task()[0], 0)

    def test_with_the_refusal_on_a_second_round_that_repeats_a_row_already_covered_by_a_red_does_not_refuse(self):
        self.review()
        self.red()
        self.review("findings-review-round2.md")
        code, out = self.enforced_task()
        self.assertEqual(code, 0, out)

    def test_with_the_refusal_on_a_return_amended_as_a_wrong_report_holds_no_rows(self):
        self.review()
        self.assertEqual(self.enforced_task()[0], 2)
        code, out = self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--amend",
                                "--wrong-report")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.enforced_task()[0], 0)

    def test_with_the_refusal_on_a_later_clean_return_of_the_same_reviewer_does_not_release_the_row(self):
        self.review()
        self.assertEqual(self.enforced_task()[0], 2)
        self.review("findings-review-round4.md")
        code, out = self.enforced_task()
        self.assertEqual(code, 2, out)
        self.assertIn("1 behaviour finding(s) of T01 have no red record", out)

    def test_a_later_clean_return_does_not_release_a_security_reviewers_row_either(self):
        self.review("findings-security.md", "security-reviewer-agent")
        self.review("findings-security-round2.md", "security-reviewer-agent", text=CLEAN)
        code, out = self.enforced_task()
        self.assertEqual(code, 2, out)
        self.assertIn("open behaviour finding of T01 (security-reviewer-agent)", self.task()[1])

    def test_a_clean_return_after_an_overrule_stays_silent(self):
        self.review()
        self.review("findings-review-round4.md")
        self.assertEqual(self.enforced_task()[0], 2)
        self.assertEqual(self.overrule()[0], 0)
        self.assertEqual(self.enforced_task()[0], 0)

    def test_a_correct_run_red_fix_green_clean_re_review_stays_silent(self):
        self.review()
        self.assertEqual(self.red()[0], 0)
        self.review("findings-review-round4.md")
        code, out = self.enforced_task()
        self.assertEqual(code, 0, out)
        self.assertNotIn("behaviour finding", out)
        self.assertNotIn("behaviour finding", self.script("write")[1])

    def begin(self, agent):
        """Run begin for a build-stage agent of the given name; return (code, output)."""
        return self.script("begin", "--stage", "build", "--agent", agent, "--task", "T01")

    def test_begin_refuses_every_name_the_plugin_does_not_ship_with_one_line_naming_the_accepted_set(self):
        for name in ("", " ", "security-reviewer", "Security-Reviewer-Agent", "security-reviewer-agent-2",
                     "security-reviewer-agent ", "Reviewer-Agent", "reviewer-agent-2", "sec-reviewer-agent",
                     "\u0455ecurity-reviewer-agent", "s\u00e9curity-reviewer-agent", "secur1ty-reviewer-agent",
                     "the-reviewer-agent", "code-reviewer-agent", "re-viewer-agent", "reviewer agent",
                     "branch-reviewer-agent", "x-agent"):
            with self.subTest(name=name):
                code, out = self.begin(name)
                self.assertEqual(code, 2, out)
                self.assertIn("begin: unknown agent name", out)
                self.assertIn("security-reviewer-agent", out)
                self.assertEqual(len(out.strip().splitlines()), 1, out)
        self.assertNotIn("start", self.kinds() if os.path.exists(os.path.join(self.spec_dir, ".run")) else [])

    def test_begin_accepts_every_shipped_agent_and_the_set_is_the_shipped_agent_files(self):
        shipped = {os.path.basename(path)[:-3] for path in glob.glob(
            os.path.join(collect_run_summary.PLUGIN_DIR, "skills", "*", "agents", "*-agent.md"))}
        self.assertEqual(shipped, {agent for agents in collect_run_summary.MODEL_GROUPS.values() for agent in agents})
        for name in sorted(shipped):
            with self.subTest(name=name):
                self.assertEqual(self.begin(name)[0], 0)

    def test_a_correct_run_with_each_shipped_reviewer_name_stays_silent(self):
        for agent, name in (("reviewer-agent", "findings-review.md"),
                            ("security-reviewer-agent", "findings-security.md")):
            with self.subTest(agent=agent):
                self.setUp()
                self.review(name, agent)
                self.assertEqual(self.red()[0], 0)
                self.review("findings-review-round4.md" if agent == "reviewer-agent" else "findings-security-round2.md",
                            agent, text=CLEAN)
                code, out = self.enforced_task()
                self.assertEqual(code, 0, out)
                self.assertNotIn("behaviour finding", out)

    def amend(self, agent):
        """Mark the latest return of a build-stage agent of this task a wrong report."""
        return self.script("end", "--stage", "build", "--agent", agent, "--task", "T01", "--amend", "--wrong-report")

    def test_amend_refuses_to_close_a_security_reviewers_row_and_the_row_stays_open(self):
        self.review("findings-security.md", "security-reviewer-agent")
        code, out = self.amend("security-reviewer-agent")
        self.assertEqual(code, 1, out)
        self.assertIn("a security finding is never closed", out)
        self.assertEqual(self.enforced_task()[0], 2)
        self.assertNotIn("wrong_report", {key for event in self.events() for key in event})

    def test_amend_refuses_a_general_reviewers_row_that_names_security(self):
        text = "blocking: [behaviour] src/c.py:1 the security token is written to the log\nfindings: 1 blocking, 0 non-blocking\n"
        self.review(text=text)
        self.assertEqual(self.amend("reviewer-agent")[0], 1)
        self.assertEqual(self.enforced_task()[0], 2)

    def test_amend_still_closes_a_general_reviewers_wrong_report(self):
        self.review()
        self.assertEqual(self.amend("reviewer-agent")[0], 0)
        self.assertEqual(self.enforced_task()[0], 0)

    def test_a_security_behaviour_row_saved_to_a_recheck_named_file_is_tracked(self):
        self.review("findings-security-recheck.md", "security-reviewer-agent", text=self.texts["findings-security.md"])
        code, out = self.enforced_task()
        self.assertEqual(code, 2, out)
        self.assertIn("1 behaviour finding(s) of T01 have no red record", out)
        self.assertEqual(self.red()[0], 0)
        self.assertEqual(self.enforced_task()[0], 0)

    def test_with_the_refusal_on_a_clean_return_of_another_reviewer_releases_nothing(self):
        self.review()
        self.review("findings-security.md", "security-reviewer-agent", text=CLEAN)
        self.assertEqual(self.enforced_task()[0], 2)

    def test_with_the_refusal_on_a_security_reviewers_behaviour_finding_needs_a_red_record(self):
        self.review("findings-security.md", "security-reviewer-agent")
        self.assertEqual(self.enforced_task()[0], 2)
        self.red()
        self.assertEqual(self.enforced_task()[0], 0)

    def test_the_orchestrator_overrules_a_general_reviewers_finding_with_a_reason(self):
        self.review()
        code, out = self.overrule()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.enforced_task()[0], 0)
        event = next(event for event in self.events() if event["kind"] == "overrule")
        self.assertEqual((event["task"], event["why"]), ("T01", "a one-line comment fix, nothing runs differently"))

    def test_overrule_refuses_no_reason_an_other_row_a_row_no_return_carried_and_an_unknown_task(self):
        self.review()
        for refused in (self.overrule(why=" "), self.overrule(row="2"), self.overrule(row="3")):
            self.assertEqual(refused[0], 1, refused[1])
        unknown = self.script("overrule", "--task", "T09", "--findings", os.path.join(self.handoff, "findings-review.md"),
                              "--row", "1", "--why", "x")
        self.assertEqual(unknown[0], 1, unknown[1])
        self.assertEqual(self.overrule()[0], 0)

    def test_overrule_never_clears_a_security_finding_copied_into_a_general_reviewers_file(self):
        self.review("findings-security.md", "security-reviewer-agent")
        row = "blocking: [behaviour] src/c.py:1 the token is written to the log"
        write(self.handoff, "findings-review.md", f"{row}\nfindings: 1 blocking, 0 non-blocking\n")
        code, out = self.overrule()
        self.assertEqual(code, 1, out)
        self.assertIn("REFUSED", out)
        self.assertNotIn("overrule", self.kinds())
        self.assertEqual(self.enforced_task()[0], 2)

    def test_overrule_refuses_a_findings_file_outside_the_tasks_handoff_folder(self):
        self.review()
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        copy = write(elsewhere.name, "findings-review.md", BEHAVIOUR)
        code, out = self.script("overrule", "--task", "T01", "--findings", copy, "--row", "1", "--why", "x")
        self.assertEqual(code, 1, out)
        self.assertIn("--findings is a file in", out)
        self.assertNotIn("overrule", self.kinds())

    def test_a_behaviour_finding_its_reviewer_withdraws_is_not_open(self):
        self.review()
        self.script("send-back", "--task", "T01", "--findings", os.path.join(self.handoff, "findings-review.md"),
                    "--row", "1")
        self.run_reviewer(sent=(), send=False)
        reply = self.reply(f"withdrawn: {ROW}\nfindings: 0 blocking, 0 non-blocking\n")
        self.assertEqual(self.end()[0], 0)
        self.assertEqual(self.enforced_task()[0], 2)
        self.assertEqual(self.recheck(reply)[0], 0)
        self.assertEqual(self.enforced_task()[0], 0)

    def test_a_behaviour_finding_that_stood_after_a_send_back_still_needs_a_red_record(self):
        self.review()
        self.script("send-back", "--task", "T01", "--findings", os.path.join(self.handoff, "findings-review.md"),
                    "--row", "1")
        self.run_reviewer(sent=(), send=False)
        reply = self.reply(f"{ROW} || evidence: the loop test hangs\nfindings: 1 blocking, 0 non-blocking\n")
        self.assertEqual(self.end()[0], 0)
        self.assertEqual(self.recheck(reply)[0], 0)
        self.assertEqual(self.enforced_task()[0], 2)
        self.red()
        self.assertEqual(self.enforced_task()[0], 0)

    def test_a_run_with_no_findings_file_marks_nothing_and_closes_as_before(self):
        self.script("begin", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01")
        self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--blocking", "1",
                    "--non-blocking", "0")
        self.assertEqual(self.enforced_task()[0], 0)


if __name__ == "__main__":
    unittest.main()
