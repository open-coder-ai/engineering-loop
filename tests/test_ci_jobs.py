"""ci.yml runs the Windows suite only when started by hand, and the suite as shards that cover it exactly once."""
import contextlib
import importlib.util
import io
import os
import re
import sys
import tempfile
import types
import unittest
from unittest import mock

from test_workflows import ROOT, read, strip_comments
import helpers  # noqa: F401  (sets the suite's own HOME and git config)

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
    """Return, for each of COUNT shards, the seconds its tests took (added up: one process) in the run test_times.json has."""
    times = test_shards.load_test_times()
    median = sorted(times.values())[len(times) // 2]
    return [sum(times.get(key, median) for key in test_shards.shard_ids(index, count, names, times))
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

    def test_the_shards_together_run_every_test_once_and_none_is_empty(self):
        parts = [test_shards.shard_ids(index, self.count) for index in self.indexes]
        self.assertEqual(sorted(key for part in parts for key in part), sorted(test_shards.test_ids()))
        self.assertNotIn(0, [len(part) for part in parts])

    def test_the_timeout_is_above_the_slowest_shards_measured_time_at_the_windows_rate(self):
        """Linux seconds of the slowest shard times the Windows-to-Linux rate of the timed runs; 360 is GitHub's limit."""
        slowest = max(shard_seconds(self.count)) * WINDOWS_SLOWDOWN
        self.assertGreater(self.minutes * 60, slowest)
        self.assertLessEqual(self.minutes, 360, "GitHub ends a hosted job at 360 minutes")

    def test_one_job_at_the_windows_rate_would_not_fit_so_the_suite_stays_split(self):
        count = unittest.TestLoader().discover(TESTS, top_level_dir=TESTS).countTestCases()
        self.assertGreater(count * WINDOWS_SECONDS / WINDOWS_TESTS, 0.75 * 360 * 60)
        self.assertGreater(self.count, 1)


def discovered_ids(suite):
    """Return the id of every test in a suite, one entry per test."""
    return test_shards.flatten(suite)


class ParallelWorkers(unittest.TestCase):
    """A shard runs its tests in worker processes that share neither HOME nor a temporary folder."""

    def test_each_worker_gets_its_own_home_and_temporary_folder_and_the_parent_keeps_its_own(self):
        seen = []

        def fake(argv, env, **_):
            seen.append(env)
            with open(argv[-1], "w", encoding="utf-8") as handle:
                handle.write('{"tests": [["a.A.t", 0.1]], "passed": true}')
            return types.SimpleNamespace(stdout="")

        before = os.environ.get("HOME")
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(test_shards.subprocess, "run", fake):
            test_shards.launch(1, ["a.A.t"], folder)
            test_shards.launch(2, ["a.A.t"], folder)
        self.assertEqual(len(seen), 2)
        for name in ("HOME", "TMPDIR"):
            self.assertNotEqual(seen[0][name], seen[1][name])
            self.assertNotEqual(seen[0][name], before)
        self.assertEqual(os.environ.get("HOME"), before)

    def test_a_failing_or_missing_or_crashed_worker_fails_the_shard(self):
        def run(found):
            with mock.patch.object(test_shards, "launch", return_value=("", found)), \
                    contextlib.redirect_stderr(io.StringIO()):
                return test_shards.run_parallel(["a.A.t", "a.A.u"], {}, 1)[0]

        self.assertTrue(run({"tests": [["a.A.t", 0.1], ["a.A.u", 0.1]], "passed": True}))
        self.assertFalse(run({"tests": [["a.A.t", 0.1], ["a.A.u", 0.1]], "passed": False}))
        self.assertFalse(run({"tests": [["a.A.t", 0.1]], "passed": True}), "a test that did not run")
        self.assertFalse(run({"tests": [], "passed": False}), "a worker that crashed")

    def test_the_tests_are_split_over_the_workers_with_none_run_twice_or_lost(self):
        ids = test_shards.test_ids(["test_loop_paths", "test_check_task"])
        with mock.patch.object(test_shards, "launch", side_effect=lambda n, part, folder: (
                "", {"tests": [[test_shards.test_id(key), 0.1] for key in part], "passed": True})) as launched, \
                contextlib.redirect_stderr(io.StringIO()):
            passed, seconds = test_shards.run_parallel(ids, {}, 3)
        self.assertTrue(passed)
        self.assertEqual(sorted(seconds), sorted(ids))
        self.assertEqual(launched.call_count, 3)

    def test_two_real_workers_run_real_tests_and_report_their_seconds(self):
        ids = test_shards.test_ids(["test_loop_paths", "test_ai_signals"])
        with contextlib.redirect_stderr(io.StringIO()):
            passed, seconds = test_shards.run_parallel(ids, {}, 2)
        self.assertTrue(passed)
        self.assertEqual(sorted(seconds), sorted(ids))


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

    def test_the_whole_suite_is_the_discovered_tests_each_in_exactly_one_shard(self):
        whole = unittest.TestLoader().discover(TESTS, top_level_dir=TESTS)
        count = len(self.indexes)
        parts = [test_shards.shard_ids(index, count) for index in self.indexes]
        ran = [key for part in parts for key in part]
        self.assertEqual(len(ran), whole.countTestCases(), "the shards run as many tests as discovery finds")
        self.assertEqual(len(ran), len(set(ran)), "a test key is in one shard only")
        self.assertEqual(sorted(ran), sorted(test_shards.test_ids()))
        self.assertEqual(sorted(test_shards.test_id(key) for key in ran), sorted(discovered_ids(whole)))
        self.assertNotIn(0, [len(part) for part in parts])
        self.assertNotIn("unittest.loader", {test_shards.test_id(key).split(".")[0] for key in ran})

    def test_every_test_id_is_found_by_name_so_a_worker_can_load_it(self):
        keys = test_shards.test_ids()
        loaded = test_shards.suite_of(keys)
        self.assertEqual(loaded.countTestCases(), len(keys))
        self.assertEqual(test_shards.flatten(loaded), [test_shards.test_id(k) for k in keys])

    def test_a_class_found_in_two_modules_keeps_a_key_for_each_find(self):
        keys = test_shards.test_ids(["test_project_step", "test_project_step_record"])
        repeats = [key for key in keys if "#" in key]
        self.assertTrue(repeats)
        self.assertEqual(len(keys), len(set(keys)))
        for key in repeats:
            self.assertIn(test_shards.test_id(key), keys)

    def test_any_split_of_any_ids_keeps_each_id_once(self):
        ids = [f"test_m.C.test_{letter}" for letter in "hgfedcba"]
        for count in range(1, 11):
            parts = test_shards.split(ids, count, {})
            self.assertEqual(sorted(key for part in parts for key in part), sorted(ids), count)

    def test_an_unmeasured_test_counts_as_the_median_and_the_split_follows_the_times(self):
        times = {"a.A.t": 100.0, "a.A.u": 10.0, "a.A.v": 10.0, "a.A.w": 10.0}
        self.assertEqual(test_shards.split(["a.A.t", "a.A.u", "a.A.v", "a.A.w"], 2, times),
                         [["a.A.t"], ["a.A.u", "a.A.v", "a.A.w"]])
        parts = test_shards.split(["a.A.t", "a.A.new"], 2, times)
        self.assertEqual(sorted(sum(parts, [])), ["a.A.new", "a.A.t"])

    def test_most_tests_have_a_measured_time_and_no_one_test_is_over_a_shards_share(self):
        times = test_shards.load_test_times()
        keys = set(test_shards.test_ids())
        measured = len(keys & set(times))
        self.assertGreaterEqual(measured, 0.95 * len(keys), "refresh the times: too many tests have none (median)")
        share = sum(times.values()) / select_tests.FULL_SHARDS
        self.assertLess(max(times.values()), share, "one test must not bound a shard")
        modules = test_shards.load_times()
        by_module = [sum(test_shards.estimates(test_shards.modules()[i::16], modules).values()) for i in range(16)]
        self.assertLess(max(shard_seconds(16)), max(by_module))
        self.assertLess(max(shard_seconds(16)), 1.1 * share + max(times.values()))

    def test_the_committed_module_times_name_only_modules_that_exist(self):
        self.assertEqual(sorted(set(test_shards.load_times()) - set(test_shards.modules())), [])

    def test_a_module_with_no_measurement_counts_as_the_median_in_the_module_estimate(self):
        times = {"test_a": 100.0, "test_b": 10.0, "test_c": 10.0, "test_d": 10.0}
        self.assertEqual(test_shards.estimates(["test_a", "test_new"], times)["test_new"], 10.0)
        self.assertEqual(test_shards.shard(0, 2, ["test_a", "test_b", "test_c", "test_d"], times), ["test_a"])

    def test_times_are_read_from_the_lines_a_shard_prints(self):
        log = "2026-12-04T12:12:27Z   55.4 s     4 tests  test_dry_run_hook_mark\nnoise\n   0.0 s    1 tests  test_x\n"
        self.assertEqual(test_shards.times_from_logs([log]), {"test_dry_run_hook_mark": 55.4, "test_x": 0.0})

    def test_a_shard_outside_the_count_is_refused(self):
        for index, count in ((4, 4), (-1, 4), (0, 0), (1, -1)):
            with self.assertRaises(ValueError):
                test_shards.shard(index, count)
            with self.assertRaises(ValueError):
                test_shards.shard_ids(index, count)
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
