"""Tests for C3e: the gate tells an item's sub-agent from the main session by the hook input's agent_id and
agent_type (the fields Claude Code's hooks reference gives), names the item only from the step scripts' record, and
fails closed on an input it cannot read."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_subagent  # noqa: E402
import gate_unread  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "gate_subagent")


def payload(name, **changes):
    """Return a fixture hook input, with fields changed (a value of None removes the field)."""
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as handle:
        body = json.load(handle)
    for key, value in changes.items():
        if value is None:
            body.pop(key, None)
        else:
            body[key] = value
    return body


class Caller(unittest.TestCase):
    """caller() reads who made a call from agent_id and agent_type."""

    def test_the_main_session_has_no_agent_id(self):
        who = gate_subagent.caller(payload("main.json"))
        self.assertEqual((who.kind, who.agent_id, who.agent_type, who.session_id), ("main", None, None, "abc123"))

    def test_a_main_session_started_with_agent_is_still_the_main_session(self):
        who = gate_subagent.caller(payload("main_with_agent_flag.json"))
        self.assertEqual((who.kind, who.agent_type), ("main", "project-lead"))
        self.assertFalse(gate_subagent.is_item_agent(who))

    def test_a_sub_agent_call_carries_its_id_and_type(self):
        who = gate_subagent.caller(payload("subagent_item.json"))
        self.assertEqual((who.kind, who.agent_id, who.agent_type), ("agent", "agent-abc123", "item-worker"))
        self.assertTrue(gate_subagent.is_item_agent(who))

    def test_the_item_agent_under_the_plugin_name_is_the_item_agent(self):
        self.assertTrue(gate_subagent.is_item_agent(gate_subagent.caller(payload("subagent_item_namespaced.json"))))

    def test_another_sub_agent_is_a_sub_agent_but_not_the_item_agent(self):
        who = gate_subagent.caller(payload("subagent_explore.json"))
        self.assertEqual(who.kind, "agent")
        self.assertFalse(gate_subagent.is_item_agent(who))

    def test_a_look_alike_type_is_not_the_item_agent(self):
        for kind in ("other:item-worker", "item-worker2", "Item-Worker", "engineering-loop:item-worker:x"):
            with self.subTest(kind=kind):
                who = gate_subagent.caller(payload("subagent_item.json", agent_type=kind))
                self.assertFalse(gate_subagent.is_item_agent(who))

    def test_a_sub_agent_without_a_type_is_a_sub_agent(self):
        who = gate_subagent.caller(payload("subagent_item.json", agent_type=None))
        self.assertEqual((who.kind, who.agent_type), ("agent", None))
        self.assertFalse(gate_subagent.is_item_agent(who))


class FailsClosed(unittest.TestCase):
    """An input the gate cannot read is never taken for the main session."""

    def test_not_an_object(self):
        for body in (None, [], "main", 3):
            with self.subTest(body=body):
                self.assertEqual(gate_subagent.caller(body).kind, "unknown")

    def test_a_malformed_agent_id(self):
        for value in ("", "   ", "agent 1", "agent\n1", 7, [], {}, False, "a" * 201):
            with self.subTest(value=value):
                self.assertEqual(gate_subagent.caller(payload("subagent_item.json", agent_id=value)).kind, "unknown")

    def test_a_null_agent_id_is_not_absent(self):
        body = payload("subagent_item.json")
        body["agent_id"] = None
        self.assertEqual(gate_subagent.caller(body).kind, "unknown")

    def test_a_malformed_agent_type(self):
        for name in ("main.json", "subagent_item.json"):
            for value in ("", 3, None, "item worker"):
                with self.subTest(name=name, value=value):
                    body = payload(name)
                    body["agent_type"] = value
                    self.assertEqual(gate_subagent.caller(body).kind, "unknown")

    def test_a_malformed_session_id_is_dropped_not_trusted(self):
        self.assertIsNone(gate_subagent.caller(payload("main.json", session_id=["x"])).session_id)


class InItem(unittest.TestCase):
    """in_item holds a call to an item's rules: the driver's mark, any sub-agent, or an unreadable input."""

    def setUp(self):
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop(gate_unread.ITEM_SESSION, None)

    def test_the_main_session_is_not_an_item(self):
        self.assertFalse(gate_subagent.in_item(payload("main.json")))
        self.assertFalse(gate_subagent.in_item(payload("main_with_agent_flag.json")))

    def test_every_sub_agent_and_every_unreadable_input_is_held_as_an_item(self):
        for body in (payload("subagent_item.json"), payload("subagent_explore.json"), None,
                     payload("subagent_item.json", agent_id="")):
            with self.subTest(body=body):
                self.assertTrue(gate_subagent.in_item(body))

    def test_the_driver_mark_still_makes_the_main_session_an_item(self):
        os.environ[gate_unread.ITEM_SESSION] = "1"
        self.assertTrue(gate_subagent.in_item(payload("main.json")))


class ItemOf(unittest.TestCase):
    """item_of names the item only from the step scripts' record, and only for the item agent."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.one, self.two = os.path.join(self.root, "W001"), os.path.join(self.root, "W002")
        for folder in (self.one, self.two):
            os.makedirs(os.path.join(folder, "src"))
        self.folders = {self.one: "W001", self.two: "W002"}

    def body(self, cwd=None, **changes):
        return payload("subagent_item.json", cwd=cwd or os.path.join(self.one, "src"), **changes)

    def test_no_record_names_no_item(self):
        self.assertIsNone(gate_subagent.item_of(self.body()))

    def test_by_the_agent_id_record(self):
        self.assertEqual(gate_subagent.item_of(self.body(), bound={"agent-abc123": "W001"}), "W001")
        self.assertIsNone(gate_subagent.item_of(self.body(), bound={"agent-other": "W001"}))

    def test_by_the_folder_the_call_runs_in(self):
        self.assertEqual(gate_subagent.item_of(self.body(), folders=self.folders), "W001")
        self.assertEqual(gate_subagent.item_of(self.body(cwd=self.two), folders=self.folders), "W002")
        self.assertIsNone(gate_subagent.item_of(self.body(cwd=self.root), folders=self.folders))
        self.assertIsNone(gate_subagent.item_of(self.body(cwd=self.one + "-x"), folders=self.folders))

    def test_two_records_that_disagree_name_no_item(self):
        self.assertIsNone(gate_subagent.item_of(self.body(), bound={"agent-abc123": "W002"}, folders=self.folders))
        self.assertEqual(gate_subagent.item_of(self.body(), bound={"agent-abc123": "W001"}, folders=self.folders),
                         "W001")

    def test_a_folder_held_by_two_items_names_no_item(self):
        folders = {self.root: "W003", **self.folders}
        self.assertIsNone(gate_subagent.item_of(self.body(), folders=folders))

    def test_a_record_value_that_is_not_an_item_id_names_no_item(self):
        for value in ("main", "W001\n", "../W001", "", 1, None):
            with self.subTest(value=value):
                self.assertIsNone(gate_subagent.item_of(self.body(), bound={"agent-abc123": value}))

    def test_only_the_item_agent_has_an_item(self):
        bound = {"agent-abc123": "W001"}
        self.assertIsNone(gate_subagent.item_of(payload("subagent_explore.json"), bound=bound))
        self.assertIsNone(gate_subagent.item_of(payload("main.json"), folders={"/": "W001"}))
        self.assertIsNone(gate_subagent.item_of(payload("main_with_agent_flag.json"), folders={"/": "W001"}))
        self.assertIsNone(gate_subagent.item_of(None, bound=bound))

    def test_records_of_the_wrong_shape_name_no_item(self):
        for bound, folders in ((["agent-abc123"], None), (None, ["W001"]), ("x", "y")):
            with self.subTest(bound=bound, folders=folders):
                self.assertIsNone(gate_subagent.item_of(self.body(), bound=bound, folders=folders))

    def test_a_missing_cwd_names_no_item_by_folder(self):
        self.assertIsNone(gate_subagent.item_of(self.body(cwd=None) | {"cwd": 5}, folders=self.folders))


if __name__ == "__main__":
    unittest.main()
