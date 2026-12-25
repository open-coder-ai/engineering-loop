"""What a shard does apart from its workers: the slow first starts before them, and the tests that judge a time.

Those tests run after the workers have ended, one after the other in one process: beside three others, a bound of
seconds measures the machine's load as much as the code. A test judges a time when its source, or the source of a
function of the tests folder it calls, says so plainly (JUDGES), or when it is named in LISTED. A test that only reads
a clock is named in UNTIMED; tests/test_shard_alone.py fails for a clock-reading test that is in none of the three.
"""
import contextlib
import glob
import hashlib
import inspect
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

TESTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests")

NOW = r"time\.(?:monotonic|perf_counter|process_time|time)\(\)\s*-"
SPENT = r"(?:seconds|took|taken|elapsed|waited|spent|best|large|large_time|ratio|\w+_ratio)\b|ratio\(|min\(times"
JUDGES = re.compile(r"run_measured\(|\bgrowth\(|assertNotIn\(\s*[\"']could not finish"
                    r"|assertLess(?:Equal)?\([\s(]*(?:" + NOW + "|" + SPENT + ")")
# a stopwatch: a clock read kept to measure from, or a difference of two; a deadline (read + seconds) is not one
CLOCK = re.compile(r"time\.(?:monotonic|perf_counter|process_time)\(\)\s*-\s*[a-z_]"
                   r"|=\s*time\.(?:monotonic|perf_counter|process_time)\(\)(?!\s*[+-])")

LISTED = frozenset({  # judges a time, or fails when a limit of seconds runs out, in a way JUDGES does not see
    "test_gate_judging_time.ReadInTime.test_a_sixty_four_kibibyte_command_is_allowed",  # the gate's own clock
    "test_input_limits.PassClause.test_adversarial_reading_scales_linearly",
    "test_lean_check.Check.test_a_slow_suite_is_waited_for_and_never_checked_twice",  # what has run after one wait
    "test_project_stall.Watchdog",  # a session silent for some seconds is stopped
    "test_project_step.SignalWindows",  # counts the waits over 5 s
    "test_scrub_content.FailClosed.test_reference_lines_scale_linearly",
})
UNTIMED = frozenset({  # times something and bounds nothing by it, or by a bound no loaded machine reaches
    "test_check_backlog_bounds.Edges", "test_check_backlog_bounds.FollowUps", "test_check_backlog_bounds.Ordinary",
    "test_folder_backend.Measured",  # prints the seconds
    "test_gate_parse.DeadLock",
    "test_loop_md_bounded.Measure", "test_loop_md_bounded.Odd.test_a_missing_file_still_says_cannot_read",
    "test_run_in_checkout.Boxed.test_a_command_inside_the_deadline_keeps_its_exit_code",
    "test_run_in_checkout.Helper.test_a_command_inside_the_deadline_keeps_its_exit_code",
})


def functions(test):
    """Return the test's method and every function of the tests folder it names, directly or through one of those."""
    cls = type(test)
    found, todo = [], [getattr(cls, test._testMethodName, None)]
    while todo:
        function = inspect.unwrap(getattr(todo[-1], "__func__", todo.pop()))
        code = getattr(function, "__code__", None)
        if code is None or function in found or os.path.dirname(code.co_filename) != TESTS:
            continue
        found.append(function)
        for name in code.co_names:
            todo += [getattr(cls, name, None), function.__globals__.get(name)]
    return found


def source(key):
    """Return the text of the functions() of the test with this key; "" for one that cannot be loaded."""
    if TESTS not in sys.path:
        sys.path.insert(0, TESTS)
    tests = list(unittest.TestLoader().loadTestsFromName(key.split("#")[0]))
    return "\n".join(inspect.getsource(function) for test in tests for function in functions(test))


def named(key, names):
    """Say whether the test with this key is named: by its id, its class or its module."""
    parts = key.split("#")[0].split(".")
    return any(".".join(parts[:count]) in names for count in range(1, len(parts) + 1))


def alone(keys):
    """Return the keys, in their order, of the tests that judge a time."""
    return [key for key in keys if named(key, LISTED) or JUDGES.search(source(key))]


def warm():
    """On Windows, make the slow first starts before the workers compete for them; a failure here stops nothing."""
    sys.path.insert(0, TESTS)
    import helpers  # its stand-in program is built once, in the folder the workers share
    with tempfile.TemporaryDirectory() as folder, contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(["git", "init", "-q", folder], check=False)
        subprocess.run([sys.executable, helpers.SCRIPTS + "/loop_gate.py", "check", "commit", "--repo", folder])
        helpers.compiled_launcher()


def plugin_files(folder=os.path.join(os.path.dirname(TESTS), "plugins")):
    """Return {path: hash} of the plugin's files, so that a run can tell a test changed one."""
    paths = glob.glob(os.path.join(folder, "**"), recursive=True, include_hidden=True)
    return {path: hashlib.sha256(pathlib.Path(path).read_bytes()).digest()
            for path in paths if os.path.isfile(path) and "__pycache__" not in path}


def untouched(before):
    """Say whether the plugin's files are as plugin_files() found them before; name those a test changed."""
    changed = sorted({name for name, _ in before.items() ^ plugin_files().items()})
    if changed:
        print(f"REFUSED: the tests changed the plugin's own files: {', '.join(changed[:20])}", file=sys.stderr)
    return not changed
