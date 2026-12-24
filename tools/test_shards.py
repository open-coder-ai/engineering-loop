"""Run one shard of the test suite: every test (module.Class.method) is in exactly one of the COUNT shards.

python3 tools/test_times_drift.py prints how far tools/test_times.json is from the tests found.
A shard runs its tests in one process for each CPU. Every process has its own HOME and temporary folder, so tests that
write there cannot meet the tests of another process.
"""
import concurrent.futures
import glob
import hashlib
import json
import os
import pathlib
import re
import statistics
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_alone  # noqa: E402  (beside this file: what runs before and after the workers)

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


def load_test_times(path=TIMES):
    """Return the measured seconds of each test, as {test id: seconds}."""
    with open(path, encoding="utf-8") as handle:
        return json.load(handle).get("tests", {})


def flatten(suite_):
    """Return the id of every test in a suite, in order."""
    found = []
    for item in suite_:
        found += flatten(item) if isinstance(item, unittest.TestSuite) else [item.id()]
    return found


FOUND = {}  # (module names, tests folder) -> keys found: discovery imports every module; it does not change


def test_ids(names=None, tests=TESTS):
    """Return the key of every test of the named modules (default all); see found_ids, which this caches."""
    at = (tuple(names) if names is not None else None, tests)
    if at not in FOUND:
        FOUND[at] = found_ids(names, tests)
    return list(FOUND[at])


def found_ids(names=None, tests=TESTS):
    """Return the key of every test of the named modules (default all), found the way `unittest discover` finds them.

    The key is the test's id. A class a module imports from another is found in both, so its tests are found twice and
    run twice (as `unittest discover` runs them); the repeat gets "#2", "#3" after its id, so each found test has a key.
    """
    loader = unittest.TestLoader()
    found, seen = [], {}
    for name in modules(tests) if names is None else names:
        for each in flatten(loader.discover(tests, pattern=f"{name}.py", top_level_dir=tests)):
            seen[each] = seen.get(each, 0) + 1
            found.append(each if seen[each] == 1 else f"{each}#{seen[each]}")
    return found


def test_id(key):
    """Return the test id of a key from test_ids()."""
    return key.split("#")[0]


def split(ids, count, times):
    """Return COUNT lists of test ids: longest first, each into the list with the least time so far.

    A test with no measured time counts as the median of the measured ones; the lists keep discovery order.
    """
    median = statistics.median(times.values()) if times else 1.0
    seconds = {name: float(times.get(name, median)) for name in ids}
    loads, bins = [0.0] * count, [[] for _ in range(count)]
    for name in sorted(seconds, key=lambda name: (-seconds[name], name)):
        target = min(range(count), key=lambda number: (loads[number], number))
        loads[target] += seconds[name]
        bins[target].append(name)
    order = {name: place for place, name in enumerate(ids)}
    return [sorted(each, key=order.__getitem__) for each in bins]


def shard_ids(index, count, names=None, times=None, tests=TESTS):
    """Return the ids of the tests of shard INDEX of COUNT (of the named modules, else all)."""
    if count < 1 or not 0 <= index < count:
        raise ValueError(f"shard {index} of {count}: the index runs from 0 to the count less one")
    return split(test_ids(names, tests), count, load_test_times() if times is None else times)[index]


def suite_of(ids):
    """Return the suite of the tests with these keys, in order (the tests folder is on the import path)."""
    loader = unittest.TestLoader()
    return unittest.TestSuite(loader.loadTestsFromName(test_id(name)) for name in ids)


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
        self.modules, self.began, self.tests = {}, 0.0, []

    def startTest(self, test):
        self.began = time.monotonic()
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        entry = self.modules.setdefault(type(test).__module__, [0, 0.0])
        entry[0] += 1
        entry[1] += time.monotonic() - self.began
        self.tests.append([test.id(), round(time.monotonic() - self.began, 3)])


def work(ids, out):
    """Run the tests with these ids in this process; write {id: seconds} to the file OUT; return 0 if all passed."""
    sys.path.insert(0, TESTS)
    result = unittest.TextTestRunner(resultclass=Timed).run(suite_of(ids))
    with open(out, "w", encoding="utf-8") as handle:
        json.dump({"tests": result.tests, "passed": result.wasSuccessful()}, handle)
    return 0 if result.wasSuccessful() else 1


