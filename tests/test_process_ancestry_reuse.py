"""WIN-H: on Windows a parent pid that a younger process now holds is not the parent, so the walk ends and does not
loop (it read "its parent process 948 could not be read" in a run where the chain looped through a reused pid)."""
import os
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import process_ancestry  # noqa: E402
from process_ancestry_read import real_parent  # noqa: E402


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

    @unittest.skipUnless(os.name == "nt", "GetProcessTimes is Windows")
    def test_on_windows_a_process_start_is_read_and_a_parent_is_not_younger(self):
        from process_ancestry_read import windows_created
        mine = windows_created(os.getpid())
        self.assertIsNotNone(mine)
        parent = windows_created(os.getppid())
        self.assertTrue(parent is None or parent <= mine)


if __name__ == "__main__":
    unittest.main()
