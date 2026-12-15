"""tools/test_times.json stays close enough to the tests found that the shards stay balanced."""
import importlib.util
import os
import unittest

import helpers  # noqa: F401  (sets the suite's own HOME and git config)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("test_shards_tool", os.path.join(ROOT, "tools", "test_shards.py"))
shards = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shards)
UNTIMED_SHARE = 0.10  # a test with no time counts as the median: more than a tenth of them skews a shard
GONE_SHARE = 0.10


class Drift(unittest.TestCase):
    """drift() reads the stored times against a discovery of the tests."""

    def test_the_counts_come_from_the_keys_the_times_and_the_modules(self):
        untimed, gone, bare = shards.drift(["a.A.one", "a.A.two", "a.A.two#2"], {"a.A.one": 1.0, "a.A.old": 2.0},
                                           {"a": 1.0})
        self.assertEqual((untimed, gone), (["a.A.two", "a.A.two#2"], ["a.A.old"]))
        self.assertEqual(bare, [name for name in shards.modules() if name != "a"])

    def test_the_stored_times_cover_the_tests_found(self):
        keys = shards.test_ids()
        untimed, gone, bare = shards.drift(keys)
        self.assertLessEqual(len(untimed), UNTIMED_SHARE * len(keys),
                             f"{len(untimed)} of {len(keys)} tests have no time: refresh \"tests\" in "
                             "tools/test_times.json (the file's own source line says how)")
        self.assertLessEqual(len(gone), GONE_SHARE * len(keys),
                             f"{len(gone)} timed tests no longer exist: refresh \"tests\" in tools/test_times.json")
        self.assertLessEqual(len(bare), UNTIMED_SHARE * len(shards.modules()),
                             f"{len(bare)} modules have no module seconds: refresh \"seconds\"")


if __name__ == "__main__":
    unittest.main()
