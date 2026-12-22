"""EL-REC: the gate's own refusal count, the saved reply closing its run-log end, a failed run's summary, spend from
the session result, and the installed plugin checked against its own hash list."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)
import plugin_skew

PLUGIN = os.path.dirname(SCRIPTS)
NO_LIMIT = "- Budget per run: [none] agent runs · [none] tokens\n"
CLEAN = "none: spec.md answers the idea, proven by its own lines\nfindings: 0 blocking, 0 non-blocking\n"

RESULT = {"type": "result", "total_cost_usd": 1.5, "modelUsage": {
    "m1": {"inputTokens": 100, "outputTokens": 50, "cacheReadInputTokens": 1000, "cacheCreationInputTokens": 10},
    "m2": {"inputTokens": 1, "outputTokens": 2, "costUSD": 0.1}}}


class Case(unittest.TestCase):
    """A specs folder with a spec, a loop home and a production repo, for the summary commands."""

    def setUp(self):
        """Make the folders and a git repo to stand in for the production repo."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        self.spec = os.path.join(self.root, "specs", "001-export")
        self.home = os.path.join(self.root, "home")
        self.repo = os.path.join(self.root, "prod")
        for path in (os.path.join(self.spec, ".run"), self.home, self.repo):
            os.makedirs(path)
        with open(os.path.join(self.root, "specs", "engineering-loop.md"), "w", encoding="utf-8") as handle:
            handle.write(NO_LIMIT)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        self.env = {**os.environ, "ENGINEERING_LOOP_HOME": self.home}

    def run_summary(self, *args, stdin=None):
        """Run collect_run_summary.py in the production repo; return (exit code, output)."""
        code, out, err = run_script("collect_run_summary.py", *args, cwd=self.repo, env=self.env, stdin=stdin)
        return code, out + err

    def events(self):
        """Return the run log's events."""
        path = os.path.join(self.spec, ".run", "run-log.jsonl")
        with open(path, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]

    def summary(self):
        """Return the text of run-summary.md."""
        with open(os.path.join(self.spec, "run-summary.md"), encoding="utf-8") as handle:
            return handle.read()

    def spec_md(self):
        """Write a spec.md so a normal write is allowed."""
        with open(os.path.join(self.spec, "spec.md"), "w", encoding="utf-8") as handle:
            handle.write("# Spec export\n")

    def gate_record(self, **sessions):
        """Write the gate's record the way gate_hooks does: refusals by rule id, per session, for the repo."""
        root = os.path.realpath(self.repo)
        held = {name: {"calls": 3, "seen": "2999-01-01T00:00:00Z", "denies": denies}  # active in any run
                for name, denies in sessions.items()}
        with open(os.path.join(self.home, "hook-seen.json"), "w", encoding="utf-8") as handle:
            json.dump({"repos": {root: {"calls": 9, "sessions": held}}}, handle)


class GateRefusals(Case):
    """The summary's refusal count is the gate's own, not the agents' `record refusal` calls."""

    def test_the_count_is_the_gates_with_its_rule_ids_timeout_included(self):
        self.gate_record(one={"timeout": 4, "tests locked": 2}, two={"timeout": 1, "other": 3})
        self.spec_md()
        self.run_summary("record", self.spec, "stage", "--stage", "ship")
        self.run_summary("record", self.spec, "refusal", "--policy", "loop-gate", "--agent", "builder-agent",
                         "--where", "pre-tool")
        code, out = self.run_summary("write", self.spec)
        self.assertEqual(code, 0, out)
        self.assertIn("- Gate refusals: at most 10 (timeout ×5, other ×3, tests locked ×2) · from the gate's own record"
                      "; a session already running when the run began is counted whole", self.summary().splitlines())

    def test_a_repo_the_gate_kept_nothing_for_is_unmeasured_never_zero(self):
        self.spec_md()
        self.run_summary("record", self.spec, "stage", "--stage", "ship")
        self.assertEqual(self.run_summary("write", self.spec)[0], 0)
        self.assertIn("- Gate refusals: unmeasured (the gate kept no record for this repo)", self.summary())

    def test_a_second_write_replaces_the_line_and_never_doubles_it(self):
        self.gate_record(one={"timeout": 2})
        self.spec_md()
        self.run_summary("record", self.spec, "stage", "--stage", "ship")
        self.run_summary("write", self.spec)
        self.gate_record(one={"timeout": 7})
        self.run_summary("write", self.spec)
        self.assertEqual([line for line in self.summary().splitlines() if line.startswith("- Gate refusals:")],
                         ["- Gate refusals: at most 7 (timeout ×7) · from the gate's own record"
                          "; a session already running when the run began is counted whole"])


