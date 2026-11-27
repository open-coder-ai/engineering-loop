"""Tests for import_spec.py on a BMAD PRD and its architecture file."""
import os
import unittest

from helpers import write
from import_spec_helpers import Case, FIXTURES, SAMPLES, read

import check_backlog  # noqa: E402


class Bmad(Case):
    """A BMAD PRD with its architecture file: OKRs, invariants, the epic map and the architecture decisions."""

    def test_okrs_are_goals_invariants_rules_and_each_epic_an_item_naming_its_okrs(self):
        _, _, _, out = self.importing("bmad")
        items = check_backlog.parse_items(read(out, "backlog.md"))
        self.assertEqual([(token, title) for token, title, _, _ in items], [("W001", "Plant list"), ("W002", "Reminders")])
        self.assertEqual([fields["Goals"] for _, _, fields, _ in items], ["G1", "G2"])
        self.assertEqual([fields["Rules"] for _, _, fields, _ in items], ["P1, P2", "P1, P2"])
        self.assertIn("| P2 | INV-2: no reminder is sent between 22:00 and 07:00 | to fill in |", read(out, "rules.md"))

    def test_the_architecture_file_beside_the_prd_gives_the_decisions_with_their_reasons(self):
        _, _, _, out = self.importing("bmad")
        decisions = read(out, "decisions.md")
        self.assertIn("| D1 | One web service with a scheduled job | to fill in | Reminders come from a job inside", decisions)
        self.assertIn("| D2 | Times kept in UTC | to fill in | People travel; the server has one clock. |", decisions)
        self.assertIn("architecture file arch-spine.md", read(out, "brief.md"))

    def test_assumptions_open_questions_and_deferred_decisions_are_asked_not_decided(self):
        _, _, _, out = self.importing("bmad")
        asked = read(out, "brief.md").split("## Open questions", 1)[1]
        self.assertIn("assumption to confirm: OKR-2: reminders arrive on the day a plant needs water", asked)
        self.assertIn("open question: Which channel carries a reminder, push or email (OQ-1)", asked)
        self.assertIn("each item's size is its number of Must lines, not an estimate", asked)

    def test_users_and_non_goals_come_from_the_prd(self):
        _, _, _, out = self.importing("bmad")
        brief = read(out, "brief.md")
        self.assertIn("| Plant owner | adds plants and gets a reminder when one needs water |", brief)
        self.assertIn("- Plant disease identification", brief)
        self.assertNotIn("- plants, reminders", brief)

    def test_a_prd_file_alone_and_an_architecture_flag_work(self):
        prd = os.path.join(FIXTURES, SAMPLES["bmad"], "prd-plant-care.md")
        arch = os.path.join(FIXTURES, SAMPLES["bmad"], "arch-spine.md")
        code, _, _, out = self.importing("bmad", source=prd)
        self.assertEqual(code, 0)
        self.assertIn("no architecture file was given", read(out, "brief.md"))
        _, _, _, out = self.importing("bmad", "--architecture", arch, source=prd)
        self.assertIn("| D2 | Times kept in UTC |", read(out, "decisions.md"))

    def test_a_folder_with_no_prd_file_is_refused(self):
        source = os.path.join(self.tmp, "none")
        write(source, "notes.md", "# Notes\n")
        code, _, error, out = self.importing("bmad", source=source)
        self.assertEqual(code, 2)
        self.assertIn("holds no PRD file", error)
        self.assertFalse(os.path.exists(out))


if __name__ == "__main__":
    unittest.main()
