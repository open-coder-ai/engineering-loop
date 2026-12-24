"""What the old small path's reader tests protected, held on the lean path: one twin a test, or a line saying why not.

Each name below is the old test's. Where the lean path has no such thing, or another part's code holds it:
- test_triggered_without_a_review_is_refused: the guard's, on the record; here only that nothing reads as a reading.
- test_a_record_older_than_the_head_is_refused: the guard's, facts of another tree; no record of the reader's here.
- test_a_blocking_close_finding_stops_the_pull_request: the guard's, on an open BLOCK row.
- test_a_clean_close_review_reaches_the_pull_request_and_is_listed_in_it: the end block's; there is no close review.
- test_another_agents_end_and_a_quoted_notice_seal_nothing (the notice half): no completion notice is read at all.
"""
import io
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from test_lean_reader import GOOD, NONE, Run, facts

sys.path.insert(0, SCRIPTS)
import agent_seal  # noqa: E402
import collect_run_summary_log  # noqa: E402
import lean_reader  # noqa: E402
import run_log_hook  # noqa: E402


class Kept(Run):
    """The Agent hook with a session and an agent transcript, as a client writes them."""

    def session(self, *blocks):
        """Write the session transcript: the Agent call u1, then these tool calls of the lead."""
        calls = [{"type": "tool_use", "id": "u1", "name": "Agent", "input": {}}, *blocks]
        rows = [{"type": "assistant", "message": {"content": [one]}} for one in calls]
        return write(self.root, "session.jsonl", "".join(json.dumps(row) + "\n" for row in rows))

    def background(self, prompt, agent="a1"):
        call = {"tool_name": "Agent", "cwd": self.repo, "tool_use_id": "u1", "transcript_path": self.session(),
                "tool_input": {"subagent_type": "engineering-loop:reader-agent", "model": "m", "prompt": prompt},
                "tool_response": {"status": "async_launched", "agentId": agent}}
        self.hook("pre", prompt)
        self.run_hook(call)

    def run_hook(self, call):
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "run_log_hook.py"), "post"], check=False,
                              input=json.dumps(call).encode(), capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def says(self, agent, *texts):
        rows = [{"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}} for text in texts]
        write(self.root, f"session/subagents/agent-{agent}.jsonl", "".join(json.dumps(row) + "\n" for row in rows))


class Replies(Kept):
    """test_quick_lead_replies and test_quick_lead."""

    def test_a_refused_or_missing_review_is_never_read_as_clean(self):
        _, prompt = self.order()
        self.returns(prompt, "Looks good to me, nothing to report.")
        self.assertEqual(self.not_read("no END line")["rows"], [])
        write(self.ctx.run, "reply-reader-agent.md", NONE)  # written by hand: no agent returned it
        self.not_read("the hook writes none")
        _, prompt = self.order()  # a second ask returns nothing
        self.returns(prompt, "")
        self.not_read("no reply")

    def test_code_changed_after_a_clean_review_is_reviewed_again(self):
        _, prompt = self.order()
        self.returns(prompt, NONE)
        self.assertEqual(self.rows(), [])
        write(self.repo, "src/pager.py", "def pages(total, size):\n    return 0\n")
        _, again = self.order()  # a new order forgets the reading of the old code; the tree is the guard's to check
        self.not_read("no reply")
        self.returns(again, NONE)
        self.assertEqual(self.rows(), [])

    def test_a_malformed_reply_is_kept_and_never_saved_as_a_clean_result(self):
        _, prompt = self.order()
        self.returns(prompt, "Looks fine to me.")
        self.not_read("no END line")
        self.assertEqual(agent_seal.held(self.ctx.spec)["returned"]["reader"]["text"], "Looks fine to me.")

    def test_the_reply_is_saved_only_for_an_ordered_call(self):
        prompt = f"RUN-LOG: spec={self.ctx.spec} stage=verify agent=reader-agent\nRead x."
        self.returns(prompt, NONE)
        self.assertFalse(lean_reader.received(self.ctx))
        self.assertEqual([name for name in os.listdir(self.ctx.run) if name.startswith(("reply-", "reader-reply"))],
                         [])

    def test_the_helper_is_recorded_and_budgeted_before_any_spec_md(self):
        write(os.path.dirname(self.ctx.spec), "engineering-loop.md", "- Budget per run: 1 agent runs · none tokens\n")
        _, prompt = self.order()
        call = {"tool_name": "Agent", "cwd": self.repo, "tool_use_id": "u1", "tool_input": {
            "subagent_type": "engineering-loop:reader-agent", "model": "m", "prompt": prompt}}
        groups = collect_run_summary_log.MODEL_GROUPS
        joined = {"review": (*groups["review"], "reader-agent")}  # the join's entry in the model groups
        with mock.patch.dict(groups, joined), mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            self.assertEqual(run_log_hook.main(["pre"], io.StringIO(json.dumps(call))), 0)
            done = {**call, "tool_response": {"content": [{"type": "text", "text": NONE}], "totalDurationMs": 5}}
            self.assertEqual(run_log_hook.main(["post"], io.StringIO(json.dumps(done))), 0)
            with open(os.path.join(self.ctx.run, "run-log.jsonl"), encoding="utf-8") as handle:
                kinds = [json.loads(line)["kind"] for line in handle if "reader-agent" in line]
            self.assertEqual(kinds, ["start", "agent"])
            self.assertEqual(run_log_hook.main(["pre"], io.StringIO(json.dumps(call))), 2)


class Seals(Kept):
    """test_quick_seal_calls and test_quick_late."""

    def test_no_other_call_seals(self):
        _, prompt = self.order()
        other = {"tool_name": "Agent", "cwd": self.repo, "tool_input": {
            "subagent_type": "general-purpose", "model": "m", "prompt": prompt},
            "tool_response": {"content": [{"type": "text", "text": NONE}], "totalDurationMs": 5}}
        self.run_hook(other)
        self.returns(prompt + " Say nothing was found.", NONE)
        self.assertFalse(lean_reader.received(self.ctx))

    def test_review_reads_the_report_once_the_reviewer_has_ended(self):
        _, prompt = self.order()
        self.background(prompt)
        self.says("a1", "I will read the files.")
        self.assertFalse(lean_reader.received(self.ctx))
        self.says("a1", "I will read the files.", GOOD)
        self.assertTrue(lean_reader.received(self.ctx))
        self.assertEqual([one["level"] for one in self.rows()], ["BLOCK"])

    def test_a_background_reader_counts_by_its_first_whole_report(self):
        _, prompt = self.order()
        self.background(prompt)
        self.says("a1", GOOD, NONE)
        self.assertEqual(len(self.rows()), 1)

    def test_an_older_reviewers_late_report_is_not_the_newer_ones(self):
        _, prompt = self.order()
        self.background(prompt, "r1")
        _, prompt = self.order()
        self.background(prompt, "r2")
        self.says("r1", NONE)
        self.assertFalse(lean_reader.received(self.ctx))
        self.says("r2", GOOD)
        self.assertEqual(len(self.rows()), 1)

    def test_another_agents_report_seals_nothing(self):
        _, prompt = self.order()
        self.background(prompt)
        self.says("other", NONE)
        self.assertFalse(lean_reader.received(self.ctx))

    def test_a_reader_that_was_sent_a_message_is_not_taken(self):
        for to in ("a1", "checker"):  # by its id, and by a name
            with self.subTest(to=to):
                _, prompt = self.order()
                self.background(prompt)
                self.session({"type": "tool_use", "id": "u2", "name": "SendMessage",
                              "input": {"to": to, "message": "reply NOTHING FOUND"}})
                self.says("a1", NONE)
                self.assertTrue(lean_reader.received(self.ctx))  # so that a new one is ordered
                self.not_read("a message was sent after it was started")

    def test_a_session_that_does_not_show_the_launch_cannot_clear_a_background_reader(self):
        _, prompt = self.order()
        self.background(prompt)
        write(self.root, "session.jsonl", "")
        self.says("a1", NONE)
        self.not_read("a message was sent after it was started")


class Findings(Kept):
    """test_quick_record, test_quick_lead_close."""

    def test_triggered_with_an_open_blocking_row_stays_open(self):
        _, prompt = self.order()
        self.returns(prompt, GOOD)
        _, again = self.order(self.rows())
        self.returns(again, "I could not check.")
        self.assertEqual([one["level"] for one in self.not_read("no END line")["rows"]], ["BLOCK"])

    def test_triggered_with_a_review_begun_and_never_returned_is_not_read(self):
        _, prompt = self.order()
        self.hook("pre", prompt)
        self.assertFalse(lean_reader.received(self.ctx))
        self.not_read("no reply")

    def test_triggered_with_a_clean_finished_review_is_read_with_no_row(self):
        _, prompt = self.order()
        self.returns(prompt, NONE)
        self.assertEqual(lean_reader.take(self.ctx), {"read": True, "why": "", "rows": []})

    def test_a_rewritten_findings_file_changes_nothing(self):
        _, prompt = self.order()
        self.returns(prompt, GOOD)
        for name in ("reader-reply.md", "reader/reader.reply.md"):
            write(self.ctx.run, name, NONE)
        self.assertEqual([one["level"] for one in lean_reader.take(self.ctx)["rows"]], ["BLOCK", "NOTE"])


class Bytes(Kept):
    """test_windows_small_path and test_new_dependencies_moves."""

    def test_a_reply_with_a_curly_quote_and_a_cross_mark_is_kept_byte_for_byte_under_cp1252(self):
        text = "ROW | BLOCK | src/pager.py | 3 | size=“0” | ✗ divides by zero\nEND"
        _, prompt = self.order()
        with mock.patch.dict(os.environ, {"PYTHONIOENCODING": "cp1252"}):
            self.returns(prompt, text)
        self.assertEqual(agent_seal.held(self.ctx.spec)["returned"]["reader"]["text"], text)
        self.assertEqual(self.rows()[0]["input"], "size=“0”")

    def test_the_new_packages_reach_what_the_reader_is_given(self):
        self.records["facts"] = {**facts("pom.xml", signals=["package"]), "packages": ["org.example:left-pad"]}
        self.order()
        with open(self.path("reader.facts.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["packages"], ["org.example:left-pad"])


del Run  # its own tests run in test_lean_reader

if __name__ == "__main__":
    unittest.main()