class SavedReplyClosesItsEnd(Case):
    """A shell-less critic's or challenger's reply, saved with save-findings, closes its run-log end."""

    def start(self, stage, agent):
        """Begin the agent with its findings file; return the file's path."""
        target = os.path.join(self.spec, ".run", "handoff", f"findings-{agent}.md")
        code, out = self.run_summary("begin", self.spec, "--stage", stage, "--agent", agent, "--model", "sonnet",
                                     "--findings-file", target)
        self.assertEqual(code, 0, out)
        return target

    def test_each_shell_less_agent_gets_its_end_from_the_save(self):
        for stage, agent in (("spec", "spec-critic-agent"), ("plan", "plan-challenger-agent")):
            with self.subTest(agent=agent):
                target = self.start(stage, agent)
                code, out = self.run_summary("save-findings", self.spec, target, stdin=CLEAN)
                self.assertEqual(code, 0, out)
                self.assertIn(f"{stage} {agent} recorded (its return, closed by the save)", out)
                last = self.events()[-1]
                self.assertEqual((last["kind"], last["agent"], last["model"], last["blocking"]),
                                 ("agent", agent, "sonnet", 0))
                self.assertEqual(last["read"], os.path.relpath(target, self.spec).replace(os.sep, "/"))
        code, out = self.run_summary("budget", self.spec)
        self.assertIn("2 of no limit agent runs", out)

    def test_an_end_already_recorded_by_hand_is_not_recorded_twice(self):
        target = self.start("spec", "spec-critic-agent")
        self.run_summary("save-findings", self.spec, target, stdin=CLEAN)
        before = len(self.events())
        code, out = self.run_summary("end", self.spec, "--stage", "spec", "--agent", "spec-critic-agent",
                                     "--findings-file", target)
        self.assertEqual(code, 2, out)  # refused: the start the file names is closed already
        self.assertEqual(len(self.events()), before)

    def test_a_read_only_reviewer_is_closed_by_the_save_the_orchestrator_makes(self):
        target = os.path.join(self.spec, ".run", "handoff", "T01", "findings-review.md")
        self.run_summary("begin", self.spec, "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                         "--findings-file", target)
        code, out = self.run_summary("save-findings", self.spec, target, stdin=CLEAN)
        self.assertEqual(code, 0, out)
        self.assertEqual([event["kind"] for event in self.events()], ["start", "agent"])

    def test_an_agent_that_is_not_one_of_those_is_never_closed_by_a_save(self):
        target = os.path.join(self.spec, ".run", "handoff", "T01", "findings-review.md")
        self.run_summary("begin", self.spec, "--stage", "build", "--agent", "builder-agent", "--task", "T01",
                         "--findings-file", target)
        self.run_summary("save-findings", self.spec, target, stdin=CLEAN)
        self.assertEqual([event["kind"] for event in self.events()], ["start"])


class FailedRun(Case):
    """A failed or parked run still writes run-summary.md, marked with its reason."""

    def test_a_failed_run_with_no_spec_and_no_log_still_gets_a_summary(self):
        code, out = self.run_summary("write", self.spec, "--failed", "the verifier timed out twice")
        self.assertEqual(code, 0, out)
        self.assertIn("- Result: stopped: failed: the verifier timed out twice · Started unmeasured · "
                      "Finished unmeasured", self.summary())
        self.assertIn("- Tool: engineering-loop version", self.summary())

    def test_a_failed_run_takes_its_times_from_the_log_and_a_parked_one_says_parked(self):
        self.run_summary("record", self.spec, "stage", "--stage", "spec")
        first = self.events()[0]["time"]
        code, out = self.run_summary("write", self.spec, "--parked", "needs a person\nsecond line")
        self.assertEqual(code, 0, out)
        result = next(line for line in self.summary().splitlines() if line.startswith("- Result:"))
        self.assertIn("stopped: parked: needs a person", result)
        self.assertIn(f"Started {first}", result)
        self.assertNotIn("\n", result)

    def test_without_failed_a_missing_spec_is_still_refused(self):
        self.run_summary("record", self.spec, "stage", "--stage", "spec")
        code, out = self.run_summary("write", self.spec)
        self.assertEqual(code, 1, out)
        self.assertFalse(os.path.exists(os.path.join(self.spec, "run-summary.md")))


class SessionSpend(Case):
    """Spend comes from the item session's result when the Agent result carried no usage."""

    def write_result(self, result, name="result.json"):
        """Save a session result and return its path."""
        path = os.path.join(self.root, name)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(result, handle)
        return path

    def test_an_agent_run_with_no_usage_is_filled_from_modelusage_and_total_cost(self):
        self.spec_md()
        self.run_summary("begin", self.spec, "--stage", "build", "--agent", "builder-agent", "--task", "T01")
        self.run_summary("end", self.spec, "--stage", "build", "--agent", "builder-agent", "--task", "T01")
        text = "| build | builder-agent ×1 | | | 0 | 0 | unmeasured |\n"
        with open(os.path.join(self.spec, "run-summary.md"), "w", encoding="utf-8") as handle:
            handle.write("- Result: [x] · Started [t] · Finished [t]\n" + text)
        code, out = self.run_summary("write", self.spec, "--session-result", self.write_result(RESULT))
        self.assertEqual(code, 0, out)
        lines = self.summary().splitlines()
        self.assertIn("- Spend (session result): 1,163 tokens · $1.50 (1 session result(s))", lines)
        self.assertNotIn("unmeasured |", self.summary())
        self.assertIn("| build | builder-agent ×1 | | builder-agent 0 / 0 | 0 | 0 | in the session total (Spend line) |", lines)

    def test_a_result_with_neither_figure_says_unmeasured_and_changes_no_cell(self):
        self.spec_md()
        self.run_summary("begin", self.spec, "--stage", "ship", "--agent", "reviewer-agent")
        self.run_summary("end", self.spec, "--stage", "ship", "--agent", "reviewer-agent")
        with open(os.path.join(self.spec, "run-summary.md"), "w", encoding="utf-8") as handle:
            handle.write("- Result: [x] · Started [t] · Finished [t]\n| ship | none | | | 0 | 0 | unmeasured |\n")
        path = self.write_result({"type": "result"})
        self.assertEqual(self.run_summary("write", self.spec, "--session-result", path)[0], 0)
        self.assertIn("- Spend (session result): unmeasured (the session result carries neither", self.summary())
        self.assertIn("| unmeasured |", self.summary())

    def test_an_unreadable_result_is_refused_not_estimated(self):
        self.spec_md()
        self.run_summary("record", self.spec, "stage", "--stage", "ship")
        code, out = self.run_summary("write", self.spec, "--session-result", os.path.join(self.root, "none.json"))
        self.assertEqual(code, 2, out)


class CiLine(Case):
    """The summary's CI line is never `passing` unless a CI run passed."""

    def written(self, *flags, line="- CI: [runs, failures fixed] · Left open (non-blocking): [list]"):
        """Write a summary holding the given CI line, run `write` with the flags, return its CI line."""
        self.spec_md()
        self.run_summary("record", self.spec, "stage", "--stage", "ship")
        with open(os.path.join(self.spec, "run-summary.md"), "w", encoding="utf-8") as handle:
            handle.write(f"- Result: [x] · Started [t] · Finished [t]\n{line}\n")
        self.assertEqual(self.run_summary("write", self.spec, *flags)[0], 0)
        return next(one for one in self.summary().splitlines() if one.startswith("- CI:"))

    def test_a_run_that_never_ran_says_so_and_keeps_the_left_open_part(self):
        line = self.written("--ci-state", "not-run", "--ci-detail", "billing stopped the runner")
        self.assertEqual(line, "- CI: not running (billing stopped the runner); verification relies on local "
                               "checks only · Left open (non-blocking): [list]")

    def test_a_passed_state_is_the_only_way_to_a_passed_line(self):
        self.assertTrue(self.written("--ci-state", "passed", "--ci-detail", "run 12").startswith("- CI: passed (run 12)"))
        self.assertTrue(self.written("--ci-state", "unknown").startswith("- CI: unknown, not confirmed passing"))

    def test_a_line_that_claims_a_pass_with_no_state_becomes_unknown(self):
        line = self.written(line="- CI: 3 runs, all passing · Left open (non-blocking): none")
        self.assertEqual(line, "- CI: unknown, not confirmed passing (the summary named no CI result) · Left open "
                               "(non-blocking): none")
        self.assertIn("[runs, failures fixed]", self.written())  # a template line is left as it is


class PluginSkew(unittest.TestCase):
    """The installed plugin's files are checked against the hash list it carries."""

    def copy(self):
        """Return a small plugin of its own, as an install would have it, with its hash list; never the live source,
        which another test running at the same time may be editing."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        target = os.path.join(folder.name, "engineering-loop")
        for rel, text in (("scripts/a.py", "x = 1\n"), ("scripts/b.py", "y = 2\n"), ("skills/run/guide.md", "# run\n"),
                          (".claude-plugin/plugin.json", '{"version": "0.1.0"}\n')):
            os.makedirs(os.path.dirname(os.path.join(target, rel)), exist_ok=True)
            with open(os.path.join(target, rel), "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        with open(os.path.join(target, plugin_skew.LIST), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(plugin_skew.hash_text(target))
        return target

    def test_stray_files_a_tool_leaves_are_not_skew_and_a_real_extra_file_still_is(self):
        target = self.copy()
        for rel in (".DS_Store", "scripts/.DS_Store", ".pytest_cache/v/cache/x", "scripts/Thumbs.db"):
            os.makedirs(os.path.dirname(os.path.join(target, rel)), exist_ok=True)
            with open(os.path.join(target, rel), "w", encoding="utf-8") as handle:
                handle.write("x")
        self.assertEqual(plugin_skew.check(target)[0], 0)
        with open(os.path.join(target, "scripts", "stray.py"), "w", encoding="utf-8") as handle:
            handle.write("x = 1\n")
        self.assertEqual(plugin_skew.check(target)[0], 1)

    def test_an_install_that_matches_is_none(self):
        code, line = plugin_skew.check(self.copy())
        self.assertEqual((code, line.startswith("plugin skew: none (all ")), (0, True), line)

    def test_a_changed_a_missing_and_an_extra_file_are_named_in_one_line(self):
        target = self.copy()
        with open(os.path.join(target, "scripts", "a.py"), "a", encoding="utf-8") as handle:
            handle.write("# edited\n")
        os.remove(os.path.join(target, "scripts", "b.py"))
        with open(os.path.join(target, "scripts", "stray.py"), "w", encoding="utf-8") as handle:
            handle.write("x = 1\n")
        code, line = plugin_skew.check(target)
        self.assertEqual(code, 1)
        self.assertNotIn("\n", line)
        for part in ("1 changed (scripts/a.py)", "1 missing (scripts/b.py)",
                     "1 extra (scripts/stray.py)", "version 0.1.0"):
            self.assertIn(part, line)

    def test_a_crlf_checkout_is_not_a_mismatch(self):
        target = self.copy()
        path = os.path.join(target, "scripts", "a.py")
        with open(path, "rb") as handle:
            data = handle.read()
        with open(path, "wb") as handle:
            handle.write(data.replace(b"\n", b"\r\n"))
        code, line = plugin_skew.check(target)
        self.assertEqual(code, 0, line)

    def test_an_install_with_no_list_is_unmeasured_not_ok(self):
        target = self.copy()
        os.remove(os.path.join(target, plugin_skew.LIST))
        code, line = plugin_skew.check(target)
        self.assertEqual(code, 2)
        self.assertIn("plugin skew: unmeasured", line)

    def test_the_command_prints_the_line_and_exits_with_its_code(self):
        target = self.copy()
        code, out, err = run_script("plugin_skew.py", "--plugin-dir", target)
        self.assertEqual((code, out.count("\n")), (0, 1), out + err)


if __name__ == "__main__":
    unittest.main()
