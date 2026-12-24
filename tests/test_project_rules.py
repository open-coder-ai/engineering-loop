"""Tests which sentences project_rules counts: ten of each kind and ten near misses, written without its patterns."""
import json
import os
import sys
import time
import unittest

import helpers  # noqa: F401  (sets the suite's own HOME and git config)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "plugins", "engineering-loop", "scripts"))
import project_rules_match  # noqa: E402
import project_rules_md  # noqa: E402

HELD = {"dist", "docs/api.md", "src/schema.py", "package-lock.json", "generated"}
PATTERNS = project_rules_match.Patterns()
with open(os.path.join(ROOT, "tests", "data", "project_rules_sentences.json"), encoding="utf-8") as handle:
    SENTENCES = json.load(handle)
# sentences that count and are not found: each needs a pattern too vague to be sure of
MISSED = {
    "Always open a pull request to get your work into `main`; never push there yourself.",
    "You must submit a PR for any change to the default branch rather than pushing to it.",
    "Once history is shared, never rewrite it.",
    "Add new commits instead of rewriting ones already published; history must never be rewritten.",
}


def kinds(markdown, default="main"):
    """Return the kinds found in a piece of markdown, with the paths of the fixture held."""
    found = []
    for one in project_rules_md.sentences(markdown):
        hit = project_rules_match.match(PATTERNS, one, default)
        if hit and (hit[0] != "path" or set(hit[1]) & HELD):
            found.append(hit[0])
        elif not hit and set(project_rules_match.note(PATTERNS, one)) & HELD:
            found.append("note")
    return found


class HelperSentences(unittest.TestCase):
    """The blind helper's sentences."""

    def test_each_sentence_that_counts_is_found_but_the_listed_misses(self):
        missed = {text for kind, group in SENTENCES.items() for text in group["yes"] if kind not in kinds(text)}
        self.assertEqual(missed, MISSED)

    def test_no_near_miss_is_counted_as_its_kind_or_as_a_rule(self):
        for kind, group in SENTENCES.items():
            for text in group["no"]:
                with self.subTest(text=text):
                    self.assertEqual([hit for hit in kinds(text) if hit == kind or hit != "note"], [])


class SilentWhenUnsure(unittest.TestCase):
    """The design's silent situations that concern finding."""

    def test_a_quoted_fenced_indented_or_commented_rule_is_not_a_rule(self):
        for text in ("```\nNever push to main.\n```", "> Never push to main.", "Text.\n\n    Never push to main.",
                     "<!-- Never push to main. -->", "~~~text\nNever force-push.", "| Never force-push. |",
                     "They wrote: \"never push to main\"."):
            with self.subTest(text=text):
                self.assertEqual(kinds(text), [])

    def test_an_example_upstream_or_maintainer_section_is_not_read(self):
        for heading in ("Examples", "For maintainers", "Release process", "Contributing upstream", "Features"):
            with self.subTest(heading=heading):
                self.assertEqual(kinds(f"## {heading}\n\n### Git\n\n- Never push to main."), [])
        self.assertEqual(kinds("## Examples\n\ntext\n\n## Git\n\nNever push to main."), ["push"])

    def test_a_conditional_rule_is_not_a_rule(self):
        for text in ("Do not push to main during a release freeze.", "Never push to main. Except for hotfixes.",
                     "When reviewing:\n\n- Never push to main."):
            with self.subTest(text=text):
                self.assertEqual(kinds(text), [])

    def test_a_task_list_item_and_what_hangs_under_it_are_no_rule(self):
        for text in ("- [ ] Never force-push.", "- [x] Never push to main.", "* [X] Never force-push.",
                     "1. [ ] Never force-push.", "- [ ] Before merging\n  - Never force-push.",
                     "- [ ] Checked:\n\n  Never force-push.", "- [x] I did\nNever force-push."):
            with self.subTest(text=text):
                self.assertEqual(kinds(text), [])
        self.assertEqual(kinds("- [ ] Tests pass.\n- Never force-push."), ["force"])
        self.assertEqual(kinds("- [ ] Tests pass.\n\nNever force-push."), ["force"])

    def test_a_lead_in_of_never_turns_its_items_into_rules(self):
        self.assertEqual(kinds("**Never:**\n- Push to `main`.\n- Force-push."), ["push", "force"])
        self.assertEqual(kinds("Bad habits:\n\n- Never push to main."), [])

    def test_another_branch_or_an_unknown_default_is_not_the_push_rule(self):
        self.assertEqual(kinds("Never push to main.", "develop"), [])
        self.assertEqual(kinds("Never push to the default branch.", None), [])

    def test_no_sentence_takes_long_however_it_is_written(self):
        hostile = ["never " * 39, "Do not edit " + "`a`, " * 40, "no force push " * 16, "commits " * 29,
                   "may " * 20 + "push " * 20, "**" * 110, "[" * 230, "`" * 230, "Use only the " + " " * 200]
        started = time.perf_counter()
        for text in hostile:
            for one in project_rules_md.sentences(text * 3):
                project_rules_match.match(PATTERNS, one, "main")
                project_rules_match.note(PATTERNS, one)
                project_rules_match.opposites(PATTERNS, [one], set(PATTERNS.kinds))
        project_rules_md.sentences("<!--" * 60000 + "\n" + "[a](" * 60000 + "\n" + ("x\n" * 60000))
        self.assertLess(time.perf_counter() - started, 3)


if __name__ == "__main__":
    unittest.main()
