"""Run one shard of the test suite: every tests/test_*.py module is in exactly one of the COUNT shards."""
import glob
import json
import os
import re
import statistics
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, "tests")
TIMES = os.path.join(ROOT, "tools", "test_times.json")


def modules(tests=TESTS):
    """Return the name of every test module in the tests folder, sorted."""
    return sorted(os.path.basename(path)[:-3] for path in glob.glob(os.path.join(tests, "test_*.py")))


def load_times(path=TIMES):
    """Return the measured seconds of each test module, as {module name: seconds}."""
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)["seconds"]


def estimates(names, times=None):
    """Return {name: seconds} for each name: its measured time, or the median of all the measured ones."""
    times = load_times() if times is None else times
    median = statistics.median(times.values()) if times else 1.0
    return {name: float(times.get(name, median)) for name in names}


def shard(index, count, names=None, times=None):
    """Return the modules of shard INDEX of COUNT: longest first, each into the shard with the least time so far."""
    if count < 1 or not 0 <= index < count:
        raise ValueError(f"shard {index} of {count}: the index runs from 0 to the count less one")
    seconds = estimates(modules() if names is None else names, times)
    loads, bins = [0.0] * count, [[] for _ in range(count)]
    for name in sorted(seconds, key=lambda name: (-seconds[name], name)):
        target = min(range(count), key=lambda number: (loads[number], number))
        loads[target] += seconds[name]
        bins[target].append(name)
    return sorted(bins[index])


def suite(names, tests=TESTS):
    """Return the tests of the named modules, found the way `unittest discover -s tests` finds them."""
    loader = unittest.TestLoader()
    return unittest.TestSuite(loader.discover(tests, pattern=f"{name}.py", top_level_dir=tests) for name in names)


def times_from_logs(texts):
    """Return {module: seconds} read from the per-module lines a shard prints ("  12.3 s   45 tests  test_name")."""
    found = {}
    for text in texts:
        for line in text.splitlines():
            match = re.search(r"\s([\d.]+) s\s+\d+ tests\s+(test_\w+)\s*$", line)
            if match:
                found[match.group(2)] = round(float(match.group(1)), 1)
    return dict(sorted(found.items()))


class Timed(unittest.TextTestResult):
    """A text result that also keeps, for each module, how many tests ran and the seconds they took."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.modules, self.began = {}, 0.0

    def startTest(self, test):
        self.began = time.monotonic()
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        entry = self.modules.setdefault(type(test).__module__, [0, 0.0])
        entry[0] += 1
        entry[1] += time.monotonic() - self.began


def main(argv):
    """Run shard argv[0] of argv[1] (of the modules named after them, else all); 0 only if every test passed."""
    if argv[:1] == ["--times-from"]:
        logs = []
        for path in argv[1:]:
            with open(path, encoding="utf-8", errors="replace") as handle:
                logs.append(handle.read())
        print(json.dumps(times_from_logs(logs), indent=1))
        return 0
    try:
        wanted = argv[2:] or None
        unknown = sorted(set(wanted or []) - set(modules()))
        if unknown:
            raise ValueError(f"no such test module: {' '.join(unknown)}")
        names = shard(int(argv[0]), int(argv[1]), wanted)
    except (IndexError, ValueError) as error:
        print(f"usage: test_shards.py INDEX COUNT [MODULE ...] ({error})", file=sys.stderr)
        return 2
    print(f"shard {argv[0]} of {argv[1]}: {len(names)} modules: {' '.join(names)}", file=sys.stderr)
    result = unittest.TextTestRunner(resultclass=Timed).run(suite(names))
    for name, (count, seconds) in sorted(result.modules.items(), key=lambda item: -item[1][1]):
        print(f"{seconds:8.1f} s {count:5d} tests  {name}", file=sys.stderr)
    return 0 if result.wasSuccessful() and result.testsRun else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
