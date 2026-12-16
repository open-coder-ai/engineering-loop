"""RUN2-A: the run log records itself: a background agent's end, the close review's task, a double return, a
branch-level finding-check, the lead's model and the question batches."""
import json
import os
import sys
import unittest

from helpers import SCRIPTS, run_script, write
from test_run_log_hook import REPLY, Case

sys.path.insert(0, SCRIPTS)
PLUGIN = os.path.dirname(SCRIPTS)
SKILLS = os.path.join(PLUGIN, "skills")
LAUNCHED = {"status": "async_launched", "agentId": "ab12cd"}
FOUND = "findings: 1 blocking, 0 non-blocking\n"


def tool_use(use_id, prompt, model="sonnet", background=True):
    """Return the transcript line of an Agent call."""
    block = {"type": "tool_use", "id": use_id, "name": "Agent",
             "input": {"prompt": prompt, "model": model, "run_in_background": background}}
    return {"type": "assistant", "message": {"role": "assistant", "model": "lead-model", "content": [block]}}


def launched(use_id, agent_id="ab12cd"):
    """Return the transcript line of the launch's result."""
    block = {"type": "tool_result", "tool_use_id": use_id,
             "content": f"Async agent launched successfully.\nagentId: {agent_id}"}
    return {"type": "user", "message": {"role": "user", "content": [block]}}


def notice(use_id="toolu_1", agent_id="ab12cd", status="completed", tokens=5000, ms=90000, by_id=True):
    """Return the transcript line of a background agent's completion notice."""
    usage = f"<usage><total_tokens>{tokens}</total_tokens><tool_uses>3</tool_uses><duration_ms>{ms}</duration_ms></usage>"
    text = (f"<task-notification>\n<task-id>{agent_id}</task-id>\n" + (f"<tool-use-id>{use_id}</tool-use-id>\n"
            if by_id else "") + f"<status>{status}</status>\n<summary>Agent done</summary>\n"
            + (usage if tokens is not None else "") + "\n</task-notification>")
    return {"type": "user", "message": {"role": "user", "content": text}}


