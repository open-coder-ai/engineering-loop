"""Tests for RUNSUMMARY-FIX: the run summary's counts, locks, paths and texts (one test of each reproduced case, and
one that the correct case still passes)."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script, write

sys.path.insert(0, SCRIPTS)
import collect_run_summary_agent as agent  # noqa: E402
import collect_run_summary_budget as budget  # noqa: E402
import collect_run_summary_log as run_log  # noqa: E402

NO_LIMIT = "- Budget per run: [none] agent runs · [none] tokens\n"
CLEAN = "none: nothing found\nfindings: 0 blocking, 0 non-blocking\n"


class Case(unittest.TestCase):
    """A spec folder beside its settings file."""

    def setUp(self):
        """Create the spec folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        self.spec = os.path.join(self.root, "001-export")
        os.makedirs(os.path.join(self.spec, ".run", "handoff"))
        write(self.root, "engineering-loop.md", NO_LIMIT)

    def summary(self, *args, stdin=None):
        """Run collect_run_summary.py on the spec folder: (exit code, stdout, stderr)."""
        return run_script("collect_run_summary.py", args[0], self.spec, *args[1:], stdin=stdin)

    def log_text(self):
        """Return the run log's text."""
        with open(run_log.log_path(self.spec), encoding="utf-8") as handle:
            return handle.read()

    def handoff(self, name):
        """Return a path in the spec folder's handoff folder."""
        return os.path.join(self.spec, ".run", "handoff", name)


class BudgetText(Case):
    """C-R-n5, C-R-n6."""

    def test_a_limit_of_zero_says_zero_not_no_limit(self):
        write(self.root, "engineering-loop.md", "- Budget per run: [0] agent runs · [0] tokens\n")
        code, out, _ = self.summary("budget")
        self.assertEqual(code, 1, out)
        self.assertIn("- 0 of 0 agent runs; 0 of 0 tokens", out)
        self.assertNotIn("no limit", out)

    def test_no_limit_and_a_real_limit_still_read_as_before(self):
        self.assertIn("0 of no limit agent runs; 0 of no limit tokens", self.summary("budget")[1])
        write(self.root, "engineering-loop.md", "- Budget per run: [5] agent runs · [1,000] tokens\n")
        self.assertIn("0 of 5 agent runs; 0 of 1,000 tokens", self.summary("budget")[1])

    def test_each_lock_names_itself_in_its_timeout_message(self):
        wanted = {"budget.lock": "error: begin: ", "progress.lock": "error: progress: ",
                  "background.lock": "error: run log: "}
        for name, start in wanted.items():
            write(self.spec, f".run/{name}", "")
            with self.subTest(name), mock.patch.object(budget, "LOCK_WAIT", 0.2), \
                    mock.patch("sys.stderr") as err, self.assertRaises(SystemExit) as caught:
                with budget.budget_lock(self.spec, name):
                    self.fail("the lock was free")
            self.assertEqual(caught.exception.code, budget.LOCK_BUSY)
            said = "".join(call.args[0] for call in err.write.call_args_list)
            self.assertTrue(said.startswith(start), said)
            self.assertNotIn("another begin holds" if name != "budget.lock" else "no such text", said)
            os.remove(os.path.join(self.spec, ".run", name))


