"""Tests for the text half of the amendment route (design G-4): what the skills and rules say, pinned.

The code half is test_project_amend_layout2.py and test_project_repin_layout2.py. Here: every `amend` and
`resume --approval` command line the text writes parses with its script's real argparse; every document that names a
person's step names all of `person_step.STEPS` and `FLAGGED`; the challenger file has each amendment check under its
own heading; project-mode.md has its section and still holds the plain-limits paragraph; the place the text names for
the reason of a feature-only change is accepted by the real `check_backlog.py check` with no new finding.
"""
import argparse
import contextlib
import importlib
import io
import os
import re
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, write
import test_project_amend_layout2 as amending

sys.path.insert(0, SCRIPTS)
import person_step  # noqa: E402
from helpers import person_only  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
SKILLS = os.path.join(PLUGIN, "skills")
IDEA = os.path.join(SKILLS, "idea-to-pr", "references", "amend.md")
CHALLENGER = os.path.join(SKILLS, "idea-to-pr", "agents", "backlog-challenger-agent.md")
MODE = os.path.join(SKILLS, "rules", "project-mode.md")
SPLIT = os.path.join(SKILLS, "rules", "project-split.md")  # the amendment section moved here: item sessions never read it
GATE_LAYERS = os.path.join(ROOT, "docs", "gate-layers.md")
LEAD = os.path.join(SKILLS, "project-lead", "run-exits.md")
SECURITY = os.path.join(ROOT, "SECURITY.md")
SPAN = re.compile(r"`([^`]+)`", re.DOTALL)
COMMAND = re.compile(r"(\w+\.py)\"?\s+((?:amend|resume)\b.*)$")
AMEND_CHECKS = ("Does a changed rule cover merged code?", "Is every touched unmerged feature named under Features changed?",
                "Is no merged feature named under Features changed?")
WINDOW = 700  # characters after a script's name in which its person's steps are named


def read(path):
    """Return a file's text."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def section(text, heading):
    """Return the text under a `## heading` up to the next `## ` heading, or None when it is not there."""
    found = re.search(r"^## " + re.escape(heading) + r"[^\n]*\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    return found.group(1) if found else None


def instruction_files():
    """Return every skill, agent and rules file, the text that tells an agent what to run."""
    found = []
    for folder, _, names in os.walk(SKILLS):
        found += [os.path.join(folder, name) for name in names if name.endswith(".md")]
    return sorted(found)


def command_lines(texts):
    """Return (script, words) for each `amend` or `resume --approval` command a span of the texts writes.

    A `[placeholder]` or `<placeholder>` is one word; HASH is a hash. Spans may wrap over lines.
    """
    found = []
    for text in texts:
        for span in SPAN.findall(text):
            named = COMMAND.search(" ".join(span.split()))
            if not named or (named.group(2).startswith("resume") and "--approval" not in named.group(2)):
                continue
            words = re.sub(r"\[[^\]]*\]|<[^>]*>", "x", named.group(2).replace('"', " ")).replace("HASH", "abcdef012345")
            found.append((named.group(1), words.split()))
    return found


class Parsed(Exception):
    """Raised once the real parser has accepted a command line, so that nothing runs."""


def parses(script, words):
    """Return None when the script's real argparse accepts the words, else what it said (it runs nothing)."""
    module = importlib.import_module(script[:-3])
    real = argparse.ArgumentParser.parse_args

    def parse_only(parser, *args, **kwargs):
        """Parse as the script's own parser does, then stop."""
        real(parser, *args, **kwargs)
        raise Parsed

    said = io.StringIO()
    with mock.patch.object(argparse.ArgumentParser, "parse_args", parse_only), contextlib.redirect_stderr(said):
        try:
            module.main(words)
        except Parsed:
            return None
        except SystemExit:
            return said.getvalue() or "refused"
    return "the script did not parse its words"


def names_every_step(text):
    """Return the steps of person_step.STEPS and FLAGGED that the text does not name, as "script command" strings."""
    text = " ".join(text.replace("`", " ").split())
    missing = []
    for script, words in person_step.STEPS.items():
        after = " ".join(text[found.start():found.start() + WINDOW] for found in re.finditer(re.escape(script), text))
        for word in words:
            if not re.search(r"(?<![\w-])" + re.escape(word) + r"(?![\w-])", after):
                missing.append(f"{script} {word}")
    for word, flags in person_step.FLAGGED.items():
        missing += [f"{word} {flag}" for flag in flags if flag not in text]
    return missing


