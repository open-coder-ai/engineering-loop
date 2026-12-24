"""RUN3-ASK: after the spec the run does not wait on the person (what the skills tell the lead to do)."""
import os
import unittest

from helpers import SCRIPTS

SKILLS = os.path.join(os.path.dirname(SCRIPTS), "skills")
NO_PAUSE = "asking whether to continue is a stop the rules do not allow"


def flat(stage):
    """Return a skill's text with its white space folded."""
    with open(os.path.join(SKILLS, stage, "SKILL.md"), encoding="utf-8") as handle:
        return " ".join(handle.read().split())


def reference(name):
    """Return a rules reference's text with its white space folded."""
    with open(os.path.join(SKILLS, "rules", "references", name), encoding="utf-8") as handle:
        return " ".join(handle.read().split())


def between(text, start, end):
    """Return the part of text from start up to end."""
    return text[text.index(start):text.index(end, text.index(start))]


class AskRule(unittest.TestCase):
    """The ask rule in the rules skill."""

    def setUp(self):
        self.rules = between(reference("autonomy.md"), "- Ask the user **only** when", "- Present once, at the end")

    def test_a_decision_the_spec_or_the_split_states_is_never_a_question(self):
        self.assertIn("A decision already made is never a question", self.rules)
        self.assertIn("`decisions.md`", self.rules)
        self.assertIn("Only an architectural choice the planner makes beyond them is a question", self.rules)

    def test_from_the_plan_on_a_question_with_a_recommendation_takes_it_and_goes_on(self):
        self.assertIn("does not stop the run", self.rules)
        self.assertIn("[spec-folder]/.run/assumed.md", self.rules)
        self.assertIn("\"Assumed while you were away\"", self.rules)

    def test_exhausted_fix_rounds_get_one_more_round_then_are_listed_open(self):
        self.assertIn("run one more round automatically", self.rules)
        self.assertIn("list each as open in the pull request body", self.rules)

    def test_a_blocking_security_finding_stays_a_stop(self):
        self.assertIn("A blocking security finding is the exception", self.rules)
        self.assertIn("never build, ship or go on with one open", self.rules)

    def test_the_questions_the_rules_do_allow_are_still_there(self):
        self.assertIn("the intent of the request is ambiguous", self.rules)
        self.assertIn("a choice has architectural impact", self.rules)
        self.assertIn("`--no-questions`", self.rules)

    def test_asking_to_continue_is_named_as_not_allowed(self):
        self.assertIn("Never ask whether to continue to the next stage", self.rules)


class Stages(unittest.TestCase):
    """The plan step 3a, each stage's end and the pull request body."""

    def test_plan_step_3a_asks_nothing_and_never_re_asks_the_spec(self):
        step = between(flat("plan"), "3a. **Architectural decisions.**", "4. **Check it yourself.**")
        self.assertIn("never a question", step)
        self.assertIn("`decisions.md`", step)
        self.assertIn("take its recommendation and record it as assumed", step)
        self.assertIn("ask nothing", step)
        self.assertNotIn("ask the user", step)

    def test_plan_goes_straight_on_to_build(self):
        step = flat("plan")[flat("plan").index("7. Update progress.md"):]
        self.assertIn("Go straight on to build in the same turn", step)
        self.assertIn(NO_PAUSE, step)

    def test_build_and_verify_go_straight_on(self):
        self.assertIn("Go straight on to verify in the same turn", flat("build"))
        self.assertIn(NO_PAUSE, flat("build"))
        self.assertIn("go straight on to ship", flat("verify"))
        self.assertIn(NO_PAUSE, flat("verify"))

    def test_build_says_where_exhausted_findings_go(self):
        self.assertIn("one more round, then the finding is listed as open", flat("build"))

    def test_ship_lists_the_assumed_items_in_the_pull_request_body(self):
        with open(os.path.join(SKILLS, "ship", "references", "pull-request.md"), encoding="utf-8") as handle:
            ship = " ".join(handle.read().split())
        self.assertIn("\"Assumed while you were away\"", ship)
        self.assertIn(".run/assumed.md", ship)

    def test_a_hard_stop_that_needs_a_person_is_still_a_stop(self):
        text = flat("rules")
        self.assertIn("Merge a pull request; only a person merges", text)
        self.assertIn("If any task is failed at the end, do not ship: stop and report", reference("fix-rounds.md"))


if __name__ == "__main__":
    unittest.main()
