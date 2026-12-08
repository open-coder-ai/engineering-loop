"""Tests for run_order.py: the order of recorded run-log events graded against a spec of ordered steps."""
import contextlib
import io
import json
import os
import random
import sys
import tempfile
import time
import unittest

from helpers import SCRIPTS, run_script, write

sys.path.insert(0, SCRIPTS)
import collect_run_summary  # noqa: E402
import run_order  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "run_order")
READ = ("red-before-builder-code", "red-before-implementation", "review-after-builder-code",
        "review-after-implementer", "spec-before-plan")
UNREAD = ("lock-before-implementation", "no-pull-request-before-record", "test-commit-before-implementation",
          "verify-on-stamped-commit")
BAD = ("BROKEN", "GATED")


class Log:
    """A run log written by collect_run_summary.py record, one call per event, as the orchestrator writes it."""

    def __init__(self, spec_dir):
        """Start an empty log in a spec folder."""
        self.spec_dir = spec_dir

    def rec(self, kind, **options):
        """Record one event through add_event, the writer 'record' calls, with record's red check first."""
        if kind == "red":
            assert not collect_run_summary.red_refusal(options["test"], options["output"]), options
        if "commit" in options:
            options["commit"] = [options["commit"]]
        collect_run_summary.add_event(self.spec_dir, kind, options)

    def run(self, stage, agent, task=None, returns=True):
        """Record the start and (unless returns is False) the return of one agent run."""
        extra = {"task": task} if task else {}
        self.rec("start", stage=stage, agent=agent, model="inherit", **extra)
        if returns:
            self.rec("agent", stage=stage, agent=agent, model="inherit", **extra)

    def red(self, task):
        """Record one red run for a task."""
        self.rec("red", task=task, test=f"tests/test_x.py::test_{task.lower()}",
                 output=f"FAILED tests/test_x.py::test_{task.lower()} - AssertionError: 1 != 2")

    def front(self):
        """Record the spec and plan stages."""
        self.rec("guardrails", policies="none (instructions only)")
        self.run("spec", "spec-critic-agent")
        self.run("plan", "planner-agent")
        self.run("plan", "plan-challenger-agent")

    def full_task(self, task, rounds=0, pin=False):
        """Record a full-path task: tests, red, implementer, reviewer, fix rounds, commit."""
        self.run("build", "test-author-agent", task)
        if not pin:
            self.red(task)
        self.run("build", "implementer-agent", task)
        self.run("build", "reviewer-agent", task)
        for _ in range(rounds):
            self.rec("fix-round", stage="build", task=task)
            self.run("build", "implementer-agent", task)
            self.run("build", "reviewer-agent", task)
        self.rec("task", task=task, path="full", declared=2, actual=2, commit="abc1234")

    def small_task(self, task, rounds=0):
        """Record a small-path task: builder tests run, red, builder code run, reviewer, commit."""
        self.run("build", "builder-agent", task)
        self.red(task)
        self.run("build", "builder-agent", task)
        self.run("build", "reviewer-agent", task)
        for _ in range(rounds):
            self.rec("fix-round", stage="build", task=task)
            self.run("build", "builder-agent", task)
            self.run("build", "reviewer-agent", task)
        self.rec("task", task=task, path="small", declared=1, actual=1, commit="abc1234")

    def back(self):
        """Record the verify and ship stages."""
        self.run("verify", "verifier-agent")
        self.rec("stage", stage="ship")


