"""Tests for run_order.py --repo: the tests commit, tests lock, verify stamp and pull request read from git, not the log."""
import datetime
import json
import os
import random
import re
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, run_script, write
from test_run_order import Log

sys.path.insert(0, SCRIPTS)
import run_order_git  # noqa: E402

BASE = int(datetime.datetime(2026, 1, 1, 10, 0, tzinfo=datetime.timezone.utc).timestamp())
EVENTS = 300  # the minute every run-log event is recorded in; commits are placed before, in and after it
ROW = re.compile(r"^- (\S+?)(?: (\S+))?: ([A-Z]+) \((.*)\)$", re.MULTILINE)
STEPS = ("test-commit-before-implementation", "lock-before-implementation", "verify-on-stamped-commit",
         "no-pull-request-before-record")


class Scene(RepoCase):
    """A production repo and a specs repo that hold one run, with each record's time chosen by the test."""

    seconds = 30  # where in its minute a commit is made

    def setUp(self):
        """Create both repos and the spec folder."""
        super().setUp()
        self.specs, _ = self.specs_repo()
        self.folder = os.path.join(self.specs, "001-demo")

    def at(self, repo, minute, *args):
        """Run git in a repo with the author and committer dates set to a minute (plus self.seconds) after BASE."""
        stamp = f"@{BASE + minute * 60 + self.seconds} +0000"
        with mock.patch.dict(os.environ, {"GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp}):
            return self.git(*args, repo=repo)

    def commit_at(self, repo, minute, message):
        """Commit everything in a repo at a minute and return the commit hash."""
        self.at(repo, minute, "add", "-A")
        self.at(repo, minute, "commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD", repo=repo)

    def lock(self, minute, tasks=("T01", "T02")):
        """Commit a tests lock holding the tasks to the specs repo at a minute."""
        held = {task: {"files": {f"tests/test_{task.lower()}.py": "a" * 64}} for task in tasks}
        write(self.folder, "tests-lock.json", json.dumps({"tasks": held, "changes": []}))
        return self.commit_at(self.specs, minute, "lock")

    def run_summary(self, minute, number=None):
        """Commit a run summary at a minute, naming a pull request, or the unfilled template when none."""
        result = f"PR open #{number}" if number else "[merged #PR | PR open #PR | stopped: reason]"
        write(self.folder, "run-summary.md", f"# Run summary 001: demo\n\n- Result: {result} · Started x · Finished y\n")
        return self.commit_at(self.specs, minute, "summary")

    def verify(self, minute, commit):
        """Commit a verification record stamping a commit to the specs repo at a minute."""
        write(self.folder, "verify.md", f"# Verification\n\n- Commit verified: {commit} · Spec: sha256 {'b' * 64} · "
                                        f"Tests lock: sha256 {'c' * 64}\n")
        return self.commit_at(self.specs, minute, "verify")

    def build(self, tests_at=10, lock_at=12, verify_at=200, pr_at=210, small=("T01",), full=("T02",), stamp="last",
            repo_commits=True):
        """Write a correct run of small and full tasks, commits at the minutes given; return the task commits."""
        log, commits = Log(self.folder), {}
        log.front()
        for task in small + full:
            write(self.repo, f"tests/test_{task.lower()}.py", f"# tests of {task}\n")
            if task in small and tests_at is not None:
                self.commit_at(self.repo, tests_at, f"[001] {task} tests: pin {task}")
            write(self.repo, f"src_{task.lower()}.py", f"# code of {task}\n")
            commits[task] = self.commit_at(self.repo, 100, f"[001] {task} code")
        for task in small:
            log.run("build", "builder-agent", task)
            log.red(task)
            log.run("build", "builder-agent", task)
            log.run("build", "reviewer-agent", task)
            log.rec("task", task=task, path="small", declared=1, actual=1, commit=commits[task])
        for task in full:
            log.run("build", "test-author-agent", task)
            log.red(task)
            log.run("build", "implementer-agent", task)
            log.run("build", "reviewer-agent", task)
            log.rec("task", task=task, path="full", declared=1, actual=1, commit=commits[task])
        log.back()
        self.retime()
        if lock_at is not None:
            self.lock(lock_at, tasks=small + full)
        stamped = {"last": self.git("rev-parse", "HEAD"), "first": commits[(small + full)[0]]}.get(stamp, stamp)
        if verify_at is not None:
            self.verify(verify_at, stamped)
        if pr_at is not None:
            self.run_summary(pr_at, 12)
        return commits

    def retime(self, minute=EVENTS):
        """Set every event of the run log to one minute."""
        path = os.path.join(self.folder, ".run", "run-log.jsonl")
        with open(path, encoding="utf-8") as handle:
            events = [json.loads(line) for line in handle]
        stamp = datetime.datetime.fromtimestamp(BASE + minute * 60, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        for event in events:
            event["time"] = stamp
        write(self.folder, ".run/run-log.jsonl", "".join(json.dumps(event, sort_keys=True) + "\n" for event in events))

    def grade(self, *extra, folder=None):
        """Run run_order.py on the spec folder with --repo and return (exit code, {(step, task): (outcome, proof)}, out)."""
        code, out, err = run_script("run_order.py", folder or self.folder, "--repo", self.repo, *extra)
        return code, {(name, task or None): (outcome, proof) for name, task, outcome, proof in ROW.findall(out)}, out + err

    def outcome(self, rows, step, task=None):
        """Return the outcome of a row, failing when it is absent."""
        self.assertIn((step, task), rows, sorted(rows))
        return rows[(step, task)][0]


class GitSteps(Scene):
    """The four steps the log cannot show, graded from git."""

    def test_a_correct_run_has_all_four_steps_followed_and_no_row_for_a_step_that_does_not_apply(self):
        self.build()
        code, rows, out = self.grade()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.outcome(rows, STEPS[0], "T01"), "FOLLOWED", out)
        self.assertNotIn((STEPS[0], "T02"), rows)  # the full path commits no tests commit
        self.assertEqual([self.outcome(rows, STEPS[1], "T01"), self.outcome(rows, STEPS[1], "T02")], ["FOLLOWED"] * 2)
        self.assertEqual(self.outcome(rows, STEPS[2]), "FOLLOWED")
        self.assertEqual(self.outcome(rows, STEPS[3]), "FOLLOWED")
        self.assertIn("tests commit", rows[(STEPS[0], "T01")][1])
        self.assertNotIn("BROKEN", out.splitlines()[-1].replace("0 BROKEN", ""))

    def test_without_repo_the_four_steps_are_unreadable_as_before(self):
        self.build()
        code, out, _ = run_script("run_order.py", self.folder)
        self.assertEqual(code, 0, out)
        rows = {(name, task or None): (outcome, proof) for name, task, outcome, proof in ROW.findall(out)}
        for step in STEPS:
            self.assertEqual(self.outcome(rows, step), "UNREADABLE")
            self.assertIn("no --repo given", rows[(step, None)][1])

    def test_a_small_task_with_no_tests_commit_is_broken_and_a_commit_of_another_spec_does_not_count(self):
        self.build(tests_at=None)
        code, rows, out = self.grade()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.outcome(rows, STEPS[0], "T01"), "BROKEN")
        self.assertIn("no commit '[nnn] T01 tests:'", rows[(STEPS[0], "T01")][1])
        write(self.repo, "other.txt", "x")
        self.commit_at(self.repo, 5, "[002] T01 tests: the tests of another spec")
        self.assertEqual(self.outcome(self.grade()[1], STEPS[0], "T01"), "BROKEN")
        write(self.repo, "same.txt", "x")
        self.commit_at(self.repo, 6, "[001] T01 tests: the right one")
        self.assertEqual(self.outcome(self.grade()[1], STEPS[0], "T01"), "FOLLOWED")

    def test_a_tests_commit_after_the_code_run_is_broken_and_in_the_same_minute_unreadable(self):
        for minute, expected in ((EVENTS + 5, "BROKEN"), (EVENTS, "UNREADABLE"), (EVENTS - 1, "FOLLOWED")):
            with self.subTest(minute=minute):
                scene = type(self)("test_a_correct_run_has_all_four_steps_followed_and_no_row_for_a_step_that_does_not_apply")
                scene.setUp()
                try:
                    scene.build(tests_at=minute)
                    rows = scene.grade()[1]
                    self.assertEqual(scene.outcome(rows, STEPS[0], "T01"), expected, rows[(STEPS[0], "T01")])
                    if expected == "UNREADABLE":
                        self.assertIn("same minute", rows[(STEPS[0], "T01")][1])
                    self.assertEqual(scene.outcome(rows, STEPS[1], "T01"), "FOLLOWED")
                finally:
                    scene.doCleanups()

    def test_the_tests_lock_must_hold_the_task_in_a_commit_made_before_the_code(self):
        self.build(lock_at=None)
        rows = self.grade()[1]
        self.assertEqual(self.outcome(rows, STEPS[1], "T01"), "BROKEN")
        self.assertIn("holds no entry for T01", rows[(STEPS[1], "T01")][1])
        write(self.folder, "tests-lock.json", json.dumps({"tasks": {"T01": {"files": {"a.py": "a" * 64}}}, "changes": []}))
        rows = self.grade()[1]
        self.assertEqual(self.outcome(rows, STEPS[1], "T01"), "UNREADABLE")
        self.assertIn("working tree only", rows[(STEPS[1], "T01")][1])
        self.assertEqual(self.outcome(rows, STEPS[1], "T02"), "BROKEN")
        self.lock(EVENTS + 3, tasks=("T01",))
        rows = self.grade()[1]
        self.assertEqual(self.outcome(rows, STEPS[1], "T01"), "BROKEN")
        self.assertIn("out of order", rows[(STEPS[1], "T01")][1])

    def test_a_task_added_to_the_lock_later_is_graded_by_the_commit_that_first_held_it(self):
        self.build(lock_at=None)
        self.lock(12, tasks=("T01",))
        self.lock(EVENTS + 9, tasks=("T01", "T02"))
        rows = self.grade()[1]
        self.assertEqual(self.outcome(rows, STEPS[1], "T01"), "FOLLOWED")
        self.assertEqual(self.outcome(rows, STEPS[1], "T02"), "BROKEN")

    def test_verify_must_stamp_a_commit_that_holds_every_task_commit(self):
        self.build(stamp="first")
        rows = self.grade()[1]
        self.assertEqual(self.outcome(rows, STEPS[2]), "BROKEN")
        self.assertIn("does not hold the task commit", rows[(STEPS[2], None)][1])
        self.verify(220, self.git("rev-parse", "HEAD"))
        self.assertEqual(self.outcome(self.grade()[1], STEPS[2]), "FOLLOWED")

    def test_a_stamped_commit_the_repo_does_not_know_a_commit_off_the_branch_and_no_record_are_told_apart(self):
        self.build()
        self.verify(220, "d" * 40)
        self.assertEqual(self.outcome(self.grade()[1], STEPS[2]), "UNREADABLE")
        off = self.git("commit-tree", "-m", "side", "HEAD^{tree}", "-p", self.git("rev-parse", "HEAD~1"))
        self.verify(221, off)
        rows = self.grade()[1]
        self.assertEqual(self.outcome(rows, STEPS[2]), "BROKEN")
        self.assertIn("not in the history of", rows[(STEPS[2], None)][1])
        self.verify(222, "not-a-hash")
        self.assertEqual(self.outcome(self.grade()[1], STEPS[2]), "UNREADABLE")
        os.remove(os.path.join(self.folder, "verify.md"))
        rows = self.grade()[1]
        self.assertEqual(self.outcome(rows, STEPS[2]), "UNREADABLE")
        self.assertIn("no verify.md", rows[(STEPS[2], None)][1])

    def test_verify_with_no_verifier_start_is_unreached(self):
        self.build()
        path = os.path.join(self.folder, ".run", "run-log.jsonl")
        with open(path, encoding="utf-8") as handle:
            kept = [line for line in handle if '"verifier-agent"' not in line]
        write(self.folder, ".run/run-log.jsonl", "".join(kept))
        self.assertEqual(self.outcome(self.grade()[1], STEPS[2]), "UNREACHED")

    def test_a_pull_request_must_come_after_the_first_commit_of_the_verification_record(self):
        self.build(verify_at=None, pr_at=None)
        self.assertEqual(self.outcome(self.grade()[1], STEPS[3]), "UNREACHED")  # no run summary names one
        self.run_summary(205)  # the unfilled template: '#PR' is no pull request number
        self.assertEqual(self.outcome(self.grade()[1], STEPS[3]), "UNREACHED")
        self.run_summary(210, 12)
        rows = self.grade()[1]
        self.assertEqual(self.outcome(rows, STEPS[3]), "BROKEN")
        self.assertIn("no commit holds a verification record", rows[(STEPS[3], None)][1])
        self.verify(220, self.git("rev-parse", "HEAD"))
        rows = self.grade()[1]
        self.assertEqual(self.outcome(rows, STEPS[3]), "BROKEN")
        self.assertIn("out of order", rows[(STEPS[3], None)][1])

    def test_one_commit_for_both_and_a_summary_only_in_the_working_tree_are_unreadable(self):
        self.build(verify_at=None, pr_at=None)
        self.verify(200, self.git("rev-parse", "HEAD"))
        write(self.folder, "run-summary.md", "- Result: PR open #12 · Started x · Finished y\n")
        rows = self.grade()[1]
        self.assertEqual(self.outcome(rows, STEPS[3]), "UNREADABLE")
        self.assertIn("working tree only", rows[(STEPS[3], None)][1])
        self.commit_at(self.specs, 201, "both")
        self.assertEqual(self.outcome(self.grade()[1], STEPS[3]), "FOLLOWED")

    def test_a_broken_gate_step_gates_the_four_git_steps(self):
        self.build()
        path = os.path.join(self.folder, ".run", "run-log.jsonl")
        with open(path, encoding="utf-8") as handle:
            events = [json.loads(line) for line in handle]
        plan = [event for event in events if event.get("stage") == "plan"]
        events = plan + [event for event in events if event.get("stage") != "plan"]  # plan before spec: BROKEN
        write(self.folder, ".run/run-log.jsonl", "".join(json.dumps(event, sort_keys=True) + "\n" for event in events))
        code, rows, out = self.grade()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.outcome(rows, "spec-before-plan"), "BROKEN")
        for step, task in ((STEPS[0], "T01"), (STEPS[1], "T01"), (STEPS[2], None), (STEPS[3], None)):
            self.assertEqual(self.outcome(rows, step, task), "GATED", (step, rows[(step, task)]))

    def test_odd_inputs_are_unreadable_or_refused_never_a_traceback(self):
        self.build()
        code, _, out = self.grade(folder=self.folder + "/.run/run-log.jsonl")  # the spec folder is derived from .run
        self.assertEqual(code, 0, out)
        code, out, err = run_script("run_order.py", self.folder, "--repo", os.path.join(self.repo, "absent"))
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", err)
        code, rows, out = self.grade("--rev", "no-such-branch")
        self.assertNotIn("Traceback", out)
        self.assertEqual(self.outcome(rows, STEPS[0], "T01"), "UNREADABLE")
        self.assertEqual(self.outcome(rows, STEPS[2]), "UNREADABLE")
        elsewhere = os.path.join(self.repo, "outside-run")  # a log with no .run folder and no --spec-folder
        with open(os.path.join(self.folder, ".run", "run-log.jsonl"), encoding="utf-8") as handle:
            write(elsewhere, "run-log.jsonl", handle.read())
        code, out, _ = run_script("run_order.py", os.path.join(elsewhere, "run-log.jsonl"), "--repo", self.repo)
        self.assertEqual(code, 0, out)
        self.assertIn("no spec folder is known", out)
        self.assertEqual(run_script("run_order.py", os.path.join(elsewhere, "run-log.jsonl"), "--repo", self.repo,
                                    "--spec-folder", self.folder)[0], 0)

    def test_a_subject_with_control_characters_or_a_hostile_hash_prints_one_plain_line(self):
        self.build(tests_at=None)
        write(self.repo, "x.txt", "x")
        self.commit_at(self.repo, 10, "[001] T01 tests: x\x1b[31mred\nfake: FOLLOWED (ok)")
        self.verify(220, "e" * 39 + "\x1b")
        code, rows, out = self.grade()
        self.assertNotIn("\x1b", out)
        self.assertEqual(len([line for line in out.splitlines() if line.startswith("- ")]), len(rows) + 0)

    def test_a_history_past_the_cap_is_unreadable_never_cut_short(self):
        self.build()
        for number in range(7):
            write(self.folder, "tests-lock.json", json.dumps({"tasks": {"T01": {"files": {"a.py": "a" * 64}}, "T02": {
                "files": {"a.py": "a" * 64}}, f"X{number}": {"files": {"a.py": "a" * 64}}}, "changes": []}))
            self.commit_at(self.specs, 230 + number, f"lock {number}")
        with mock.patch.object(run_order_git, "MAX_COMMITS", 5):
            from run_order import main
            import contextlib
            import io
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                main([self.folder, "--repo", self.repo])
        self.assertIn("more than 5 commits changed tests-lock.json", out.getvalue())
        self.assertNotIn("Traceback", out.getvalue())

    def test_a_commit_made_in_the_first_second_of_the_events_minute_is_the_same_minute(self):
        self.seconds = 0
        self.build(tests_at=EVENTS, lock_at=EVENTS)
        rows = self.grade()[1]
        self.assertEqual(self.outcome(rows, STEPS[0], "T01"), "UNREADABLE")
        self.assertEqual(self.outcome(rows, STEPS[1], "T01"), "UNREADABLE")
        self.seconds = 59
        write(self.repo, "late.txt", "x")
        self.commit_at(self.repo, EVENTS - 1, "[001] T01 tests: again")
        self.assertEqual(self.outcome(self.grade()[1], STEPS[0], "T01"), "FOLLOWED")  # the earliest one counts

    def test_a_verification_record_and_a_pull_request_first_named_in_one_commit_are_unreadable(self):
        self.build(verify_at=None, pr_at=None)
        write(self.folder, "run-summary.md", "- Result: PR open #12 · Started x · Finished y\n")
        self.verify(220, self.git("rev-parse", "HEAD"))
        rows = self.grade()[1]
        self.assertEqual(self.outcome(rows, STEPS[3]), "UNREADABLE")
        self.assertIn("one commit", rows[(STEPS[3], None)][1])

    def test_many_commits_that_mention_tests_are_unreadable_never_cut_short(self):
        self.build()
        for number in range(7):
            write(self.repo, f"more{number}.txt", "x")
            self.commit_at(self.repo, 20 + number, f"[001] T09 tests: more {number}")
        with mock.patch.object(run_order_git, "MAX_COMMITS", 5):
            import contextlib
            import io
            from run_order import main
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                main([self.folder, "--repo", self.repo])
        self.assertIn("more than 5 commits mention 'tests:'", out.getvalue())

    def test_the_cost_of_grading_grows_with_the_history_not_with_the_square_of_it(self):
        self.build()
        calls = []
        real = run_order_git.ask

        def counting(repo, *args, **kwargs):
            """Count the git commands one grading runs."""
            calls.append(args[:1])
            return real(repo, *args, **kwargs)

        with mock.patch.object(run_order_git, "ask", counting):
            self.grade()  # in a child process: not counted; run in this one below
            from run_order import main
            import contextlib
            import io
            with contextlib.redirect_stdout(io.StringIO()):
                main([self.folder, "--repo", self.repo])
        small = len(calls)
        for number in range(40):
            write(self.folder, "tests-lock.json", json.dumps({"tasks": {"T01": {"files": {"a.py": "a" * 64}}, "T02": {
                "files": {"a.py": "a" * 64}}, f"X{number}": {"files": {"a.py": "a" * 64}}}, "changes": []}))
            self.commit_at(self.specs, 230 + number, f"lock {number}")
        calls.clear()
        with mock.patch.object(run_order_git, "ask", counting):
            with contextlib.redirect_stdout(io.StringIO()):
                main([self.folder, "--repo", self.repo])
        self.assertGreater(small, 3)
        self.assertEqual(len(calls), small)  # the number of git commands does not grow with the lock's history


class OrdinaryRuns(Scene):
    """Correct runs of several shapes, each with real commits: no row may be BROKEN or GATED."""

    def test_correct_runs_of_every_shape_report_nothing_broken(self):
        rng, total, bad = random.Random(7), 0, []
        for number in range(12):
            scene = type(self)("test_correct_runs_of_every_shape_report_nothing_broken")
            scene.setUp()
            try:
                tasks = [f"T{n:02d}" for n in range(1, rng.randint(2, 4) + 1)]
                small = tuple(task for task in tasks if rng.random() < 0.5)
                scene.build(small=small, full=tuple(task for task in tasks if task not in small),
                          tests_at=rng.randint(1, 50), lock_at=rng.randint(1, 50), verify_at=rng.randint(100, 150),
                          pr_at=rng.randint(151, 190))
                code, rows, out = scene.grade()
                total += len(rows)
                bad += [(number, key, value) for key, value in rows.items() if value[0] in ("BROKEN", "GATED")]
                self.assertEqual(code, 0, out)
            finally:
                scene.doCleanups()
        self.assertGreater(total, 50)
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
