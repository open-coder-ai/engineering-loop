"""run_log_hook.py: the Agent tool's begin and end records are written by a hook, with the schema the commands write."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, SH, run_script, write
from test_check_coverage import SPEC

sys.path.insert(0, SCRIPTS)
import run_log_hook

PLUGIN = os.path.dirname(SCRIPTS)
HOOKS_JSON = os.path.join(PLUGIN, "hooks", "claude-hooks.json")
NO_LIMIT = "- Budget per run: [none] agent runs · [none] tokens\n"
TWO_RUNS = "- Budget per run: 1 agent runs · [none] tokens\n"
REPLY = "findings: 0 blocking, 0 non-blocking\n"


class Case(unittest.TestCase):
    """A spec folder with a spec and a settings file, and a way to call the hook as Claude Code does."""

    settings = NO_LIMIT

    def setUp(self):
        """Make the spec folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.spec = os.path.join(folder.name, "001-export")
        write(self.spec, "spec.md", SPEC)
        write(folder.name, "engineering-loop.md", self.settings)

    def call(self, stage="plan", agent="planner-agent", task="T01", extra="", model="sonnet", reply=None, prompt=None):
        """Return the hook's input for one Agent call whose prompt carries the RUN-LOG line."""
        spec = self.spec.replace(os.sep, "/")  # the line is read as shell words: a backslash would be dropped
        line = f"RUN-LOG: spec={spec} stage={stage} agent={agent}" + (f" task={task}" if task else "") + extra
        tool = {"description": "do the work", "prompt": prompt if prompt is not None else f"Do it.\n{line}\nThanks."}
        if model:
            tool["model"] = model
        event = {"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_input": tool}
        if reply is not None:
            event.update(hook_event_name="PostToolUse", tool_response=reply)
        return event

    def run_hook(self, when, event):
        """Run the hook as its own process, as the hook command does; return (exit code, stdout, stderr)."""
        return run_script("run_log_hook.py", when, stdin=json.dumps(event))

    def said(self, out):
        """Return the one visible line the hook printed."""
        lines = out.strip().splitlines()
        self.assertEqual(len(lines), 1, out)
        return json.loads(lines[0])["systemMessage"]

    def log(self):
        """Return the run log's events, or [] when there is none."""
        path = os.path.join(self.spec, ".run", "run-log.jsonl")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]


