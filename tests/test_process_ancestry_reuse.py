"""WIN-H: on Windows a parent pid that a younger process now holds is not the parent, so the walk ends and does not
loop (it read "its parent process 948 could not be read" in a run where the chain looped through a reused pid)."""
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import process_ancestry  # noqa: E402
from process_ancestry_read import real_parent  # noqa: E402

CIRCLING = {5: (948, ["python"]), 948: (7, ["python"]), 7: (5, ["pwsh"])}
CLEAR = {5: (948, ["python"]), 948: (7, ["pwsh"])}  # the reused number is gone: the chain ends
AGENT = {5: (948, ["python"]), 948: (7, ["claude"])}


class Reuse(unittest.TestCase):
    """real_parent and the walk it feeds."""

    def test_a_parent_that_started_after_its_child_is_a_reused_pid(self):
        self.assertEqual(real_parent(948, 100, 200), 0)

    def test_a_parent_that_started_before_its_child_stays_and_unknown_times_change_nothing(self):
        self.assertEqual(real_parent(948, 200, 100), 948)
        self.assertEqual(real_parent(948, None, 100), 948)
        self.assertEqual(real_parent(948, 100, None), 948)

    def test_a_chain_that_loops_is_unreadable_and_one_cut_at_the_reused_pid_is_clear(self):
        looping = {5: (948, ["python"]), 948: (7, ["python"]), 7: (5, ["pwsh"])}
        kind = process_ancestry.walk(looping.get, 5, hides=lambda: False)
        self.assertEqual(kind, ("unreadable", 5))
        cut = {5: (948, ["python"]), 948: (7, ["python"]), 7: (real_parent(5, 100, 200), ["pwsh"])}
        self.assertEqual(process_ancestry.walk(cut.get, 5, hides=lambda: False), (None, None))

    def signalled(self, *tables):
        """Return (signal's answer, snapshots taken) when each fresh reader reads the next made-up table."""
        reads = iter(tables)
        with mock.patch.object(process_ancestry, "reader", side_effect=lambda: next(reads).get) as taken, \
                mock.patch.object(process_ancestry, "namespace_hides", return_value=False):
            return process_ancestry.signal(5), taken.call_count

    def test_a_circle_is_walked_again_on_a_fresh_snapshot(self):
        self.assertEqual(self.signalled(CIRCLING, CLEAR), (None, 2))

    def test_an_agent_found_in_a_later_walk_is_an_agent(self):
        said, taken = self.signalled(CIRCLING, AGENT)
        self.assertEqual((said, taken), ("an agent, claude, is among its parent processes", 2))

    def test_a_circle_in_all_three_walks_is_refused_as_before(self):
        said, taken = self.signalled(CIRCLING, CIRCLING, CIRCLING, CLEAR)
        self.assertEqual(taken, 3)
        self.assertEqual(said.split(" could not be read ")[1][:len(process_ancestry.CIRCLE) + 1],
                         f"({process_ancestry.CIRCLE}")

    def test_no_other_unreadable_link_is_tried_again(self):
        class Shut(dict):
            def get(self, pid):
                raise process_ancestry.Unreadable("access is denied")

        said, taken = self.signalled(Shut(), CLEAR)
        self.assertEqual(taken, 1)
        self.assertIn("access is denied", said)

    def test_a_reused_pid_whose_times_are_known_is_cut_at_the_first_walk(self):
        cut = {**CIRCLING, 7: (real_parent(5, 100, 200), ["pwsh"])}
        self.assertEqual(self.signalled(cut, CIRCLING), (None, 1))

    @unittest.skipUnless(os.name == "nt", "GetProcessTimes is Windows")
    def test_on_windows_a_process_start_is_read_and_a_parent_is_not_younger(self):
        from process_ancestry_read import windows_created
        mine = windows_created(os.getpid())
        self.assertIsNotNone(mine)
        parent = windows_created(os.getppid())
        self.assertTrue(parent is None or parent <= mine)


if __name__ == "__main__":
    unittest.main()
