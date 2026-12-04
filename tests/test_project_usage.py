"""Tests for project_usage.py: a sub-agent's spend and the project's total, read from fixture transcripts.

The fixture follows the layout the Claude Code docs give and the rows Claude Code 2.1.336 wrote in one measured
`claude -p` run with one sub-agent (ids replaced, token counts and dollars kept): the lead's three requests and the
sub-agent's one sum to 140112 tokens, the tokens the lead's cost-state modelUsage recorded for the whole run.
"""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_usage  # noqa: E402

LEAD = "0b7c2a1e-4f3d-4a59-9c1e-2d6f8a0b4c11"
AGAIN = "5e2d9f40-7a1b-4c3e-8d2f-6b0a1c9e7d33"
AGENT = "a5bdcd7da3c7101ff"
FOLDER = "-work-demo"
USD = 0.00665875


def usage(inputs, outputs, created, read):
    """Return a message.usage with the four counts the budget reads and fields it does not."""
    return {"input_tokens": inputs, "output_tokens": outputs, "cache_creation_input_tokens": created,
            "cache_read_input_tokens": read, "service_tier": "standard",
            "output_tokens_details": {"thinking_tokens": 0}}


def assistant(message_id, counts, session=LEAD, agent=None):
    """Return an assistant row; a sub-agent's carries the lead's sessionId, its agentId and isSidechain."""
    found = {"type": "assistant", "sessionId": session, "requestId": "req_" + message_id, "version": "2.1.336",
             "message": {"id": message_id, "role": "assistant", "model": "claude-haiku-5-5", "usage": usage(*counts)}}
    return {**found, "agentId": agent, "isSidechain": True} if agent else found


def cost_state(total, session=LEAD):
    """Return the lead's cost-state row."""
    return {"type": "cost-state", "sessionId": session, "totalCostUSD": total, "hasUnknownModelCost": False,
            "modelUsage": {"claude-haiku-5-5": {"inputTokens": 8, "outputTokens": 165, "cacheReadInputTokens": 102720,
                                                "cacheCreationInputTokens": 37219, "costUSD": total}}}


