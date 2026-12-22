"""An agent's report is saved from whichever form the client returns it in, and its delivery notice never is."""
import json
import os
import unittest

from helpers import run_script, write
from quick_walk import AGENT, CLEAN, Walk, read

NOTICE = ('  This agent\'s report was delivered to you as a message from "a0b1c2d3" (its SubagentHandback call). '
          "Read it there; it is not repeated here.\n")


class Reports(Walk):
    """The reviewer's report reaches the run in each form, from stand-in hook inputs."""

    def reviewing(self):
        """Take the run to the reviewer's call; return (spec folder, the call's input, the reply file)."""
        spec = self.approved()
        self.build(spec)
        out = self.q("check-task", "--tests", "Ran 1 test in 0.001s OK")
        lines = out.splitlines()
        at = next(i for i, line in enumerate(lines) if line.startswith("Start engineering-loop:reviewer-agent,"))
        prompt = "\n".join(lines[at + 1:at + 3])
        call = {"tool_name": "Agent", "tool_input": {"prompt": prompt, "model": "sonnet"}, "cwd": self.repo}
        self.hook("pre", call, "PreToolUse")
        return spec, call, os.path.join(spec, ".run", "reply-findings-review.md")

    def hook(self, event, call, name):
        """Run the run-log hook on one input; return what it printed."""
        code, out, err = run_script(os.path.join(self.scripts, "run_log_hook.py"), event, env={**self.env, **AGENT},
                                    cwd=self.repo, stdin=json.dumps({**call, "hook_event_name": name}))
        self.assertEqual(code, 0, out + err)
        return out

    def returned(self, call, response, **more):
        """Give the hook the Agent call's return."""
        return self.hook("post", {**call, **more, "tool_response": {"totalDurationMs": 10, **response}}, "PostToolUse")

    def transcripts(self, prompt, *reports):
        """Write a session transcript and the sub-agent's, which hands back each report; return the session's path."""
        folder = os.path.join(self.home, "sessions")
        rows = [{"type": "user", "message": {"content": prompt}}]
        rows += [{"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "SubagentHandback", "input": {"message": text}}]}} for text in reports]
        write(folder, "s1/subagents/agent-a0b1c2d3.jsonl", "".join(json.dumps(row) + "\n" for row in rows))
        write(folder, "s1.jsonl", "")
        return os.path.join(folder, "s1.jsonl")

    def test_the_report_beside_the_notice_is_saved(self):
        _, call, reply = self.reviewing()
        self.returned(call, {"content": [{"type": "text", "text": NOTICE}], "handbackReport": {"text": CLEAN}})
        self.assertEqual(read(reply), CLEAN)

    def test_the_report_is_read_from_the_agents_own_transcript(self):
        _, call, reply = self.reviewing()
        session = self.transcripts(call["tool_input"]["prompt"], "a first try", CLEAN)
        self.returned(call, {"content": [{"type": "text", "text": NOTICE}], "agentId": "a0b1c2d3"},
                      transcript_path=session)
        self.assertEqual(read(reply), CLEAN)

    def test_a_returned_report_is_saved_as_before(self):
        _, call, reply = self.reviewing()
        self.returned(call, {"content": [{"type": "text", "text": CLEAN}]})
        self.assertEqual(read(reply), CLEAN)

    def test_a_notice_alone_is_never_saved_and_is_said_in_one_sentence(self):
        _, call, reply = self.reviewing()
        out = self.returned(call, {"content": [{"type": "text", "text": NOTICE}]})
        self.assertFalse(os.path.exists(reply))
        self.assertIn("reply not saved, this client delivered the report in a form this hook does not read", out)

    def test_a_resumed_agents_report_replaces_its_refused_one(self):
        spec, call, reply = self.reviewing()
        prompt = call["tool_input"]["prompt"]
        session = self.transcripts(prompt, "Looks good.")
        self.returned(call, {"content": [{"type": "text", "text": NOTICE}], "agentId": "a0b1c2d3"},
                      transcript_path=session)
        self.assertIn("REFUSED: nothing saved", self.q("review", code=2))
        self.assertIn("REFUSED: nothing saved", self.q("review", code=2))  # nothing new handed back: still refused
        self.transcripts(prompt, "Looks good.", CLEAN)  # resumed: it hands back again, and no hook sees that
        self.assertIn("nothing blocking", self.q("review"))
        self.assertEqual(read(spec, ".run", "handoff", "T01", "findings-review.md").strip(), CLEAN.strip())

    def test_a_saved_review_is_not_replaced_by_a_later_hand_back(self):
        spec, call, reply = self.reviewing()
        prompt = call["tool_input"]["prompt"]
        session = self.transcripts(prompt, CLEAN)
        self.returned(call, {"content": [{"type": "text", "text": NOTICE}], "agentId": "a0b1c2d3"},
                      transcript_path=session)
        self.assertIn("nothing blocking", self.q("review"))
        self.transcripts(prompt, CLEAN, "stands: an answer to a send-back, not a review")
        self.assertIn("nothing blocking", self.q("review"))
        self.assertEqual(read(spec, ".run", "handoff", "T01", "findings-review.md").strip(), CLEAN.strip())
        self.assertFalse(os.path.exists(reply))

    def test_a_noted_path_that_is_no_longer_the_agents_transcript_is_not_read(self):
        spec, call, reply = self.reviewing()
        prompt = call["tool_input"]["prompt"]
        session = self.transcripts(prompt, "Looks good.")
        self.returned(call, {"content": [{"type": "text", "text": NOTICE}], "agentId": "a0b1c2d3"},
                      transcript_path=session)
        other = write(self.home, "elsewhere.jsonl", "".join(json.dumps(row) + "\n" for row in [
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "SubagentHandback", "input": {"message": CLEAN}}]}}]))
        noted = json.loads(read(spec, ".run", "agents-taken.json"))
        noted["reply-findings-review.md"]["transcript"] = other
        write(spec, ".run/agents-taken.json", json.dumps(noted))
        self.assertIn("REFUSED: nothing saved", self.q("review", code=2))

    def test_an_agent_id_that_is_no_file_name_reads_nothing(self):
        _, call, reply = self.reviewing()
        session = self.transcripts(call["tool_input"]["prompt"], CLEAN)
        out = self.returned(call, {"content": [{"type": "text", "text": NOTICE.replace("a0b1c2d3", "..")}],
                                   "agentId": "../../x"}, transcript_path=session)
        self.assertFalse(os.path.exists(reply))
        self.assertIn("reply not saved", out)


del Walk  # not this module's tests

if __name__ == "__main__":
    unittest.main()
