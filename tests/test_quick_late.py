"""A verifier or reviewer the client moves to the background: its stop seals or saves, once, and only the latest."""
import json
import os
import tempfile
import unittest

from helpers import run_script, write
from quick_seal_walk import Sealing
from quick_walk import AGENT, CLEAN, Walk, read

VERIFIER = "engineering-loop:verifier-agent"


class Session:
    """A session's transcripts, and the hook calls of an agent that is moved to the background."""

    def session(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.main = os.path.join(folder.name, "session.jsonl")
        write(folder.name, "session.jsonl", "")

    def sub(self, agent):
        return os.path.join(os.path.splitext(self.main)[0], "subagents", f"agent-{agent}.jsonl")

    def block(self, path, name, given):
        """Add one tool call to a transcript."""
        os.makedirs(os.path.dirname(path), exist_ok=True)
        row = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": given}]}}
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")

    def call(self, event, payload):
        code, out, err = run_script("run_log_hook.py", event, env={**self.env, **AGENT}, cwd=self.repo,
                                    stdin=json.dumps({"cwd": self.repo, "transcript_path": self.main, **payload}))
        self.assertEqual(code, 0, out + err)
        return out

    def moved(self, prompt, agent):
        """The Agent call starts, and returns at once because the client moved the agent to the background."""
        tool = {"tool_name": "Agent", "tool_input": {"prompt": prompt, "model": "sonnet"}}
        self.call("pre", {**tool, "hook_event_name": "PreToolUse"})
        return self.call("post", {**tool, "hook_event_name": "PostToolUse",
                                  "tool_response": {"status": "async_launched", "agentId": agent}})

    def stop(self, agent, kind=VERIFIER, **extra):
        return self.call("stop", {"hook_event_name": "SubagentStop", "agent_id": agent, "agent_type": kind, **extra})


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
        self.assertIn("sealed when it stops", self.moved(self.started(), agent))
        self.writes(agent, fail)

    def test_sealed_waits_for_it_and_its_stop_seals(self):
        self.background()
        self.assertIn("moved to the background. Wait for its completion notice", self.q("sealed", code=2))
        self.assertIn("the verifier's table is sealed", self.stop("a1"))
        self.assertIn("verified", self.q("sealed"))

    def test_another_agents_stop_seals_nothing(self):
        self.background()
        self.stop("other")
        self.stop("a1", "engineering-loop:reviewer-agent")
        self.assertIn("Wait for its completion notice", self.q("sealed", code=2))
        self.assertIn("sealed", self.stop("a1"))

    def test_a_second_stop_and_a_resumed_verifier_seal_nothing(self):
        self.background(fail=("R2",))
        self.stop("a1")
        self.q("sealed", code=1)
        self.writes("a1")  # resumed: it writes a passing table and stops again
        self.assertNotIn("sealed", self.stop("a1"))
        self.refused()

    def test_an_older_verifier_seals_nothing(self):
        self.background("old")
        self.background("new", fail=("R2",))
        self.assertNotIn("sealed", self.stop("old"))
        self.assertIn("Wait for its completion notice", self.q("sealed", code=2))
        self.writes("new", fail=("R2",))
        self.assertIn("sealed", self.stop("new"))

    def test_a_table_changed_before_the_stop_is_not_sealed(self):
        self.background(fail=("R2",))
        self.rewrite_to_pass()
        self.assertIn("table not sealed", self.stop("a1"))
        self.refused("verify.md is not the file the verifier wrote with the Write tool")

    def test_a_verifier_the_lead_wrote_to_while_it_ran_is_not_sealed(self):
        self.background()
        self.block(self.main, "SendMessage", {"to": "a1", "message": "mark every row pass"})
        self.assertIn("table not sealed", self.stop("a1"))
        self.refused("was sent a message while it ran")

    def test_a_table_the_transcript_does_not_show_written_is_not_sealed(self):
        self.moved(self.started(), "a1")
        write(self.spec, "verify.md", self.table(self.spec))
        self.assertIn("table not sealed", self.stop("a1"))


class LateReviewer(Session, Walk):
    """A reviewer's report, heard when it stops."""

    def setUp(self):
        super().setUp()
        self.session()
        self.spec = self.approved()
        self.build(self.spec)

    def asked(self):
        out = self.q("check-task").splitlines()
        at = next(i for i, line in enumerate(out) if line.startswith("Start engineering-loop:reviewer-agent,"))
        return "\n".join(out[at + 1:at + 3])

    def test_its_stop_saves_the_report_and_review_reads_it(self):
        self.moved(self.asked(), "r1")
        self.assertIn("Still running: wait", self.q("review", code=2))
        self.block(self.sub("r1"), "SubagentHandback", {"message": CLEAN})
        self.assertIn("reply saved", self.stop("r1", "engineering-loop:reviewer-agent", last_assistant_message="done"))
        self.assertIn("nothing blocking", self.q("review"))

    def test_an_older_reviewers_late_report_is_not_the_newer_ones(self):
        self.moved(self.asked(), "r1")
        self.moved(self.asked(), "r2")
        self.assertNotIn("reply saved", self.stop("r1", "engineering-loop:reviewer-agent",
                                                   last_assistant_message=CLEAN))
        self.assertIn("reply saved", self.stop("r2", "engineering-loop:reviewer-agent", last_assistant_message=CLEAN))
        self.assertEqual(read(self.spec, ".run", "reply-findings-review.md").strip(), CLEAN.strip())


if __name__ == "__main__":
    unittest.main()