class BeginAndEnd(Case):
    """The hook writes the records and prints the lines the person reads."""

    def test_an_agent_start_and_return_are_recorded_and_each_prints_one_line(self):
        code, out, err = self.run_hook("pre", self.call())
        self.assertEqual((code, self.said(out)), (0, "[plan] planner started (model sonnet)"), err)
        done = {"totalDurationMs": 750_000, "totalTokens": 4321}
        code, out, err = self.run_hook("post", self.call(reply=done))
        self.assertEqual((code, self.said(out)), (0, "[plan] planner done 12m30s"), err)
        start, agent = self.log()
        self.assertEqual((start["kind"], agent["kind"]), ("start", "agent"))
        self.assertEqual((agent["stage"], agent["agent"], agent["task"], agent["model"], agent["tokens"]),
                         ("plan", "planner-agent", "T01", "sonnet", 4321))

    def test_a_call_with_no_model_is_refused_naming_the_group_and_records_no_start(self):
        for model in (None, "inherit"):
            code, out, err = self.run_hook("pre", self.call(model=model))
            self.assertEqual((code, out), (2, ""), err)
            self.assertIn("no model chosen for the write group", err)
            self.assertIn("Models line", err)
        self.assertEqual(self.log(), [])

    def test_each_group_is_named_in_its_own_refusal(self):
        for agent, group in (("explorer-agent", "explore"), ("reviewer-agent", "review"), ("builder-agent", "write")):
            _code, _out, err = self.run_hook("pre", self.call("plan", agent, None, model=None))
            self.assertIn(f"no model chosen for the {group} group", err)

    def test_a_call_that_names_a_model_passes_and_a_run_log_model_word_counts_too(self):
        code, out, err = self.run_hook("pre", self.call(model="model-c"))
        self.assertEqual((code, self.said(out)), (0, "[plan] planner started (model model-c)"), err)
        shutil.rmtree(os.path.join(self.spec, ".run"))
        code, out, err = self.run_hook("pre", self.call(model=None, extra=" model=model-b"))
        self.assertEqual((code, self.said(out)), (0, "[plan] planner started (model model-b)"), err)

    def test_an_agent_that_is_in_no_model_group_is_not_refused_for_a_model(self):
        code, out, _err = self.run_hook("pre", self.call("plan", "progress-agent", None, model=None))
        self.assertEqual(code, 0)
        self.assertIn("not recorded", self.said(out))

    def test_an_unreadable_run_log_refuses_the_call_and_names_repair(self):
        write(self.spec, ".run/run-log.jsonl", '{"kind": "stage", "stage": "spec", "time": "2026-01-01T00:00:00Z"}\n'
              "not json\n" + '{"kind": "stage", "stage": "plan", "time": "2026-01-01T00:00:01Z"}\n')
        code, out, err = self.run_hook("pre", self.call())
        self.assertEqual((code, out), (2, ""), err)
        self.assertIn("repair", err)

    def test_a_healthy_log_and_an_absent_one_are_not_refused(self):
        self.assertEqual(self.run_hook("pre", self.call())[0], 0)
        self.run_hook("post", self.call(reply={"totalDurationMs": 1000}))
        self.assertEqual(self.run_hook("pre", self.call("plan", "plan-reviewer-agent", None, model="model-c"))[0], 0)

    def test_a_background_launch_records_no_return_and_prints_the_end_command(self):
        self.run_hook("pre", self.call())
        for event in (self.call(reply={"status": "async_launched", "agentId": "a1"}),
                      self.call(reply="Async agent launched successfully")):
            code, out, err = self.run_hook("post", event)
            message = self.said(out)
            self.assertEqual(code, 0, err)
            self.assertIn("launched in the background", message)
            self.assertIn("collect_run_summary.py end", message)
        self.assertEqual([event["kind"] for event in self.log()], ["start"])

    def test_the_background_flag_on_the_call_alone_is_enough_when_the_reply_has_no_run_time(self):
        self.run_hook("pre", self.call())
        event = self.call(reply={"status": "queued"})
        event["tool_input"]["run_in_background"] = True
        self.run_hook("post", event)
        self.assertEqual([event["kind"] for event in self.log()], ["start"])

    def test_a_foreground_return_that_reports_its_time_is_recorded_even_with_the_flag_set(self):
        self.run_hook("pre", self.call())
        event = self.call(reply={"totalDurationMs": 5000})
        event["tool_input"]["run_in_background"] = True
        self.run_hook("post", event)
        self.assertEqual([event["kind"] for event in self.log()], ["start", "agent"])

    def test_tokens_the_tool_did_not_report_stay_unmeasured(self):
        self.run_hook("pre", self.call())
        for reply in ({"totalDurationMs": 5000}, {"totalDurationMs": 5000, "totalTokens": "lots"}):
            shutil.rmtree(os.path.join(self.spec, ".run"))
            self.run_hook("pre", self.call())
            _code, out, err = self.run_hook("post", self.call(reply=reply))
            self.assertEqual(self.said(out), "[plan] planner done 5s", err)
            self.assertNotIn("tokens", self.log()[1])

    def test_the_run_time_falls_back_to_the_start_record_when_the_tool_gave_none(self):
        self.run_hook("pre", self.call())
        _code, out, _err = self.run_hook("post", self.call(reply={}))
        self.assertRegex(self.said(out), r"^\[plan\] planner done \d+s$")

    def test_the_time_is_written_as_seconds_minutes_and_hours(self):
        for seconds, text in ((0, "0s"), (59, "59s"), (60, "1m00s"), (750, "12m30s"), (3600, "1h00m"), (7385, "2h03m")):
            self.assertEqual(run_log_hook.taken(seconds), text)

    def test_an_agent_call_with_no_run_log_line_is_left_alone(self):
        for event in (self.call(prompt="Explore the repo."), self.call(prompt=None, reply=None)):
            event["tool_input"]["prompt"] = "Explore the repo."
            code, out, err = self.run_hook("pre", event)
            self.assertEqual((code, out, err), (0, "", ""))
        self.assertEqual(self.log(), [])

    def test_a_return_with_no_recorded_start_records_nothing_and_says_so(self):
        code, out, _err = self.run_hook("post", self.call(reply={"totalDurationMs": 1000}))
        self.assertEqual(code, 0)
        self.assertIn("no start was recorded", self.said(out))
        self.assertEqual(self.log(), [])


