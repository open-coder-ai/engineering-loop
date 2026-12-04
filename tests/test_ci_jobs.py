"""ci.yml runs the Windows suite only when started by hand, and the suite as shards that cover it exactly once."""
import importlib.util
import os
import re
import sys
import unittest

from test_workflows import ROOT, read, strip_comments

CI = os.path.join(ROOT, ".github", "workflows", "ci.yml")
# The slowest of the eight shards of the first split on a hosted runner: 1007 s for 456 tests (job 144817360917,
# pull request 156). One module, test_project_run, took 754 s of it (858 s in the run tools/test_times.json is from).
MEASURED_SHARD_SECONDS = 1007
# Windows: the slowest timed hosted run, 2505 tests in 17243 s (windows-2025, job 142504177237). The Linux run that
# tools/test_times.json is from ran 2875 tests in 3702 s, so a test took 5.34 times as long on Windows.
WINDOWS_TESTS, WINDOWS_SECONDS = 2505, 17243
LINUX_TESTS, LINUX_SECONDS = 2875, 3702.4
WINDOWS_SLOWDOWN = (WINDOWS_SECONDS / WINDOWS_TESTS) / (LINUX_SECONDS / LINUX_TESTS)
TESTS = os.path.dirname(os.path.abspath(__file__))


def tool(name):
    """Load tools/<name>.py as a module."""
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "tools", f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(name, module)
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, os.path.join(ROOT, "tools"))
test_shards = tool("test_shards")
select_tests = tool("select_tests")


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
        self.assertRegex(text, r"(?m)^  pull_request:\n    types: \[opened, synchronize, reopened, ready_for_review\]$")
        self.assertRegex(text, r"(?m)^  push:\n    branches: \[main\]$")
        for name in ("plan", "script-tests-shard", "plugin-validate"):
            self.assertNotIn("if:", job(name), name)
        self.assertEqual(re.findall(r"(?m)^ *if: (.*)$", job("script-tests")), ["always()"])

    def test_the_check_script_pins_the_trigger_types_the_tiers_need(self):
        """A pull request marked ready must start a run: that is the push that runs the whole suite."""
        types = re.search(r"(?m)^  pull_request:\n    types: \[(.*)\]$", strip_comments(read(CI))).group(1)
        self.assertEqual(sorted(types.split(", ")), ["opened", "ready_for_review", "reopened", "synchronize"])


class JobSettings(unittest.TestCase):
    """Full history on Windows as on Linux, and a shard timeout above the slowest shard's time."""

    def test_the_windows_job_checks_out_full_history(self):
        self.assertIn("fetch-depth: 0", job("script-tests-windows"))

    def test_a_shards_timeout_is_30_minutes_and_above_the_slowest_measured_shard(self):
        minutes = int(re.search(r"timeout-minutes:\s*(\d+)", job("script-tests-shard")).group(1))
        self.assertEqual(minutes, 30)
        self.assertGreater(minutes * 60, MEASURED_SHARD_SECONDS)
        self.assertGreater(minutes * 60, 1.5 * max(shard_seconds(select_tests.FULL_SHARDS)))

    def test_the_slowest_whole_suite_shard_is_under_20_minutes(self):
        self.assertLess(max(shard_seconds(select_tests.FULL_SHARDS)), 20 * 60)


def shard_seconds(count, names=None):
    """Return, for each of COUNT shards, the Linux seconds its modules took in the run test_times.json is from."""
    times = test_shards.load_times()
    return [sum(test_shards.estimates(test_shards.shard(index, count, names), times).values())
            for index in range(count)]


