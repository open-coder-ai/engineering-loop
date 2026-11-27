"""Tests for `check_backlog.py design`: what an item is handed from design.md, and how item mode says to use it."""
import os
import re
import unittest

from helpers import SCRIPTS, run_script, write
from test_check_backlog import DESIGN, MOCK, PERSON, UI_BACKLOG, Folder, edit

PLUGIN = os.path.join(os.path.dirname(SCRIPTS))
TWO_COMPONENTS = edit(DESIGN, "| Phrase box | S1 | empty, filled, wrong |\n",
                      "| Phrase box | S1 | empty, filled, wrong |\n| Help text | S2 | static |\n")


def read(*parts):
    """Return a plugin file's text with its whitespace collapsed."""
    with open(os.path.join(PLUGIN, *parts), encoding="utf-8") as handle:
        return " ".join(handle.read().split())


def snapshot(folder):
    """Return {relative path: bytes} for every file under the folder."""
    found = {}
    for root, _, names in os.walk(folder):
        for name in names:
            with open(os.path.join(root, name), "rb") as handle:
                found[os.path.relpath(os.path.join(root, name), folder)] = handle.read()
    return found


class DesignHandedOver(Folder):
    """The read-only subcommand prints the section, not the file."""

    def designed(self, **changes):
        """Build a folder with a design and its mock, with changes; return the project folder."""
        folder = self.build(**{"design_md": TWO_COMPONENTS, "backlog_md": UI_BACKLOG, **changes})
        write(folder, "design/S1-keys.html", MOCK)
        return folder

    def hand(self, folder, item):
        """Run `design` for an item and return (exit code, stdout, stderr)."""
        return run_script("check_backlog.py", "design", folder, "--item", item, env=PERSON)

    def test_an_item_gets_its_screen_the_visual_language_its_components_and_its_mock_path(self):
        code, out, err = self.hand(self.designed(), "W002")
        self.assertEqual((code, err), (0, ""))
        for text in ("## S1: Keys", "### Controls", "| Lock | locks the key |", "Heading, then the phrase box",
                     "## Visual language", "- Colour: ink #111111, paper #ffffff", "| Phrase box | S1 |",
                     "- S1: design/S1-keys.html"):
            self.assertIn(text, out)

    def test_nothing_of_another_screen_is_handed_over(self):
        out = self.hand(self.designed(), "W002")[1]
        for text in ("## S2: Help", "One column of text.", "Help text", "## Flows", "Lock a key", "- S2:"):
            self.assertNotIn(text, out)

    def test_an_item_of_the_other_screen_gets_that_one(self):
        out = self.hand(self.designed(), "W001")[1]
        self.assertIn("## S2: Help", out)
        self.assertIn("| Help text | S2 | static |", out)
        self.assertIn("- S2: none", out)
        self.assertNotIn("Phrase box", out)
        self.assertNotIn("## S1: Keys", out)

    def test_an_item_with_two_screens_gets_both_in_the_order_it_names_them(self):
        backlog = edit(UI_BACKLOG, "- Screens: S1\n", "- Screens: S2, S1\n")
        out = self.hand(self.designed(backlog_md=backlog), "W002")[1]
        self.assertLess(out.index("## S2: Help"), out.index("## S1: Keys"))
        self.assertIn("| Phrase box | S1 |", out)
        self.assertIn("| Help text | S2 |", out)

    def test_an_item_with_no_screens_is_handed_nothing_and_it_is_not_a_refusal(self):
        backlog = edit(UI_BACKLOG, "- Screens: S2\n", "- Screens: none\n")
        code, out, _ = self.hand(self.designed(backlog_md=backlog), "W001")
        self.assertEqual(code, 0)
        self.assertIn("names no screens", out)
        self.assertNotIn("## Visual language", out)

    def test_a_folder_with_no_design_md_is_exit_2_and_prints_nothing(self):
        code, out, err = self.hand(self.build(), "W001")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("has no design.md", err)

    def test_an_item_that_is_not_in_the_backlog_is_exit_2(self):
        code, out, err = self.hand(self.designed(), "W009")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("backlog.md has no item W009", err)

    def test_a_screen_the_design_has_no_section_for_is_refused_with_exit_1(self):
        backlog = edit(UI_BACKLOG, "- Screens: S1\n", "- Screens: S9\n")
        code, out, _ = self.hand(self.designed(backlog_md=backlog), "W002")
        self.assertEqual(code, 1)
        self.assertIn("W002 names S9, which design.md has no section for", out)

    def test_a_component_row_of_screen_s10_is_not_handed_to_an_item_of_screen_s1(self):
        text = edit(TWO_COMPONENTS, "| Help text | S2 | static |\n", "| Help text | S2 | static |\n| Wide | S10 | none |\n")
        out = self.hand(self.designed(design_md=text), "W002")[1]
        self.assertIn("| Phrase box | S1 |", out)
        self.assertNotIn("Wide", out)

    def test_a_screen_named_twice_is_printed_once(self):
        backlog = edit(UI_BACKLOG, "- Screens: S1\n", "- Screens: S1, S1\n")
        self.assertEqual(self.hand(self.designed(backlog_md=backlog), "W002")[1].count("## S1: Keys"), 1)

    def test_a_top_level_heading_after_the_last_screen_is_not_printed_with_it(self):
        text = TWO_COMPONENTS.replace("## S2: Help", "## S3: Other").replace("S2", "S3") + "\n# Appendix\nNot a screen.\n"
        out = self.hand(self.designed(design_md=text, backlog_md=UI_BACKLOG.replace("S2", "S3")), "W001")[1]
        self.assertIn("## S3: Other", out)
        self.assertNotIn("Appendix", out)
        self.assertNotIn("Not a screen", out)

    def test_a_file_that_is_not_utf_8_is_a_one_line_error_with_exit_2(self):
        for name in ("design.md", "backlog.md"):
            folder = self.designed()
            with open(os.path.join(folder, name), "ab") as handle:
                handle.write(b"\xff\xfe\x80")
            code, out, err = self.hand(folder, "W002")
            self.assertEqual((code, out), (2, ""), name)
            self.assertEqual(len(err.strip().splitlines()), 1, err)
            self.assertIn("cannot read", err)
            self.assertNotIn("Traceback", err)

    def test_the_item_is_required(self):
        code, _, err = run_script("check_backlog.py", "design", self.designed(), env=PERSON)
        self.assertEqual(code, 2)
        self.assertIn("--item", err)

    def test_the_project_folder_above_project_is_accepted_too(self):
        self.designed()
        self.assertEqual(self.hand(os.path.join(self.root, "demo"), "W002")[0], 0)

    def test_it_writes_nothing(self):
        folder = self.designed()
        before = snapshot(self.root)
        self.hand(folder, "W002")
        self.assertEqual(snapshot(self.root), before)

    def test_a_comment_in_the_design_is_not_handed_over(self):
        text = edit(TWO_COMPONENTS, "Lock one key with a phrase.", "Lock one key.<!-- internal note -->")
        self.assertNotIn("internal note", self.hand(self.designed(design_md=text), "W002")[1])