class Findings(Case):
    """An agent that names a findings file is recorded when the file holds and told to save it when it does not."""

    def named(self):
        """Return the RUN-LOG words that name the spec critic's findings file."""
        return f" findings={self.spec}/.run/handoff/findings-spec.md"

    def test_a_saved_file_is_read_and_its_counts_are_recorded(self):
        event = self.call("spec", "spec-critic-agent", None, self.named(), reply={"totalDurationMs": 60_000})
        self.run_hook("pre", self.call("spec", "spec-critic-agent", None, self.named()))
        write(self.spec, ".run/handoff/findings-spec.md", "blocking: R1 has no test\nfindings: 1 blocking, 0 non-blocking\n")
        code, out, err = self.run_hook("post", event)
        self.assertEqual((code, self.said(out)), (0, "[spec] spec-critic done 1m00s"), err)
        agent = self.log()[1]
        self.assertEqual((agent["blocking"], agent["non_blocking"]), (1, 0))
        self.assertTrue(agent["read"].endswith("findings-spec.md"))

    def test_a_reply_not_saved_yet_records_nothing_and_names_the_command_to_run(self):
        self.run_hook("pre", self.call("spec", "spec-critic-agent", None, self.named()))
        code, out, _err = self.run_hook("post", self.call("spec", "spec-critic-agent", None, self.named(), reply={}))
        self.assertEqual(code, 0)
        self.assertIn("reply not saved yet", self.said(out))
        self.assertIn("end --findings-file", self.said(out))
        self.assertEqual([event["kind"] for event in self.log()], ["start"])

    def test_a_file_whose_count_does_not_match_is_not_recorded(self):
        self.run_hook("pre", self.call("spec", "spec-critic-agent", None, self.named()))
        write(self.spec, ".run/handoff/findings-spec.md", "findings: 3 blocking, 0 non-blocking\n")
        code, out, _err = self.run_hook("post", self.call("spec", "spec-critic-agent", None, self.named(), reply={}))
        self.assertEqual(code, 0)
        self.assertIn("return not recorded", self.said(out))
        self.assertEqual([event["kind"] for event in self.log()], ["start"])

    def test_a_return_that_drops_the_findings_word_the_start_named_is_not_recorded(self):
        self.run_hook("pre", self.call("spec", "spec-critic-agent", None, self.named()))
        write(self.spec, ".run/handoff/findings-spec.md", REPLY)
        _code, out, _err = self.run_hook("post", self.call("spec", "spec-critic-agent", None, "", reply={}))
        self.assertIn("add findings=", self.said(out))
        self.assertEqual([event["kind"] for event in self.log()], ["start"])

    def test_the_close_review_head_reaches_both_records(self):
        extra = f" findings={self.spec}/.run/handoff/close/findings-close-security.md head={'a' * 40}"
        with mock.patch("close_witness.note_begun"):
            self.run_hook("pre", self.call("ship", "close-security-reviewer-agent", "close", extra))
        self.assertEqual(self.log()[0]["head"], "a" * 40)


