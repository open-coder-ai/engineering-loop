"""LEAD-FIX-3: the skill text that sent the lead the wrong way (review C-S: S-L2, S-L4, S-T3, S-T4, S-T5), each tested
against the code's own behaviour, with a control that the correct path is still written down."""
import os
import re
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import collect_run_summary_findings  # noqa: E402
import gate_ghwrites  # noqa: E402
import keep_run_log  # noqa: E402

SKILLS = os.path.join(os.path.dirname(SCRIPTS), "skills")
RESUME = r'project_step\.py" resume'


def text_of(name):
    """Return a skill file's text, line breaks folded to spaces."""
    with open(os.path.join(SKILLS, *name.split("/")), encoding="utf-8") as handle:
        return re.sub(r"\s+", " ", handle.read())


def between(text, start, end):
    """Return the text from the start marker to the end marker."""
    return text.split(start, 1)[1].split(end, 1)[0]


LEAD = text_of("project-lead/references/stops.md")  # read before anything is done about an exit 1
FAILED = between(LEAD, "- exit 1 with the item failed", "- exit 1 with the feature parked because the project branch moved")
STOPS = between(LEAD, "- exit 1, a stop it names.", "- When project_run.py or project_step.py exits 1 or 2")
NEXT = LEAD.split("- When project_run.py or project_step.py exits 1 or 2", 1)[1]


class ParkedRetry(unittest.TestCase):
    """S-L2: a park the branch did not cause records a stop, so `retry` exits 2 until `project_step.py resume`."""

    def test_the_skill_puts_a_parked_feature_back_with_resume_and_then_retry(self):
        self.assertRegex(FAILED, rf"parked.{{0,600}}{RESUME}.{{0,100}}the same `retry`")

    def test_the_park_stop_is_the_leads_to_resume_not_the_persons(self):
        self.assertRegex(STOPS, rf"the lead: project_step\.py resume, then project_step\.py retry.{{0,300}}{RESUME}.{{0,200}}yourself")
        self.assertRegex(STOPS, r"a person \.\.\. unpark.{0,200}report it and stop")
        self.assertIn("project_step.py resume --lift-stop", STOPS)

    def test_the_stop_after_run_and_a_persons_stop_are_still_the_persons(self):
        """Control: the brake and a stop a person made stay theirs to lift."""
        self.assertIn("never resume around it", STOPS)
        self.assertIn("A stop the person made themselves", STOPS)


class NextCommand(unittest.TestCase):
    """S-L4: the next-command sub-agent is for a person's step; the lead takes its own steps without it."""

    def test_the_sub_agent_is_dispatched_only_for_a_persons_command(self):
        self.assertRegex(NEXT, r"names a person's command.{0,120}and only then, dispatch one sub-agent")

    def test_a_step_the_lead_runs_is_taken_with_no_sub_agent(self):
        self.assertRegex(NEXT, r"(?i)(?:tip|resume|retry|run).{0,300}take that step yourself: no sub-agent")
        for case in ("features are running", "tip not green"):
            self.assertIn(case, NEXT)

    def test_a_persons_step_still_goes_through_the_sub_agent_unchanged(self):
        """Control: the person's steps and the unchanged hand-over stay."""
        self.assertIn("Pass the command to the person unchanged.", NEXT)
        self.assertIn("It writes next-command.json", NEXT)
        self.assertIn("stands in the skill's musts", NEXT)
        self.assertIn("`project_run.py` `accept`", text_of("project-lead/SKILL.md"))


