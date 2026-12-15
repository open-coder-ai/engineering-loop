"""Say how far tools/test_times.json is from the tests found: python3 tools/test_times_drift.py."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_shards as shards  # noqa: E402


def drift(keys=None, times=None, per_module=None, names=None):
    """Return how far the stored times are from the tests found: (untimed keys, timed ids that no longer exist,
    modules with no seconds). A test with no time counts as the median, so a share of them unbalances the shards."""
    keys = shards.test_ids(names) if keys is None else keys
    times = shards.load_test_times() if times is None else times
    per_module = shards.load_times() if per_module is None else per_module
    ids = {shards.test_id(key) for key in keys}
    untimed = sorted(key for key in keys if key not in times and shards.test_id(key) not in times)
    gone = sorted(name for name in times if shards.test_id(name) not in ids)
    bare = sorted(name for name in shards.modules() if name not in per_module)
    return untimed, gone, bare


def main():
    """Print the three counts; exit 0 (tests/test_shard_times.py holds the limits)."""
    untimed, gone, bare = drift()
    print(f"times drift: {len(untimed)} tests have no time, {len(gone)} timed tests no longer exist, "
          f"{len(bare)} modules have no module seconds")
    return 0


if __name__ == "__main__":
    sys.exit(main())
