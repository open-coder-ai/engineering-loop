"""The smallest-change rule (SM1): each agent file that must carry it does, as subagents do not inherit session rules."""
import os
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import collect_run_summary

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "plugins", "engineering-loop", "skills")
EXEMPT = ("trust boundary", "security controls", "data loss handling", "accessibility")


def read(*parts):
    """Return the text of a file under the skills folder, line breaks folded to single spaces."""
    with open(os.path.join(SKILLS, *parts), encoding="utf-8") as handle:
        return " ".join(handle.read().split())


class SmallestChangeRule(unittest.TestCase):
    """Reuse: is written and checked in plan; excess: is raised in review, non-blocking, with its exemptions."""

    def test_implementer_and_builder_carry_the_rule(self):
        tail = ("use what the task's `Reuse:` line found, and add no option, wrapper or code for later that nothing "
                "asks for")
        implementer = read("build", "agents", "implementer-agent.md")
        self.assertIn("Write the smallest change that passes the tests: " + tail, implementer)
        builder = read("build", "agents", "builder-agent.md")
        self.assertIn("- Write more than the smallest change that passes: " + tail, builder)

    def test_reviewer_reports_excess_and_writes_none_lines_only_without_findings(self):
        text = read("build", "agents", "reviewer-agent.md")
        self.assertIn("Report speculative code as an `excess:` finding (`findings-format.md` says what it is and "
                      "what it never covers). When the review has no finding rows, its `none:` lines also say which "
                      "of those kinds you saw and left alone; a `none:` line never goes in a file that has a finding "
                      "row.", text)

    def test_planner_records_reuse_and_smallest_for_each_task(self):
        text = read("plan", "agents", "planner-agent.md")
        self.assertIn("Each task also gets `Reuse:` (the search you ran, with its command,", text)
        self.assertIn("and `Smallest:` (one line: why nothing smaller works).", text)
        self.assertIn("a task with neither is a PLAN GAP.", text)

    def test_plan_template_has_both_lines_in_a_task(self):
        task = read("rules", "templates", "plan.md").split("### T01")[1]
        self.assertIn("- Do: [what to build] - Reuse: [", task)
        self.assertIn("- Smallest: [one line: why nothing smaller works] - Done when:", task)

    def test_plan_stage_refuses_a_task_with_no_reuse(self):
        text = read("plan", "SKILL.md")
        self.assertIn("a task whose `Reuse:` or `Smallest:` line is missing or empty, or names no search that was "
                      "run, is a blocking PLAN GAP (the planner agent's file says what the lines hold).", text)

    def test_excess_is_non_blocking_and_names_what_it_never_covers(self):
        text = read("rules", "findings-format.md")
        self.assertIn("an `excess:` finding: `non-blocking: excess: [file]:[line] ...`, for code no requirement or "
                      "test needs:", text)
        self.assertNotIn("blocking: excess:", text.replace("non-blocking: excess:", ""))
        self.assertIn("It is non-blocking until a measured run shows it does not fire on correct work.", text)
        section = text.split("an `excess:` finding:")[1].split("Reviewer and security reviewer agents only")[0]
        for word in EXEMPT:
            self.assertIn(word, section, word)

    def test_one_caller_wrapper_is_named_and_validation_is_not_raised(self):
        text = read("rules", "findings-format.md")
        self.assertIn("an abstraction with one caller (interface, base class, factory or wrapper)", text)
        self.assertIn("Never raised against: validation at a trust boundary,", text)


class ReviewerFileIsAccepted(unittest.TestCase):
    """A findings file written the way the reviewer text instructs passes the count check, with or without excess."""

    def accepted(self, lines):
        counts, message = collect_run_summary.check_findings("\n".join(lines) + "\n", "findings-review.md")
        self.assertIsNotNone(counts, message)
        return counts

    def test_a_review_with_an_excess_row_and_no_none_line_is_accepted(self):
        self.assertEqual(self.accepted([
            "non-blocking: excess: scripts/x.py:12 wrap() has one caller; call open() there and delete wrap()",
            "findings: 0 blocking, 1 non-blocking"]), (0, 1))

    def test_a_review_with_no_rows_and_none_lines_that_name_what_was_left_alone_is_accepted(self):
        self.assertEqual(self.accepted([
            "none: left alone: validation of the path argument at the trust boundary, scripts/x.py:30",
            "none: the diff matches the task",
            "findings: 0 blocking, 0 non-blocking"]), (0, 0))

    def test_a_none_line_beside_an_excess_row_is_refused_so_the_text_must_not_ask_for_it(self):
        counts, _ = collect_run_summary.check_findings(
            "non-blocking: excess: a.py:1 x\nnone: left alone: validation\nfindings: 0 blocking, 1 non-blocking\n",
            "findings-review.md")
        self.assertIsNone(counts)


if __name__ == "__main__":
    unittest.main()
