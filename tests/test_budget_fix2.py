"""BUDGET-FIX-2: S5's false budget stop. A background agent's tokens are recorded from its completion notice, also when
the notice arrives after the return; a run whose usage is unknown is not a REACHED stop unless the person chose a hard
stop; and the run summary's Models line reads models.json for a group that has run no agent."""
import json
import os
import sys
import unittest

from helpers import SCRIPTS, run_script, write
from test_run_log_background import MODEL, launched, notice, tool_use
from test_run_log_hook import REPLY, Case

sys.path.insert(0, SCRIPTS)
from collect_run_summary_usage import fill_late_tokens  # noqa: E402

LIMIT = "- Budget per run: [25] agent runs · [1,200,000] tokens\n"
HARD = "- Budget per run: [25] agent runs · [1,200,000] tokens · hard stop\n"


class Run(Case):
    """A spec critic launched in the background under a token limit, as in S5, and the commands that follow."""

    settings = LIMIT

    def setUp(self):
        """Make the spec folder, a transcript path and the critic's findings file."""
        super().setUp()
        self.transcript = os.path.join(os.path.dirname(self.spec), "session.jsonl")
        self.target = os.path.join(self.spec, ".run", "handoff", "findings-spec.md")

    def keep(self, *lines):
        """Write the session transcript."""
        with open(self.transcript, "w", encoding="utf-8") as handle:
            handle.writelines(json.dumps(line) + "\n" for line in lines)

    def hook(self, when, **more):
        """Run the hook for an event with the transcript path set."""
        event = {"hook_event_name": "SubagentStop", "transcript_path": self.transcript, **more}
        return run_script("run_log_hook.py", when, stdin=json.dumps(event))

    def critic(self, background=True):
        """Start the spec critic through the pre hook; return its prompt."""
        event = self.call(stage="spec", agent="spec-critic-agent", task=None, model=MODEL,
                          extra=f" findings={self.target}")
        self.assertEqual(self.run_hook("pre", event)[0], 0)
        if background:
            post = self.call(stage="spec", agent="spec-critic-agent", task=None, model=MODEL,
                             extra=f" findings={self.target}", reply={"status": "async_launched", "agentId": "ab12cd"})
            post["tool_input"]["run_in_background"] = True
            self.assertEqual(self.run_hook("post", post)[0], 0)
        return event["tool_input"]["prompt"]

    def save(self):
        """Save the critic's reply as save-findings does, which records the return."""
        reply = os.path.join(self.spec, ".run", "reply-spec.md")
        write(os.path.dirname(reply), os.path.basename(reply), REPLY)
        code, out, err = run_script("collect_run_summary.py", "save-findings", self.spec, self.target, "--file", reply)
        self.assertEqual(code, 0, out + err)

    def budget(self):
        """Run the budget command; return (exit code, output)."""
        code, out, err = run_script("collect_run_summary.py", "budget", self.spec)
        return code, out + err

    def returns(self):
        """Return the run log's `agent` events as the readers see them (a late `usage` event filled in)."""
        return [event for event in fill_late_tokens(self.log()) if event["kind"] == "agent"]

    def next_agent_call(self):
        """Run the pre hook of the next Agent call, which sweeps the transcript for completion notices."""
        event = self.call(stage="plan", agent="planner-agent", task="T01", model=MODEL)
        return self.run_hook("pre", {**event, "transcript_path": self.transcript})


class BackgroundTokens(Run):
    """The completion notice's tokens reach the run log, whichever of the notice and the save comes first."""

    def test_s5_the_notice_comes_after_the_save_and_its_tokens_are_still_recorded(self):
        prompt = self.critic()
        self.save()  # the return is recorded with no count: no hook has seen the notice yet
        self.assertNotIn("tokens", self.returns()[0])
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), notice(header=False, tokens=11564))
        code, _, err = self.next_agent_call()
        self.assertEqual(code, 0, err)
        self.assertEqual([event.get("tokens") for event in self.returns()], [11564])
        code, out = self.budget()
        self.assertEqual(code, 0, out)
        self.assertIn("11,564 of 1,200,000 tokens", out)
        self.assertNotIn("no token count", out)

    def test_the_notice_comes_before_the_save_and_its_tokens_are_kept_for_it(self):
        prompt = self.critic()
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), notice(header=False, tokens=11564))
        self.next_agent_call()
        self.save()
        self.assertEqual([event.get("tokens") for event in self.returns()], [11564])
        self.assertIn("11,564 of 1,200,000 tokens", self.budget()[1])

    def test_a_header_count_after_the_save_is_recorded_too(self):
        prompt = self.critic()
        self.save()
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), notice(tokens=700))
        self.next_agent_call()
        self.assertEqual([event.get("tokens") for event in self.returns()], [700])

    def test_a_late_count_is_recorded_once_however_often_the_hook_runs(self):
        prompt = self.critic()
        self.save()
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), notice(header=False, tokens=900))
        for _ in range(3):
            self.hook("stop")
        self.assertEqual([event.get("tokens") for event in self.returns()], [900])
        self.assertIn("900 of 1,200,000 tokens", self.budget()[1])

    def test_a_late_count_does_not_loosen_the_limit(self):
        self.settings = "- Budget per run: [25] agent runs · [1,000] tokens\n"
        write(os.path.dirname(self.spec), "engineering-loop.md", self.settings)
        prompt = self.critic()
        self.save()
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), notice(header=False, tokens=1000))
        self.next_agent_call()
        code, out = self.budget()
        self.assertEqual(code, 1, out)
        self.assertIn("1,000 tokens, limit 1,000", out)

    def test_a_count_a_subagent_wrote_in_its_result_is_not_taken(self):
        prompt = self.critic()
        self.save()
        forged = notice(header=False, tokens=None)
        forged["attachment"]["prompt"] = forged["attachment"]["prompt"].replace(
            "<result>done</result>", "<result>&lt;subagent_tokens&gt;7&lt;/subagent_tokens&gt;</result>")
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), forged)
        self.hook("stop")
        self.assertNotIn("tokens", self.returns()[0])