class WindowsShards(unittest.TestCase):
    """The Windows suite is split like the Linux one, and no shard needs more than the job's limit."""

    def setUp(self):
        windows = job("script-tests-windows")
        self.indexes = [int(n) for n in re.search(r"(?m)^ +shard: \[([\d, ]+)\]$", windows).group(1).split(",")]
        self.count = int(re.search(r"(?m)^ +run: python tools/test_shards\.py \$env:SHARD (\d+)$", windows).group(1))
        self.minutes = int(re.search(r"timeout-minutes:\s*(\d+)", windows).group(1))

    def test_the_matrix_runs_each_shard_of_the_count_once(self):
        self.assertEqual(self.indexes, list(range(self.count)))
        self.assertIn("        env:\n          SHARD: ${{ matrix.shard }}\n", job("script-tests-windows"))
        self.assertIn("fail-fast: false", job("script-tests-windows"))

    def test_the_shards_together_run_every_module_once_and_none_is_empty(self):
        ran = [name for index in self.indexes for name in test_shards.shard(index, self.count)]
        self.assertEqual(sorted(ran), test_shards.modules())
        self.assertNotIn(0, [test_shards.suite(test_shards.shard(i, self.count)).countTestCases() for i in self.indexes])

    def test_the_timeout_is_above_the_slowest_shards_measured_time_at_the_windows_rate(self):
        """Linux seconds of the slowest shard times the Windows-to-Linux rate of the timed runs; 360 is GitHub's limit."""
        slowest = max(shard_seconds(self.count)) * WINDOWS_SLOWDOWN
        self.assertGreater(self.minutes * 60, slowest)
        self.assertLessEqual(self.minutes, 360, "GitHub ends a hosted job at 360 minutes")

    def test_one_job_at_the_windows_rate_would_not_fit_so_the_suite_stays_split(self):
        count = unittest.TestLoader().discover(TESTS, top_level_dir=TESTS).countTestCases()
        self.assertGreater(count * WINDOWS_SECONDS / WINDOWS_TESTS, 0.75 * 360 * 60)
        self.assertGreater(self.count, 1)


def discovered(suite):
    """Return the module name of every test in a suite, one entry per test."""
    names = []
    for item in suite:
        names += discovered(item) if isinstance(item, unittest.TestSuite) else [type(item).__module__]
    return names