class SameRecords(Case):
    """The hook's records are the ones the begin and end commands write, so every reader still works."""

    def by_hand(self, spec):
        """Record the same run with the commands, as the skills told the orchestrator to."""
        spec_args = ["--stage", "plan", "--agent", "planner-agent", "--task", "T01", "--model", "sonnet"]
        for command, more in (("begin", []), ("end", ["--tokens", "4321"])):
            code, out, err = run_script("collect_run_summary.py", command, spec, *spec_args, *more)
            self.assertEqual(code, 0, out + err)

    def test_the_hook_writes_the_same_fields_as_begin_and_end(self):
        self.run_hook("pre", self.call())
        self.run_hook("post", self.call(reply={"totalDurationMs": 1000, "totalTokens": 4321}))
        other = os.path.join(os.path.dirname(self.spec), "002-other")
        write(other, "spec.md", SPEC)
        self.by_hand(other)
        with open(os.path.join(other, ".run", "run-log.jsonl"), encoding="utf-8") as handle:
            by_hand = [json.loads(line) for line in handle]
        strip = [{key: value for key, value in event.items() if key != "time"} for event in self.log()]
        self.assertEqual(strip, [{key: value for key, value in event.items() if key != "time"} for event in by_hand])

    def test_the_kept_log_and_the_run_summary_read_what_the_hook_wrote(self):
        steps = (("plan", "planner-agent", "T01"), ("build", "reviewer-agent", "T01"),
                 ("build", "security-reviewer-agent", "T01"))
        for stage, agent, task in steps:
            self.run_hook("pre", self.call(stage, agent, task))
            self.run_hook("post", self.call(stage, agent, task, reply={"totalDurationMs": 1000, "totalTokens": 100}))
        code, out, err = run_script("keep_run_log.py", self.spec)
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(self.spec, "run-log.jsonl"), encoding="utf-8") as handle:
            kept = [json.loads(line) for line in handle]
        self.assertEqual([(event["kind"], event["agent"]) for event in kept],
                         [(kind, agent) for _, agent, _ in steps for kind in ("start", "agent")])
        self.assertEqual({event["tokens"] for event in kept if event["kind"] == "agent"}, {100})
        code, out, err = run_script("collect_run_summary.py", "write", self.spec)
        self.assertEqual(code, 0, out + err)
        self.assertIn("from 6 event(s)", out)
        self.assertNotIn("no model recorded", out)
        code, out, err = run_script("collect_run_summary.py", "budget", self.spec)
        self.assertEqual(code, 0, out + err)
        self.assertIn("3 of no limit agent runs; 300 of no limit tokens", out)

    def test_a_return_amended_as_wrong_still_marks_the_hook_written_record(self):
        self.run_hook("pre", self.call())
        self.run_hook("post", self.call(reply={"totalTokens": 5}))
        code, out, err = run_script("collect_run_summary.py", "end", self.spec, "--stage", "plan", "--agent",
                                    "planner-agent", "--task", "T01", "--amend", "--wrong-report")
        self.assertEqual(code, 0, out + err)
        self.assertTrue(self.log()[1]["wrong_report"])


