"""Tests for review 3, finding 14: the hook notes every tool call its matcher sends, not only Bash, and calls made at
the same time each count once."""
import io
import json
import os
import sys
import threading
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script
from test_state_integrity import StateGateBase

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402
from gate_patch import patch_gate
import loop_paths  # noqa: E402


class HookSeenCount(StateGateBase):
    """The hook-seen note on a loop branch of a linked production repo."""

    def note(self):
        """Return the path of the note in the loop home."""
        return os.path.join(self.env["ENGINEERING_LOOP_HOME"], "hook-seen.json")

    def entry(self):
        """Return the note for this repo's root."""
        with open(self.note(), encoding="utf-8") as handle:
            return json.load(handle)["repos"][loop_paths.production_root(self.repo)]

    def test_R3_14_every_tool_the_matcher_names_is_counted_not_only_bash(self):
        with open(os.path.join(SCRIPTS, "..", "hooks", "claude-hooks.json"), encoding="utf-8") as handle:
            matcher = json.load(handle)
        tools = matcher["hooks"]["PreToolUse"][0]["matcher"].split("|")
        self.assertEqual(tools, ["Bash", "PowerShell", "Write", "Edit", "MultiEdit", "NotebookEdit"])
        inputs = {"Bash": {"command": "git status"}, "PowerShell": {"command": "Get-ChildItem"},
                  "Write": {"file_path": os.path.join(self.repo, "notes.txt"), "content": "x"},
                  "Edit": {"file_path": os.path.join(self.repo, "notes.txt"), "old_string": "x", "new_string": "y"},
                  "MultiEdit": {"file_path": os.path.join(self.repo, "notes.txt"), "edits": []},
                  "NotebookEdit": {"notebook_path": os.path.join(self.repo, "n.ipynb"), "new_source": ""}}
        env = {**self.env, "ENGINEERING_LOOP_ITEM_SESSION": "1"}
        for number, tool in enumerate(tools, 1):
            payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": self.repo,
                       "tool_input": inputs[tool]}
            code, _, err = run_script("loop_gate.py", "hook", env=env, stdin=json.dumps(payload))
            self.assertEqual(code, 0, err)
            self.assertEqual(self.entry()["calls"], number, tool)
        self.assertEqual(self.entry()["item_session"], {"yes": len(tools), "no": 0})

    def test_R3_14_two_hundred_calls_at_the_same_time_count_two_hundred(self):
        start, failed = threading.Barrier(200), []

        def call():
            """Wait for the others, then note one hook call."""
            try:
                start.wait(timeout=120)
                loop_gate.mark_hook_seen(self.repo)
            except Exception as error:  # noqa: BLE001 - a failed thread is reported by the assertion below
                failed.append(error)

        with mock.patch.dict(os.environ, {**self.env, "ENGINEERING_LOOP_ITEM_SESSION": "1"}):
            threads = [threading.Thread(target=call) for _ in range(200)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=300)
        self.assertEqual(failed, [])
        entry = self.entry()
        self.assertEqual((entry["calls"], entry["item_session"]), (200, {"yes": 200, "no": 0}))
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.note()))),
                         sorted(name for name in os.listdir(os.path.dirname(self.note()))
                                if not name.startswith("hook-seen.json.")))
        self.assertFalse(os.path.exists(self.note() + ".lock"))

    def slow_marks(self, seconds_per_write, threads):
        """Note marks from many threads at once while each rewrite of the note costs seconds on a shared clock.

        The clock is the gate's monotonic one, moved only by the rewrites, so a queue of calls that takes longer than
        10 s in all is simulated without sleeping (B5: 200 marks on a loaded runner counted 102)."""
        clock, guard, real = [0.0], threading.Lock(), loop_gate.write_json_atomically

        def write(path, data):
            """Rewrite the note, then move the clock as a slow disk would."""
            real(path, data)
            with guard:
                clock[0] += seconds_per_write

        start, failed = threading.Barrier(threads), []

        def call():
            """Wait for the others, then note one hook call."""
            try:
                start.wait(timeout=120)
                loop_gate.mark_hook_seen(self.repo)
            except Exception as error:  # noqa: BLE001 - a failed thread is reported by the assertion below
                failed.append(error)

        with mock.patch.dict(os.environ, {**self.env, "ENGINEERING_LOOP_ITEM_SESSION": "1"}), \
                patch_gate("write_json_atomically", write), \
                mock.patch.object(loop_gate.time, "monotonic", lambda: clock[0]):
            workers = [threading.Thread(target=call) for _ in range(threads)]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(timeout=300)
        self.assertEqual(failed, [])
        return clock[0]

    def test_B5_a_queue_of_marks_longer_than_ten_seconds_counts_every_mark_while_the_lock_changes_hands(self):
        spent = self.slow_marks(0.5, 40)
        self.assertGreater(spent, 10)
        entry = self.entry()
        self.assertEqual((entry["calls"], entry["item_session"]), (40, {"yes": 40, "no": 0}))
        self.assertFalse(os.path.exists(self.note() + ".lock"))

    def test_B5_a_lock_one_holder_keeps_ten_seconds_is_left_alone_and_the_mark_not_counted_says_so(self):
        os.makedirs(os.path.dirname(self.note()), exist_ok=True)
        lock = self.note() + ".lock"
        with open(lock, "w", encoding="ascii") as handle:
            handle.write("someone")
        clock = [0.0]

        def tick():
            """Move the shared clock a second on each reading."""
            clock[0] += 1
            return clock[0]

        with mock.patch.dict(os.environ, self.env), mock.patch.object(loop_gate.time, "monotonic", tick), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            loop_gate.mark_hook_seen(self.repo)
        self.assertFalse(os.path.exists(self.note()))
        with open(lock, encoding="ascii") as handle:
            self.assertEqual(handle.read(), "someone")
        self.assertIn("hook call not counted", err.getvalue())
        self.assertLessEqual(clock[0], 13)

    def test_R3_14_a_lock_left_by_a_stopped_call_is_taken_over(self):
        os.makedirs(os.path.dirname(self.note()), exist_ok=True)
        lock = self.note() + ".lock"
        with open(lock, "w", encoding="ascii") as handle:
            handle.write("someone")
        old = time.time() - 120
        os.utime(lock, (old, old))
        with mock.patch.dict(os.environ, self.env):
            loop_gate.mark_hook_seen(self.repo)
        self.assertEqual(self.entry()["calls"], 1)
        self.assertFalse(os.path.exists(lock))

    def test_R3_14_a_held_lock_is_left_alone_and_the_call_not_counted_once_the_hooks_time_is_spent(self):
        os.makedirs(os.path.dirname(self.note()), exist_ok=True)
        lock = self.note() + ".lock"
        with open(lock, "w", encoding="ascii") as handle:
            handle.write("someone")
        with mock.patch.dict(os.environ, self.env), \
                mock.patch.dict(loop_gate.CLOCK, {"deadline": time.monotonic() + 0.2}):
            loop_gate.mark_hook_seen(self.repo)
        self.assertFalse(os.path.exists(self.note()))
        with open(lock, encoding="ascii") as handle:
            self.assertEqual(handle.read(), "someone")


if __name__ == "__main__":
    unittest.main()