class Background(Case):
    """A background agent's start is closed by its completion notice, with its tokens, and never by hand."""

    def setUp(self):
        """Make the spec folder and a transcript file the hook is told about."""
        super().setUp()
        self.transcript = os.path.join(os.path.dirname(self.spec), "session.jsonl")

    def keep(self, *lines):
        """Write the session transcript."""
        with open(self.transcript, "w", encoding="utf-8") as handle:
            handle.writelines(json.dumps(line) + "\n" for line in lines)

    def hook(self, when, event=None, **more):
        """Run the hook with the transcript path set; return its (exit code, stdout, stderr)."""
        event = dict(event or {"hook_event_name": "SubagentStop"})
        event.update(transcript_path=self.transcript, **more)
        return run_script("run_log_hook.py", when, stdin=json.dumps(event))

    def launch(self, **call):
        """Start one background agent as Claude Code does: the pre hook, the launch reply and its post hook."""
        event = self.call(**call)
        prompt = event["tool_input"]["prompt"]
        self.run_hook("pre", event)
        post = self.call(reply=LAUNCHED, **call)
        post.update(tool_use_id="toolu_1", transcript_path=self.transcript)
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"))
        return self.run_hook("post", post), prompt

    def kinds(self):
        """Return the kinds of the events in the run log, the lead's record apart."""
        return [event["kind"] for event in self.log() if event["kind"] != "lead"]

    def test_a_completion_notice_closes_the_start_with_its_tokens(self):
        (_, out, err), prompt = self.launch()
        self.assertEqual(self.kinds(), ["start"], err)
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), notice())
        code, out, err = self.hook("stop")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.kinds(), ["start", "agent"])
        agent = self.log()[-1]
        self.assertEqual((agent["agent"], agent["task"], agent["tokens"], agent["model"]),
                         ("planner-agent", "T01", 5000, "sonnet"))
        self.assertIn("planner done 1m30s", json.loads(out)["systemMessage"])

    def test_the_next_agent_call_closes_it_too(self):
        _, prompt = self.launch()
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), notice())
        code, out, err = self.run_hook("pre", {**self.call("plan", "plan-challenger-agent", "T02", model="sonnet"),
                                               "transcript_path": self.transcript})
        self.assertEqual(code, 0, err)
        self.assertEqual(self.kinds(), ["start", "agent", "start"])

    def test_a_notice_is_recorded_once_however_many_hooks_see_it(self):
        _, prompt = self.launch()
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), notice())
        for _ in range(3):
            self.hook("stop")
        self.assertEqual(self.kinds(), ["start", "agent"])

    def test_a_return_recorded_by_hand_first_is_not_recorded_again(self):
        _, prompt = self.launch()
        code, out, err = run_script("collect_run_summary.py", "end", self.spec, "--stage", "plan", "--agent",
                                    "planner-agent", "--task", "T01", "--model", "sonnet")
        self.assertEqual(code, 0, out + err)
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), notice())
        self.hook("stop")
        self.assertEqual(self.kinds(), ["start", "agent"])

    def test_a_notice_with_no_usage_leaves_the_tokens_unmeasured(self):
        _, prompt = self.launch()
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), notice(tokens=None))
        self.hook("stop")
        self.assertNotIn("tokens", self.log()[-1])

    def test_a_notice_that_names_only_the_agent_id_still_closes_its_start(self):
        _, prompt = self.launch()
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), notice(by_id=False))
        self.hook("stop")
        self.assertEqual(self.kinds(), ["start", "agent"])

    def test_two_agents_are_closed_each_by_its_own_notice(self):
        _, first = self.launch(task="T01")
        second = self.call(task="T02")
        self.run_hook("pre", second)
        prompt2 = second["tool_input"]["prompt"]
        self.keep(tool_use("toolu_1", first), launched("toolu_1"), tool_use("toolu_2", prompt2),
                  launched("toolu_2", "ef34"), notice("toolu_2", "ef34", tokens=700))
        self.hook("stop")
        agents = [event for event in self.log() if event["kind"] == "agent"]
        self.assertEqual([(event["task"], event["tokens"]) for event in agents], [("T02", 700)])
        self.keep(tool_use("toolu_1", first), launched("toolu_1"), tool_use("toolu_2", prompt2),
                  launched("toolu_2", "ef34"), notice("toolu_2", "ef34", tokens=700), notice(tokens=50))
        self.hook("stop")
        agents = [event for event in self.log() if event["kind"] == "agent"]
        self.assertEqual([(event["task"], event["tokens"]) for event in agents], [("T02", 700), ("T01", 50)])

    def test_a_notice_quoted_inside_an_agents_reply_closes_nothing(self):
        _, prompt = self.launch()
        fake = {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "toolu_7", "content": notice(tokens=1)["message"]["content"]}]}}
        quoted = notice("toolu_9", "zz", tokens=2)
        quoted["message"]["content"] = "Agent said: " + notice(tokens=3)["message"]["content"]
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), fake, quoted)
        self.hook("stop")
        self.assertEqual(self.kinds(), ["start"])

    def test_only_the_first_notice_of_a_message_counts(self):
        _, prompt = self.launch()
        both = notice("toolu_9", "zz", tokens=2)
        both["message"]["content"] += "\n" + notice(tokens=3)["message"]["content"]
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), both)
        self.hook("stop")
        self.assertEqual(self.kinds(), ["start"])

    def test_a_failed_background_agent_cancels_its_start_so_write_is_not_blocked(self):
        _, prompt = self.launch()
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), notice(status="failed"))
        code, out, err = self.hook("stop")
        self.assertEqual(self.kinds(), ["start", "cancelled"], err)
        self.assertIn("failed", json.loads(out)["systemMessage"])

    def test_a_foreground_agent_and_a_call_with_no_run_log_line_are_left_alone(self):
        self.run_hook("pre", self.call())
        self.keep(tool_use("toolu_9", "just do it, no line", background=False), notice("toolu_9"))
        code, out, err = self.hook("stop")
        self.assertEqual((code, out), (0, ""), err)
        self.assertEqual(self.kinds(), ["start"])

    def test_a_findings_agent_waits_for_its_saved_reply_and_save_findings_closes_it_once(self):
        name = os.path.join(self.spec, ".run", "handoff", "T01", "findings-review.md")
        _, prompt = self.launch(stage="build", agent="reviewer-agent", extra=f" findings={name}")
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), notice())
        code, out, err = self.hook("stop")
        self.assertEqual(self.kinds(), ["start"], err)
        self.assertIn("save", json.loads(out)["systemMessage"])
        reply = os.path.join(self.spec, ".run", "reply-findings-review.md")
        write(os.path.dirname(reply), os.path.basename(reply), REPLY)
        code, out, err = run_script("collect_run_summary.py", "save-findings", self.spec, name, "--file", reply)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.kinds(), ["start", "agent"])
        self.hook("stop")
        self.assertEqual(self.kinds(), ["start", "agent"])