class FailsOpen(Case):
    """A hook that breaks lets the agent call through and says so; only a reached budget refuses it."""

    def test_a_crash_while_recording_prints_a_line_and_exits_zero(self):
        out = io.StringIO()
        with mock.patch("collect_run_summary_agent.begin", side_effect=RuntimeError("boom")), \
                mock.patch("sys.stdout", out), mock.patch("sys.stderr", io.StringIO()):
            code = run_log_hook.main(["pre"], io.StringIO(json.dumps(self.call())))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["systemMessage"],
                         "[plan] planner run-log hook failed (RuntimeError: boom); this call was let through, not recorded")

    def test_a_crash_while_recording_a_return_does_the_same(self):
        out = io.StringIO()
        with mock.patch("collect_run_summary_log.load_or_empty", side_effect=OSError("disk")), \
                mock.patch("sys.stdout", out), mock.patch("sys.stderr", io.StringIO()):
            code = run_log_hook.main(["post"], io.StringIO(json.dumps(self.call(reply={}))))
        self.assertEqual(code, 0)
        said = json.loads(out.getvalue())["systemMessage"]
        self.assertIn("run-log hook failed (OSError: disk)", said)
        self.assertIn("the call had already run; its return is not recorded", said)
        self.assertNotIn("let through", said)

    def test_a_lead_note_failure_does_not_say_the_start_was_not_recorded(self):
        out = io.StringIO()
        with mock.patch("run_log_background.note_lead", side_effect=RuntimeError("no lead")), \
                mock.patch("sys.stdout", out), mock.patch("sys.stderr", io.StringIO()):
            code = run_log_hook.main(["pre"], io.StringIO(json.dumps(self.call())))
        said = json.loads(out.getvalue())["systemMessage"]
        self.assertEqual(code, 0)
        self.assertIn("started", said)
        self.assertIn("the lead note failed (RuntimeError: no lead)", said)
        self.assertNotIn("not recorded", said)
        self.assertEqual([event["kind"] for event in self.log()], ["start"])

    def test_a_spec_folder_that_cannot_be_written_lets_the_call_through(self):
        blocker = os.path.join(os.path.dirname(self.spec), "file")
        write(os.path.dirname(self.spec), "file", "x")
        event = self.call()
        event["tool_input"]["prompt"] = f"RUN-LOG: spec={blocker} stage=plan agent=planner-agent task=T01"
        code, out, err = self.run_hook("pre", event)
        self.assertEqual(code, 0, err)
        self.assertIn("planner", self.said(out))

    def test_input_that_is_not_a_call_is_let_through_without_a_word(self):
        for text in ("", "not json", "[1, 2]", json.dumps({"tool_input": "x"}), json.dumps({"tool_input": {"prompt": 3}})):
            code, out, err = run_script("run_log_hook.py", "pre", stdin=text)
            self.assertEqual((code, out), (0, ""), (text, err))

    def test_a_word_quoted_whole_is_read_on_windows_as_the_shell_reads_it_elsewhere(self):
        line = "RUN-LOG: 'spec=C:\\a b\\s' stage=verify \"agent=verifier-agent\""
        expected = {"spec": "C:\\a b\\s", "stage": "verify", "agent": "verifier-agent"}
        self.assertEqual(run_log_hook.run_log_line(line, windows=True), expected)
        kept = run_log_hook.run_log_line("RUN-LOG: spec=C:\\it's stage=verify", windows=True)
        self.assertEqual(kept, {"spec": "C:\\it's", "stage": "verify"})

    def test_a_run_log_line_that_is_incomplete_or_wrong_says_so_and_lets_the_call_through(self):
        for prompt, expect in ((f"RUN-LOG: spec={self.spec.replace(os.sep, "/")} agent=planner-agent", "no stage"),
                               ("RUN-LOG: stage=plan agent=planner-agent", "no spec"),
                               (f"RUN-LOG: spec={self.spec.replace(os.sep, "/")} stage=nope agent=planner-agent", "is not one of"),
                               (f"RUN-LOG: spec={self.spec.replace(os.sep, "/")} stage=plan agent=nobody", "start not recorded")):
            event = self.call()
            event["tool_input"]["prompt"] = prompt
            code, out, err = self.run_hook("pre", event)
            self.assertEqual(code, 0, (prompt, err))
            self.assertIn(expect, self.said(out))
        self.assertEqual(self.log(), [])

    def test_the_shell_command_lets_the_call_through_when_python_is_missing(self):
        for key in ("PreToolUse", "PostToolUse"):
            command = hook_command(key)
            done = subprocess.run([SH, "-c", command], input="{}", capture_output=True, text=True,
                                  env={"PATH": "/nonexistent", "CLAUDE_PLUGIN_ROOT": PLUGIN}, check=False)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("not recorded", json.loads(done.stdout)["systemMessage"])


