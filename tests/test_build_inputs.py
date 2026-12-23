"""Tests that the build stage's text uses what plan and the run log give it, and keeps the rules in one place."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "plugins", "engineering-loop", "skills")


def read(*parts):
    """Return the text of a file under the skills folder, with line breaks folded to spaces."""
    with open(os.path.join(SKILLS, *parts), encoding="utf-8") as handle:
        return re.sub(r"\s+", " ", handle.read())


class BuildInputs(unittest.TestCase):
    """Build's SKILL.md, its agents, evidence.md and the templates."""

    def test_the_implementer_never_runs_the_whole_suite(self):
        text = read("build", "agents", "implementer-agent.md")
        self.assertIn("Never run the whole suite", text)
        self.assertIn("task's tests, lint and type checks", text)

    def test_a_baseline_run_comes_before_the_first_task(self):
        text = read("build", "SKILL.md")
        self.assertLess(text.index("the baseline"), text.index("For each task whose"))
        self.assertIn("baseline.md", text)

    def test_a_repeated_fingerprint_stops_the_fix_rounds_and_the_last_round_is_fresh(self):
        text = read("build", "references", "fix-round.md")
        self.assertIn("collect_run_summary.py\" fingerprint", text)
        self.assertIn("start no further round", text)
        self.assertIn("a fresh one for the third", text)
        self.assertIn("diagnosis", text[text.index("The third round's agent"):])

    def test_step_seven_reruns_the_whole_suite_after_a_fix_that_changed_code(self):
        text = read("build", "references", "fix-round.md")
        step =text[text.index("7. **Fix rounds**"):text.index("## When a task keeps failing")]
        self.assertIn("after any fix round that changed code, re-run step 5's whole-suite run before the commit", step)
        self.assertIn("only on green", step)

    def test_reviewers_are_handed_a_command_not_a_pasted_diff(self):
        for name in ("reviewer-agent.md", "security-reviewer-agent.md"):
            self.assertIn("the command that prints", read("build", "agents", name), name)
        self.assertIn("you never paste it", read("build", "SKILL.md"))

    def test_failing_output_goes_by_path_with_its_tail(self):
        self.assertIn("the last 40 lines and the path", read("rules", "evidence.md"))
        self.assertIn("--tail [N from evidence.md]", read("build", "references", "check-task.md"))

    def test_the_branch_review_triages_the_non_blocking_lines(self):
        self.assertIn("non-blocking.md", read("build", "references", "branch-review.md"))
        self.assertIn("non-blocking.md", read("build", "agents", "reviewer-agent.md"))

    def test_a_pin_test_is_written_against_the_original_code_and_must_pass(self):
        for parts in (("rules", "templates", "spec.md"), ("rules", "templates", "plan.md")):
            self.assertIn("Unchanged:", read(*parts), parts)
        self.assertIn("against the original code", read("rules", "templates", "plan.md"))
        self.assertIn("must pass before any change", read("build", "references", "tests-first.md"))
        self.assertIn("must pass", read("build", "agents", "test-author-agent.md"))


if __name__ == "__main__":
    unittest.main()