class CommandLines(unittest.TestCase):
    """Every amend and resume --approval line in the text parses with the real argparse."""

    def test_the_idea_to_pr_text_writes_both_commands(self):
        found = command_lines([read(IDEA)])
        self.assertIn(("project_run.py", ["amend", "--split", "x", "--repo", "x"]), found)
        self.assertTrue([one for one in found if "--approval" in one[1]], found)
        self.assertIn(("project_run.py", ["amend", "--cancel", "--split", "x", "--repo", "x"]), found)

    def test_every_line_in_the_text_parses_with_its_scripts_real_parser(self):
        found = command_lines([read(path) for path in instruction_files()] + [read(SECURITY)])
        self.assertGreaterEqual(len(found), 2)
        for script, words in found:
            self.assertIsNone(parses(script, words), f"{script} {' '.join(words)}")

    def test_the_check_is_not_vacuous_a_line_the_parser_refuses_is_found_out(self):
        self.assertIsNone(parses("project_run.py", ["amend", "--split", "x", "--repo", "x"]))
        self.assertIsNone(parses("project_run.py", ["resume", "--approval", "abcdef012345", "--split", "x"]))
        self.assertIsNone(parses("project_run.py", ["amend", "--cancel", "--split", "x", "--repo", "x"]))
        self.assertIn("unrecognized arguments", parses("project_run.py", ["amend", "--spilt", "x"]))
        self.assertIn("unrecognized arguments", parses("project_run.py", ["resume", "--cancel", "--split", "x"]))
        self.assertIn("--approval", parses("project_step.py", ["resume", "--approval", "abcdef012345"]))

    def test_a_span_that_is_no_amend_or_approval_line_is_not_read(self):
        text = "`project_run.py resume --split x` and `project_run.py finish` and `amend`"
        self.assertEqual(command_lines([text]), [])
        self.assertEqual(command_lines(["`project_run.py amend --cancel --split [s] --repo [r]`"]),
                         [("project_run.py", ["amend", "--cancel", "--split", "x", "--repo", "x"])])
        self.assertEqual(command_lines(["`python \"p/project_run.py\" resume --approval HASH\n --split [s]`"]),
                         [("project_run.py", ["resume", "--approval", "abcdef012345", "--split", "x"])])


class PersonSteps(unittest.TestCase):
    """The four texts that list a person's steps each name every step."""

    def test_each_text_names_every_step_of_steps_and_flagged(self):
        doc = person_step.__doc__
        for name, text in (("gate-layers.md", read(GATE_LAYERS)), ("SECURITY.md", read(SECURITY)),
                           ("project-lead/run-exits.md", read(LEAD)), ("the person_step.py docstring", doc)):
            self.assertEqual(names_every_step(text), [], name)

    def test_a_text_that_omits_a_step_is_found_out(self):
        text = read(SECURITY)
        self.assertEqual(names_every_step(text), [])
        self.assertEqual(names_every_step(text.replace("`amend` (also `amend --cancel`), ", "")), ["project_run.py amend"])
        self.assertEqual(names_every_step(text.replace("accept-finding", "")), ["close_review.py accept-finding"])
        self.assertEqual(names_every_step(text.replace("--approval", "")), ["resume --approval"])

    def test_each_list_of_a_persons_steps_names_amend_cancel(self):
        for name, path in (("gate-layers.md", GATE_LAYERS), ("SECURITY.md", SECURITY), ("project-lead", LEAD),
                           ("docs/reference.md", os.path.join(ROOT, "docs", "reference.md")),
                           ("docs/overview.md", os.path.join(ROOT, "docs", "overview.md")), ("project-mode.md", MODE)):
            self.assertIn("amend --cancel", read(path), name)
        self.assertIn("amend --cancel", person_step.__doc__)


