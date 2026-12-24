"""GATE-CLOCK: the other places that list or walk the disk stop at the hook's bounds, never with "nothing there"."""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from test_gate_clock import all_spent, repo_on
from test_gate_trial_refusals import refusal_of

sys.path.insert(0, SCRIPTS)
import gate_base  # noqa: E402
import gate_folders  # noqa: E402
import gate_judge_specs_names  # noqa: E402
import gate_layout2  # noqa: E402
import gate_layout2_verify  # noqa: E402
import gate_shell_env  # noqa: E402


class Places(unittest.TestCase):
    """names_of, cd and the two walks."""

    def setUp(self):
        """Make a folder with two folders in one and a single one in another."""
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.top = os.path.realpath(scratch.name)
        for name in ("two/a/x", "two/b/x", "one/a/x"):
            write(self.top, name, "x\n")

    def test_a_word_names_of_cannot_list_whole_counts_as_the_folder_in_front(self):
        front, over = os.path.join(self.top, "two"), []
        with mock.patch.object(gate_layout2, "GLOB_LIMIT", 1):
            self.assertEqual(gate_layout2.names_of("two/*", self.top)[1:], [front])
            self.assertEqual(len(gate_layout2.names_of("two/*", self.top, over)), 1)
        self.assertEqual(over, [front])
        with mock.patch.object(gate_folders, "LIST_SECONDS", -1):
            self.assertEqual(gate_layout2.names_of("two/*", self.top)[1:], [front])

    def test_cd_goes_to_the_one_match_and_stays_for_more(self):
        self.assertEqual(gate_shell_env.moved_to(self.top, "one/*"), os.path.join(self.top, "one", "a"))
        self.assertEqual(gate_shell_env.moved_to(self.top, "two/*"), self.top)
        self.assertEqual(gate_shell_env.moved_to(self.top, "no*"), self.top)

    def test_a_cd_that_cannot_be_listed_in_time_is_no_folder_at_all(self):
        with mock.patch.object(gate_folders, "LIST_SECONDS", -1), self.assertRaises(gate_base.OutOfTime):
            gate_shell_env.moved_to(self.top, "one/*")
        repo = repo_on(self, "main")
        with mock.patch.object(gate_folders, "LIST_SECONDS", -1):
            said = refusal_of(f"cd {self.top}/one/* && git push", repo)[0]
        self.assertIn("could not", said)

    def test_a_spent_clock_stops_both_walks(self):
        with mock.patch.dict(gate_base.CLOCK, deadline=time.monotonic() - 1):
            for walk in (gate_judge_specs_names.held_state_files, gate_layout2_verify.holds_repo):
                with self.subTest(walk=walk.__name__), self.assertRaises(gate_base.OutOfTime):
                    walk(self.top)


class StillAsked(unittest.TestCase):
    """The failed-judging path keeps its pass where the loop does not judge."""

    def test_an_ordinary_command_passes_after_a_spent_clock(self):
        with mock.patch("loop_gate_hook.judged", all_spent):
            self.assertEqual(refusal_of("ls", repo_on(self, "main"))[0], "")


if __name__ == "__main__":
    unittest.main()