class BranchReviewSave(unittest.TestCase):
    """S-T3: the branch reviewer's reply ends with `## Verdicts`, which the save refuses; the text says what to save."""

    COUNT = "findings: 1 blocking, 0 non-blocking"
    ROW = "blocking: [other] a.py:3 the branch drops task T02's check (plan task T02)"
    REPLY = f"{ROW}\n{COUNT}\n## Verdicts\nleave: non-blocking: b.py:1 a name\n"

    def test_the_whole_reply_is_refused_and_the_part_before_the_verdicts_is_not(self):
        """The record's case, measured: the file as the text said to save it, and the file as it must be."""
        _, whole = collect_run_summary_findings.check_findings(self.REPLY, "findings-review.md")
        self.assertIn("does not end with the line", whole)
        counts, part = collect_run_summary_findings.check_findings(self.REPLY.split("## Verdicts")[0],
                                                                   "findings-review.md")
        self.assertEqual(counts, (1, 0))
        self.assertTrue(part.startswith("findings: pass"), part)

    def test_the_build_skill_saves_the_part_before_the_verdicts_for_the_branch_review(self):
        branch = between(text_of("build/references/branch-review.md"), "Each returns its findings as its reply, which you save to "
                         "`[spec-folder]/.run/handoff/branch/findings-review.md`", "are the triage file")
        self.assertRegex(branch, r"(?i)lines before the `## Verdicts` line.{0,200}count line")
        self.assertNotRegex(branch, r"through `save-findings --file` \(script `collect_run_summary.py`\), as above;")

    def test_the_in_full_rule_names_the_branch_review_as_the_one_cut(self):
        full = between(text_of("build/SKILL.md"), "save its reply unchanged and in full", "Read the file only when")
        self.assertIn("branch review", full)

    def test_a_task_review_is_still_saved_whole(self):
        """Control: a reply with no verdicts passes as it is."""
        message = collect_run_summary_findings.check_findings(f"{self.ROW}\n{self.COUNT}\n", "f.md")[1]
        self.assertTrue(message.startswith("findings: pass"), message)


class ReviewReply(unittest.TestCase):
    """S-T4: the gate refuses every way an agent posts a reply to a pull request, so the skill sends it to the person."""

    def test_the_gate_refuses_a_comment_from_the_loop_and_says_a_person_posts_it(self):
        refusal = " ".join(gate_ghwrites.pr_refusal("comment", ["5", "--body", "done"]))
        self.assertIn("is refused", refusal)
        self.assertIn("the person posts it", refusal)

    def test_ship_does_not_offer_a_reply_the_gate_refuses(self):
        comments = text_of("ship/references/review-comments.md")
        self.assertNotRegex(comments, r"(?i)or a one-line reply")
        self.assertRegex(comments, r"(?i)a person posts")
        self.assertIn("Never resolve a thread", comments)  # control: the standing refusals stay

    def test_a_fix_round_for_a_comment_is_still_written_down(self):
        """Control."""
        comments = text_of("ship/references/review-comments.md")
        self.assertIn("a fix round", comments)


class RetroKeptLog(unittest.TestCase):
    """S-T5: ship deletes `.run` and keeps `[spec]/run-log.jsonl`, whose fixed fields leave the retro's keys out."""

    RETRO = text_of("retro/SKILL.md")

    def test_the_kept_log_drops_what_the_retro_forms_three_of_its_keys_from(self):
        for field in ("fingerprint", "policy", "findings_file", "reply"):
            self.assertNotIn(field, keep_run_log.KEPT)
        for field in ("kind", "agent", "time"):
            self.assertIn(field, keep_run_log.KEPT)

    def test_retro_reads_a_log_directly_in_a_spec_folder_as_a_kept_log_not_as_a_set_aside_one(self):
        self.assertRegex(self.RETRO, r"(?i)kept log.{0,300}directly inside (?:its|a|the) spec folder")
        self.assertRegex(self.RETRO, r"(?i)print `kept log: <run id>`")

    def test_a_kept_log_forms_only_the_keys_its_fields_allow(self):
        kept = between(self.RETRO, "kept log", "e) A run counts once")
        self.assertIn("`plan-gap` and `spec-gap`", kept)
        for key in ("fingerprint", "refusal", "recheck"):
            self.assertIn(key, kept)
        self.assertIn("never from a field it does not hold", kept)

    def test_the_older_format_case_that_cannot_happen_is_gone(self):
        """keep_run_log refuses a log with the old time form, and `.run` is never committed."""
        self.assertNotIn("older format:", self.RETRO)

    def test_a_working_log_in_run_is_still_counted_as_before(self):
        """Control."""
        self.assertRegex(self.RETRO, r"directly inside a folder named `\.run`")
        self.assertIn("`unread: <run id> line <n>:", self.RETRO)
        self.assertIn("not a run: <run id>", self.RETRO)


if __name__ == "__main__":
    unittest.main()