class Shards(unittest.TestCase):
    """The shards run every test module of the suite exactly once, and the check passes only when all of them do."""

    def setUp(self):
        self.shard = job("script-tests-shard")
        self.indexes = list(range(select_tests.FULL_SHARDS))

    def test_the_matrix_comes_from_the_plan_and_the_shard_gets_its_count_and_modules(self):
        self.assertIn("    needs: plan\n", self.shard)
        self.assertIn("        shard: ${{ fromJSON(needs.plan.outputs.shards) }}\n", self.shard)
        for line in ("          SHARD: ${{ matrix.shard }}\n", "          COUNT: ${{ needs.plan.outputs.count }}\n",
                     "          MODULES: ${{ needs.plan.outputs.modules }}\n"):
            self.assertIn(line, self.shard)
        self.assertIn('          python3 tools/test_shards.py "$SHARD" "$COUNT" "${names[@]}"\n', self.shard)
        self.assertIn("fetch-depth: 0", self.shard)
        self.assertEqual(self.indexes, list(range(16)))

    def test_the_whole_suite_is_the_discovered_modules_each_in_exactly_one_shard(self):
        whole = unittest.TestLoader().discover(TESTS, top_level_dir=TESTS)
        modules = set(discovered(whole))
        self.assertNotIn("unittest.loader", modules, "a module failed to load")
        ran = [name for index in self.indexes for name in test_shards.shard(index, len(self.indexes))]
        self.assertEqual(sorted(ran), sorted(modules))
        self.assertEqual(len(ran), len(set(ran)))
        files = {name[:-3] for name in os.listdir(TESTS) if name.startswith("test_") and name.endswith(".py")}
        self.assertEqual(set(ran), files)

    def test_the_shards_run_as_many_tests_as_the_whole_suite(self):
        whole = unittest.TestLoader().discover(TESTS, top_level_dir=TESTS).countTestCases()
        parts = [test_shards.suite(test_shards.shard(index, len(self.indexes))).countTestCases()
                 for index in self.indexes]
        self.assertEqual(sum(parts), whole)
        self.assertNotIn(0, parts)

    def test_any_split_of_any_names_keeps_each_name_once(self):
        names = [f"test_{letter}" for letter in "hgfedcba"]
        for count in range(1, 11):
            ran = [name for index in range(count) for name in test_shards.shard(index, count, names)]
            self.assertEqual(sorted(ran), sorted(names), count)

    def test_a_module_with_no_measurement_counts_as_the_median_and_the_split_follows_the_times(self):
        times = {"test_a": 100.0, "test_b": 10.0, "test_c": 10.0, "test_d": 10.0}
        self.assertEqual(test_shards.estimates(["test_a", "test_new"], times)["test_new"], 10.0)
        self.assertEqual(test_shards.shard(0, 2, ["test_a", "test_b", "test_c", "test_d"], times), ["test_a"])
        self.assertEqual(test_shards.shard(1, 2, ["test_a", "test_b", "test_c", "test_d"], times),
                         ["test_b", "test_c", "test_d"])

    def test_the_committed_times_name_only_modules_that_exist_and_the_split_beats_every_eighth_module(self):
        times = test_shards.load_times()
        self.assertEqual(sorted(set(times) - set(test_shards.modules())), [])
        by_name = [sum(test_shards.estimates(test_shards.modules()[i::16], times).values()) for i in range(16)]
        self.assertLess(max(shard_seconds(16)), max(by_name))

    def test_times_are_read_from_the_lines_a_shard_prints(self):
        log = "2026-12-04T12:12:27Z   55.4 s     4 tests  test_dry_run_hook_mark\nnoise\n   0.0 s    1 tests  test_x\n"
        self.assertEqual(test_shards.times_from_logs([log]), {"test_dry_run_hook_mark": 55.4, "test_x": 0.0})

    def test_a_shard_outside_the_count_is_refused(self):
        for index, count in ((4, 4), (-1, 4), (0, 0), (1, -1)):
            with self.assertRaises(ValueError):
                test_shards.shard(index, count)
        self.assertEqual(test_shards.main(["4", "4"]), 2)
        self.assertEqual(test_shards.main([]), 2)
        self.assertEqual(test_shards.main(["0", "1", "test_no_such_module"]), 2)

    def test_the_check_passes_only_when_the_plan_and_every_shard_passed_and_it_says_the_tier(self):
        final = job("script-tests")
        self.assertIn("    needs: [plan, script-tests-shard]\n", final)
        for line in ("          PLAN: ${{ needs.plan.result }}\n", "          SHARDS: ${{ needs.script-tests-shard.result }}\n",
                     "          TIER: ${{ needs.plan.outputs.tier }}\n", '          echo "tier: ${TIER:-unknown}"\n',
                     '          test "$PLAN" = success\n', '          test "$SHARDS" = success\n'):
            self.assertIn(line, final)
        self.assertNotIn("continue-on-error", strip_comments(read(CI)))
        self.assertIn("fail-fast: false", self.shard)

    def test_the_plan_job_runs_the_tool_with_only_the_event_the_draft_flag_and_the_base(self):
        plan = job("plan")
        for line in ("          EVENT: ${{ github.event_name }}\n", "          DRAFT: ${{ github.event.pull_request.draft }}\n",
                     "          BASE_SHA: ${{ github.event.pull_request.base.sha }}\n"):
            self.assertIn(line, plan)
        self.assertIn('python3 tools/select_tests.py "${args[@]}"', plan)
        self.assertNotIn("${{ github.event.pull_request.title", plan)
        for name in ("tier", "modules", "count", "shards", "summary"):
            self.assertIn(f"      {name}: ${{{{ steps.plan.outputs.{name} }}}}\n", plan)


if __name__ == "__main__":
    unittest.main()
