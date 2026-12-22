"""`run` takes the small path for a small task by itself, and the full path only where the text says so."""
import os
import re
import sys
import unittest

from helpers import SCRIPTS
from quick_walk import FEATURE, SKILLS, Walk, read

sys.path.insert(0, SCRIPTS)
import quick_record  # noqa: E402

RUN = read(SKILLS, "run", "SKILL.md")
QUICK = " ".join(read(SKILLS, "quick", "SKILL.md").split())


def cases():
    """Return the numbered cases of run's "Which path", each as one line of text, in their order."""
    text = RUN.split("## Which path\n", 1)[1].split("You are the **orchestrator agent**", 1)[0]
    return [" ".join(case.split()) for case in re.split(r"(?m)^\d\. ", text)[1:]]


class WhichPath(unittest.TestCase):
    """The text of `run` for each case; the first line that holds wins, so the small path is last."""

    def test_the_path_is_decided_before_any_skill_or_rules_are_loaded(self):
        head = " ".join(RUN[:RUN.index("Load the `engineering-loop:rules` skill")].split())
        self.assertIn("before loading any skill or rules. The first line that holds wins", head)
        self.assertEqual(len(cases()), 4)

    def test_project_mode_takes_the_full_path(self):
        self.assertEqual(cases()[0], "`--feature` or `--item` (project mode): the full path, below.")

    def test_the_full_path_is_taken_when_the_person_asks(self):
        self.assertEqual(cases()[1],
                         "`--full`, or the message asks for the full path or the full loop: the full path, below.")
        self.assertIn("[--quick | --full]", RUN)

    def test_an_unfinished_full_run_is_resumed_on_the_full_path(self):
        case = cases()[2]
        self.assertIn("An unfinished run of this request on the full path: resume it, below.", case)
        self.assertIn('loop_paths.py" show', case)
        self.assertIn(".run/progress.md", case)
        self.assertIn(f"`request.md` or `critic-review.json` and no `{quick_record.LEFT}`", case)

    def test_everything_else_takes_the_small_path_and_reads_only_its_text(self):
        case = cases()[3]
        self.assertIn("Everything else, with `--quick` or without: the small path (the quick path)", case)
        self.assertIn("do not load the rules skill or follow anything below", case)
        self.assertIn("read `${CLAUDE_SKILL_DIR}/../quick/SKILL.md` and follow only it", case)

    def test_only_the_quick_path_writes_the_file_the_resume_case_looks_for(self):
        for name in ("run", "rules", "spec", "plan", "build", "verify", "ship"):
            for folder, _, files in os.walk(os.path.join(SKILLS, name)):
                for file in files:
                    if (name, file) != ("run", "SKILL.md"):
                        self.assertNotIn("request.md", read(folder, file), f"{name}/{file}")


class TheLeadText(unittest.TestCase):
    """What the small path's text says when the task is not small."""

    def test_a_request_plainly_too_big_is_said_before_a_writer_and_asked_once(self):
        self.assertIn('plainly more than one small task (several features, a rewrite, "and also"): before `Q open`, '
                      "say so and ask once", QUICK)
        self.assertIn("(the `run` skill with `--full`)", QUICK)

    def test_with_no_questions_a_task_that_is_not_small_takes_the_full_path_recorded_as_assumed(self):
        self.assertIn('full path (the `run` skill with `--full`); `--no-questions`: take it, marked "assumed".', QUICK)
        self.assertIn('offer the full path and wait (`--no-questions`: take it, marked "assumed")', QUICK)

    def test_the_switch_is_never_silent_and_the_approval_stays_the_persons(self):
        for line in ("never switch silently or trim the request to fit.", "**The person approves**",
                     "Their Allow is the approval; nothing is built before it.", "alone, their Allow"):
            self.assertIn(line, QUICK)

    def test_no_text_says_the_small_path_has_to_be_asked_for(self):
        plugin = os.path.dirname(SKILLS)
        said = [" ".join(read(folder, name).split()) for folder, _, files in os.walk(SKILLS)
                for name in files if name.endswith(".md")]
        said.append(" ".join(read(plugin, "scripts", "quick_flow.py").split()))
        for words in ("opt-in", "opted in", "never opt one in", "never pick it for them",
                      "asks for the quick path"):
            self.assertEqual([text[:60] for text in said if words in text], [], words)

    def test_the_dry_run_asks_for_the_full_path(self):
        self.assertIn("with `--full`, `--no-questions` and", " ".join(read(SKILLS, "dry-run", "SKILL.md").split()))


class FromRunWithoutAFlag(Walk):
    """The walk of the small path, found from `run`'s own text for a request with no flag."""

    def test_the_text_run_names_leads_from_the_request_to_the_pull_request(self):
        named = re.search(r"read `\$\{CLAUDE_SKILL_DIR\}/(\S+)` and follow only it", cases()[-1]).group(1)
        lead = read(SKILLS, "run", *named.split("/"))
        self.assertIn("# The quick path", lead)
        self.assertIn("`Q open [feature]`", lead)
        spec = self.approved()
        self.assertTrue(os.path.isfile(os.path.join(spec, ".run", "progress.md")), FEATURE)
        self.assertTrue(os.path.isfile(os.path.join(spec, ".run", "request.md")))  # case 3 reads it as small
        self.build(spec)
        self.commit_reviewed()
        out = self.run_line(self.open_pr(self.verified(spec)), "gh pr create")
        self.assertIn("Done.", out)


if __name__ == "__main__":
    unittest.main()
