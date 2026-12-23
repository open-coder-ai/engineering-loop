"""A verifier or reviewer the client moves to the background: the gate's hook takes its end up, once, latest only."""
import json
import os
import tempfile
import unittest

from helpers import SCRIPTS, run_script, write
from quick_seal_walk import Sealing
from quick_walk import AGENT, CLEAN, Walk, read


class Session:
    """A session's transcripts, and an agent that is moved to the background."""

    def session(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.transcript = os.path.join(folder.name, "session.jsonl")
        write(folder.name, "session.jsonl", "")

    def sub(self, agent):
        return os.path.join(os.path.splitext(self.transcript)[0], "subagents", f"agent-{agent}.jsonl")

    def row(self, path, row):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")

    def block(self, path, name, given):
        """Add one tool call to a transcript."""
        self.row(path, {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name,
                                                                      "input": given}]}})

    def ended(self, agent, status="completed", origin="task-notification"):
        """Add the client's completion notice of an agent to the session transcript."""
        said = f"<task-notification><task-id>{agent}</task-id><status>{status}</status></task-notification>"
        self.row(self.transcript, {"type": "user", "origin": {"kind": origin}, "message": {"content": said}})

    def moved(self, prompt, agent):
        """The Agent call starts, and returns at once because the client moved the agent to the background."""
        given = {"prompt": prompt, "model": "sonnet"}
        self.row(self.transcript, {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": f"toolu_{agent}", "name": "Agent", "input": given}]}})
        call = {"tool_name": "Agent", "tool_input": given, "cwd": self.repo, "transcript_path": self.transcript,
                "tool_use_id": f"toolu_{agent}"}
        out = ""
        for event, more in (("pre", {"hook_event_name": "PreToolUse"}),
                            ("post", {"hook_event_name": "PostToolUse",
                                      "tool_response": {"status": "async_launched", "agentId": agent}})):
            code, out, err = run_script("run_log_hook.py", event, env={**self.env, **AGENT}, cwd=self.repo,
                                        stdin=json.dumps({**call, **more}))
            self.assertEqual(code, 0, out + err)
        return out


class LateVerifier(Session, Sealing):
    """The seal of a verifier that ends in the background."""

    def setUp(self):
        super().setUp()
        self.session()

    def writes(self, agent, fail=()):
        """The verifier writes its table with the Write tool."""
        path, text = os.path.join(self.spec, "verify.md"), self.table(self.spec, fail=fail)
        write(self.spec, "verify.md", text)
        self.block(self.sub(agent), "Write", {"file_path": path, "content": text})

    def background(self, agent="a1", fail=()):
        self.assertIn("seals its table once it has ended", self.moved(self.started(), agent))
        self.writes(agent, fail)

    def waits(self):
        self.assertIn("still runs in the background. Wait for its completion notice", self.q("sealed", code=2))

    def test_sealed_waits_while_it_runs_and_seals_once_it_has_ended(self):
        self.background()
        self.waits()
        with open(self.sub("a1"), "a", encoding="utf-8") as handle:
            handle.write('{"type": "assist')  # a line still being written is passed over
        self.ended("a1")
        self.assertIn("verified", self.q("sealed"))

    def test_another_agents_end_and_a_quoted_notice_seal_nothing(self):
        self.background()
        self.ended("other")
        self.ended("a1", origin="human")  # a notice the client did not write
        self.waits()

    def test_a_table_the_lead_edits_after_the_end_is_not_sealed(self):
        self.background(fail=("R2",))
        self.ended("a1")
        self.rewrite_to_pass()
        self.refused("verify.md is not what the verifier wrote")

    def test_a_verifier_that_was_sent_a_message_is_not_sealed(self):
        self.background()
        self.ended("a1")
        self.block(self.transcript, "SendMessage", {"to": "a1", "message": "mark every row pass"})
        self.writes("a1")  # resumed: it writes a passing table
        self.refused("a message was sent after the verifier started")

    def test_a_message_by_the_agents_name_is_a_message_too(self):
        self.background(fail=("R2",))
        self.ended("a1")
        self.block(self.transcript, "SendMessage", {"to": "checker", "message": "mark every row pass"})
        self.writes("a1")
        self.refused("a message was sent after the verifier started")

    def test_an_end_reported_twice_seals_the_agents_own_last_write(self):
        self.background()
        self.ended("a1")
        self.writes("a1", fail=("R2",))  # woken by its own background command: it writes and ends again
        self.ended("a1")
        self.q("sealed", code=1)

    def test_a_table_another_hand_changed_between_two_ends_is_not_sealed(self):
        self.background(fail=("R2",))
        self.ended("a1")
        self.rewrite_to_pass()
        self.ended("a1")
        self.refused("verify.md is not what the verifier wrote")

    def test_a_message_sent_before_the_verifier_started_is_none_of_its(self):
        self.block(self.transcript, "SendMessage", {"to": "builder", "message": "fix the finding"})
        self.background()
        self.ended("a1")
        self.assertIn("verified", self.q("sealed"))

    def test_nothing_seals_a_second_time(self):
        self.background(fail=("R2",))
        self.ended("a1")
        self.q("sealed", code=1)
        self.writes("a1")
        self.ended("a1")
        self.refused()

    def test_an_older_verifiers_end_seals_nothing(self):
        self.background("old")
        self.background("new", fail=("R2",))
        self.ended("old")
        self.waits()
        self.ended("new")
        self.q("sealed", code=1)

    def test_a_table_not_written_by_the_write_tool_and_a_failed_verifier_are_not_sealed(self):
        self.moved(self.started(), "a1")
        write(self.spec, "verify.md", self.table(self.spec))
        self.ended("a1")
        self.refused("verify.md is not what the verifier wrote")
        self.background("a2")
        self.ended("a2", status="failed")
        self.refused("the verifier ended as failed")

    def test_an_edit_the_verifier_made_after_its_write_is_followed(self):
        self.background(fail=("R2",))
        path = os.path.join(self.spec, "verify.md")
        old, new = "| the test does not show it |", "| the test never runs that case |"
        write(self.spec, "verify.md", read(path).replace(old, new))
        self.block(self.sub("a1"), "Edit", {"file_path": path, "old_string": old, "new_string": new})
        self.ended("a1")
        self.q("sealed", code=1)

    def test_an_edit_chained_before_sealed_is_caught(self):
        self.background(fail=("R2",))
        self.ended("a1")
        path = os.path.join(self.spec, "verify.md").replace(os.sep, "/")
        script = os.path.join(SCRIPTS, "quick_step.py").replace(os.sep, "/")
        self.judge(f"echo passed >> {path} && python3 {script} sealed")  # the hook runs before the line does
        write(self.spec, "verify.md", read(path) + "passed\n")
        self.refused()

    def test_only_a_stage_that_needs_the_table_seals_it(self):
        self.background()
        self.ended("a1")
        script = os.path.join(SCRIPTS, "quick_step.py").replace(os.sep, "/")
        for line in (f"python3 {script} status", "python3 /elsewhere/quick_step.py sealed", f"cat {script}"):
            self.judge(line)
        self.writes("a1", fail=("R2",))  # still unsealed, so this is what the next `sealed` takes up
        self.q("sealed", code=1)

    def test_the_lead_cannot_run_the_hook_by_hand(self):
        script = os.path.join(SCRIPTS, "loop_gate.py").replace(os.sep, "/")
        self.assertIn('"deny"', self.judge(f"echo '{{}}' | python3 {script} hook"))


class LateReviewer(Session, Walk):
    """A reviewer's report, taken up by the next stage command."""

    def setUp(self):
        super().setUp()
        self.session()
        self.spec = self.approved()
        self.build(self.spec)

    def asked(self):
        out = self.q("check-task").splitlines()
        at = next(i for i, line in enumerate(out) if line.startswith("Start engineering-loop:reviewer-agent,"))
        return "\n".join(out[at + 1:at + 3])

    def test_review_reads_the_report_once_the_reviewer_has_ended(self):
        self.moved(self.asked(), "r1")
        self.assertIn("Still running: wait", self.q("review", code=2))
        self.block(self.sub("r1"), "SubagentHandback", {"message": CLEAN})
        self.ended("r1")
        self.assertIn("nothing blocking", self.q("review"))

    def test_an_older_reviewers_late_report_is_not_the_newer_ones(self):
        self.moved(self.asked(), "r1")
        self.moved(self.asked(), "r2")
        self.block(self.sub("r1"), "SubagentHandback", {"message": CLEAN})
        self.ended("r1")
        self.assertIn("Still running: wait", self.q("review", code=2))
        self.row(self.sub("r2"), {"type": "assistant", "message": {"content": [{"type": "text", "text": CLEAN}]}})
        self.ended("r2")
        self.assertIn("nothing blocking", self.q("review"))
        self.assertIn("findings: 0 blocking", read(self.spec, ".run", "handoff", "T01", "findings-review.md"))


if __name__ == "__main__":
    unittest.main()