class BusyRetry(Case):
    """The post hook retries a busy lock a bounded number of times, then still fails loudly."""

    def busy_then(self, free_after):
        """Return an `end` stand-in that reports LOCK_BUSY `free_after` times, then records for real."""
        import collect_run_summary_agent as agent
        real, calls = agent.end, []

        def end(args):
            """Report busy until `free_after` calls have been made."""
            calls.append(1)
            if len(calls) <= free_after:
                print("error: run log: held by another call")
                return agent.LOCK_BUSY
            return real(args)
        return end, calls

    def post_with(self, free_after):
        """Start the agent, then run the post hook with the lock busy `free_after` times; return (message, calls)."""
        self.run_hook("pre", self.call())
        end, calls = self.busy_then(free_after)
        out = io.StringIO()
        with mock.patch("collect_run_summary_agent.end", end), mock.patch("run_log_hook.time.sleep"), \
                mock.patch("sys.stdout", out), mock.patch("sys.stdin", io.StringIO(json.dumps(
                    self.call(reply={"totalDurationMs": 5000, "totalTokens": 7})))):
            code = run_log_hook.main(["post"])
        return code, json.loads(out.getvalue())["systemMessage"], len(calls)

    def test_busy_then_free_is_written(self):
        code, said, calls = self.post_with(2)
        self.assertEqual((code, said, calls), (0, "[plan] planner done 5s", 3))
        self.assertEqual([event["kind"] for event in self.log()], ["start", "agent"])

    def test_busy_throughout_fails_loudly_within_the_bound(self):
        code, said, calls = self.post_with(10_000)
        self.assertEqual(code, 0)
        self.assertIn("return not recorded", said)
        self.assertEqual(calls, run_log_hook.RETRIES + 1)
        self.assertEqual([event["kind"] for event in self.log()], ["start"])


class HookAppend(Case):
    """The hook's own append to the run log is accepted."""

    def test_the_hooks_own_append_is_accepted(self):
        self.run_hook("pre", self.call())
        code, _out, err = self.run_hook("post", self.call(reply={"totalDurationMs": 1000, "totalTokens": 9}))
        self.assertEqual(code, 0, err)
        self.assertEqual([event["kind"] for event in self.log()], ["start", "agent"])