def ordinary(log, shape, rng):
    """Write one correct run of a shape; return the tasks of pin tests only."""
    log.front()
    tasks = [f"T{n:02d}" for n in range(1, rng.randint(2, 5) + 1)]
    pins = []
    if shape == "interleaved":
        for task in tasks:
            log.run("build", "test-author-agent", task)
            log.red(task)
        for task in tasks:
            log.rec("start", stage="build", agent="implementer-agent", task=task, model="inherit")
        for task in reversed(tasks):
            log.rec("agent", stage="build", agent="implementer-agent", task=task, model="inherit")
        for task in tasks:
            log.run("build", "reviewer-agent", task)
    for task in tasks if shape != "interleaved" else []:
        if shape == "small" or (shape == "mixed" and rng.random() < 0.5):
            log.small_task(task, rounds=rng.randint(0, 2))
        elif shape == "pin" and task == tasks[-1]:
            pins.append(task)
            log.full_task(task, pin=True)
        elif shape == "cancelled":
            log.run("build", "test-author-agent", task)
            log.red(task)
            log.rec("start", stage="build", agent="implementer-agent", task=task, model="inherit")
            log.rec("cancelled", stage="build", agent="implementer-agent", task=task)
            log.run("build", "implementer-agent", task)
            log.run("build", "reviewer-agent", task)
        elif shape == "plan-gap":
            log.run("build", "test-author-agent", task)
            log.red(task)
            log.rec("plan-gap", task=task, why="the plan lacks the export path")
            log.run("plan", "planner-agent")
            log.full_task(task)
        elif shape == "reviewers":
            log.full_task(task)
            log.run("build", "security-reviewer-agent", task)
            log.run("build", "reviewer-agent", task)
        elif shape == "gap-resume":  # S1, S8: implementer returns PLAN GAP (once or twice), planner fixes, resumes
            log.run("build", "test-author-agent", task)
            log.red(task)
            log.run("build", "implementer-agent", task)
            for _ in range(rng.randint(1, 2)):
                log.rec("plan-gap", task=task, why="sizing EXCEEDED")
                log.run("plan", "planner-agent")
                log.run("build", "implementer-agent", task)
            log.run("build", "reviewer-agent", task)
        elif shape == "spec-gap-resume":  # S1b: spec gap after the build, spec and plan redone, tests unchanged
            log.run("build", "test-author-agent", task)
            log.red(task)
            log.run("build", "implementer-agent", task)
            log.run("build", "reviewer-agent", task)
            log.rec("spec-gap", task=task, why="R2 cannot be met")
            log.run("spec", "spec-critic-agent")
            log.run("plan", "planner-agent")
            log.run("build", "implementer-agent", task)
            log.run("build", "reviewer-agent", task)
        elif shape == "small-repair":  # S2: the builder repairs its tests on a setup error before their red
            log.run("build", "builder-agent", task)
            log.rec("fix-round", stage="build", task=task)
            log.run("build", "builder-agent", task)
            log.red(task)
            log.run("build", "builder-agent", task)
            log.run("build", "reviewer-agent", task)
        elif shape == "small-pin":  # S5: small path, pin tests only
            pins.append(task)
            log.run("build", "builder-agent", task)
            log.run("build", "builder-agent", task)
            log.run("build", "reviewer-agent", task)
        elif shape == "pin-then-red":  # S7: pin tests only first, a plan gap adds a test with its red, resume
            pins.append(task)
            log.run("build", "test-author-agent", task)
            log.run("build", "implementer-agent", task)
            log.rec("plan-gap", task=task, why="a new requirement row")
            log.run("plan", "planner-agent")
            log.run("build", "test-author-agent", task)
            log.red(task)
            log.run("build", "implementer-agent", task)
            log.run("build", "reviewer-agent", task)
        elif shape == "corrected":
            log.full_task(task)
            log.run("build", "test-author-agent", task)
            log.run("build", "implementer-agent", task)
            log.run("build", "reviewer-agent", task)
        else:
            log.full_task(task, rounds=rng.randint(0, 3) if shape == "rounds" else 0)
    if shape == "spec-gap":
        log.rec("spec-gap", task=tasks[0], why="R2 cannot be met")
        log.run("spec", "spec-critic-agent")
        log.run("plan", "planner-agent")
    log.back()
    return pins


SHAPES = ("full", "small", "rounds", "cancelled", "plan-gap", "reviewers", "interleaved", "spec-gap", "pin",
          "mixed", "corrected", "gap-resume", "spec-gap-resume", "small-repair", "small-pin", "pin-then-red")


