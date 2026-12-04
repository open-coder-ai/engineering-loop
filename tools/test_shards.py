"""Run one shard of the test suite: every tests/test_*.py module is in exactly one of the COUNT shards."""
import glob
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, "tests")


def modules(tests=TESTS):
    """Return the name of every test module in the tests folder, sorted."""
    return sorted(os.path.basename(path)[:-3] for path in glob.glob(os.path.join(tests, "test_*.py")))


def shard(index, count, names=None):
    """Return the modules of shard INDEX of COUNT: every COUNT-th name of the sorted list, starting at INDEX."""
    if count < 1 or not 0 <= index < count:
        raise ValueError(f"shard {index} of {count}: the index runs from 0 to the count less one")
    return (modules() if names is None else sorted(names))[index::count]


def suite(names, tests=TESTS):
    """Return the tests of the named modules, found the way `unittest discover -s tests` finds them."""
    loader = unittest.TestLoader()
    return unittest.TestSuite(loader.discover(tests, pattern=f"{name}.py", top_level_dir=tests) for name in names)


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
    """Run shard argv[0] of argv[1]; exit 0 only when it ran at least one test and every test passed."""
    try:
        names = shard(int(argv[0]), int(argv[1]))
    except (IndexError, ValueError) as error:
        print(f"usage: test_shards.py INDEX COUNT ({error})", file=sys.stderr)
        return 2
    print(f"shard {argv[0]} of {argv[1]}: {len(names)} modules: {' '.join(names)}", file=sys.stderr)
    result = unittest.TextTestRunner(resultclass=Timed).run(suite(names))
    for name, (count, seconds) in sorted(result.modules.items(), key=lambda item: -item[1][1]):
        print(f"{seconds:8.1f} s {count:5d} tests  {name}", file=sys.stderr)
    return 0 if result.wasSuccessful() and result.testsRun else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