def put(path, rows):
    """Write rows as JSON lines."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("".join(json.dumps(item) + "\n" for item in rows))


class Fixture(unittest.TestCase):
    """A projects folder under a throwaway root, holding the measured run."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "projects")
        patch = mock.patch.object(project_run, "projects_root", return_value=self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def lead(self, rows, session=LEAD):
        """Write a lead session's transcript."""
        put(os.path.join(self.root, FOLDER, session + ".jsonl"), rows)

    def agent(self, rows, agent=AGENT, session=LEAD, meta=None):
        """Write a sub-agent's transcript and, when given, its meta.json."""
        base = os.path.join(self.root, FOLDER, session, "subagents", f"agent-{agent}")
        put(base + ".jsonl", rows)
        if meta is not None:
            with open(base + ".meta.json", "w", encoding="utf-8") as handle:
                handle.write(meta if isinstance(meta, str) else json.dumps(meta))

    def measured_run(self):
        """Write the measured run: three lead requests (one written twice), a cost-state and one sub-agent."""
        first = assistant("msg_l1", (2, 118, 10835, 26829))
        self.lead([{"type": "user", "sessionId": LEAD}, first, first, assistant("msg_l2", (2, 26, 563, 37664)),
                   assistant("msg_l3", (2, 17, 547, 38227)), cost_state(USD)])
        self.agent([{"type": "user", "sessionId": LEAD, "agentId": AGENT},
                    assistant("msg_a1", (2, 4, 25274, 0), agent=AGENT)],
                   meta={"agentType": "general-purpose", "finished": True, "description": "W001"})


class SubAgent(Fixture):
    """One sub-agent's spend from its own transcript."""

    def test_a_sub_agent_is_read_by_its_id_with_tokens_requests_and_type_and_no_invented_dollars(self):
        self.measured_run()
        found = project_usage.agent_usage(AGENT)
        self.assertEqual(found, {"agent_id": AGENT, "agent_type": "general-purpose", "finished": True,
                                 "tokens": 25280, "cache_read": 0, "requests": 1, "usd": None})
        self.assertEqual(project_usage.agent_usage(AGENT, LEAD), found)

    def test_a_missing_ambiguous_or_unsafe_id_reads_nothing(self):
        self.measured_run()
        self.agent([assistant("msg_b1", (1, 1, 1, 1), session=AGAIN, agent=AGENT)], session=AGAIN)
        self.assertIsNone(project_usage.agent_usage(AGENT))  # two sessions hold that id
        self.assertEqual(project_usage.agent_usage(AGENT, AGAIN)["tokens"], 4)
        for name in ("nope", "*", "../x", "a/b", "", None, "a" * 129):
            self.assertIsNone(project_usage.agent_usage(name, LEAD), name)
        self.assertIsNone(project_usage.agent_usage(AGENT, "*"))

    def test_a_missing_or_damaged_meta_file_leaves_type_and_finished_unknown(self):
        self.agent([assistant("msg_a1", (1, 2, 3, 4), agent=AGENT)], meta="{not json")
        found = project_usage.agent_usage(AGENT, LEAD)
        self.assertEqual((found["agent_type"], found["finished"], found["tokens"]), (None, None, 10))
        self.agent([assistant("msg_a1", (1, 2, 3, 4), agent=AGENT)], meta={"agentType": 7, "finished": "yes"})
        self.assertEqual(project_usage.agent_usage(AGENT, LEAD)["agent_type"], None)

    def test_a_sub_agent_with_no_request_yet_reads_nothing(self):
        self.agent([{"type": "user", "sessionId": LEAD, "agentId": AGENT}])
        self.assertIsNone(project_usage.agent_usage(AGENT, LEAD))


class Session(Fixture):
    """A lead session: its own requests, each sub-agent's, the total and the dollars."""

    def test_the_measured_run_adds_up_to_the_tokens_the_cost_state_recorded(self):
        self.measured_run()
        found = project_usage.session_usage(LEAD)
        self.assertEqual(found["lead"], {"tokens": 114832, "cache_read": 102720, "requests": 3})
        self.assertEqual(list(found["agents"]), [AGENT])
        self.assertEqual(found["tokens"], 140112)  # 8 + 165 + 102720 + 37219, the cost-state's modelUsage
        self.assertEqual(found["requests"], 4)
        self.assertEqual(found["usd"], USD)  # the lead's cost-state, which covers the sub-agent
        self.assertEqual(found["tokens"], project_run.recover_usage(LEAD)["tokens"])  # the driver reads the same

    def test_no_dollars_are_invented_when_the_lead_records_no_cost_state(self):
        self.agent([assistant("msg_a1", (1, 2, 3, 4), agent=AGENT)])
        self.agent([assistant("msg_a2", (5, 0, 0, 0), agent="b2")], agent="b2")
        found = project_usage.session_usage(LEAD)
        self.assertIsNone(found["lead"])
        self.assertIsNone(found["usd"])
        self.assertEqual((found["tokens"], sorted(found["agents"])), (15, [AGENT, "b2"]))

    def test_a_cost_row_in_a_sub_agent_transcript_is_not_taken_for_the_session(self):
        self.lead([assistant("msg_l1", (1, 1, 1, 1))])
        self.agent([assistant("msg_a1", (1, 1, 1, 1), agent=AGENT), cost_state(9.0)])
        self.assertIsNone(project_usage.session_usage(LEAD)["usd"])

    def test_nothing_is_read_for_an_unknown_or_unsafe_session(self):
        self.assertIsNone(project_usage.session_usage(LEAD))
        self.assertIsNone(project_usage.session_usage("../" + LEAD))
        self.assertIsNone(project_usage.session_usage(None))

    def test_a_lead_folder_renamed_is_found_by_its_rows_only_with_a_start_time(self):
        put(os.path.join(self.root, "other-encoding", "renamed.jsonl"), [assistant("msg_l1", (1, 1, 1, 1))])
        self.assertIsNone(project_usage.session_usage(LEAD))
        self.assertEqual(project_usage.session_usage(LEAD, since=time.time() - 60)["tokens"], 4)


class Project(Fixture):
    """The project's total across its lead sessions, for begin's budget check."""

    def test_two_lead_sessions_and_their_sub_agents_are_summed_once_each(self):
        self.measured_run()
        self.lead([assistant("msg_n1", (10, 20, 30, 40), session=AGAIN), cost_state(0.5, session=AGAIN)], AGAIN)
        self.agent([assistant("msg_n2", (1, 1, 1, 1), session=AGAIN, agent="c3")], agent="c3", session=AGAIN)
        found = project_usage.project_usage([LEAD, AGAIN, LEAD])
        self.assertEqual(found["tokens"], 140112 + 100 + 4)
        self.assertEqual(found["requests"], 6)
        self.assertAlmostEqual(found["usd"], USD + 0.5)
        self.assertTrue(found["usd_complete"])
        self.assertEqual((found["sessions_measured"], found["sessions_costed"], found["agents"]), (2, 2, 2))

    def test_a_session_without_dollars_makes_the_usd_total_a_lower_bound(self):
        self.measured_run()
        self.lead([assistant("msg_n1", (10, 20, 30, 40), session=AGAIN)], AGAIN)
        found = project_usage.project_usage([LEAD, AGAIN, "unknown-session"])
        self.assertEqual(found["usd"], USD)
        self.assertFalse(found["usd_complete"])
        self.assertEqual((found["sessions_measured"], found["sessions_costed"]), (2, 1))
        self.assertIsNone(found["sessions"]["unknown-session"])

    def test_no_session_is_zero_and_complete(self):
        found = project_usage.project_usage([])
        self.assertEqual((found["tokens"], found["usd"], found["usd_complete"]), (0, 0.0, True))


if __name__ == "__main__":
    unittest.main()
