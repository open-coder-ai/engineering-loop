"""ci.yml runs the Windows job only when started by hand, and the Linux suite as shards that cover it exactly once."""
import importlib.util
import os
import re
import unittest

from test_workflows import ROOT, read, strip_comments

CI = os.path.join(ROOT, ".github", "workflows", "ci.yml")
# The slowest of eight shards on a hosted runner: 1007 s for 456 tests (job 144817360917, pull request 156; the
# eight ran 2657 tests in 3022 s of job time). One module, test_project_run, took 754 s of it.
MEASURED_SHARD_SECONDS = 1007
# Windows: the slowest timed hosted run, 2505 tests in 17243 s (windows-2025, job 142504177237).
WINDOWS_TESTS, WINDOWS_SECONDS = 2505, 17243
TESTS = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("test_shards", os.path.join(ROOT, "tools", "test_shards.py"))
test_shards = importlib.util.module_from_spec(spec)
spec.loader.exec_module(test_shards)


def job(name):
    """Return the text of one job of ci.yml, comments removed."""
    text = strip_comments(read(CI))
    start = text.index(f"\n  {name}:\n")
    following = re.search(r"(?m)^  [\w-]+:\s*$", text[start + 2:])
    return text[start:start + 2 + following.start()] if following else text[start:]


class WindowsJobRuns(unittest.TestCase):
    """Owner decision 2026-12-01: the Windows job runs only when started by hand; Linux on every pull request."""

    def test_the_windows_jobs_only_trigger_is_workflow_dispatch(self):
        windows = job("script-tests-windows")
        self.assertEqual(re.findall(r"(?m)^    if: (.*)$", windows), ["github.event_name == 'workflow_dispatch'"])
        self.assertNotIn("needs:", windows)
        self.assertNotIn("\n  changes:\n", strip_comments(read(CI)))

    def test_the_linux_jobs_run_on_every_pull_request_and_push_to_main(self):
        text = strip_comments(read(CI))
        self.assertRegex(text, r"(?m)^  pull_request:\s*$")
        self.assertRegex(text, r"(?m)^  push:\n    branches: \[main\]$")
        for name in ("script-tests-shard", "plugin-validate"):
            self.assertNotIn("if:", job(name), name)
        self.assertEqual(re.findall(r"(?m)^ *if: (.*)$", job("script-tests")), ["always()"])


class JobSettings(unittest.TestCase):
    """Full history on Windows as on Linux, and a suite timeout above the measured suite time."""

    def test_the_windows_job_checks_out_full_history(self):
        self.assertIn("fetch-depth: 0", job("script-tests-windows"))

    def test_a_shards_timeout_is_30_minutes_and_above_the_slowest_measured_shard(self):
        minutes = int(re.search(r"timeout-minutes:\s*(\d+)", job("script-tests-shard")).group(1))
        self.assertEqual(minutes, 30)
        self.assertGreater(minutes * 60, MEASURED_SHARD_SECONDS)

    def test_the_windows_suite_timeout_is_above_the_measured_rate_times_the_suite(self):
        minutes = int(re.search(r"timeout-minutes:\s*(\d+)", job("script-tests-windows")).group(1))
        count = unittest.TestLoader().discover(TESTS, top_level_dir=TESTS).countTestCases()
        self.assertGreater(minutes * 60, count * WINDOWS_SECONDS / WINDOWS_TESTS)
        self.assertLessEqual(minutes, 360, "GitHub ends a hosted job at 360 minutes")


def discovered(suite):
    """Return the module name of every test in a suite, one entry per test."""
    names = []
    for item in suite:
        names += discovered(item) if isinstance(item, unittest.TestSuite) else [type(item).__module__]
    return names


class Shards(unittest.TestCase):
    """The shards run every test module of the suite exactly once, and the check passes only when all of them do."""

    def setUp(self):
        shard = job("script-tests-shard")
        self.indexes = [int(n) for n in re.search(r"(?m)^ +shard: \[([\d, ]+)\]$", shard).group(1).split(",")]
        self.count = int(re.search(r'(?m)^ +run: python3 tools/test_shards\.py "\$SHARD" (\d+)$', shard).group(1))

    def test_the_matrix_runs_each_shard_of_the_count_once(self):
        self.assertEqual(self.indexes, list(range(self.count)))
        self.assertIn("        env:\n          SHARD: ${{ matrix.shard }}\n", job("script-tests-shard"))
        self.assertIn("fetch-depth: 0", job("script-tests-shard"))

    def test_the_shards_together_are_the_discovered_modules_and_none_is_in_two(self):
        whole = unittest.TestLoader().discover(TESTS, top_level_dir=TESTS)
        modules = set(discovered(whole))
        self.assertNotIn("unittest.loader", modules, "a module failed to load")
        ran = [name for index in self.indexes for name in test_shards.shard(index, self.count)]
        self.assertEqual(sorted(ran), sorted(modules))
        self.assertEqual(len(ran), len(set(ran)))
        files = {name[:-3] for name in os.listdir(TESTS) if name.startswith("test_") and name.endswith(".py")}
        self.assertEqual(set(ran), files)

    def test_the_shards_run_as_many_tests_as_the_whole_suite(self):
        whole = unittest.TestLoader().discover(TESTS, top_level_dir=TESTS).countTestCases()
        parts = [test_shards.suite(test_shards.shard(index, self.count)).countTestCases() for index in self.indexes]
        self.assertEqual(sum(parts), whole)
        self.assertNotIn(0, parts)

    def test_any_split_of_any_names_keeps_each_name_once(self):
        names = [f"test_{letter}" for letter in "hgfedcba"]
        for count in range(1, 11):
            ran = [name for index in range(count) for name in test_shards.shard(index, count, names)]
            self.assertEqual(sorted(ran), sorted(names), count)

    def test_a_shard_outside_the_count_is_refused(self):
        for index, count in ((4, 4), (-1, 4), (0, 0), (1, -1)):
            with self.assertRaises(ValueError):
                test_shards.shard(index, count)
        self.assertEqual(test_shards.main(["4", "4"]), 2)
        self.assertEqual(test_shards.main([]), 2)

    def test_the_check_passes_only_when_every_shard_passed(self):
        final = job("script-tests")
        self.assertIn("    needs: script-tests-shard\n", final)
        self.assertIn("          SHARDS: ${{ needs.script-tests-shard.result }}\n", final)
        self.assertIn('        run: test "$SHARDS" = success\n', final)
        self.assertNotIn("continue-on-error", strip_comments(read(CI)))
        self.assertIn("fail-fast: false", job("script-tests-shard"))


if __name__ == "__main__":
    unittest.main()
