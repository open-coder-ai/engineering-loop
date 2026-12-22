"""What the person and the run summary are told: the name on the approval line, the critic's and the reviewer's notes
and the commit rule (fixture: quick_walk.py)."""
import json
import os
import shlex
import unittest
from unittest import mock

from helpers import run_script, write
from quick_walk import AGENT, CLEAN, CODE, FEATURE, TEST_FILE, Walk, person_step, read

NOTE = "non-blocking: slug.py:2 keeps punctuation in a word (proven)\nfindings: 0 blocking, 1 non-blocking\n"
GAPS = json.dumps({"stage": "quick", "tasks": [{"id": "T01"}], "verdict": "gaps", "findings": [
    {"where": "R1", "text": "one", "blocking": True}, {"where": "R2", "text": "two"}]})


class Told(Walk):
    """The lines a run prints and the summary it leaves."""

    def approve_line(self):
        """Take the run to the brief; return (output, the printed approval line)."""
        out = self.q("open", FEATURE, "--model-explore", "sonnet", "--model-write", "sonnet", "--model-review",
                     "sonnet", "--model-lead", "sonnet")
        spec = self.spec_folder()
        write(spec, ".run/request.md", "Make slugify join the words with a hyphen.\n")
        out = self.q("brief")
        self.agent(out, "writer-agent", "written", lambda _: self.brief_files(spec))
        self.agent(self.q("brief"), "critic-agent", json.dumps({"stage": "quick", "tasks": [{"id": "T01"}],
                                                                "findings": [], "verdict": "ok"}))
        out = self.q("brief")
        return out, self.printed(out, shlex.join(self.python))[0]

    def test_the_approval_line_carries_gits_user_name(self):
        self.git("config", "user.name", "Robin O'Hare")
        out, line = self.approve_line()
        words = shlex.split(line)
        self.assertEqual(words[-2:], ["--by", "Robin O'Hare"])
        self.assertIn("shows the name", out)

    def test_without_a_name_one_question_asks_for_both(self):
        self.git("config", "user.name", "$(whoami)")  # not a written-out word: as good as none
        out, line = self.approve_line()
        self.assertEqual(shlex.split(line)[-2:], ["--by", "[name]"])
        self.assertIn("in one question, ask them to approve and for the name", out)

    def test_the_summary_counts_the_critic_and_lists_the_notes_left_open(self):
        spec = self.approved()
        log = [json.loads(line) for line in read(spec, ".run", "run-log.jsonl").splitlines()]
        critic = [e for e in log if e["kind"] == "agent" and e["agent"] == "critic-agent"]
        self.assertEqual((critic[0].get("blocking"), critic[0].get("non_blocking")), (0, 0))
        self.build(spec)
        out = self.q("check-task", "--tests", "Ran 1 test in 0.001s OK")
        self.agent(out, "reviewer-agent", NOTE)
        out = self.q("review")
        self.assertIn("credits a model or links an agent session", out)
        self.run_printed(out, self.gate_script())
        self.run_printed(out, "git add")
        self.run_printed(out, "git commit")
        self.verified(spec)
        self.open_pr()
        self.q("done", "--pr", "1", "--ci", "not-run")
        summary = read(spec, "run-summary.md")
        self.assertIn("Left open (non-blocking): 1: slug.py:2 keeps punctuation in a word (proven)", summary)

    def test_the_critics_findings_are_counted(self):
        out = self.q("open", FEATURE, "--model-explore", "sonnet", "--model-write", "sonnet", "--model-review",
                     "sonnet", "--model-lead", "sonnet")
        spec = self.spec_folder()
        write(spec, ".run/request.md", "Make slugify join the words with a hyphen.\n")
        out = self.q("brief")
        self.agent(out, "writer-agent", "written", lambda _: self.brief_files(spec))
        self.agent(self.q("brief"), "critic-agent", GAPS)
        log = [json.loads(line) for line in read(spec, ".run", "run-log.jsonl").splitlines()]
        (critic,) = [e for e in log if e["kind"] == "agent" and e["agent"] == "critic-agent"]
        self.assertEqual((critic["blocking"], critic["non_blocking"]), (1, 1))


    def test_ship_refuses_a_pull_request_text_that_links_a_session(self):
        link = "https://claude." + "ai/code/" + "session_" + "0123456789ABCDEFGHJKLMNP"
        spec = self.approved()
        self.build(spec)
        self.commit_reviewed()
        self.verified(spec)
        write(spec, ".run/assumed.md", f"- ship: which footer? -> {link}\n")
        self.run_printed(self.q("ship"), "git push")
        out = self.q("ship", code=2)
        self.assertIn("pull request text line", out)
        self.assertNotIn("gh pr create --title", out)


del Walk  # not this module's tests

if __name__ == "__main__":
    unittest.main()