class BigLog(Case):
    """A run log over the reader's cap is refused with its cause, not with a repair that cannot help."""

    def test_an_oversize_log_names_its_size_and_the_person_step_not_repair(self):
        line = json.dumps({"kind": "stage", "stage": "spec", "time": "2026-01-01T00:00:00Z", "pad": "x" * 100}) + "\n"
        write(self.spec, ".run/run-log.jsonl", line * (2 * 1024 * 1024 // len(line) + 10))
        code, _out, err = self.run_hook("pre", self.call())
        self.assertEqual(code, 2)
        self.assertIn("bytes, over the 2097152", err)
        self.assertNotIn("repair", err)

    def test_a_log_under_the_cap_is_not_refused(self):
        self.assertEqual(self.run_hook("pre", self.call())[0], 0)


class SpecMustBeASpecFolder(Case):
    """spec= names a spec folder: any other path gets no .run folder from the hook."""

    def test_a_path_that_is_not_a_spec_folder_is_not_written_to(self):
        other = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, other)
        prompt = f"Do it.\nRUN-LOG: spec={other.replace(os.sep, '/')} stage=plan agent=planner-agent task=T01\n"
        code, out, err = self.run_hook("pre", self.call(prompt=prompt))
        self.assertEqual(code, 0, err)
        self.assertIn("is not a spec folder", self.said(out))
        self.assertFalse(os.path.exists(os.path.join(other, ".run")))

    def test_the_quick_paths_writer_is_recorded_in_a_numbered_folder_before_spec_md_exists(self):
        folder = os.path.join(os.path.dirname(self.spec), "004-slug")
        os.makedirs(folder)
        prompt = f"Do it.\nRUN-LOG: spec={folder.replace(os.sep, '/')} stage=spec agent=writer-agent\n"
        code, out, err = self.run_hook("pre", self.call(agent="writer-agent", prompt=prompt))
        self.assertEqual(code, 0, err)
        self.assertIn("writer started", self.said(out))
        self.assertTrue(os.path.isfile(os.path.join(folder, ".run", "run-log.jsonl")))

    def test_only_feature_md_makes_a_named_folder_a_spec_folder(self):
        for marker, recorded in (("feature.md", True), ("split.md", False), ("notes.md", False)):
            with self.subTest(marker):
                folder = os.path.join(os.path.dirname(self.spec), "greet-" + marker[:-3])
                write(folder, marker, "x\n")
                prompt = f"Do it.\nRUN-LOG: spec={folder.replace(os.sep, '/')} stage=spec agent=writer-agent\n"
                code, out, err = self.run_hook("pre", self.call(agent="writer-agent", prompt=prompt))
                self.assertEqual(code, 0, err)
                self.assertEqual(os.path.exists(os.path.join(folder, ".run", "run-log.jsonl")), recorded)
                if not recorded:
                    self.assertIn("no spec.md, item.json or feature.md", self.said(out))

    def test_the_real_spec_folder_is_still_recorded(self):
        code, out, err = self.run_hook("pre", self.call())
        self.assertEqual((code, self.said(out)), (0, "[plan] planner started (model sonnet)"), err)
        self.assertTrue(os.path.isdir(os.path.join(self.spec, ".run")))


class TwoRunsAllowed(Case):
    """A reached budget is the one refusal: begin's own check, now in the hook."""

    settings = TWO_RUNS

    def test_a_reached_budget_refuses_the_call_and_records_no_start(self):
        self.assertEqual(self.run_hook("pre", self.call())[0], 0)
        self.run_hook("post", self.call(reply={}))
        code, out, err = self.run_hook("pre", self.call("plan", "plan-reviewer-agent", None))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("budget reached", err)
        self.assertEqual([event["kind"] for event in self.log()], ["start", "agent"])

    def test_the_shell_command_passes_the_refusal_on(self):
        self.run_hook("pre", self.call())
        self.run_hook("post", self.call(reply={}))
        done = subprocess.run([SH, "-c", hook_command("PreToolUse")], text=True, capture_output=True,
                              input=json.dumps(self.call("plan", "plan-reviewer-agent", None)), check=False,
                              env={**os.environ, "CLAUDE_PLUGIN_ROOT": PLUGIN})
        self.assertEqual(done.returncode, 2, done.stderr)


def hook_command(event):
    """Return the claude-hooks.json command for an Agent matcher entry of an event."""
    with open(HOOKS_JSON, encoding="utf-8") as handle:
        entries = [entry for entry in json.load(handle)["hooks"][event] if entry["matcher"] == "Agent"]
    assert len(entries) == 1, entries
    return entries[0]["hooks"][0]["command"]


class HookFile(unittest.TestCase):
    """The hook file wires the script to the Agent tool before and after, and fast."""

    def test_both_events_run_the_script_with_a_short_timeout(self):
        with open(HOOKS_JSON, encoding="utf-8") as handle:
            hooks = json.load(handle)["hooks"]
        for event, word in (("PreToolUse", "pre"), ("PostToolUse", "post")):
            entry = next(entry for entry in hooks[event] if entry["matcher"] == "Agent")
            self.assertEqual(len(entry["hooks"]), 1)
            self.assertIn(f'scripts/run_log_hook.py" {word};', entry["hooks"][0]["command"])
            self.assertLessEqual(entry["hooks"][0]["timeout"], 10)

    def test_the_gate_entry_is_still_first_and_unchanged_in_what_it_matches(self):
        with open(HOOKS_JSON, encoding="utf-8") as handle:
            first = json.load(handle)["hooks"]["PreToolUse"][0]
        self.assertEqual(first["matcher"], (
            "Bash|PowerShell|Monitor|Write|Edit|MultiEdit|NotebookEdit|mcp__.+__(merge_pull_request|"
            "merge_merge_request|enable_pr_auto_merge|push_files|create_or_update_file|delete_file|"
            "pull_request_review_write|create_pull_request_review|submit_pending_pull_request_review|"
            "approve_merge_request|update_pull_request_branch|create_repository|delete_repository|"
            "actions_run_trigger|create_pull_request|update_pull_request|create_merge_request|update_merge_request)"))
        self.assertIn("scripts/loop_gate.py", first["hooks"][0]["command"])


if __name__ == "__main__":
    unittest.main()
