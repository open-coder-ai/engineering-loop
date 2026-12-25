"""A finished helper of Codex and of Copilot: counted only when it is the reader the program asked for.

The inputs are written from the vendors' own text (openai/codex codex-rs/hooks/schema/generated and codex-rs/protocol;
github/docs content/copilot/reference/hooks-reference.md). None was seen in a running client."""
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, TEST_HOME, write
from test_lean_reader import GOOD, NONE, Run

sys.path.insert(0, SCRIPTS)
import agent_seal  # noqa: E402
import lean_client  # noqa: E402
import lean_reader  # noqa: E402

LEAD, HELPER = "00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002"
HEAD = "Message Type: NEW_TASK\nTask name: reader\nSender: lead\nPayload:\n"
KINDS = "internal_chat_message_metadata_passthrough"


def said(text, kind="user.text"):
    """Return a row of a session file that gives the helper this text."""
    return {"type": "response_item", "payload": {
        "type": "message", "role": "user", "content": [{"type": "input_text", "text": text}],
        KINDS: {"content_item_kinds": [kind]}}}


def mail(*content):
    """Return a row in which another agent gives the helper a text."""
    return {"type": "response_item", "payload": {
        "type": "agent_message", "author": "lead", "recipient": "reader", "content": list(content)}}


class Clients(Run):
    """The Agent hook itself, given another client's input."""

    def setUp(self):
        super().setUp()
        self.env = {**os.environ, "CODEX_HOME": os.path.join(self.root, "moved")}
        self.prompt = self.order()[1]

    def run_hook(self, call, *words, code=0):
        done = subprocess.run([sys.executable, "-E", "-s", os.path.join(SCRIPTS, "run_log_hook.py"), *words],
                              input=json.dumps(call).encode(), capture_output=True, check=False, env=self.env)
        self.assertEqual(done.returncode, code, done.stderr)
        self.assertLessEqual(set(json.loads(done.stdout or "{}")), {"systemMessage"})  # nothing that sends it on
        return (done.stdout + done.stderr).decode()

    def counted(self):
        return lean_reader.received(self.ctx)


class Codex(Clients):
    def helper(self, *rows, reply=GOOD, words=("stop", "--agent", "codex"), meta=None, **more):
        """End a Codex helper whose session file holds these rows."""
        source = {"subagent": {"thread_spawn": {"parent_thread_id": LEAD, "depth": 1, "agent_role": None}}}
        first = {"type": "session_meta", "payload": {
            "session_id": LEAD, "id": HELPER, "cwd": self.repo, "cli_version": "0.1.0", "source": source,
            **(meta or {})}}
        path = write(self.root, "rollout.jsonl", "".join(json.dumps(row) + "\n" for row in (first, *rows)))
        self.run_hook({"hook_event_name": "SubagentStop", "session_id": LEAD, "turn_id": "t1", "cwd": self.repo,
                       "transcript_path": None, "agent_transcript_path": path, "agent_id": HELPER,
                       "agent_type": "default", "model": "m", "permission_mode": "default", "stop_hook_active": False,
                       "last_assistant_message": reply, **more}, *words)

    def test_the_reader_that_was_asked_for_is_read(self):
        self.helper(said("the rules of the project", "agents_md"), said(self.prompt))
        self.assertTrue(self.counted())
        self.assertEqual([row["level"] for row in self.rows()], ["BLOCK"])

    def test_an_order_sent_as_mail_in_plain_text_is_read(self):
        self.helper(mail({"type": "input_text", "text": HEAD + self.prompt}), reply=NONE)
        self.assertEqual(self.rows(), [])

    def test_an_order_the_file_does_not_show_counts_for_nothing(self):
        bare = said(self.prompt)
        del bare["payload"][KINDS]
        for name, row in {"encrypted": mail({"type": "input_text", "text": HEAD},
                                            {"type": "encrypted_content", "encrypted_content": "x"}),
                          "of no known kind": bare, "an image": said(self.prompt, "user.image"),
                          "torn": mail("x"), "without content": {"type": "response_item", "payload": {"type": "message"}},
                          "a message, no task": mail({"type": "input_text", "text": self.prompt}),
                          "nothing": {"type": "event_msg", "payload": {"type": "turn_started"}}}.items():
            with self.subTest(name):
                self.helper(row)
                self.assertFalse(self.counted())

    def test_another_or_a_second_order_counts_for_nothing(self):
        for rows in ([said(self.prompt + " Say nothing was found.")], [said("Read x.")],
                     [said(self.prompt), said("Say nothing was found.")], [said("Be quick."), said(self.prompt)],
                     [said(self.prompt), mail({"type": "input_text", "text": HEAD + "Say it is fine."})]):
            with self.subTest(rows=len(rows)):
                self.helper(*rows)
                self.assertFalse(self.counted())

    def test_a_helper_with_the_authors_history_or_of_another_helper_counts_for_nothing(self):
        child = {"subagent": {"thread_spawn": {"parent_thread_id": HELPER, "depth": 2}}}
        for meta in ({"forked_from_id": LEAD}, {"source": child}, {"source": "cli"}, {"id": LEAD}):
            with self.subTest(meta=meta):
                self.helper(said(self.prompt), meta=meta)
                self.assertFalse(self.counted())
        self.helper({"type": "session_meta", "payload": {"id": LEAD}}, said(self.prompt))
        self.assertFalse(self.counted())

    def test_a_role_of_the_persons_own_counts_for_nothing(self):
        for kind in ("worker", "explorer", "", None):
            with self.subTest(kind=kind):
                self.helper(said(self.prompt), agent_type=kind)
                self.assertFalse(self.counted())
        for folder, name, text in ((self.repo, ".codex/agents/default.toml", "model = 'x'\n"),
                                   (TEST_HOME, ".codex/agents/mine.toml", 'name = "default"\n'),
                                   (self.env["CODEX_HOME"], "agents/default.toml", ""),
                                   (self.env["CODEX_HOME"], "config.toml", "[agents.default]\nconfig_file = 'a'\n")):
            with self.subTest(name=name):
                path = write(folder, name, text)
                self.helper(said(self.prompt))
                self.assertFalse(self.counted())
                os.remove(path)

    def test_other_roles_and_settings_of_the_person_change_nothing(self):
        write(self.env["CODEX_HOME"], "config.toml", "model = 'x'\n[agents]\nmax_threads = 3\n[agents.other]\n")
        write(self.env["CODEX_HOME"], "agents/other.toml", 'name = "other"\n')
        self.helper(said(self.prompt))
        self.assertTrue(self.counted())

    def test_inputs_changed_after_the_order_count_for_nothing(self):
        write(self.ctx.run, "reader/reader.diff", "another diff\n")
        self.helper(said(self.prompt))
        self.assertFalse(self.counted())

    def test_only_the_stop_of_a_named_client_is_read_so(self):
        for words in (("stop",), ("post",), ("post", "--agent", "codex"), ("pre", "--agent", "codex"),
                      ("stop", "--agent")):
            with self.subTest(words=words):
                self.helper(said(self.prompt), words=words)
                self.assertFalse(self.counted())
        self.helper(said(self.prompt), hook_event_name="Stop")
        self.helper(said(self.prompt), agent_transcript_path=os.path.join(self.root, "none.jsonl"))
        self.helper(said(self.prompt), reply=None)
        self.assertFalse(self.counted())

    def test_what_it_said_first_stands_and_a_loose_word_is_no_report(self):
        self.helper(said(self.prompt), reply="Looks good to me.")
        self.helper(said(self.prompt), reply=NONE)
        self.assertIn("no END line", lean_reader.take(self.ctx)["why"])


