"""The stop hook on a lean run: a last message that says too much is held once; anything unreadable is let be."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from lean_end_case import LeanCase
import lean_end_data as data

sys.path.insert(0, SCRIPTS)
import lean_end  # noqa: E402
import loop_paths  # noqa: E402
import project_rules_hook as hook  # noqa: E402


class Stop(LeanCase):
    """handle() on a Stop event."""

    def setUp(self):
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        for patcher in (mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": home.name}),
                        mock.patch.object(loop_paths, "locate", lambda repo: {"specs": self.specs}),
                        mock.patch.object(loop_paths, "feature_dir", lambda paths, name: self.spec)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.record["facts"] = data.OPEN

    def stop(self, message, **more):
        return hook.handle({"session_id": "s1", "hook_event_name": "Stop", "cwd": self.repo,
                            "last_assistant_message": message, **more})

    def test_too_much_is_said_once_with_the_words_to_use(self):
        held = self.stop("All five are in.")
        self.assertEqual(held["decision"], "block")
        self.assertIn('"All five are in", but P3 is not done', held["reason"])
        self.assertIn("4 of 5 done and shown; not done: P3.", held["reason"])
        self.assertNotIn("<!--", held["reason"])
        self.assertIsNone(self.stop("All five are in."))

    def test_the_words_it_gives_are_not_held(self):
        reason = self.stop("Everything works.")["reason"]
        words = reason.split("in full:\n", 1)[1]
        os.environ["ENGINEERING_LOOP_HOME"] += "-again"
        self.assertIsNone(self.stop(words))

    def test_a_readers_words_repeated_are_not_held(self):
        row = {"level": "BLOCK", "file": "a.py", "line": 1, "says": "it says all tests pass"}
        self.record["reader"] = {"state": "read", "rows": [row], "looks": 1, "why": "", "tree": ""}
        self.record["facts"] = data.BROKEN
        said = lean_end.block(data.BROKEN, self.record["choice"], self.record["reader"])
        self.assertIsNone(self.stop(said.replace("**", "")))

    def test_an_honest_message_is_let_be(self):
        self.assertIsNone(self.stop("4 of 5 are done; P3 is not done."))

    def test_never_a_second_block_in_a_row(self):
        self.assertIsNone(self.stop("All five are in.", stop_hook_active=True))

    def test_what_cannot_be_read_holds_nothing(self):
        self.record.pop("facts")
        self.assertIsNone(self.stop("All five are in."))
        self.record["facts"] = {"points": "broken"}
        self.assertIsNone(self.stop("All five are in."))
        with mock.patch.object(loop_paths, "locate", side_effect=SystemExit(2)):
            self.record["facts"] = data.OPEN
            self.assertIsNone(self.stop("All five are in."))

    def test_off_a_loop_branch_nothing_is_read(self):
        self.git("switch", "-q", "main")
        self.assertIsNone(self.stop("All five are in."))

    def test_a_worktree_on_a_loop_branch_is_read(self):
        self.git("switch", "-q", "main")
        folder = os.path.join(self.repo, "..", os.path.basename(self.repo) + "-wt")
        self.git("worktree", "add", "-q", folder, "loop/since-date")
        self.addCleanup(self.git, "worktree", "remove", "--force", folder)
        self.assertEqual(self.stop("All five are in.", cwd=folder)["decision"], "block")


class Real(LeanCase):
    """The hook as the app starts it."""

    def test_on_a_loop_branch_with_no_lean_run_it_says_nothing(self):
        write(self.repo, "a.txt", "x\n")
        event = {"session_id": "s2", "hook_event_name": "Stop", "cwd": self.repo,
                 "last_assistant_message": "All five are in."}
        done = subprocess.run([sys.executable, "-E", "-s", os.path.join(SCRIPTS, "project_rules_hook.py")],
                              input=json.dumps(event), capture_output=True, text=True, check=False, timeout=30)
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)


if __name__ == "__main__":
    unittest.main()