def launch(number, ids, folder):
    """Run one worker process on the ids with its own HOME and temporary folder; return (its output, its times)."""
    home, scratch = (os.path.join(folder, f"{kind}{number}") for kind in ("home", "tmp"))
    os.makedirs(home)
    os.makedirs(scratch)
    listing, out = (os.path.join(folder, f"{kind}{number}.json") for kind in ("ids", "out"))
    with open(listing, "w", encoding="utf-8") as handle:
        json.dump(ids, handle)
    env = {**os.environ, "HOME": home, "USERPROFILE": home, "TMPDIR": scratch, "TEMP": scratch, "TMP": scratch}
    done = subprocess.run([sys.executable, os.path.abspath(__file__), "--worker", listing, out], env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                          errors="replace", check=False)
    try:
        with open(out, encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError):
        found = {"tests": [], "passed": False}
    return done.stdout, found


def run_parallel(ids, times, jobs):
    """Run the ids in JOBS workers, then those that judge a time alone (test_alone); return (all passed, seconds)."""
    alone = test_alone.alone(ids)
    rest = [key for key in ids if key not in set(alone)]
    parts = [part for part in split(rest, max(1, min(jobs, len(rest))), times) if part]
    seconds, passed = {}, True
    with tempfile.TemporaryDirectory() as folder:
        with concurrent.futures.ThreadPoolExecutor(len(parts) or 1) as pool:
            done = list(pool.map(lambda item: launch(*item, folder), enumerate(parts)))
        if alone:  # the pool has ended: nothing runs beside these
            done.append(launch(len(parts), alone, folder))
            parts.append(alone)
    for number, (text, found) in enumerate(done):
        kind = ", alone" if alone and number == len(parts) - 1 else ""
        print(f"--- worker {number + 1} of {len(parts)}: {len(parts[number])} tests{kind} ---", file=sys.stderr)
        print(text, file=sys.stderr, end="")
        ran = [(test_id(key), key) for key in parts[number]]
        matched = [item[0] for item in found["tests"]] == [name for name, _ in ran]
        seconds.update({key: item[1] for (_, key), item in zip(ran, found["tests"])})
        passed = passed and found["passed"] and matched
    return passed, seconds


def report(seconds):
    """Print, for each module, the seconds and tests it ran, slowest first: the lines times_from_logs reads."""
    found = {}
    for name, value in seconds.items():
        entry = found.setdefault(test_id(name).split(".")[0], [0, 0.0])
        entry[0] += 1
        entry[1] += value
    for name, (count, total) in sorted(found.items(), key=lambda item: -item[1][1]):
        print(f"{total:8.1f} s {count:5d} tests  {name}", file=sys.stderr)


def plugin_files(folder=os.path.join(ROOT, "plugins")):
    """Return {path: hash} of the plugin's files, so that a run can tell a test changed one."""
    paths = glob.glob(os.path.join(folder, "**"), recursive=True, include_hidden=True)
    return {path: hashlib.sha256(pathlib.Path(path).read_bytes()).digest()
            for path in paths if os.path.isfile(path) and "__pycache__" not in path}


def main(argv):
    """Run shard argv[0] of argv[1] (of the modules named after them, else all); 0 only if every test passed."""
    if argv[:1] == ["--worker"]:
        with open(argv[1], encoding="utf-8") as handle:
            return work(json.load(handle), argv[2])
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
        times = load_test_times()
        ids = shard_ids(int(argv[0]), int(argv[1]), wanted, times)
    except (IndexError, ValueError) as error:
        print(f"usage: test_shards.py INDEX COUNT [MODULE ...] ({error})", file=sys.stderr)
        return 2
    jobs = int(os.environ.get("TEST_JOBS") or os.cpu_count() or 1)
    print(f"shard {argv[0]} of {argv[1]}: {len(ids)} tests in {jobs} processes", file=sys.stderr)
    if os.name == "nt":
        test_alone.warm()
    started, before = time.monotonic(), plugin_files()
    passed, seconds = run_parallel(ids, times, jobs)
    after = plugin_files()
    if changed := sorted(name for name, _ in before.items() ^ after.items()):
        print(f"REFUSED: the tests changed the plugin's own files: {', '.join(changed[:20])}", file=sys.stderr)
        passed = False
    report(seconds)
    if os.environ.get("TEST_TIMES_OUT"):
        with open(os.environ["TEST_TIMES_OUT"], "w", encoding="utf-8") as handle:
            json.dump(seconds, handle)
    print(f"shard {argv[0]} of {argv[1]}: {len(seconds)} of {len(ids)} tests ran in "
          f"{time.monotonic() - started:.1f} s", file=sys.stderr)
    return 0 if passed and ids and len(seconds) == len(ids) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
