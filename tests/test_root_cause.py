"""Root cause before a fix (SP2): the fix-round text, the diagnosis template and the verify line say it exactly."""
import os
import re
import unittest

from helpers import skill_text

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "plugins", "engineering-loop", "skills")

LINES = ("`Cause:` line (what is wrong, at which file and line), an `Evidence:` line (the output line or code line "
         "that shows it) and a `Not the cause:` line (what you checked and is not the cause, or `none`)")


def read(*parts):
    """Return the text of a file under the skills folder, line breaks folded to single spaces."""
    with open(os.path.join(SKILLS, *parts), encoding="utf-8") as handle:
        return re.sub(r"\s+", " ", handle.read())


class RootCauseBeforeAFix(unittest.TestCase):
    """Both fix-round agents state a cause first; build checks it; the diagnosis has a shape; verify passes it on."""

    def test_implementer_states_a_cause_before_changing_code(self):
        text = read("build", "agents", "implementer-agent.md")
        self.assertIn("5. On a fix round, before you change code, run the failing check and keep its output, and "
                      "write in `impl-notes.md` a " + LINES + ". Then change only what the cause needs.", text)

    def test_implementer_return_names_the_three_lines(self):
        text = read("build", "agents", "implementer-agent.md")
        self.assertIn("On a fix round it opens with the `Cause:`, `Evidence:` and `Not the cause:` lines.", text)

    def test_builder_states_a_cause_before_changing_code(self):
        text = read("build", "agents", "builder-agent.md")
        self.assertIn("**On a fix round,** before you change code, run the failing check and keep its output, and "
                      "write in `impl-notes.md` a " + LINES + ". Then change only what the cause needs.", text)

    def test_build_refuses_a_fix_round_return_with_no_cause(self):
        step = read("build", "references", "fix-round.md")
        step = step[step.index("7. **Fix rounds**"):step.index("## When a task keeps failing")]
        self.assertIn("A fix round's return with no `Cause:` line, or whose `Evidence:` line is not in the output it "
                      "cites, goes back to the same agent as a fix round (`end --wrong-report`, the rules, Never "
                      "accept a report); it does not count toward the two wrong reports that send a task's path to "
                      "the planner as a PLAN GAP (the rules, Sizing).", step)
        self.assertIn("A `Cause:` line is text you read; it proves nothing by itself.", step)

    def test_build_names_the_diagnosis_template(self):
        text = read("build", "references", "fix-round.md")
        keeps = text[text.index("## When a task keeps failing"):text.index("## A SPEC GAP")]
        self.assertIn("Write the diagnosis in `[spec-folder]/.run/handoff/T[nn]/diagnosis.md` in the shape of "
                      "`templates/diagnosis.md`, then route once:", keeps)

    def test_template_has_the_six_parts_in_order(self):
        text = read("rules", "templates", "diagnosis.md")
        parts = ("Symptom", "Reproduced", "Cause", "Evidence", "Not the cause", "Routes to")
        positions = [text.index("## " + part) for part in parts]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("## Symptom [the tail and the path of the full log, as `evidence.md` says]", text)
        self.assertIn("## Reproduced [the command and its result, or \"not reproduced\"]", text)
        self.assertIn("## Routes to [the row of the table in build, \"When a task keeps failing\", and why]", text)

    def test_verify_hands_the_planner_the_failing_output(self):
        text = re.sub(r"\s+", " ", skill_text("verify"))
        self.assertIn("the planner agent is also given each failed requirement's failing output and the line it "
                      "cites, so the fix task's approach names the cause;", text)

    def test_no_other_file_in_scope_gained_a_second_copy_of_the_rule(self):
        for parts in (("rules", "SKILL.md"), ("build", "agents", "reviewer-agent.md"),
                      ("verify", "agents", "verifier-agent.md"), ("plan", "agents", "planner-agent.md")):
            self.assertNotIn("`Cause:`", read(*parts), "/".join(parts))


if __name__ == "__main__":
    unittest.main()