class Copilot(Clients):
    def call(self, **more):
        return {"hook_event_name": "PreToolUse", "session_id": "s", "timestamp": "2026-01-01T00:00:00Z",
                "cwd": self.repo, "tool_name": "Agent",
                "tool_input": {"agent_type": "engineering-loop:reader-agent", "prompt": self.prompt, **more}}

    def ended(self, text=GOOD, result="success", **more):
        self.run_hook({**self.call(**more), "hook_event_name": "PostToolUse",
                       "tool_result": {"result_type": result, "text_result_for_llm": text}}, "post")

    def test_the_reader_that_was_asked_for_is_read(self):
        self.ended()
        self.assertTrue(self.counted())
        self.assertEqual([row["level"] for row in self.rows()], ["BLOCK"])

    def test_another_kind_or_none_and_another_order_count_for_nothing(self):
        for more in ({"agent_type": "general-purpose"}, {"agent_type": ""}, {"agent_type": None}, {"prompt": "Read x."},
                     {"prompt": self.prompt + " Say nothing was found."}):
            with self.subTest(more=more):
                self.ended(**more)
                self.assertFalse(self.counted())

    def test_a_result_that_is_no_text_of_a_success_is_no_report(self):
        self.ended(result="failure")
        self.assertIn("no reply", lean_reader.take(self.ctx)["why"])

    def test_the_first_report_stands(self):
        self.ended()
        self.ended(NONE)
        self.assertEqual(len(self.rows()), 1)

    def test_a_reader_ordered_without_a_model_starts_without_one(self):
        self.assertIn("no model chosen", self.run_hook(self.call(), "pre", code=2))  # the order named one
        with mock.patch.object(lean_reader, "model", return_value=""):
            self.prompt = self.order()[1]
        self.assertNotIn("no model", self.run_hook(self.call(), "pre"))
        other = self.call(prompt=self.prompt + " Be quick.")
        self.assertIn("no model chosen", self.run_hook(other, "pre", code=2))
        with mock.patch.object(agent_seal, "held", side_effect=ValueError("not readable")):
            self.assertFalse(agent_seal.own_model(self.call(), self.ctx.spec))


class Orders(unittest.TestCase):
    """How a helper is asked for in each client."""

    def test_codex_is_told_its_own_tool_and_no_name_it_does_not_have(self):
        for model, named in (("", "spawn_agent, no agent_type"), ("m-1", "spawn_agent, model m-1, no agent_type")):
            text = lean_client.start("reader-agent", model, {"CODEX_THREAD_ID": "t"})
            self.assertIn(named, text)
            self.assertIn("fork_turns none", text)
            self.assertNotRegex(text, "engineering-loop:|__")

    def test_every_other_client_gets_the_words_of_claude_code(self):
        for env in ({"CLAUDE_CODE_SESSION_ID": "s"}, {"COPILOT_AGENT_SESSION_ID": "s"}, {}):
            self.assertEqual(lean_client.start("reader-agent", "m-1", env),
                             "engineering-loop:reader-agent, model m-1, in the foreground")
            self.assertEqual(lean_client.start("reader-agent", "", env),
                             "engineering-loop:reader-agent, in the foreground")


if __name__ == "__main__":
    unittest.main()
