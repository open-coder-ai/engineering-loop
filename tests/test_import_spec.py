"""Tests for import_spec.py: one sample per tool becomes a draft folder that check_backlog.py accepts or refuses by name."""
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

from helpers import SCRIPTS, SYMLINKS, run_script, write
from test_headless_rules import allowed, session_rules

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import import_spec  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "import_spec")
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
CASE = os.path.join(SCRIPTS, "dry_run_cases", "project-three-items", "project-folder", "preflight.md")
SAMPLES = {"speckit": "speckit/001-shared-list", "openspec": "openspec/changes/add-quiet-hours",
           "bmad": "bmad/prd-plant-care"}
# What the unfilled preflight.md and the unset first test command refuse, in the order check_backlog.py reports them.
UNFILLED = [
    "preflight.md: Budget has no positive number of sessions",
    "preflight.md: Budget has no positive number of tokens or none",
    "preflight.md: Budget has no positive number of hours or none",
    "preflight.md: Budget has no positive whole number of agent runs per item",
    "preflight.md: Per session has no positive whole number of turns or none",
    "preflight.md: Per session has no positive number of usd or none",
    "preflight.md: Time limit per item has no positive number of hours",
]
NO_TESTS = ("backlog.md: the repo has no working test command, so the first item must be a 'skeleton' item with "
            "'After: none'")
RULE_FINDINGS = [f"rules.md: P{number} names 'to fill in', which is not an enforcement "
                 "(test, guardrail, sensitive path, check pack, gate)" for number in (1, 2)]


def findings(folder):
    """Return the findings check_backlog.py gives a folder."""
    code, out, _ = run_script("check_backlog.py", "check", folder)
    return code, [line[2:] for line in out.splitlines() if line.startswith("- ")]


def read(folder, name):
    """Return one file of a folder."""
    with open(os.path.join(folder, name), encoding="utf-8") as handle:
        return handle.read()


def fill_in(folder, rules=False):
    """Fill in preflight.md from the built-in project case, as a person would; optionally also each rule's enforcement."""
    branch = re.search(r"Project branch: (\S+)", read(folder, "preflight.md")).group(1)
    with open(CASE, encoding="utf-8") as handle:
        write(folder, "preflight.md", handle.read().replace("project/tally", branch))
    if rules:
        write(folder, "rules.md", read(folder, "rules.md").replace("to fill in | to fill in | to fill in", "gate | none | none"))


class Case(unittest.TestCase):
    """A scratch folder for each test."""

    def setUp(self):
        """Make the scratch folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = os.path.realpath(folder.name)

    def importing(self, kind, *extra, source=None):
        """Import one sample into a fresh folder and return (exit code, stdout, stderr, folder)."""
        self.count = getattr(self, "count", 0) + 1
        out = os.path.join(self.tmp, f"{kind}-out-{self.count}")
        code, text, error = run_script("import_spec.py", source or os.path.join(FIXTURES, SAMPLES[kind]), "--out", out, *extra)
        return code, text, error, out


class EverySample(Case):
    """Each tool's sample gives six files, no approval, and a folder the check judges by name."""

    def test_each_sample_writes_the_six_files_and_never_an_approval(self):
        for kind in SAMPLES:
            with self.subTest(kind):
                code, text, _, out = self.importing(kind)
                self.assertEqual(code, 0, text)
                self.assertEqual(sorted(os.listdir(out)), sorted(check_backlog.FILES))
                self.assertIn("Nothing is approved", text)

    def test_no_template_token_is_left_in_any_file(self):
        for kind in SAMPLES:
            _, _, _, out = self.importing(kind)
            for name in check_backlog.FILES:
                self.assertEqual(re.findall(r"__[A-Z_]+__", read(out, name)), [], (kind, name))

    def test_the_unfilled_draft_is_refused_with_the_findings_the_markers_cause_and_no_other(self):
        expected = {"speckit": UNFILLED + [NO_TESTS], "openspec": UNFILLED + [NO_TESTS],
                    "bmad": UNFILLED + RULE_FINDINGS + [NO_TESTS]}
        for kind, wanted in expected.items():
            with self.subTest(kind):
                _, _, _, out = self.importing(kind)
                code, found = findings(out)
                self.assertEqual((code, found), (1, wanted))

    def test_the_draft_is_accepted_once_the_person_fills_in_preflight_and_each_rule(self):
        for kind in SAMPLES:
            with self.subTest(kind):
                _, _, _, out = self.importing(kind)
                fill_in(out, rules=True)
                code, found = findings(out)
                self.assertEqual((code, found), (0, []))

    def test_every_gap_is_an_open_question_in_the_brief(self):
        _, _, _, out = self.importing("speckit")
        brief = read(out, "brief.md")
        asked = brief.split("## Open questions", 1)[1]
        for gap in ("sign-in method not stated", "Performance Goals is not set", "Scale/Scope is not set",
                    "no standing rule was imported"):
            self.assertIn(gap, asked)
        self.assertIn("preflight.md, human-checks.md and the paths in rules.md hold only [to fill in] markers", asked)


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


