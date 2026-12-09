"""Tests of the text of item mode: how an item run is told to use design.md."""
import os
import unittest

from helpers import SCRIPTS
from test_check_backlog import DESIGN, Folder, edit

PLUGIN = os.path.join(os.path.dirname(SCRIPTS))
TWO_COMPONENTS = edit(DESIGN, "| Phrase box | S1 | empty, filled, wrong |\n",
                      "| Phrase box | S1 | empty, filled, wrong |\n| Help text | S2 | static |\n")


def read(*parts):
    """Return a plugin file's text with its whitespace collapsed."""
    with open(os.path.join(PLUGIN, *parts), encoding="utf-8") as handle:
        return " ".join(handle.read().split())


class ItemModeText(Folder):
    """project-mode.md tells an item run to use the design text, only when there is a design, and parks a clash."""

    def test_every_design_step_is_gated_on_the_design_and_the_item_naming_screens(self):
        modes = read("skills", "rules", "project-mode.md")
        self.assertIn("A screen the item names that `design.md` has no section for parks the item", modes)
        self.assertIn("Design (only when `project/design.md` exists and the item's `Screens:` names screens).", modes)
        self.assertIn("Without a design, or with `Screens: none`, no step of an item run changes", modes)

    def test_each_stage_is_told_what_to_do_with_the_printed_text(self):
        modes = read("skills", "rules", "project-mode.md")
        for text in ("The spec lists each screen under Constraints by its `S` ID", "turns each State and each Control into a "
                     "requirement or cites it", "give the planner and the challenger the text of those sections",
                     "cites its `S` ID and its mock path in its approach", "reads them through the plan and decides "
                     "nothing", "compare with the screen's section", "records each listed state as shown, "
                     "not shown or cannot tell"):
            self.assertIn(text, modes)

    def test_a_clash_with_a_must_line_parks_and_the_run_never_edits_the_design(self):
        modes = read("skills", "rules", "project-mode.md")
        self.assertIn("A design that contradicts a Must line parks the item", modes)
        self.assertIn("never edits `design.md` or a mock", modes)

    def test_the_always_loaded_rules_do_not_mention_the_design(self):
        rules = read("skills", "rules", "SKILL.md")
        for text in ("design.md", "check_backlog.py design", "Screens:"):
            self.assertNotIn(text, rules)


if __name__ == "__main__":
    unittest.main()