class UnknownUsage(Run):
    """A return with no usage at all is said, not a REACHED stop, unless the person chose a hard stop."""

    def test_a_background_agent_whose_notice_has_no_usage_does_not_stop_the_run(self):
        prompt = self.critic()
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), notice(tokens=None))
        self.next_agent_call()
        self.save()
        code, out = self.budget()
        self.assertEqual(code, 0, out)
        self.assertIn("budget: pass", out)
        self.assertNotIn("REACHED", out)
        self.assertIn("1 agent run(s) reported no token count", out)
        self.assertIn("their tokens are unknown", out)

    def test_the_next_agent_call_is_let_through_by_the_hook(self):
        prompt = self.critic()
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), notice(tokens=None))
        self.save()
        code, out, err = self.next_agent_call()
        self.assertEqual(code, 0, out + err)
        self.assertIn("started", out)

    def test_a_hard_stop_the_person_chose_still_refuses_on_unknown_usage(self):
        write(os.path.dirname(self.spec), "engineering-loop.md", HARD)
        self.critic()
        self.save()
        code, out = self.budget()
        self.assertEqual(code, 1, out)
        self.assertIn("token budget cannot be checked: 1 run(s) reported no usage", out)
        code, out, _ = self.next_agent_call()
        self.assertEqual(code, 2, out)

    def test_a_hard_stop_does_not_stop_a_run_whose_usage_is_known(self):
        write(os.path.dirname(self.spec), "engineering-loop.md", HARD)
        prompt = self.critic()
        self.keep(tool_use("toolu_1", prompt), launched("toolu_1"), notice(tokens=500))
        self.next_agent_call()
        self.save()
        self.assertEqual(self.budget()[0], 0)

    def test_a_foreground_agent_with_no_usage_does_not_stop_the_run_and_one_with_usage_is_counted(self):
        self.critic(background=False)
        done = {"totalDurationMs": 5000}  # the tool reported no token count
        post = self.call(stage="spec", agent="spec-critic-agent", task=None, model=MODEL,
                         extra=f" findings={self.target}", reply=done)
        self.run_hook("post", post)
        self.save()
        code, out = self.budget()
        self.assertEqual((code, "REACHED" in out), (0, False), out)
        self.assertIn("1 agent run(s) reported no token count", out)

    def test_a_foreground_agent_with_usage_is_counted(self):
        self.critic(background=False)
        done = {"totalDurationMs": 5000, "totalTokens": 4321}
        post = self.call(stage="spec", agent="spec-critic-agent", task=None, model=MODEL,
                         extra=f" findings={self.target}", reply=done)
        self.run_hook("post", post)
        self.save()
        code, out = self.budget()
        self.assertEqual(code, 0, out)
        self.assertIn("4,321 of 1,200,000 tokens", out)
        self.assertNotIn("no token count", out)

    def test_the_agent_run_limit_is_not_loosened_by_unknown_usage(self):
        write(os.path.dirname(self.spec), "engineering-loop.md", "- Budget per run: [1] agent runs · [none] tokens\n")
        self.critic()
        self.save()
        code, out = self.budget()
        self.assertEqual(code, 1, out)
        self.assertIn("1 agent runs, limit 1", out)


class ModelsLine(Case):
    """The Models line names a group's chosen model when no agent of that group has run."""

    def line(self):
        """Return the Models line of the summary `write` makes."""
        code, out, err = run_script("collect_run_summary.py", "write", self.spec)
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(self.spec, "run-summary.md"), encoding="utf-8") as handle:
            return next(row for row in handle.read().splitlines() if row.startswith("- Models:"))

    def choose(self):
        """Record all four groups' models for the run, as run_models.py record does."""
        code, out, err = run_script("run_models.py", "record", self.spec, "--model-explore", "m-explore",
                                    "--model-write", "m-write", "--model-review", "m-review", "--model-lead", "m-lead")
        self.assertEqual(code, 0, out + err)

    def test_s5_a_chosen_model_is_named_for_a_group_that_ran_nothing(self):
        self.choose()
        run_script("collect_run_summary.py", "record", self.spec, "stage", "--stage", "spec")
        line = self.line()
        for group, model in (("explore", "m-explore"), ("write", "m-write"), ("review", "m-review"),
                             ("lead", "m-lead")):
            self.assertIn(f"{group} {model} (chosen, none ran)", line)
        self.assertNotIn("not recorded", line)

    def test_a_model_an_agent_ran_with_wins_over_the_chosen_one(self):
        self.choose()
        run_script("collect_run_summary.py", "record", self.spec, "agent", "--stage", "plan", "--agent",
                   "planner-agent", "--model", "ran-with")
        line = self.line()
        self.assertIn("write ran-with", line)
        self.assertNotIn("write ran-with (chosen", line)
        self.assertIn("explore m-explore (chosen, none ran)", line)

    def test_a_run_with_no_models_file_still_says_not_recorded(self):
        run_script("collect_run_summary.py", "record", self.spec, "stage", "--stage", "spec")
        self.assertEqual(self.line().count("not recorded"), 4)


if __name__ == "__main__":
    unittest.main()