class Refusals(Case):
    """The importer never writes an approval, never writes over one, and never writes over a draft."""

    def test_an_out_folder_that_holds_an_approval_is_refused_and_left_as_it_was(self):
        for place in ("approval.json", os.path.join("project", "approval.json")):
            with self.subTest(place):
                out = os.path.join(self.tmp, "approved-" + place.replace(os.sep, "-"))
                write(out, place, json.dumps({"approved_by": "a person"}))
                before = sorted(os.listdir(out))
                code, _, error = run_script("import_spec.py", os.path.join(FIXTURES, SAMPLES["speckit"]), "--out", out)
                self.assertEqual(code, 2)
                self.assertIn("already holds approval.json", error)
                self.assertEqual(sorted(os.listdir(out)), before)

    def test_an_out_folder_that_already_holds_a_project_file_is_refused_and_not_changed(self):
        out = os.path.join(self.tmp, "held")
        write(out, "brief.md", "# a person's own brief\n")
        code, _, error = run_script("import_spec.py", os.path.join(FIXTURES, SAMPLES["speckit"]), "--out", out)
        self.assertEqual(code, 2)
        self.assertIn("already holds brief.md", error)
        self.assertEqual(read(out, "brief.md"), "# a person's own brief\n")
        self.assertEqual(os.listdir(out), ["brief.md"])

    def test_a_missing_source_and_a_folder_of_the_wrong_tool_are_refused(self):
        out = os.path.join(self.tmp, "o")
        self.assertEqual(run_script("import_spec.py", os.path.join(self.tmp, "nope"), "--out", out)[0], 2)
        code, _, error = run_script("import_spec.py", os.path.join(FIXTURES, SAMPLES["bmad"]), "--out", out,
                                    "--format", "speckit")
        self.assertEqual(code, 2)
        self.assertIn("spec.md is missing", error)
        self.assertFalse(os.path.exists(out))

    @SYMLINKS
    def test_a_symbolic_link_for_a_spec_file_is_refused(self):
        source = os.path.join(self.tmp, "linked")
        os.makedirs(source)
        real = write(self.tmp, "real.md", read(os.path.join(FIXTURES, SAMPLES["speckit"]), "spec.md"))
        os.symlink(real, os.path.join(source, "spec.md"))
        code, _, error, out = self.importing("speckit", source=source)
        self.assertEqual(code, 2)
        self.assertIn("is a symbolic link", error)
        self.assertFalse(os.path.exists(out))


class Detection(unittest.TestCase):
    """The tool is told from the files unless --format says."""

    def test_each_sample_is_told_apart(self):
        found = {kind: import_spec.detect(os.path.join(FIXTURES, path)) for kind, path in SAMPLES.items()}
        self.assertEqual(found, {kind: kind for kind in SAMPLES})

    def test_the_slug_is_a_branch_the_loop_accepts(self):
        for name in ("Shared shopping list", "  Ünïcode!! & more ", "***", "A" * 5):
            self.assertRegex(f"project/{import_spec.slug(name)}", r"^project/[a-z0-9]+(-[a-z0-9]+)*$")


class Classification(unittest.TestCase):
    """The importer is run by a person, in their own terminal: no item session may run it, and the project skill names it."""

    def test_the_driver_adds_no_rule_for_it_whatever_path_an_item_session_writes(self):
        rules = session_rules()
        for base in (f"{PLUGIN}/skills/run/../../scripts", f"{PLUGIN}/scripts"):
            for quote in ('"', ""):
                command = f"python {quote}{base}/import_spec.py{quote} spec --out out"
                self.assertFalse(allowed(command, rules), command)

    def test_it_is_not_in_the_scripts_headless_json_lets_an_item_session_run(self):
        with open(os.path.join(SCRIPTS, "headless.json"), encoding="utf-8") as handle:
            self.assertNotIn("import_spec", json.load(handle)["claude"]["scripts"])

    def test_the_project_skill_names_it_as_a_way_to_start_intake_and_leaves_review_to_the_person(self):
        with open(os.path.join(PLUGIN, "skills", "project", "SKILL.md"), encoding="utf-8") as handle:
            text = " ".join(handle.read().split())
        self.assertIn("scripts/import_spec.py", text)
        for name in ("Spec Kit", "OpenSpec", "BMAD"):
            self.assertIn(name, text)
        self.assertIn("never writes `approval.json`", text)

    def test_no_item_skill_names_it(self):
        for stage in ("run", "rules", "spec", "plan", "build", "verify", "ship"):
            folder = os.path.join(PLUGIN, "skills", stage)
            for root, _, names in os.walk(folder):
                for name in names:
                    with open(os.path.join(root, name), encoding="utf-8") as handle:
                        self.assertNotIn("import_spec", handle.read(), os.path.join(root, name))


if __name__ == "__main__":
    unittest.main()
