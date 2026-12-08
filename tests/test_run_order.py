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
READ = ("red-before-implementation", "review-after-build", "spec-before-plan")
UNREAD = ("lock-before-implementation", "no-pull-request-before-record", "test-commit-before-implementation",
          "verify-on-stamped-commit")


def event(kind, **fields):
    """Return one run-log line as collect_run_summary writes it."""
    return json.dumps({"kind": kind, "time": "2026-12-08 10:00 UTC", **fields}, sort_keys=True)


def agent_pair(stage, agent, task=None):
    """Return the start and agent lines of one agent run."""
    extra = {"task": task} if task else {}
    return [event("start", stage=stage, agent=agent, model="inherit", **extra),
            event("agent", stage=stage, agent=agent, model="inherit", **extra)]


def red(task):
    """Return a red line for a task."""
    return event("red", task=task, test=f"tests/test_x.py::test_{task}", output=f"FAILED test_{task} - AssertionError")


def ordinary_run(rng):
    """Return (lines, full-path tasks) of an ordinary run that follows every readable step, varied by the rng."""
    lines = [event("guardrails", policies="none (instructions only)")]
    lines += agent_pair("spec", "spec-critic-agent")
    if rng.random() < 0.3:
        lines += [event("question", count=rng.randint(1, 3))]
    if rng.random() < 0.3:
        lines += agent_pair("spec", "spec-critic-agent")
    if rng.random() < 0.5:
        lines += agent_pair("plan", "explorer-agent")
    lines += agent_pair("plan", "planner-agent") + agent_pair("plan", "plan-challenger-agent")
    full = []
    for number in range(1, rng.randint(1, 5) + 1):
        task = f"T{number:02d}"
        if rng.random() < 0.6:
            full.append(task)
            lines += agent_pair("build", "test-author-agent", task) + [red(task)]
            if rng.random() < 0.3:
                lines += [red(task)]
            lines += agent_pair("build", "implementer-agent", task)
            builder = "implementer-agent"
        else:
            lines += agent_pair("build", "builder-agent", task) + [red(task)] + agent_pair("build", "builder-agent", task)
            builder = "builder-agent"
        if rng.random() < 0.3:
            lines += [event("skip", stage="build", agent="security-reviewer-agent", task=task, why="no security area")]
        lines += agent_pair("build", "reviewer-agent", task)
        for _ in range(rng.randint(0, 2)):
            lines += [event("fix-round", stage="build", task=task)] + agent_pair("build", builder, task)
            lines += agent_pair("build", "reviewer-agent", task)
        if rng.random() < 0.2:
            lines += [event("refusal", policy="loop-gate", agent=builder, where="commit", task=task)]
        lines += [event("task", task=task, path="full" if task in full else "small", declared=2, actual=2,
                        commit=["abc1234"])]
    lines += agent_pair("verify", "verifier-agent") + [event("stage", stage="ship")]
    return lines, full


def graded(lines, spec=None):
    """Return the rows run_order grades for the lines."""
    events = [(number, json.loads(line)) for number, line in enumerate(lines, 1)]
    return run_order.grade(spec or run_order.DEFAULT_SPEC, events)


def outcomes(rows):
    """Return {(step, task): outcome}."""
    return {(name, task): outcome for name, task, outcome, _ in rows}


