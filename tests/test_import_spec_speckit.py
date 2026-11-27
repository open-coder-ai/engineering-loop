"""Tests for import_spec.py on a Spec Kit feature folder."""
import os
import shutil
import unittest

from helpers import write
from import_spec_helpers import Case, FIXTURES, SAMPLES, findings, fill_in, read

import check_backlog  # noqa: E402


class SpecKit(Case):
    """A Spec Kit feature folder: stories, task phases and the technical context."""

    def test_task_phases_become_items_in_order_and_a_story_phase_carries_the_story(self):
        _, _, _, out = self.importing("speckit")
        items = check_backlog.parse_items(read(out, "backlog.md"))
        self.assertEqual([(token, title) for token, title, _, _ in items],
                         [("W001", "Setup"), ("W002", "Foundational"), ("W003", "Keep one list"),
                          ("W004", "Share the list")])
        story = items[2]
        self.assertEqual(story[2]["Size"], "about 3 tasks")
        self.assertEqual(len(story[3]), 3)
        self.assertIn("Given an empty list, When the person adds", story[3][1])
        self.assertEqual([fields["After"] for _, _, fields, _ in items], ["none", "W001", "W002", "W003"])

    def test_the_stories_are_the_goals_and_the_technical_context_the_decisions(self):
        _, _, _, out = self.importing("speckit")
        brief, decisions = read(out, "brief.md"), read(out, "decisions.md")
        self.assertIn("| G1 | Keep one list:", brief)
        self.assertIn("| G2 | Share the list:", brief)
        self.assertIn("| D2 | Primary Dependencies: Flask, SQLAlchemy |", decisions)
        self.assertNotIn("Performance Goals", decisions)
        self.assertIn("## Allowed dependencies\nFlask, SQLAlchemy", decisions)
        self.assertIn("- Phone apps are out of scope for the first version.", brief)
        self.assertNotIn("People have a stable connection", brief.split("## Not doing")[1].split("## Milestones")[0])

    def test_a_story_phase_over_the_size_limit_is_refused_by_name(self):
        source = os.path.join(self.tmp, "big")
        shutil.copytree(os.path.join(FIXTURES, SAMPLES["speckit"]), source)
        extra = "".join(f"- [ ] T{number:03d} [US1] Add step {number}\n" for number in range(20, 25))
        write(source, "tasks.md", read(source, "tasks.md").replace("## Phase 4", extra + "\n## Phase 4"))
        _, _, _, out = self.importing("speckit", source=source)
        fill_in(out)
        code, found = findings(out)
        self.assertEqual((code, found), (1, ["backlog.md: W003 is about 8 tasks, over the limit of 6"]))

    def test_without_tasks_or_plan_each_story_is_an_item_and_both_gaps_are_asked(self):
        source = os.path.join(self.tmp, "bare")
        os.makedirs(source)
        shutil.copy(os.path.join(FIXTURES, SAMPLES["speckit"], "spec.md"), source)
        _, _, _, out = self.importing("speckit", source=source)
        self.assertEqual([title for _, title, _, _ in check_backlog.parse_items(read(out, "backlog.md"))],
                         ["Keep one list", "Share the list"])
        asked = read(out, "brief.md").split("## Open questions", 1)[1]
        self.assertIn("plan.md is missing", asked)
        self.assertIn("tasks.md is missing or lists no task", asked)

    def test_a_pipe_a_separator_and_a_comment_in_the_source_cannot_break_the_folder(self):
        source = os.path.join(self.tmp, "odd")
        shutil.copytree(os.path.join(FIXTURES, SAMPLES["speckit"]), source)
        write(source, "spec.md", read(source, "spec.md").replace(
            "Keep one list (Priority: P1)", "Keep a | list · Goals: G9 <!-- x --> (Priority: P1)"))
        write(source, "tasks.md", read(source, "tasks.md").replace("Keep one list", "Keep a | list"))
        _, _, _, out = self.importing("speckit", source=source)
        fill_in(out)
        self.assertEqual(findings(out), (0, []))
        goals = [fields["Goals"] for _, _, fields, _ in check_backlog.parse_items(read(out, "backlog.md"))]
        self.assertEqual(goals, ["G1", "G1", "G1", "G2"])


if __name__ == "__main__":
    unittest.main()