class Locks(Case):
    """C-R-p1, C-R-p2."""

    def test_a_held_log_lock_stops_an_append_a_repair_and_an_amend_before_they_write(self):
        run_log.add_event(self.spec, "agent", {"stage": "verify", "agent": "reviewer-agent"})
        before = self.log_text()
        write(self.spec, ".run/log.lock", "")
        operations = {
            "append": lambda: run_log.add_event(self.spec, "stage", {"stage": "build"}),
            "repair": lambda: run_log.repair(type("Args", (), {"spec_dir": self.spec})),
            "amend": lambda: agent.amend(type("Args", (), {"spec_dir": self.spec, "stage": "verify",
                                                           "agent": "reviewer-agent", "task": None})),
        }
        for name, operation in operations.items():
            with self.subTest(name), mock.patch.object(run_log, "LOG_LOCK_WAIT", 0.2), mock.patch("sys.stderr"), \
                    mock.patch("sys.stdout"), self.assertRaises(SystemExit) as caught:
                operation()
            self.assertEqual(caught.exception.code, budget.LOCK_BUSY)
            self.assertEqual(self.log_text(), before)

    def test_with_the_lock_free_each_works_and_leaves_no_lock_behind(self):
        run_log.add_event(self.spec, "agent", {"stage": "verify", "agent": "reviewer-agent"})
        run_log.add_event(self.spec, "stage", {"stage": "build"})
        self.assertEqual(agent.amend(type("Args", (), {"spec_dir": self.spec, "stage": "verify",
                                                       "agent": "reviewer-agent", "task": None})), 0)
        self.assertEqual(run_log.repair(type("Args", (), {"spec_dir": self.spec})), 0)
        self.assertIn('"wrong_report": true', self.log_text())
        self.assertEqual(self.log_text().count('"kind": "stage"'), 1)
        self.assertFalse(os.path.exists(os.path.join(self.spec, ".run", "log.lock")))

    def test_a_cut_last_line_is_mended_inside_an_append_with_no_deadlock(self):
        run_log.add_event(self.spec, "stage", {"stage": "spec"})
        with open(run_log.log_path(self.spec), "a", encoding="utf-8") as handle:
            handle.write('{"kind": "start", "stage": "pl')
        run_log.add_event(self.spec, "stage", {"stage": "plan"})
        self.assertEqual(self.log_text().count('"kind": "stage"'), 2)
        self.assertIn('"kind": "repair"', self.log_text())

    # A child that waits LOG_LOCK_WAIT seconds for the log lock and fails gets exit code LOCK_BUSY and records nothing
    # (a refusal, not a lost event), so a busy runner can starve one of four children that take the lock 400 times
    # each. The child asks again after a refusal, up to argv[5] times, so what is checked is that no event is lost.
    WORKER = ("import sys\nsys.path.insert(0, sys.argv[1])\nimport collect_run_summary_agent as a\n"
              "import collect_run_summary_log as l\nspec = sys.argv[2]\nl.LOG_LOCK_WAIT = float(sys.argv[4])\n"
              "args = type('A', (), {'spec_dir': spec, 'stage': 'verify', 'agent': 'reviewer-agent', 'task': None})\n"
              "def once(work):\n    for _ in range(int(sys.argv[5])):\n        try:\n            return work()\n"
              "        except SystemExit as stop:\n            if stop.code != 3:\n                raise\n"
              "    sys.exit(3)\n"
              "for _ in range(int(sys.argv[6])):\n    (once(lambda: a.amend(args)) if sys.argv[3] == 'amend' else\n"
              "     once(lambda: l.add_event(spec, 'stage', {'stage': 'build'})))\n")

    def workers(self, kinds, wait, tries, rounds):
        """Run one child per kind to the end (all of them, before anything is asserted) and return their exit codes."""
        procs = [subprocess.Popen([sys.executable, "-c", self.WORKER, SCRIPTS, self.spec, which, str(wait),
                                   str(tries), str(rounds)], stdout=subprocess.PIPE) for which in kinds]
        for proc in procs:
            proc.communicate()
        return [proc.returncode for proc in procs]

    def test_parallel_appends_and_amends_lose_no_event(self):
        run_log.add_event(self.spec, "agent", {"stage": "verify", "agent": "reviewer-agent"})
        codes = self.workers(("append", "append", "append", "amend"), 3, 100, 400)
        self.assertEqual(codes, [0, 0, 0, 0])
        self.assertEqual(self.log_text().count('"kind": "stage"'), 1200)

    def test_a_refused_write_is_asked_again_and_lands_once_the_lock_is_free(self):
        """Correct case: a lock held for a moment refuses the child, which asks again; the event is recorded once."""
        write(self.spec, ".run/log.lock", f"{os.getpid()} {socket.gethostname()}")
        holder = threading.Timer(1.0, os.remove, [os.path.join(self.spec, ".run", "log.lock")])
        holder.start()
        self.addCleanup(holder.join)
        self.assertEqual(self.workers(("append",), 0.1, 100, 1), [0])
        self.assertEqual(self.log_text().count('"kind": "stage"'), 1)

    def test_a_lock_that_stays_held_leaves_the_child_refused_and_the_log_untouched(self):
        """Wrong case: a lock held throughout is not worked around; the child gives up and writes nothing."""
        write(self.spec, ".run/log.lock", f"{os.getpid()} {socket.gethostname()}")
        self.assertEqual(self.workers(("append", "amend"), 0.1, 3, 1), [budget.LOCK_BUSY, budget.LOCK_BUSY])
        self.assertFalse(os.path.exists(run_log.log_path(self.spec)))

    def test_a_lock_whose_holder_has_gone_is_cleared_at_once_and_a_live_holders_is_waited_for(self):
        if os.name == "nt":
            self.skipTest("no way to ask whether a process runs")
        import socket
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        path = os.path.join(self.spec, ".run", "budget.lock")
        write(self.spec, ".run/budget.lock", f"{gone.pid} {socket.gethostname()}")
        with budget.budget_lock(self.spec):  # a fresh file, but its holder is dead: taken at once
            with open(path, encoding="ascii") as handle:
                self.assertEqual(handle.read().split()[0], str(os.getpid()))
        for held in (f"{os.getpid()} {socket.gethostname()}", f"{gone.pid} another-host", "not a holder"):
            write(self.spec, ".run/budget.lock", held)
            with self.subTest(held), mock.patch.object(budget, "LOCK_WAIT", 0.2), mock.patch("sys.stderr"), \
                    self.assertRaises(SystemExit):
                with budget.budget_lock(self.spec):
                    self.fail("a lock held by a live or unknown holder was taken")
            os.remove(path)

    def test_the_hook_names_the_lock_that_stayed_held(self):
        spec = self.spec.replace(os.sep, "/")
        write(self.spec, "spec.md", "# spec\n")  # the hook records only in a spec folder
        tool = {"description": "plan", "model": "model-a",
                "prompt": f"Do it.\nRUN-LOG: spec={spec} stage=plan agent=planner-agent task=T01\n"}
        call = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_input": tool})
        for lock, said in (("log.lock", "run log lock busy"), ("budget.lock", "budget lock busy")):
            with self.subTest(lock):
                write(self.spec, f".run/{lock}", "")
                done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "run_log_hook.py"), "pre"], input=call,
                                      capture_output=True, text=True, timeout=30, check=False)
                os.remove(os.path.join(self.spec, ".run", lock))
                self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
                self.assertIn(said, done.stderr)

    def lock_file(self, age):
        """Make the budget lock, `age` seconds old; return its path."""
        path = os.path.join(self.spec, ".run", "budget.lock")
        write(self.spec, ".run/budget.lock", "")
        old = time.time() - age
        os.utime(path, (old, old))
        return path

    def test_a_waiter_that_saw_a_stale_lock_does_not_remove_the_fresh_one_made_since(self):
        path = self.lock_file(500)
        real = os.path.getmtime
        calls = []

        def getmtime(name):
            """The first look at the lock sees it stale; then another waiter replaces it with a fresh one."""
            seen = real(name)
            if os.fspath(name) == path and not calls:
                calls.append(name)
                os.remove(path)
                write(self.spec, ".run/budget.lock", "")
            return seen

        with mock.patch.object(budget, "LOCK_WAIT", 0.3), mock.patch("os.path.getmtime", getmtime), \
                mock.patch("sys.stderr"), self.assertRaises(SystemExit) as caught:
            with budget.budget_lock(self.spec):
                self.fail("the fresh lock another waiter holds was removed")
        self.assertEqual(caught.exception.code, budget.LOCK_BUSY)
        self.assertTrue(os.path.exists(path))
        self.assertLess(time.time() - real(path), 60)

    def test_a_lock_that_is_really_stale_is_cleared_and_taken_and_a_fresh_one_is_waited_for(self):
        self.lock_file(500)
        with budget.budget_lock(self.spec):
            self.assertTrue(os.path.exists(os.path.join(self.spec, ".run", "budget.lock")))
        self.assertFalse(os.path.exists(os.path.join(self.spec, ".run", "budget.lock")))
        self.assertFalse(os.path.exists(os.path.join(self.spec, ".run", "budget.lock.reap")))
        self.lock_file(1)
        with mock.patch.object(budget, "LOCK_WAIT", 0.2), mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            with budget.budget_lock(self.spec):
                self.fail("a fresh lock was taken")