class Challenger(unittest.TestCase):
    """The backlog challenger has each amendment check under its own heading."""

    def test_each_check_has_its_heading_and_the_text_is_advisory(self):
        text = read(CHALLENGER)
        for check in AMEND_CHECKS:
            self.assertRegex(text, r"(?m)^#{2,4} " + re.escape(check) + r"$")
        block = text[text.index(AMEND_CHECKS[0]) - 600:]
        self.assertIn("never blocking", block)
        self.assertIn("amendments.md", text.split("## Check")[0])  # it is given the record when there is one


class ProjectMode(unittest.TestCase):
    """project-mode.md states the limits of changing an approved project plainly."""

    def test_the_section_and_the_plain_limits_paragraph_are_there(self):
        text = read(MODE)
        self.assertIn("The limit, stated plainly: an agent with write access to the specs repo can still rewrite", text)
        self.assertIn("nothing in the loop can stop that", text)
        self.assertIsNotNone(section(read(SPLIT), "Changing an approved project"))

    def test_it_states_the_limits(self):
        text = " ".join(section(read(SPLIT), "Changing an approved project").split())
        for words in ("a speed bump, not a lock", "an item run that proposes or makes an amendment parks",
                      "To abandon it, a person runs `project_run.py amend --cancel --split S --repo R`",
                      "the way on is `approve` and then a person's `resume --approval HASH`",
                      "`approval.json` is no longer the pin"):
            self.assertIn(words.lower(), text.lower())


class AmendSection(unittest.TestCase):
    """idea-to-pr has the Amend section: the conversation, in order."""

    def setUp(self):
        """Read the section."""
        self.text = " ".join((section(read(IDEA), "Amend") or "").split())

    def test_it_covers_each_step(self):
        for words in ("what changes and why", "which unstarted features", "merged work changes only by new features",
                      "never by editing a merged feature's block, spec or locked tests",
                      "the lock's approved-correction route", "amend --split", "a person's step", "amendments.md",
                      "`check`", "backlog-challenger-agent", "amendment checks", "at the permission prompt",
                      "resume --approval"):
            self.assertIn(words.lower(), self.text.lower())

    def test_it_says_a_feature_only_change_is_not_recorded_and_names_where_the_reason_goes(self):
        for words in ("A feature-only change does not re-pin and is not recorded in `amendments.md`",
                      "the new or changed feature's own `spec.md`", "its feature approval covers it"):
            self.assertIn(words, self.text)

    def test_it_runs_each_step_of_a_person_only_at_the_permission_prompt_and_types_none(self):
        """ES-8: a person's step is an Allow prompt (person_step.py), never a command the person types."""
        self.assertIn("none is typed: you run `project_run.py amend`, `project_run.py amend --cancel`, "
                      "`project_run.py resume --approval HASH` and `check_backlog.py approve` each as one command "
                      "on its own", self.text)
        self.assertIn("their Allow is the step, their Deny stops it", self.text)
        self.assertNotIn("own terminal", self.text)
        for step in ("amend", "resume", "approve"):
            self.assertTrue(any(step in names for names in person_step.STEPS.values()), step)


class FeatureOnlyReason(amending.EndToEnd):
    """The place the text names for a feature-only change's reason is accepted by `check` with no new finding."""

    test_the_whole_route = None  # the end-to-end test of the code half runs in its own module

    @person_only
    def test_a_reason_in_the_features_spec_md_adds_no_finding(self):
        before = amending.checked_in_process(self.folder)
        self.assertIn("check_backlog: pass", before)
        write(self.folder, "beta/spec.md", "# Spec\n\nChanged 2026-12-10: the export also lists owners, because a "
                                           "pilot user asked.\n")
        self.assertEqual(amending.checked_in_process(self.folder), before)
        self.assertEqual(amending.checked_in_process(os.path.join(self.folder, "beta")),
                         "check_backlog: pass (feature beta) in " + os.path.join(self.folder, "beta") + "\n")

    @person_only
    def test_a_feature_only_change_needs_no_record_in_amendments_md(self):
        write(self.folder, "beta/spec.md", "# Spec\n\nChanged, no amendment block.\n")
        self.assertFalse(os.path.exists(os.path.join(self.folder, "amendments.md")))
        self.assertIn("check_backlog: pass", amending.checked_in_process(self.folder))


if __name__ == "__main__":
    unittest.main()
