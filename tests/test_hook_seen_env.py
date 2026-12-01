"""Tests for G3 part 2: the hook notes, per production root, whether its environment had the item-session mark and
the specs repo, as yes or no counts and never a path."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script
from test_state_integrity import StateGateBase

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402
import loop_paths  # noqa: E402


class HookSeenEnvironment(StateGateBase):
    """The hook-seen note on a loop branch of a linked production repo."""

    def marker(self):
        """Return the note for this repo's root."""
        with open(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "hook-seen.json"), encoding="utf-8") as handle:
            return json.load(handle)["repos"][loop_paths.production_root(self.repo)]

    def mark(self, **env):
        """Run mark_hook_seen once in this process with the case's variables, no item-session mark unless given, and
        these over them (None takes one away)."""
        with mock.patch.dict(os.environ):
            os.environ.pop("ENGINEERING_LOOP_ITEM_SESSION", None)
            for name, value in {**self.env, **env}.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
            loop_gate.mark_hook_seen(self.repo)

    def test_G3_an_item_session_with_its_specs_repo_is_noted_yes_and_yes(self):
        self.mark(ENGINEERING_LOOP_ITEM_SESSION="1")
        self.mark(ENGINEERING_LOOP_ITEM_SESSION="1")
        entry = self.marker()
        self.assertEqual(entry["calls"], 2)
        self.assertEqual(entry["item_session"], {"yes": 2, "no": 0})
        self.assertEqual(entry["specs"], {"yes": 2, "no": 0})

    def test_G3_no_mark_and_no_or_another_specs_repo_are_noted_no(self):
        other = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(other, ignore_errors=True))
        self.mark()
        self.mark(ENGINEERING_LOOP_ITEM_SESSION="0", ENGINEERING_LOOP_SPECS=other)
        self.mark(ENGINEERING_LOOP_ITEM_SESSION="1", ENGINEERING_LOOP_SPECS=None)
        self.mark(ENGINEERING_LOOP_SPECS=os.path.join(other, "missing"))
        entry = self.marker()
        self.assertEqual(entry["item_session"], {"yes": 1, "no": 3})
        self.assertEqual(entry["specs"], {"yes": 1, "no": 3})

    def test_G3_the_note_holds_no_path_and_an_older_note_is_carried_on(self):
        root = loop_paths.production_root(self.repo)
        path = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "hook-seen.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"repos": {root: {"seen": "2026-11-30T00:00:00Z", "calls": 5}}}, handle)
        self.mark(ENGINEERING_LOOP_ITEM_SESSION="1")
        entry = self.marker()
        self.assertEqual((entry["calls"], entry["item_session"], entry["specs"]),
                         (6, {"yes": 1, "no": 0}, {"yes": 1, "no": 0}))
        text = json.dumps({key: value for key, value in entry.items() if key != "seen"})
        self.assertNotIn(os.sep, text)
        self.assertNotIn(self.specs, text)

    def test_G3_the_hook_itself_writes_the_note(self):
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.repo,
                   "tool_input": {"command": "git status"}}
        env = {**self.env, "ENGINEERING_LOOP_ITEM_SESSION": "1"}
        code, _, err = run_script("loop_gate.py", "hook", env=env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        entry = self.marker()
        self.assertEqual((entry["item_session"], entry["specs"]), ({"yes": 1, "no": 0}, {"yes": 1, "no": 0}))


if __name__ == "__main__":
    unittest.main()
