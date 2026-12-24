"""Tests that a bypass re-review runs variants, a new refusal gets a false-refusal count, and a `counted:` line says what was counted."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "plugins", "engineering-loop", "skills")
BUILD = os.path.join(SKILLS, "build", "references", "fix-round.md")
REVIEWER = os.path.join(SKILLS, "build", "agents", "reviewer-agent.md")
FORMAT = os.path.join(SKILLS, "rules", "findings-format.md")

VARIANTS = ("A re-review of a bypass finding runs variants of the original reproduction at the fix commit, not only "
            "the one, and gives \"forms tried / forms held\" or \"unmeasured\" in a `counted:` line (`findings-format.md`); it applies to "
            "bypass findings only.")
REFUSAL = ("A diff that adds or tightens a refusal: run it on the ordinary inputs the task's tests and fixtures hold "
           "and give \"N of M refused\" or \"unmeasured\" in a `counted:` line; a catch count alone does not pass it.")
SCOPE = ("Both apply only to a bypass finding and to a diff that adds or tightens a refusal; never block a correct "
         "diff that does neither.")
COUNTED = ("A `counted:` line says what was counted (forms tried and held, or N of M refused) and the result, or "
           "\"unmeasured\"; it is not a finding, and goes before the count line, with or without finding rows.")
NONZERO = ("When N is above 0, the reply has a blocking `[behaviour]` row naming one refused input: a control that "
           "fires on a correct change has failed.")
SECURITY_PATH = os.path.join(SKILLS, "build", "agents", "security-reviewer-agent.md")


def read(path):
    """Return a file's text with line breaks inside a paragraph joined."""
    with open(path, encoding="utf-8") as handle:
        return re.sub(r"\s*\n\s*", " ", handle.read())


def step7(text):
    """Return step 7 of the build skill."""
    return text.split("7. **Fix rounds**", 1)[1].split(" ## When a task keeps failing", 1)[0]


class BypassRereview(unittest.TestCase):
    """The three skill files name what a bypass re-review and a new refusal must report."""

    def test_step_7_names_the_variants_and_the_forms_output(self):
        self.assertIn(VARIANTS, step7(read(BUILD)))

    def test_step_7_limits_the_requirement_to_bypass_findings(self):
        self.assertIn("it applies to bypass findings only", step7(read(BUILD)))

    def test_reviewer_names_n_of_m_refused_or_unmeasured_for_a_refusal(self):
        self.assertIn(REFUSAL, read(REVIEWER))

    def test_reviewer_repeats_the_variants_requirement_for_a_bypass_re_review(self):
        self.assertIn("A re-review of a bypass finding runs variants of the original reproduction at the fix commit",
                      read(REVIEWER))

    def test_reviewer_never_blocks_a_correct_diff_that_adds_no_refusal(self):
        self.assertIn(SCOPE, read(REVIEWER))

    def test_the_format_names_the_counted_line_in_one_place(self):
        text = read(FORMAT)
        self.assertIn(COUNTED, text)
        self.assertNotIn("A `none:` line says what was counted", text)

    def test_reviewer_and_step_7_send_the_counts_to_a_counted_line(self):
        self.assertIn("in a `counted:` line", read(REVIEWER))
        self.assertIn("in a `counted:` line", step7(read(BUILD)))

    def test_a_non_zero_false_refusal_count_is_a_blocking_behaviour_row(self):
        self.assertIn(NONZERO, read(REVIEWER))

    def test_security_reviewer_follows_the_same_rule_for_its_own_bypass_finding(self):
        self.assertIn("A re-review of your own bypass finding follows the same rule: forms tried / forms held in a "
                      "`counted:` line.", read(SECURITY_PATH))


if __name__ == "__main__":
    unittest.main()
