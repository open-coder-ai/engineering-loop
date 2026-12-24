"""`run` takes the small path for a small task by itself, and the full path only where the text says so."""
import os
import re
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS
from quick_walk import FEATURE, SKILLS, Walk, read

sys.path.insert(0, SCRIPTS)
import quick_record  # noqa: E402

RUN = " ".join(read(SKILLS, "run", "SKILL.md").split())
FULL = " ".join(read(SKILLS, "run", "references", "full.md").split())
QUICK = " ".join(read(SKILLS, "quick", "SKILL.md").split())


class WhichPath(unittest.TestCase):
    """The text of `run`: what goes to the full path, read from its file; everything else stays."""

    ROUTE = ("If the request has --feature, --item or --full, or the person asks for the full path or to go on with a "
             "run on it: read `${CLAUDE_SKILL_DIR}/references/full.md` and follow only it. Otherwise read no other "
             "plugin file.")

    def test_the_path_is_decided_first_and_only_the_full_path_reads_its_file(self):
        self.assertIn(self.ROUTE, RUN)
        self.assertLess(RUN.index(self.ROUTE), RUN.index("Q is `python"))
        self.assertEqual(RUN.count("references/full.md"), 1)

    def test_no_other_skill_is_named_to_be_loaded(self):
        self.assertEqual(re.findall(r"engineering-loop:[a-z-]+", RUN + FULL), [])
        self.assertIn("never asked for by its name", FULL)

    def test_the_full_path_still_names_every_stage_by_its_file(self):
        for stage in ("rules", "setup", "spec", "plan", "build", "verify", "ship"):
            self.assertIn(f"[plugin scripts path]/../skills/{stage}/SKILL.md", FULL)
            self.assertTrue(os.path.isfile(os.path.join(SKILLS, stage, "SKILL.md")), stage)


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


class OpenOnAFeatureThatExists(Walk):
    """`open` looks at the folder of the one name it was given, before it reserves or changes anything."""

    FLAGS = ("--model-write", "sonnet", "--model-review", "sonnet")

    def state(self):
        """Return what `open` could change: the branch, its head, the specs repo's head and files."""
        specs = os.path.dirname(os.path.dirname(self.spec_folder()))
        return (self.git("rev-parse", "--abbrev-ref", "HEAD"), self.git("rev-parse", "HEAD"),
                self.git("rev-parse", "HEAD", repo=specs),
                self.git("status", "--porcelain", "--untracked-files=all", repo=specs))

    def test_an_unfinished_run_on_the_full_path_stops_it_and_nothing_changes(self):
        self.q("open", FEATURE, *self.FLAGS)
        spec = self.spec_folder()
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home}):
            quick_record.forget(spec)  # what a full run's folder is: progress, and no quick record or review
        self.git("checkout", "-q", "main")
        before = self.state()
        out = self.q("open", FEATURE, *self.FLAGS, code=2)
        self.assertIn("has an unfinished run on the full path", out)
        self.assertIn("`/engineering-loop:run --full ...`, or take another name", out)
        self.assertEqual(self.state(), before)
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home}):
            self.assertFalse(quick_record.is_quick(spec))

    def test_an_unfinished_quick_run_is_opened_again_as_before(self):
        self.q("open", FEATURE, *self.FLAGS)
        self.assertIn("quick run open:", self.q("open", FEATURE, *self.FLAGS))


if __name__ == "__main__":
    unittest.main()