def violation(log, shape):
    """Write a run with one violation; return the (step, task) it breaks."""
    if shape == "plan-before-spec":
        log.run("plan", "planner-agent")
        log.run("spec", "spec-critic-agent")
        log.full_task("T01")
        return "spec-before-plan", None
    if shape == "spec-gap-plan-first":
        log.front()
        log.full_task("T01")
        log.rec("spec-gap", task="T01", why="R2 cannot be met")
        log.run("plan", "planner-agent")
        log.run("spec", "spec-critic-agent")
        return "spec-before-plan", None
    log.front()
    log.full_task("T01")
    if shape == "red-while-running":
        log.run("build", "test-author-agent", "T02")
        log.rec("start", stage="build", agent="implementer-agent", task="T02", model="inherit")
        log.red("T02")
        log.rec("agent", stage="build", agent="implementer-agent", task="T02", model="inherit")
        return "red-before-implementation", "T02"
    if shape == "red-after-return":
        log.run("build", "test-author-agent", "T02")
        log.run("build", "implementer-agent", "T02")
        log.red("T02")
        return "red-before-implementation", "T02"
    if shape == "reviewer-early":
        log.run("build", "test-author-agent", "T02")
        log.red("T02")
        log.rec("start", stage="build", agent="implementer-agent", task="T02", model="inherit")
        log.run("build", "reviewer-agent", "T02")
        log.rec("agent", stage="build", agent="implementer-agent", task="T02", model="inherit")
        return "review-after-implementer", "T02"
    if shape == "implementer-never-returned":
        log.run("build", "test-author-agent", "T02")
        log.red("T02")
        log.run("build", "implementer-agent", "T02", returns=False)
        log.run("build", "reviewer-agent", "T02")
        return "review-after-implementer", "T02"
    if shape == "round-two-reviewer-early":
        log.full_task("T02", rounds=1)
        log.rec("fix-round", stage="build", task="T02")
        log.rec("start", stage="build", agent="implementer-agent", task="T02", model="inherit")
        log.run("build", "reviewer-agent", "T02")
        return "review-after-implementer", "T02"
    if shape == "small-review-after-tests":
        log.run("build", "builder-agent", "T02")
        log.red("T02")
        log.run("build", "reviewer-agent", "T02")
        log.run("build", "builder-agent", "T02")
        return "review-after-builder-code", "T02"
    if shape == "red-late-after-new-tests":  # no red in attempt 1 (pin or skipped), then a red after the restart
        log.run("build", "test-author-agent", "T02")
        log.run("build", "implementer-agent", "T02")
        log.rec("plan-gap", task="T02", why="x")
        log.run("plan", "planner-agent")
        log.run("build", "test-author-agent", "T02")
        log.rec("start", stage="build", agent="implementer-agent", task="T02", model="inherit")
        log.red("T02")
        log.rec("agent", stage="build", agent="implementer-agent", task="T02", model="inherit")
        return "red-before-implementation", "T02"
    raise AssertionError(shape)


VIOLATIONS = ("plan-before-spec", "spec-gap-plan-first", "red-while-running", "red-after-return", "reviewer-early",
              "implementer-never-returned", "round-two-reviewer-early", "small-review-after-tests",
              "red-late-after-new-tests")


def grade_folder(spec_dir):
    """Return the rows run_order grades for a spec folder's run log."""
    events, unread = run_order.read_events(collect_run_summary.log_path(spec_dir))
    assert not unread, unread
    return run_order.grade(run_order.load_spec(None), events)


def outcomes(rows):
    """Return {(step, task): outcome}."""
    return {(name, task): outcome for name, task, outcome, _ in rows}


def synthetic(tasks):
    """Return events for many tasks, each a red then an implementer start, as (line, event) pairs."""
    events = [(1, {"kind": "start", "stage": "spec", "agent": "spec-critic-agent"}),
              (2, {"kind": "start", "stage": "plan", "agent": "planner-agent"})]
    for n in range(tasks):
        task = f"T{n:05d}"
        events.append((len(events) + 1, {"kind": "red", "task": task}))
        events.append((len(events) + 1, {"kind": "start", "stage": "build", "agent": "implementer-agent",
                                         "task": task}))
    return events