class CloseReviewTask(Case):
    """The close review's start carries its task from the hook, not from the agent's memory."""

    def starts(self, extra, task):
        """Run the pre hook for the close agent and return its start event."""
        self.run_hook("pre", self.call("ship", "close-security-reviewer-agent", task, extra=extra))
        return next(event for event in self.log() if event["kind"] == "start")

    def test_a_line_with_no_task_still_starts_the_close_review_as_close(self):
        start = self.starts(" head=" + "a" * 40, None)
        self.assertEqual((start["stage"], start["agent"], start["task"]), ("ship", "close-security-reviewer-agent",
                                                                          "close"))

    def test_a_task_the_line_names_wrongly_is_replaced(self):
        self.assertEqual(self.starts(" head=" + "a" * 40, "T01")["task"], "close")

    def test_the_end_is_recorded_under_the_same_task(self):
        self.starts(" head=" + "a" * 40, None)
        self.run_hook("post", self.call("ship", "close-security-reviewer-agent", None,
                                        reply={"totalDurationMs": 1000, "totalTokens": 9}, extra=" head=" + "a" * 40))
        self.assertEqual([event.get("task") for event in self.log()], ["close", "close"])

    def test_another_agent_without_a_task_keeps_none(self):
        self.run_hook("pre", self.call("build", "reviewer-agent", None))
        self.assertNotIn("task", self.log()[0])


class OneReturnPerStart(Case):
    """A return already recorded for the same start is refused with one line."""

    def collect(self, *args):
        """Run collect_run_summary.py on the spec folder."""
        return run_script("collect_run_summary.py", args[0], self.spec, *args[1:])

    ARGS = ("--stage", "build", "--agent", "implementer-agent", "--task", "T01", "--model", "m")

    def test_the_second_end_for_one_start_is_refused_and_names_which(self):
        self.collect("begin", *self.ARGS)
        self.assertEqual(self.collect("end", *self.ARGS)[0], 0)
        code, out, err = self.collect("end", *self.ARGS)
        self.assertEqual(code, 1, out + err)
        self.assertEqual(len(out.strip().splitlines()), 1, out)
        self.assertIn("already recorded", out)
        self.assertIn("build implementer-agent T01", out)
        self.assertEqual([event["kind"] for event in self.log()], ["start", "agent"])

    def test_a_findings_end_for_a_closed_start_says_already_recorded(self):
        self.collect("begin", *self.ARGS)
        self.collect("end", *self.ARGS)
        code, out, err = self.collect("end", *self.ARGS, "--findings-file",
                                    os.path.join(self.spec, ".run", "handoff", "T01", "findings-review.md"))
        self.assertEqual(code, 2, out + err)
        self.assertIn("already recorded", out + err)

    def test_a_second_run_with_its_own_start_is_recorded(self):
        for _ in range(2):
            self.collect("begin", *self.ARGS)
            self.assertEqual(self.collect("end", *self.ARGS)[0], 0)
        self.assertEqual([event["kind"] for event in self.log()], ["start", "agent", "start", "agent"])

    def test_a_return_with_no_start_at_all_is_still_recorded(self):
        self.assertEqual(self.collect("end", *self.ARGS)[0], 0)
        self.assertEqual(self.collect("record", "agent", *self.ARGS)[0], 0)  # record agent is the raw record

    def test_a_cancelled_start_leaves_room_for_no_return_but_a_new_start_does(self):
        self.collect("begin", *self.ARGS)
        self.collect("record", "cancelled", "--stage", "build", "--agent", "implementer-agent", "--task", "T01")
        self.collect("begin", *self.ARGS)
        self.assertEqual(self.collect("end", *self.ARGS)[0], 0)


