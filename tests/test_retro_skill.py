"""Tests that the retro skill proposes only from retro_counts.py rows, keeps the ledger, and states the bar for a refusal."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
RETRO = os.path.join(PLUGIN, "skills", "retro", "SKILL.md")
GATE_LAYERS = os.path.join(PLUGIN, "skills", "rules", "gate-layers.md")
README = os.path.join(PLUGIN, "README.md")
SENTENCE = ("The verifier's runs through `run_in_checkout.py` run in the verify box on Linux with Landlock (network "
            "outside the machine, writes outside the checkout and temp folder, reads of the home folder except listed "
            "tool caches, new unix sockets and, from ABI 6, signals to other processes are stopped; "
            "`/proc/<pid>/cmdline` and `status`, git's config files read-only and, with `--allow-unix-sockets`, "
            "pathname unix sockets are not); elsewhere the command runs without it and one line says so; the other "
            "places that run approved test commands have no box.")


def read(path):
    """Return a file's text with line breaks inside a paragraph joined."""
    with open(path, encoding="utf-8") as handle:
        return re.sub(r"\s*\n\s*", " ", handle.read())


def proposing_sentences(text):
    """Return the sentences of the retro skill that tell the reader to propose or call something a candidate."""
    return [s for s in re.split(r"(?<=[.:;]) ", text) if re.search(r"\b[Pp]ropos(?:e|es|al|als)\b|\bcandidate\b", s)]


class RetroSkill(unittest.TestCase):
    """skills/retro/SKILL.md."""

    def setUp(self):
        self.text = read(RETRO)

    def test_it_runs_the_counting_script_and_the_trace_script(self):
        self.assertIn("retro_counts.py", self.text)
        self.assertIn("run_trace.py", self.text)
        self.assertRegex(self.text, r"run_trace\.py\"? summary --(?:item|session)")

    def test_every_proposal_comes_from_a_printed_row(self):
        body = self.text.split("---", 2)[2]
        before, rule, _ = body.partition("Propose a change only from a row")
        self.assertTrue(rule)
        self.assertEqual(proposing_sentences(before), [])
        self.assertIn("no row", self.text)
        self.assertIn("name the row and its run ids", self.text)

    def test_the_unconditional_proposal_line_is_gone(self):
        self.assertNotIn("Propose edits to the plugin as a list", self.text)

    def test_a_proposal_before_the_row_rule_would_be_caught(self):
        self.assertTrue(proposing_sentences("Propose edits to the plugin as a list. Then only from a row."))

    def test_the_ledger_is_added_to_by_the_script_and_decided_by_a_person(self):
        for part in ("--ledger", "proposed", "applied", "rejected", "a person"):
            self.assertIn(part, self.text)
        self.assertRegex(self.text, r"you never write (?:either|`applied`)")

    def test_a_new_refusal_must_name_the_wrong_action_and_a_correct_near_miss(self):
        self.assertIn("gate-layers.md", self.text)
        for part in ("wrong action", "near-identical correct", "not ready"):
            self.assertIn(part, self.text)

    def test_the_one_run_mode_stays_and_names_the_ten_line_limit(self):
        self.assertIn("retro --run", self.text)
        self.assertIn("ten lines", self.text)


class GateLayers(unittest.TestCase):
    """skills/rules/gate-layers.md."""

    def setUp(self):
        self.text = read(GATE_LAYERS)

    def test_the_verify_box_sentence_is_in_it_once(self):
        self.assertEqual(self.text.count(SENTENCE), 1)

    def test_it_states_the_bar_for_a_new_refusal(self):
        section = self.text.split("## The bar for a new refusal", 1)
        self.assertEqual(len(section), 2)
        for part in ("wrong action", "near-identical correct", "tests/gate_differential", "not ready"):
            self.assertIn(part, section[1])


class Readme(unittest.TestCase):
    """The Check scripts table of the plugin README."""

    def test_run_trace_and_retro_counts_have_a_row_that_names_the_retro_skill(self):
        text = read(README)
        for script in ("run_trace.py", "retro_counts.py"):
            row = re.search(r"\| `%s` \|[^|]+\| ([^|]+)\|" % re.escape(script), text)
            self.assertIsNotNone(row, script)
            self.assertIn("retro", row.group(1))


if __name__ == "__main__":
    unittest.main()