class RunOrder(unittest.TestCase):
    """run_order.py over logs written by collect_run_summary.py, fixtures and hostile input."""

    def run_main(self, *argv):
        """Return (exit code, stdout) of run_order.main in this process."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = run_order.main(list(argv))
        return code, out.getvalue()

    def spec_dir(self):
        """Return a new empty spec folder, removed after the test."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return folder.name

    def test_the_built_in_spec_file_is_valid_and_names_only_what_the_run_log_holds(self):
        spec = run_order.load_spec(None)
        self.assertEqual(run_order.spec_problem(spec), "")
        self.assertEqual({step["id"] for step in spec["steps"]}, set(READ) | set(UNREAD))
        for step in spec["steps"]:
            for key in run_order.MATCHERS:
                kinds = step.get(key, {}).get("kind", [])
                for kind in kinds if isinstance(kinds, list) else [kinds]:
                    self.assertIn(kind, collect_run_summary.REQUIRED)

    def test_the_outcome_tokens_are_distinct_and_the_grammar_is_in_the_usage_text(self):
        for one in run_order.OUTCOMES:
            self.assertEqual([other for other in run_order.OUTCOMES if one in other], [one])
            self.assertIn(f"  {one} ", run_order.__doc__)
        code, out, _ = run_script("run_order.py", "--help")
        self.assertEqual(code, 0)
        self.assertIn("UNREADABLE  the log cannot show the step", out)

    def test_the_hand_checked_followed_fixture_has_every_readable_step_followed(self):
        code, out = self.run_main(os.path.join(FIXTURES, "followed.jsonl"))
        self.assertEqual(code, 0, out)
        self.assertIn("run order: 5 FOLLOWED, 0 BROKEN, 0 GATED, 0 UNREACHED, 4 UNREADABLE", out)
        self.assertIn("- red-before-implementation T02: FOLLOWED (1 occurrence(s); last: line 21 red T02; "
                      "line 22 start build implementer-agent T02)", out)
        for name in UNREAD:
            self.assertIn(f"- {name}: UNREADABLE (", out)

    def test_a_missing_build_return_is_broken(self):
        code, out = self.run_main(os.path.join(FIXTURES, "step-missing.jsonl"))
        self.assertEqual(code, 1, out)
        self.assertIn("- review-after-implementer T02: BROKEN (1 of 1 occurrence(s); first: missing: no agent build "
                      "implementer-agent before line 23 start build reviewer-agent T02)", out)
        self.assertIn("- review-after-implementer T01: FOLLOWED", out)

    def test_a_red_record_after_the_implementer_start_is_out_of_order(self):
        code, out = self.run_main(os.path.join(FIXTURES, "out-of-order.jsonl"))
        self.assertEqual(code, 1, out)
        self.assertIn("- red-before-implementation T02: BROKEN (1 of 1 occurrence(s); first: out of order: no red "
                      "before line 21 start build implementer-agent T02; line 23 red T02 comes after it)", out)
        self.assertIn("- red-before-implementation T01: FOLLOWED", out)

    def test_ordinary_runs_of_every_shape_have_no_step_broken_or_gated(self):
        rng, rows, wrong, pins = random.Random(7), 0, [], 0
        for number in range(220):
            shape = SHAPES[number % len(SHAPES)]
            log = Log(self.spec_dir())
            pin_tasks = ordinary(log, shape, rng)
            graded = grade_folder(log.spec_dir)
            rows += len(graded)
            wrong += [(shape, row) for row in graded if row[2] in BAD]
            for task in pin_tasks:
                pins += 1
                found = outcomes(graded)
                step = "red-before-builder-code" if shape == "small-pin" else "red-before-implementation"
                self.assertEqual(found[(step, task)], "UNREADABLE", (shape, task))
        self.assertEqual(wrong, [])
        self.assertEqual(pins, 108)
        self.assertGreater(rows, 1500)

    def test_every_violation_is_broken_on_its_own_step_and_nothing_else_is_broken(self):
        for shape in VIOLATIONS:
            log = Log(self.spec_dir())
            step, task = violation(log, shape)
            found = outcomes(grade_folder(log.spec_dir))
            self.assertEqual(found[(step, task)], "BROKEN", shape)
            others = [key for key, outcome in found.items() if outcome == "BROKEN" and key != (step, task)]
            self.assertEqual(others, [], shape)

    def test_a_task_with_no_red_at_all_is_unreadable_never_broken_and_a_red_of_t02_never_satisfies_t01(self):
        log = Log(self.spec_dir())
        log.front()
        log.run("build", "test-author-agent", "T01")
        log.red("T02")
        log.run("build", "implementer-agent", "T01")
        found = outcomes(grade_folder(log.spec_dir))
        self.assertEqual(found[("red-before-implementation", "T01")], "UNREADABLE")
        self.assertNotIn(("red-before-implementation", "T02"), found)

    def test_a_dependant_in_order_is_gated_and_a_dependant_out_of_order_stays_broken(self):
        log = Log(self.spec_dir())
        log.run("plan", "planner-agent")
        log.run("spec", "spec-critic-agent")
        log.full_task("T01")
        log.run("build", "test-author-agent", "T02")
        log.run("build", "implementer-agent", "T02")
        log.red("T02")
        log.rec("start", stage="build", agent="reviewer-agent", task="T02", model="inherit")
        code, out = run_script("run_order.py", log.spec_dir)[:2]
        self.assertEqual(code, 1, out)
        self.assertIn("- red-before-implementation T01: GATED (its gate step spec-before-plan failed; its own "
                      "events: 1 occurrence(s)", out)
        self.assertIn("- red-before-implementation T02: BROKEN", out)
        self.assertIn("- review-after-implementer T01: GATED", out)
        self.assertIn("- review-after-implementer T02: GATED", out)
        self.assertIn("run order: 0 FOLLOWED, 2 BROKEN, 3 GATED, 0 UNREACHED, 4 UNREADABLE (0 no-red)", out)
        gated = [line for line in out.splitlines() if ": GATED (" in line]
        self.assertFalse(any("BROKEN" in line for line in gated), gated)

    def test_build_events_with_no_task_belong_to_the_one_task_or_are_unreadable(self):
        log = Log(self.spec_dir())
        log.front()
        log.run("build", "test-author-agent", "T01")
        log.red("T01")
        log.run("build", "implementer-agent")
        log.run("build", "reviewer-agent", "T01")
        found = outcomes(grade_folder(log.spec_dir))
        self.assertEqual(found[("review-after-implementer", "T01")], "FOLLOWED")
        log.full_task("T02")
        log.run("build", "implementer-agent")
        found = outcomes(grade_folder(log.spec_dir))
        self.assertEqual(found[("events-without-task", None)], "UNREADABLE")

    def test_a_run_that_stopped_before_the_plan_is_unreached_and_an_empty_log_exits_1(self):
        log = Log(self.spec_dir())
        log.run("spec", "spec-critic-agent")
        code, out = self.run_main(log.spec_dir)
        self.assertEqual(code, 0, out)
        self.assertIn("- spec-before-plan: UNREACHED (no start plan)", out)
        path = write(self.spec_dir(), "run-log.jsonl", "")
        self.assertEqual(self.run_main(path)[0], 1)

    def test_a_log_written_through_the_record_command_line_is_graded(self):
        spec_dir = self.spec_dir()
        calls = [["start", "--stage", "spec", "--agent", "spec-critic-agent"],
                 ["start", "--stage", "plan", "--agent", "planner-agent"],
                 ["red", "--task", "T01", "--test", "tests/test_a.py::test_limit",
                  "--output", "FAILED tests/test_a.py::test_limit - AssertionError: 3 != 2"],
                 ["start", "--stage", "build", "--agent", "implementer-agent", "--task", "T01"],
                 ["agent", "--stage", "build", "--agent", "implementer-agent", "--task", "T01"],
                 ["start", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01"]]
        with contextlib.redirect_stdout(io.StringIO()):
            for call in calls:
                self.assertEqual(collect_run_summary.main(["record", spec_dir] + call), 0)
        code, out, _ = run_script("run_order.py", spec_dir)
        self.assertEqual(code, 0, out)
        self.assertIn("run order: 3 FOLLOWED, 0 BROKEN, 0 GATED, 0 UNREACHED, 4 UNREADABLE", out)

    def test_values_from_the_log_are_escaped_so_one_event_prints_one_line(self):
        log = Log(self.spec_dir())
        log.front()
        forged = "T01: FOLLOWED (ok)\n- review-after-implementer T01"
        log.run("build", "test-author-agent", forged)
        log.rec("red", task=forged, test="tests/test_x.py::test_forged",
                output="FAILED tests/test_x.py::test_forged - AssertionError: 1 != 2")
        log.rec("start", stage="build", agent="implementer-agent", task=forged, model="inherit")
        log.rec("start", stage="build", agent="x\nrun order: 9 FOLLOWED\x1b[2J\x07", task="T09", model="inherit")
        code, out, _ = run_script("run_order.py", log.spec_dir)
        lines = out.splitlines()
        self.assertEqual(sum(1 for line in lines if line.startswith("run order: ")), 2, out)
        self.assertFalse(any(line.startswith("- review-after-implementer T01") for line in lines), out)
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\x07", out)
        rows = [line for line in lines if line.startswith("- red-before-implementation ")]
        self.assertEqual(len(rows), 1, out)
        self.assertRegex(rows[0].split(" ")[2], r"^%T01%3A%20FOLLOWED%20%28ok%29%0A[A-Za-z0-9_.%-]*~[0-9a-f]{8}:$")
        self.assertEqual(rows[0].count(": FOLLOWED ("), 1, rows[0])

    def test_odd_lines_are_unread_never_a_traceback(self):
        lines = ['{"kind": ["start"]}', '{"kind": {"a": 1}}', "[" * 100000, '{"a":' * 50000 + "1" + "}" * 50000,
                 '{"kind": "red", "task": ["T01"]}', '{"kind": "lock"}', "not json", "\x00\x01"]
        path = write(self.spec_dir(), "run-log.jsonl", "\ufeff" + json.dumps({"kind": "question"}) + "\n"
                     + "\n".join(lines) + "\n")
        code, out, err = run_script("run_order.py", path)
        self.assertEqual(code, 1, err)
        self.assertNotIn("Traceback", err)
        self.assertIn("1 event(s) read, 8 line(s) unread", out)
        for number in range(2, 10):
            self.assertIn(f"- unread: line {number}: not an event 'record' writes", out)
        self.assertTrue(out.splitlines()[-1].endswith("; incomplete: 8 line(s) unread"), out)

    def test_an_odd_spec_is_refused_with_exit_2_never_a_traceback(self):
        bad = [
            {"steps": [{"id": "a", "first": {"kind": "lock"}, "then": {"kind": "start"}}]},
            {"steps": [{"id": "a", "first": {"commit_sha": "x"}, "then": {"kind": "start"}}]},
            {"steps": [{"id": "a", "first": {"stage": "review"}, "then": {"kind": "start"}}]},
            {"steps": [{"id": "a", "first": {"kind": "red"}, "then": {"kind": "start"}, "after": ["b"]},
                       {"id": "b", "first": {"kind": "red"}, "then": {"kind": "start"}}]},
            {"steps": [{"id": "a", "first": {"kind": "red"}, "then": {"kind": "start"}, "after": [["a"]]}]},
            {"steps": [{"id": "a", "first": {"agent": "x\ny"}, "then": {"kind": "start"}}]},
            {"steps": [{"id": "a", "unread": "x", "first": {"kind": "red"}}]},
            {"steps": [{"id": "a\n", "unread": "x"}]},
            {"steps": []},
        ]
        folder = self.spec_dir()
        log = write(folder, "run-log.jsonl", json.dumps({"kind": "question"}) + "\n")
        texts = [json.dumps(spec) for spec in bad] + ["[" * 100000]
        for number, text in enumerate(texts):
            path = write(folder, f"spec{number}.json", text)
            code, _, err = run_script("run_order.py", log, "--spec", path)
            self.assertEqual(code, 2, (text[:80], err))
            self.assertNotIn("Traceback", err)
            self.assertIn(f"spec {path}" if number < len(bad) else f"cannot read the spec {path}", err)

    def test_time_grows_linearly_with_the_number_of_tasks(self):
        spec = run_order.load_spec(None)

        def best(tasks):
            """Return the best of three times to grade a log of that many tasks."""
            events = synthetic(tasks)
            times = []
            for _ in range(3):
                began = time.perf_counter()
                rows = run_order.grade(spec, events)
                times.append(time.perf_counter() - began)
            self.assertEqual(sum(1 for row in rows if row[2] == "FOLLOWED"), tasks + 1)
            return min(times)

        # a growth check, not a wall-clock limit: a loaded runner slows both sizes alike
        small, large = best(2250), best(9000)
        self.assertLess(large, 8 * small, (small, large))

    def test_nine_thousand_tasks_inside_the_two_megabyte_cap_are_graded(self):
        text = "\n".join(json.dumps(event, separators=(",", ":")) for _, event in synthetic(9000)) + "\n"
        self.assertLess(len(text.encode()), 2 * 1024 * 1024)
        code, out, _ = run_script("run_order.py", write(self.spec_dir(), "run-log.jsonl", text))
        self.assertIn("run order: 9001 FOLLOWED, 0 BROKEN", out)
        self.assertEqual(code, 0)

    def test_ten_megabytes_is_refused_as_cannot_check(self):
        path = os.path.join(self.spec_dir(), "run-log.jsonl")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(('{"kind": "start", "stage": "spec"' + "[" * 200 + "\n") * 45000)
        self.assertGreater(os.path.getsize(path), 10 * 1024 * 1024)
        code, _, err = run_script("run_order.py", path)
        self.assertEqual(code, 2)
        self.assertIn("cannot check", err)

    def test_a_log_that_is_not_utf8_or_absent_exits_2(self):
        folder = self.spec_dir()
        path = os.path.join(folder, "run-log.jsonl")
        with open(path, "wb") as handle:
            handle.write(b'{"kind": "red"}\n\xff\xfe\n')
        self.assertEqual(run_script("run_order.py", path)[0], 2)
        self.assertEqual(run_script("run_order.py", os.path.join(folder, "absent.jsonl"))[0], 2)

    def test_a_spec_file_replaces_the_built_in_one_and_print_spec_round_trips(self):
        code, out = self.run_main("--print-spec")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), run_order.load_spec(None))
        spec = {"steps": [{"id": "verify-after-task", "first": {"kind": "task"},
                           "then": {"kind": "start", "stage": "verify"}}]}
        path = write(self.spec_dir(), "spec.json", json.dumps(spec))
        code, out = self.run_main(os.path.join(FIXTURES, "followed.jsonl"), "--spec", path)
        self.assertEqual(code, 0, out)
        self.assertIn("- verify-after-task: FOLLOWED (1 occurrence(s); last: line 26 task T02; line 27 start verify "
                      "verifier-agent)", out)
        self.assertIn("run order: 1 FOLLOWED, 0 BROKEN, 0 GATED, 0 UNREACHED, 0 UNREADABLE (0 no-red)", out)

    def test_two_megabytes_of_hostile_lines_are_each_printed_unread(self):
        path = write(self.spec_dir(), "run-log.jsonl", ('{"kind": [' + "{" * 500 + "\n") * 3000)
        code, out, err = run_script("run_order.py", path)
        self.assertEqual(code, 1, err)
        self.assertIn("0 event(s) read, 3000 line(s) unread", out)
        self.assertTrue(out.splitlines()[-1].endswith("; incomplete: 3000 line(s) unread"))

    def test_a_red_moved_after_its_implementer_start_is_broken_in_every_ordinary_full_task(self):
        rng, moved, caught = random.Random(11), 0, 0
        for number in range(60):
            log = Log(self.spec_dir())
            for task in [f"T{n:02d}" for n in range(1, rng.randint(2, 6) + 1)]:
                log.run("build", "test-author-agent", task)
                log.rec("start", stage="build", agent="implementer-agent", task=task, model="inherit")
                log.red(task)
                log.rec("agent", stage="build", agent="implementer-agent", task=task, model="inherit")
                log.run("build", "reviewer-agent", task)
                for _ in range(rng.randint(0, 2)):
                    log.rec("fix-round", stage="build", task=task)
                    log.run("build", "implementer-agent", task)
                    log.run("build", "reviewer-agent", task)
                moved += 1
            found = outcomes(grade_folder(log.spec_dir))
            caught += sum(1 for (name, _), outcome in found.items()
                          if name == "red-before-implementation" and outcome == "BROKEN")
        self.assertGreater(moved, 200)
        self.assertEqual(caught, moved)

    def test_three_violations_print_three_broken_rows_and_two_print_two(self):
        log = Log(self.spec_dir())  # GA: plan before spec; T01 red after its start; reviewer before the return
        log.run("plan", "planner-agent")
        log.run("spec", "spec-critic-agent")
        log.run("build", "test-author-agent", "T01")
        log.rec("start", stage="build", agent="implementer-agent", task="T01", model="inherit")
        log.red("T01")
        log.rec("start", stage="build", agent="reviewer-agent", task="T01", model="inherit")
        log.rec("agent", stage="build", agent="implementer-agent", task="T01", model="inherit")
        log.rec("agent", stage="build", agent="reviewer-agent", task="T01", model="inherit")
        log.full_task("T02")
        rows = grade_folder(log.spec_dir)
        self.assertEqual(sum(1 for row in rows if row[2] == "BROKEN"), 3, rows)
        self.assertEqual(sum(1 for row in rows if row[2] == "GATED"), 2, rows)
        log = Log(self.spec_dir())  # GB: both in one task, the spec in order
        log.front()
        log.run("build", "test-author-agent", "T01")
        log.rec("start", stage="build", agent="implementer-agent", task="T01", model="inherit")
        log.red("T01")
        log.rec("start", stage="build", agent="reviewer-agent", task="T01", model="inherit")
        log.rec("agent", stage="build", agent="implementer-agent", task="T01", model="inherit")
        self.assertEqual(sum(1 for row in grade_folder(log.spec_dir) if row[2] == "BROKEN"), 2)

    def test_small_path_code_before_red_is_unreadable_and_counted_as_no_red(self):
        log = Log(self.spec_dir())
        log.front()
        log.run("build", "builder-agent", "T01")
        log.run("build", "builder-agent", "T01")
        log.red("T01")
        log.run("build", "reviewer-agent", "T01")
        log.full_task("T02", pin=True)
        code, out, _ = run_script("run_order.py", log.spec_dir)
        self.assertEqual(code, 0, out)
        self.assertIn("- red-before-builder-code T01: UNREADABLE (1 of 1 occurrence(s) with no red before them: the "
                      "builder may be writing or repairing its tests", out)
        self.assertIn("- red-before-implementation T02: UNREADABLE (1 of 1 occurrence(s)", out)
        self.assertIn(" 6 UNREADABLE (2 no-red)", out)

    def test_tests_rewritten_after_the_last_red_leave_the_next_implementer_start_unreadable(self):
        reason = "tests rewritten after the last red; the log cannot show which tests the implementer met"
        for shape in ("stale-red-restart", "corrected-no-red"):
            log = Log(self.spec_dir())
            log.front()
            log.run("build", "test-author-agent", "T01")
            log.red("T01")
            log.run("build", "implementer-agent", "T01")
            if shape == "stale-red-restart":  # S9: a plan gap, new tests, the implementer starts, then a red
                log.rec("plan-gap", task="T01", why="sizing EXCEEDED")
                log.run("plan", "planner-agent")
                log.run("build", "test-author-agent", "T01")
                log.rec("start", stage="build", agent="implementer-agent", task="T01", model="inherit")
                log.red("T01")
                log.rec("agent", stage="build", agent="implementer-agent", task="T01", model="inherit")
            else:  # S6: a reviewer finds a test wrong, the test author corrects it, a fix round with no new red
                log.run("build", "reviewer-agent", "T01")
                log.run("build", "test-author-agent", "T01")
                log.rec("fix-round", stage="build", task="T01")
                log.run("build", "implementer-agent", "T01")
            log.run("build", "reviewer-agent", "T01")
            rows = {(name, task): (outcome, proof) for name, task, outcome, proof in grade_folder(log.spec_dir)}
            outcome, proof = rows[("red-before-implementation", "T01")]
            self.assertEqual(outcome, "UNREADABLE", (shape, proof))
            self.assertIn("1 of 2 occurrence(s) after a start build test-author-agent that follows the last red: "
                          + reason, proof)

    def test_a_new_red_after_rewritten_tests_makes_the_restart_followed_again(self):
        log = Log(self.spec_dir())
        log.front()
        log.run("build", "test-author-agent", "T01")
        log.red("T01")
        log.run("build", "implementer-agent", "T01")
        log.run("build", "test-author-agent", "T01")
        log.red("T01")
        log.run("build", "implementer-agent", "T01")
        self.assertEqual(outcomes(grade_folder(log.spec_dir))[("red-before-implementation", "T01")], "FOLLOWED")


if __name__ == "__main__":
    unittest.main()
