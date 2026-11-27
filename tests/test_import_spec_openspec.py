"""Tests for import_spec.py on an OpenSpec change folder."""
import os
import shutil
import unittest

from helpers import write
from import_spec_helpers import Case, FIXTURES, SAMPLES, findings, fill_in, read

import check_backlog  # noqa: E402


class OpenSpec(Case):
    """An OpenSpec change folder: proposal, design decisions, task groups and delta specs."""

    def test_task_groups_become_items_traced_to_the_requirements_they_name(self):
        _, _, _, out = self.importing("openspec")
        items = check_backlog.parse_items(read(out, "backlog.md"))
        self.assertEqual([title for _, title, _, _ in items], ["Settings", "Alert sender"])
        self.assertEqual([fields["Goals"] for _, _, fields, _ in items], ["G1", "G1, G2"])
        self.assertEqual(items[1][3], ["Hold an alert when the current time is inside the person's quiet hours",
                                       "Send held alerts when the quiet hours end"])

    def test_scope_design_and_requirements_fill_the_brief_and_decisions(self):
        _, _, _, out = self.importing("openspec")
        brief, decisions = read(out, "brief.md"), read(out, "decisions.md")
        self.assertIn("- Different hours for different alert types", brief)
        self.assertNotIn("- A quiet hours setting for each person", brief.split("## Milestones")[0])
        self.assertIn("| G1 | notifications: Quiet hours setting - The system SHALL let a person choose", brief)
        self.assertIn("| D1 | Keep times in UTC |", decisions)

    def test_a_removed_requirement_is_a_question_and_never_an_item_or_a_goal(self):
        _, _, _, out = self.importing("openspec")
        brief = read(out, "brief.md")
        self.assertIn("requirement 'Always send at once' is removed", brief)
        self.assertNotIn("| G3 |", brief)

    def test_without_tasks_each_requirement_is_an_item_with_its_scenarios_as_must_lines(self):
        source = os.path.join(self.tmp, "notasks")
        shutil.copytree(os.path.join(FIXTURES, SAMPLES["openspec"]), source)
        os.remove(os.path.join(source, "tasks.md"))
        _, _, _, out = self.importing("openspec", source=source)
        items = check_backlog.parse_items(read(out, "backlog.md"))
        self.assertEqual([title for _, title, _, _ in items], ["Quiet hours setting", "Hold alerts"])
        self.assertEqual(len(items[0][3]), 2)
        self.assertIn("Equal times: GIVEN a signed-in person, WHEN they save the same start and end time", items[0][3][1])

    def test_a_group_over_the_limit_keeps_the_limit_of_must_lines_and_is_refused_by_size(self):
        source = os.path.join(self.tmp, "big")
        shutil.copytree(os.path.join(FIXTURES, SAMPLES["openspec"]), source)
        extra = "".join(f"- [ ] 1.{number} Extra step {number}\n" for number in range(3, 9))
        write(source, "tasks.md", read(source, "tasks.md").replace("\n## 2.", extra + "\n## 2."))
        _, _, _, out = self.importing("openspec", source=source)
        fill_in(out)
        code, found = findings(out)
        self.assertEqual((code, found), (1, ["backlog.md: W001 is about 8 tasks, over the limit of 6"]))
        self.assertIn("has 8 tasks, over the limit of 6: split it", read(out, "brief.md"))


if __name__ == "__main__":
    unittest.main()
