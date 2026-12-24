"""An agent's report is kept from whichever form the client returns it in, and its delivery notice never is."""
import json
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from test_lean_reader import GOOD, NONE
from test_lean_reader_kept import Kept

sys.path.insert(0, SCRIPTS)
import agent_seal  # noqa: E402

NOTICE = ('  This agent\'s report was delivered to you as a message from "a0b1c2d3" (its SubagentHandback call). '
          "Read it there; it is not repeated here.\n")


class Reports(Kept):
    """The reader's report reaches the run in each form, from stand-in hook inputs."""

    def handed_back(self, *reports):
        """Write the agent's own transcript, which hands back each report; return the session's path."""
        rows = [{"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "SubagentHandback", "input": {"message": text}}]}} for text in reports]
        write(self.root, "session/subagents/agent-a0b1c2d3.jsonl", "".join(json.dumps(row) + "\n" for row in rows))
        return self.session()

    def gives_back(self, content=NOTICE, **more):
        """Order the reader and give the hook its return in this form."""
        _, prompt = self.order()
        self.hook("pre", prompt)
        response = {"content": [{"type": "text", "text": content}], "totalDurationMs": 5}
        response.update((name, value) for name, value in more.items() if name != "transcript_path")
        self.run_hook({"tool_name": "Agent", "cwd": self.repo, "tool_use_id": "u1", "tool_response": response,
                       "transcript_path": more.get("transcript_path"), "tool_input": {
                           "subagent_type": "engineering-loop:reader-agent", "model": "middle-one", "prompt": prompt}})

    def kept(self):
        """Return the report the hook kept."""
        return agent_seal.held(self.ctx.spec)["returned"]["reader"]["text"]

    def test_the_report_beside_the_notice_is_kept(self):
        self.gives_back(handbackReport={"text": GOOD})
        self.assertEqual(self.kept(), GOOD)
        self.assertEqual(len(self.rows()), 1)

    def test_the_report_is_read_from_the_agents_own_transcript(self):
        self.gives_back(agentId="a0b1c2d3", transcript_path=self.handed_back("a first try", GOOD))
        self.assertEqual(self.kept(), GOOD)

    def test_a_returned_report_is_kept_as_it_is(self):
        self.gives_back(GOOD)
        self.assertEqual(self.kept(), GOOD)

    def test_a_notice_alone_is_never_kept_as_a_report(self):
        self.gives_back()
        self.assertEqual(self.kept(), "")
        self.not_read("no reply")

    def test_the_readers_first_report_stands_over_a_later_one(self):
        self.gives_back(agentId="a0b1c2d3", transcript_path=self.handed_back("Looks good."))
        self.handed_back("Looks good.", NONE)  # resumed: it hands back again
        self.assertEqual(agent_seal.latest(self.ctx.spec, "reader")["text"], "Looks good.")

    def test_a_reply_the_console_code_page_cannot_write_is_kept_as_it_is(self):
        said = "ROW | NOTE | src/pager.py | 3 | size=0 | He said \u201ddone\u201d \u2014 \u274c not yet\nEND"
        with mock.patch.dict(os.environ, {"PYTHONIOENCODING": "cp1252"}):
            self.gives_back(said)
        self.assertEqual(self.kept(), said)

    def test_an_agent_id_that_is_no_file_name_reads_nothing(self):
        session = self.handed_back(GOOD)
        self.gives_back(NOTICE.replace("a0b1c2d3", ".."), agentId="../../x", transcript_path=session)
        self.assertEqual(self.kept(), "")


def load_tests(loader, tests, pattern):
    """Run this module's cases only, not the fixture they stand on."""
    return loader.loadTestsFromTestCase(Reports)


if __name__ == "__main__":
    unittest.main()