class RunOrder(unittest.TestCase):
    """run_order.py over fixture logs, ordinary runs and hostile input."""

    def run_main(self, *argv):
        """Return (exit code, stdout) of run_order.main in this process."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = run_order.main(list(argv))
        return code, out.getvalue()

    def test_the_built_in_spec_names_only_kinds_stages_and_fields_the_run_log_holds(self):
        self.assertEqual(run_order.spec_problem(run_order.DEFAULT_SPEC), "")
        names = {step["id"] for step in run_order.DEFAULT_SPEC["steps"]}
        self.assertEqual(names, set(READ) | set(UNREAD))
        for step in run_order.DEFAULT_SPEC["steps"]:
            for side in ("first", "then"):
                kinds = step.get(side, {}).get("kind", [])
                for kind in kinds if isinstance(kinds, list) else [kinds]:
                    self.assertIn(kind, collect_run_summary.REQUIRED)

    def test_the_hand_checked_followed_fixture_has_every_readable_step_followed(self):
        code, out = self.run_main(os.path.join(FIXTURES, "followed.jsonl"))
        self.assertEqual(code, 0, out)
        self.assertIn("run order: 5 followed, 0 NOT followed, 0 not counted, 0 not reached, 4 cannot read", out)
        self.assertIn("- red-before-implementation T02: followed (line 21 red T02; "
                      "line 22 start build implementer-agent T02)", out)
        for name in UNREAD:
            self.assertIn(f"- {name}: cannot read (", out)

    def test_a_missing_red_record_is_not_followed_and_its_dependant_is_not_counted(self):
        code, out = self.run_main(os.path.join(FIXTURES, "step-missing.jsonl"))
        self.assertEqual(code, 1, out)
        self.assertIn("- red-before-implementation T02: NOT followed (missing: no red T02 before line 21 start build "
                      "implementer-agent T02)", out)
        self.assertIn("- review-after-build T02: not counted (its gate step red-before-implementation was not "
                      "followed)", out)
        self.assertIn("- review-after-build T01: followed", out)

    def test_a_red_record_after_the_implementer_start_is_out_of_order(self):
        code, out = self.run_main(os.path.join(FIXTURES, "out-of-order.jsonl"))
        self.assertEqual(code, 1, out)
        self.assertIn("- red-before-implementation T02: NOT followed (out of order: line 21 start build "
                      "implementer-agent T02 comes before line 23 red T02)", out)
        self.assertIn("- red-before-implementation T01: followed", out)

    def test_a_review_started_before_any_build_return_is_out_of_order(self):
        lines = agent_pair("spec", "spec-critic-agent") + agent_pair("plan", "planner-agent")
        lines += [red("T01"), event("start", stage="build", agent="implementer-agent", task="T01"),
                  event("start", stage="build", agent="reviewer-agent", task="T01"),
                  event("agent", stage="build", agent="implementer-agent", task="T01")]
        found = outcomes(graded(lines))
        self.assertEqual(found[("review-after-build", "T01")], "NOT followed")
        self.assertEqual(found[("red-before-implementation", "T01")], "followed")

    def test_plan_before_spec_fails_the_gate_and_no_task_step_is_counted(self):
        lines = agent_pair("plan", "planner-agent") + agent_pair("spec", "spec-critic-agent")
        lines += [red("T01")] + agent_pair("build", "implementer-agent", "T01")
        lines += agent_pair("build", "reviewer-agent", "T01")
        found = outcomes(graded(lines))
        self.assertEqual(found[("spec-before-plan", None)], "NOT followed")
        self.assertEqual(found[("red-before-implementation", "T01")], "not counted")
        self.assertEqual(found[("review-after-build", "T01")], "not counted")

    def test_a_run_that_stopped_before_the_plan_is_not_reached_not_failed(self):
        with tempfile.TemporaryDirectory() as folder:
            log = write(folder, "run-log.jsonl", "\n".join(agent_pair("spec", "spec-critic-agent")) + "\n")
            code, out = self.run_main(log)
        self.assertEqual(code, 0, out)
        self.assertIn("- spec-before-plan: not reached (no event plan)", out)

    def test_the_small_path_has_no_implementer_start_so_red_before_implementation_is_not_graded_for_it(self):
        lines = agent_pair("spec", "spec-critic-agent") + agent_pair("plan", "planner-agent")
        lines += agent_pair("build", "builder-agent", "T01") + [red("T01")] + agent_pair("build", "builder-agent", "T01")
        lines += agent_pair("build", "reviewer-agent", "T01")
        found = outcomes(graded(lines))
        self.assertEqual(found[("red-before-implementation", "T01")], "not reached")
        self.assertEqual(found[("review-after-build", "T01")], "followed")

    def test_two_hundred_ordinary_runs_have_no_step_not_followed_and_every_broken_one_is_caught(self):
        rng = random.Random(4)
        wrong, caught, broken = 0, 0, 0
        for _ in range(200):
            lines, full = ordinary_run(rng)
            found = outcomes(graded(lines))
            wrong += sum(1 for outcome in found.values() if outcome in ("NOT followed", "not counted"))
            for task in full:
                implementer = event("start", stage="build", agent="implementer-agent", model="inherit", task=task)
                moved = [line for line in lines if line != red(task)]
                moved.insert(moved.index(implementer) + 1, red(task))
                broken += 1
                if outcomes(graded(moved))[("red-before-implementation", task)] == "NOT followed":
                    caught += 1
        self.assertEqual(wrong, 0)
        self.assertGreater(broken, 200)
        self.assertEqual(caught, broken)

    def test_a_log_written_by_collect_run_summary_record_is_graded(self):
        with tempfile.TemporaryDirectory() as spec_dir:
            calls = [["start", "--stage", "spec", "--agent", "spec-critic-agent"],
                     ["agent", "--stage", "spec", "--agent", "spec-critic-agent"],
                     ["start", "--stage", "plan", "--agent", "planner-agent"],
                     ["agent", "--stage", "plan", "--agent", "planner-agent"],
                     ["red", "--task", "T01", "--test", "tests/test_a.py::test_limit",
                      "--output", "FAILED tests/test_a.py::test_limit - AssertionError: 3 != 2"],
                     ["start", "--stage", "build", "--agent", "implementer-agent", "--task", "T01"],
                     ["agent", "--stage", "build", "--agent", "implementer-agent", "--task", "T01"],
                     ["start", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01"],
                     ["agent", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01"]]
            with contextlib.redirect_stdout(io.StringIO()):
                for call in calls:
                    self.assertEqual(collect_run_summary.main(["record", spec_dir] + call), 0)
            code, out, _ = run_script("run_order.py", spec_dir)
        self.assertEqual(code, 0, out)
        self.assertIn("run order: 3 followed, 0 NOT followed, 0 not counted, 0 not reached, 4 cannot read", out)

    def test_a_line_that_is_not_an_event_is_printed_as_unread_and_the_result_is_incomplete(self):
        lines = agent_pair("spec", "spec-critic-agent") + ["not json", event("lock", task="T01"), "[1, 2]"]
        lines += agent_pair("plan", "planner-agent")
        with tempfile.TemporaryDirectory() as folder:
            code, out = self.run_main(write(folder, "run-log.jsonl", "\n".join(lines) + "\n"))
        self.assertEqual(code, 1, out)
        self.assertIn("4 event(s) read, 3 line(s) unread", out)
        for number in (3, 4, 5):
            self.assertIn(f"- unread: line {number}: not an event 'record' writes", out)
        self.assertIn("- spec-before-plan: followed", out)
        self.assertIn("; incomplete: 3 line(s) unread", out)

    def test_ten_megabytes_of_hostile_input_is_refused_as_cannot_check_inside_the_time_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "run-log.jsonl")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(('{"kind": "start", "stage": "spec"' + "[" * 200 + "\n") * 45000)
            self.assertGreater(os.path.getsize(path), 10 * 1024 * 1024)
            began = time.monotonic()
            code, out, err = run_script("run_order.py", path)
            spent = time.monotonic() - began
        self.assertEqual(code, 2, out)
        self.assertIn("cannot check", err)
        self.assertLess(spent, 30)

    def test_two_megabytes_of_hostile_lines_are_each_printed_unread(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "run-log.jsonl", ('{"kind": [' + "{" * 500 + "\n") * 3000)
            began = time.monotonic()
            code, out, _ = run_script("run_order.py", path)
            spent = time.monotonic() - began
        self.assertEqual(code, 1, out)
        self.assertIn("0 event(s) read, 3000 line(s) unread", out)
        self.assertLess(spent, 30)

    def test_a_log_that_is_not_utf8_or_absent_exits_2(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "run-log.jsonl")
            with open(path, "wb") as handle:
                handle.write(b'{"kind": "red"}\n\xff\xfe\n')
            self.assertEqual(run_script("run_order.py", path)[0], 2)
            self.assertEqual(run_script("run_order.py", os.path.join(folder, "absent.jsonl"))[0], 2)

    def test_a_spec_that_names_an_event_the_log_never_holds_is_refused(self):
        bad = [
            {"steps": [{"id": "a", "first": {"kind": "lock"}, "then": {"kind": "start"}}]},
            {"steps": [{"id": "a", "first": {"commit_sha": "x"}, "then": {"kind": "start"}}]},
            {"steps": [{"id": "a", "first": {"stage": "review"}, "then": {"kind": "start"}}]},
            {"steps": [{"id": "a", "first": {"kind": "red"}, "then": {"kind": "start"}, "after": ["b"]},
                       {"id": "b", "first": {"kind": "red"}, "then": {"kind": "start"}}]},
            {"steps": [{"id": "a", "unread": "x", "first": {"kind": "red"}}]},
            {"steps": []},
        ]
        with tempfile.TemporaryDirectory() as folder:
            log = write(folder, "run-log.jsonl", red("T01") + "\n")
            for number, spec in enumerate(bad):
                path = write(folder, f"spec{number}.json", json.dumps(spec))
                code, _, err = run_script("run_order.py", log, "--spec", path)
                self.assertEqual(code, 2, (spec, err))
                self.assertIn(f"spec {path}:", err)

    def test_a_spec_file_replaces_the_built_in_one_and_print_spec_round_trips(self):
        code, out = self.run_main("--print-spec")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), run_order.DEFAULT_SPEC)
        spec = {"steps": [{"id": "verify-after-task", "first": {"kind": "task"},
                           "then": {"kind": "start", "stage": "verify"}}]}
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "spec.json", json.dumps(spec))
            code, out = self.run_main(os.path.join(FIXTURES, "followed.jsonl"), "--spec", path)
        self.assertEqual(code, 0, out)
        self.assertIn("- verify-after-task: followed (line 26 task T02; line 27 start verify verifier-agent)", out)
        self.assertIn("run order: 1 followed, 0 NOT followed", out)


if __name__ == "__main__":
    unittest.main()