class Counts(Case):
    """C-R-n3, C-R-n7."""

    def test_a_question_count_below_one_is_refused_and_records_nothing(self):
        for count in ("-3", "0", "x"):
            code, _, err = self.summary("record", "question", "--stage", "plan", "--count", count)
            self.assertEqual(code, 2, count + err)
        self.assertFalse(os.path.exists(run_log.log_path(self.spec)))

    def test_a_question_count_of_one_or_more_is_recorded(self):
        self.assertEqual(self.summary("record", "question", "--stage", "plan", "--count", "2")[0], 0)
        self.assertEqual(self.summary("record", "question", "--stage", "plan")[0], 0)
        self.assertIn('"count": 2', self.log_text())

    def test_red_runs_shows_an_escape_or_a_bidi_mark_as_text(self):
        output = "FAILED t.py::test_x \x1b[31mred\u202e AssertionError"
        self.assertEqual(self.summary("record", "red", "--task", "T01", "--test", "t.py::test_x",
                                      "--output", output)[0], 0)
        code, out, _ = self.summary("red-runs")
        self.assertEqual(code, 0)
        for bad in ("\x1b", "\u202e"):
            self.assertNotIn(bad, out)
        self.assertIn("\\x1b[31mred\\u202e AssertionError", out)

    def test_red_runs_prints_a_plain_line_as_it_was_recorded(self):
        self.summary("record", "red", "--task", "T01", "--test", "t.py::test_x",
                     "--output", "FAILED t.py::test_x - AssertionError: 1 != 2")
        self.assertEqual(self.summary("red-runs")[1], "T01 | t.py::test_x | FAILED t.py::test_x - AssertionError: 1 != 2\n")