class ItemModeText(Folder):
    """project-mode.md tells an item run to use the printed text, only when there is a design, and parks a clash."""

    def test_the_command_the_skill_names_runs_on_a_folder_with_a_design_and_hands_over_the_screen(self):
        modes = read("skills", "rules", "project-mode.md")
        named = re.search(r'`python "\$\{CLAUDE_SKILL_DIR\}/\.\./\.\./scripts/check_backlog\.py" (design [^`]*)`', modes)
        self.assertIsNotNone(named)
        folder = self.build(design_md=TWO_COMPONENTS, backlog_md=UI_BACKLOG)
        write(folder, "design/S1-keys.html", MOCK)
        words = named.group(1).replace("[project]/project", folder).replace("[item ID]", "W002").split()
        code, out, _ = run_script("check_backlog.py", *words, env=PERSON)
        self.assertEqual(code, 0, out)
        self.assertIn("## S1: Keys", out)
        self.assertIn("design/S1-keys.html", out)

    def test_every_design_step_is_gated_on_the_design_and_the_item_naming_screens(self):
        modes = read("skills", "rules", "project-mode.md")
        self.assertIn("1 when the item names a screen the design lacks, 2 with no `design.md`, an unreadable file or an "
                      "item not in the backlog", modes)
        self.assertIn("Design (only when `project/design.md` exists and the item's `Screens:` names screens).", modes)
        self.assertIn("Without a design, or with `Screens: none`, no step of an item run changes", modes)

    def test_each_stage_is_told_what_to_do_with_the_printed_text(self):
        modes = read("skills", "rules", "project-mode.md")
        for text in ("The spec lists each screen under Constraints by its `S` ID", "turns each State and each Control into a "
                     "requirement or cites it", "give the planner and the challenger the printed text",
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
