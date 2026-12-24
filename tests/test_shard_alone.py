"""A shard runs the tests that judge a time alone, after its workers, and each test still exactly once."""
import contextlib
import io
import os
import sys
import threading
import unittest
from unittest import mock

import helpers  # noqa: F401  (sets the suite's own HOME and git config)

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import test_alone  # noqa: E402
import test_shards  # noqa: E402


class Alone(unittest.TestCase):
    """Which tests run alone, and when."""

    def test_a_shard_runs_its_ids_exactly_once_and_the_timed_ones_after_the_workers_have_ended(self):
        ids = test_shards.shard_ids(0, 8)
        lock, running, launched = threading.Lock(), set(), []

        def fake(number, part, folder):
            with lock:
                launched.append((list(part), set(running)))
                running.add(number)
            found = {"tests": [[test_shards.test_id(key), 0.1] for key in part], "passed": True}
            with lock:
                running.discard(number)
            return "", found

        with mock.patch.object(test_shards, "launch", fake), contextlib.redirect_stderr(io.StringIO()):
            passed, seconds = test_shards.run_parallel(ids, test_shards.load_test_times(), 4)
        self.assertTrue(passed)
        self.assertEqual(sorted(key for part, _ in launched for key in part), sorted(ids))
        self.assertEqual(sorted(seconds), sorted(ids))
        last, beside = launched[-1]
        self.assertEqual((last, beside), (test_alone.alone(ids), set()))
        self.assertEqual(test_alone.alone([key for part, _ in launched[:-1] for key in part]), [])

    def test_the_three_kinds_of_time_bound_are_found_by_source(self):
        keys = ["test_gate_clock_seeds.SameAnswer.test_ten_hash_seeds_give_one_answer",
                "test_select_checks.SelectChecks."
                "test_two_thousand_small_json_files_over_32_mb_in_all_are_cut_noted_and_the_run_goes_on",
                "test_check_backlog.Approval.test_a_long_unbroken_word_in_a_budget_line_is_read_in_linear_time"]
        self.assertEqual(test_alone.alone(keys), keys)

    def test_every_test_that_times_something_is_judged_by_source_listed_or_named_as_untimed(self):
        ids = test_shards.test_ids()
        timed = set(test_alone.alone(ids))
        unsorted_ = [key for key in ids if key not in timed and not test_alone.named(key, test_alone.UNTIMED)
                     and test_alone.CLOCK.search(test_alone.source(key))]
        self.assertEqual(unsorted_, [], "put each in LISTED or UNTIMED of tools/test_alone.py")

    def test_every_listed_name_is_a_test_that_exists(self):
        ids = test_shards.test_ids()
        for name in sorted(test_alone.LISTED | test_alone.UNTIMED):
            self.assertTrue(any(test_alone.named(key, {name}) for key in ids), name)


if __name__ == "__main__":
    unittest.main()