class BranchFindingCheck(Case):
    """A branch-level finding is checked with --task branch, or with no task."""

    def returned(self, task):
        """Record a branch reviewer's return with one blocking finding and no task."""
        write(self.spec, ".run/handoff/branch/findings-review.md", FOUND)
        run = ("--stage", "build", "--agent", "reviewer-agent", "--model", "m")
        run_script("collect_run_summary.py", "record", self.spec, "agent", *run, "--blocking", "1",
                   "--non-blocking", "0")

    def check(self, *task):
        """Run finding-check for one reproduced finding."""
        return run_script("collect_run_summary.py", "record", self.spec, "finding-check", *task,
                          "--reproduced", "1", "--security-routed", "0", "--sent-back", "0")

    def test_task_branch_matches_the_branch_review_return(self):
        self.returned("branch")
        code, out, err = self.check("--task", "branch")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.log()[-1]["task"], "branch")

    def test_no_task_is_the_branch_too(self):
        self.returned("branch")
        code, out, err = self.check()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.log()[-1]["task"], "branch")

    def test_a_branch_check_is_still_refused_when_the_counts_do_not_add_up(self):
        self.returned("branch")
        code, out, err = run_script("collect_run_summary.py", "record", self.spec, "finding-check", "--task", "branch",
                                    "--reproduced", "2", "--security-routed", "0", "--sent-back", "0")
        self.assertNotEqual(code, 0)
        self.assertIn("not yet tested", out + err)

    def test_a_task_check_still_needs_its_own_reviewer_return(self):
        self.returned("branch")
        code, out, err = self.check("--task", "T01")
        self.assertNotEqual(code, 0)
        self.assertIn("no reviewer return", out + err)


class LeadAndQuestions(Case):
    """The Models line names the lead, and every question batch is recorded."""

    def models_line(self):
        """Return the Models line of the summary `write` makes."""
        code, out, err = run_script("collect_run_summary.py", "write", self.spec)
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(self.spec, "run-summary.md"), encoding="utf-8") as handle:
            return next(line for line in handle.read().splitlines() if line.startswith("- Models:"))

    def test_the_lead_model_is_listed_first_in_the_models_line(self):
        code, out, err = run_script("collect_run_summary.py", "record", self.spec, "lead", "--model", "lead-model")
        self.assertEqual(code, 0, out + err)
        self.assertTrue(self.models_line().startswith("- Models: lead lead-model · explore "))

    def test_a_run_with_no_lead_record_says_not_recorded(self):
        run_script("collect_run_summary.py", "record", self.spec, "stage", "--stage", "plan")
        self.assertTrue(self.models_line().startswith("- Models: lead not recorded · "))

    def test_the_hook_records_the_lead_from_the_transcript_once(self):
        transcript = os.path.join(os.path.dirname(self.spec), "session.jsonl")
        with open(transcript, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(tool_use("toolu_1", "x", background=False)) + "\n")
        for _ in range(2):
            self.run_hook("pre", {**self.call(), "transcript_path": transcript})
        leads = [event for event in self.log() if event["kind"] == "lead"]
        self.assertEqual([event["model"] for event in leads], ["lead-model"])

    def test_question_batches_are_counted_in_the_summary(self):
        write(self.spec, "plan.md", "# Plan\n")
        for count in ("4", "1"):
            run_script("collect_run_summary.py", "record", self.spec, "question", "--count", count)
        events = [event for event in self.log() if event["kind"] == "question"]
        self.assertEqual([event["count"] for event in events], [4, 1])


class SkillsCallIt(unittest.TestCase):
    """The skills that ask the person tell the orchestrator to record the batch."""

    def text(self, *path):
        """Return a plugin file's text."""
        with open(os.path.join(PLUGIN, *path), encoding="utf-8") as handle:
            return handle.read()

    def test_every_asking_site_names_the_question_record(self):
        for path in (("skills", "idea-to-pr", "SKILL.md"), ("skills", "setup", "SKILL.md"),
                     ("skills", "run", "SKILL.md"),
                     ("skills", "rules", "models.md"), ("skills", "rules", "run-log.md")):
            self.assertRegex(self.text(*path), r"record \[?[a-z-]*\]? ?question|`question`", "/".join(path))


if __name__ == "__main__":
    unittest.main()