class FindingsFiles(Case):
    """C-R-n4, C-R-p3, C-R-p4, C-R-p5."""

    def begin(self, name, *more):
        """Run begin for a reviewer that will save findings under `name`."""
        return self.summary("begin", "--stage", "verify", "--agent", "reviewer-agent", "--task", "T01",
                            "--findings-file", self.handoff(name), *more)

    def test_a_count_line_in_backticks_is_refused_by_the_check(self):
        write(self.spec, ".run/handoff/findings-a.md", "none: nothing\n`findings: 0 blocking, 0 non-blocking`\n")
        code, out, _ = run_script("collect_run_summary.py", "findings", self.handoff("findings-a.md"))
        self.assertEqual(code, 1, out)
        self.assertIn("does not end with the line", out)

    def test_save_findings_takes_the_backticks_off_and_the_saved_file_is_plain(self):
        self.assertEqual(self.begin("findings-a.md")[0], 0)
        code, out, _ = self.summary("save-findings", self.handoff("findings-a.md"),
                                    stdin="none: nothing\n`findings: 0 blocking, 0 non-blocking`.\n")
        self.assertEqual(code, 0, out)
        self.assertIn("took the backticks off the count line", out)
        with open(self.handoff("findings-a.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().splitlines()[-1], "findings: 0 blocking, 0 non-blocking.")

    def test_a_plain_count_line_is_saved_as_it_is_with_no_note(self):
        self.assertEqual(self.begin("findings-a.md")[0], 0)
        code, out, _ = self.summary("save-findings", self.handoff("findings-a.md"), stdin=CLEAN)
        self.assertEqual(code, 0, out)
        self.assertNotIn("backticks", out)
        with open(self.handoff("findings-a.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), CLEAN)

    def test_a_symbolic_link_in_place_of_the_handoff_folder_is_refused_and_nothing_is_written_through_it(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        link = self.handoff("").rstrip(os.sep)
        os.rmdir(link)
        try:
            os.symlink(outside.name, link)
        except (OSError, NotImplementedError):
            self.skipTest("no symbolic links here")
        code, out, err = self.begin("findings-x.md")
        self.assertNotEqual(code, 0, out)
        code, out, err = self.summary("save-findings", self.handoff("findings-x.md"), stdin=CLEAN)
        self.assertEqual(code, 2, out + err)
        self.assertIn("symbolic link", err)
        self.assertEqual(os.listdir(outside.name), [])

    def test_a_count_line_in_backticks_from_before_is_read_with_them_off(self):
        import collect_run_summary_findings as found
        old = "blocking: [behaviour] a row is dropped\n`findings: 1 blocking, 0 non-blocking`\n"
        self.assertEqual(found.check_findings(old, "f")[0], None)
        self.assertEqual(found.check_findings(found.plain_count_line(old), "f")[0], (1, 0))
        import close_review  # reads findings through the collect_run_summary facade, which must carry the helper
        self.assertIs(close_review.crs.plain_count_line, found.plain_count_line)
        plain = "blocking: [behaviour] a row is dropped\nfindings: 1 blocking, 0 non-blocking\n"
        self.assertEqual(found.plain_count_line(plain), plain)

    def test_the_real_handoff_folder_still_takes_a_findings_file(self):
        self.assertEqual(self.begin("findings-x.md")[0], 0)
        code, out, err = self.summary("save-findings", self.handoff("findings-x.md"), stdin=CLEAN)
        self.assertEqual(code, 0, out + err)
        self.assertTrue(os.path.isfile(self.handoff("findings-x.md")))

    def test_send_back_and_recheck_refuse_findings_from_a_path_outside_the_handoff_folder(self):
        text = "blocking: [behaviour] the export drops a row\nfindings: 1 blocking, 0 non-blocking\n"
        write(self.root, "findings-review.md", text)
        outside = os.path.join(self.root, "findings-review.md")
        code, out, _ = self.summary("send-back", "--task", "T01", "--findings", outside, "--row", "1")
        self.assertEqual(code, 1, out)
        self.assertIn("is not under", out)
        code, out, _ = self.summary("recheck", "--task", "T01", "--findings", outside, "--reply", outside)
        self.assertEqual(code, 1, out)
        self.assertIn("is not under", out)
        self.assertFalse(os.path.exists(run_log.log_path(self.spec)))

    def test_send_back_takes_the_findings_file_inside_the_handoff_folder(self):
        text = "blocking: [behaviour] the export drops a row\nfindings: 1 blocking, 0 non-blocking\n"
        write(self.spec, ".run/handoff/findings-review.md", text)
        code, out, _ = self.summary("send-back", "--task", "T01", "--findings", self.handoff("findings-review.md"),
                                    "--row", "1")
        self.assertEqual(code, 0, out)
        self.assertIn("recorded 1 finding(s)", out)

    def test_a_save_closes_its_own_start_with_that_starts_model_and_head(self):
        self.assertEqual(self.begin("findings-a.md", "--model", "opus", "--head", "aaaaaaa")[0], 0)
        self.assertEqual(self.begin("findings-b.md", "--model", "haiku", "--head", "bbbbbbb")[0], 0)
        code, out, _ = self.summary("save-findings", self.handoff("findings-a.md"), stdin=CLEAN)
        self.assertEqual(code, 0, out)
        closed = [line for line in self.log_text().splitlines() if '"kind": "agent"' in line]
        self.assertEqual(len(closed), 1)
        self.assertIn('"head": "aaaaaaa"', closed[0])
        self.assertIn('"model": "opus"', closed[0])
        self.assertNotIn("bbbbbbb", closed[0])

    def test_a_save_of_the_later_start_takes_the_later_starts_model_and_head(self):
        self.begin("findings-a.md", "--model", "opus", "--head", "aaaaaaa")
        self.begin("findings-b.md", "--model", "haiku", "--head", "bbbbbbb")
        self.assertEqual(self.summary("save-findings", self.handoff("findings-b.md"), stdin=CLEAN)[0], 0)
        closed = [line for line in self.log_text().splitlines() if '"kind": "agent"' in line]
        self.assertIn('"head": "bbbbbbb"', closed[0])
        self.assertIn('"model": "haiku"', closed[0])


class Progress(Case):
    """C-R-n1."""

    def setUp(self):
        """Create a git repo for the facts line."""
        super().setUp()
        self.repo = os.path.join(self.root, "repo")
        os.makedirs(self.repo)
        subprocess.run(["git", "init", "-q", self.repo], check=True)

    def block(self):
        """Return the Ruled out: lines of progress.md."""
        with open(os.path.join(self.spec, ".run", "progress.md"), encoding="utf-8") as handle:
            text = handle.read()
        return [line for line in text.split("Ruled out:\n")[1].splitlines() if line.startswith("- T")]

    def progress(self, *args):
        """Run progress; require it to succeed."""
        code, out, err = self.summary("progress", "--repo", self.repo, *args)
        self.assertEqual(code, 0, out + err)

    def test_a_dead_end_with_a_long_reason_is_one_line_after_a_rewrite_not_two(self):
        reason = "x" * 400
        self.progress("--task", "T01", "--ruled-out", reason)
        self.assertEqual(len(self.block()), 1)
        self.progress("--stage", "build")
        self.progress("--task", "T01", "--ruled-out", reason)
        self.assertEqual(self.block(), ["- T01 | none | " + "x" * 300])

    def test_a_short_reason_is_unchanged_and_a_hand_written_long_line_of_no_form_is_still_cut(self):
        self.progress("--task", "T01", "--ruled-out", "widen the lock")
        write(self.spec, ".run/ruled-out.txt", "- T01 | none | widen the lock\n- " + "n" * 400 + "\n")
        os.remove(os.path.join(self.spec, ".run", "progress.md"))
        self.progress("--stage", "build")
        with open(os.path.join(self.spec, ".run", "progress.md"), encoding="utf-8") as handle:
            lines = [line for line in handle.read().split("Ruled out:\n")[1].splitlines() if line.startswith("- ")]
        self.assertEqual(lines, ["- T01 | none | widen the lock", "- " + "n" * 298])


class Evidence(Case):
    """C-S-n12: the verify skill says what save-evidence does with a missing reply."""

    def test_a_missing_reply_is_refused_and_an_empty_file_saves_zero_items(self):
        target = os.path.join(self.spec, ".run", "reply-evidence.md")
        code, out, _ = self.summary("save-evidence", "--file", target)
        self.assertEqual(code, 1, out)
        self.assertIn("nothing written", out)
        self.assertFalse(os.path.exists(self.handoff("branch/yagni-evidence.md")))
        write(self.spec, ".run/reply-evidence.md", "")
        code, out, _ = self.summary("save-evidence", "--file", target)
        self.assertEqual((code, out.strip()), (0, "save-evidence: 0 items listed"))
        with open(self.handoff("branch/yagni-evidence.md"), encoding="utf-8") as handle:
            self.assertIn("0 items listed by the shapes below.", handle.read())

    def test_the_skill_names_the_refusal_and_the_empty_file(self):
        path = os.path.join(os.path.dirname(SCRIPTS), "skills", "verify", "SKILL.md")
        with open(path, encoding="utf-8") as handle:
            text = " ".join(handle.read().split())
        self.assertIn("is refused with nothing written: write an empty file at that path", text)
        self.assertNotIn("is saved as an empty one", text)


if __name__ == "__main__":
    unittest.main()
