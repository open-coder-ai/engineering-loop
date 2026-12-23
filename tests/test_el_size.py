"""EL-SIZE: IDs-only plan and verify tables, the plan format template, the Size line checked against the counts,
and the size class that sets the review rounds and never removes a safety check."""
import os
import sys
import tempfile
import unittest

from helpers import SCRIPTS, review_plan, run_script, skill_text, write

sys.path.insert(0, SCRIPTS)
import check_size

PLUGIN = os.path.dirname(SCRIPTS)
SKILLS = os.path.join(PLUGIN, "skills")


def text(*parts):
    """Return the text of a file under the plugin's skills folder."""
    with open(os.path.join(SKILLS, *parts), encoding="utf-8") as handle:
        return handle.read()


def spec(count, size):
    """Return a spec with this many requirements and this Size line."""
    rows = "\n".join(f"| R{n} | When thing {n} happens, the system answers within {n} seconds | unit |"
                     for n in range(1, count + 1))
    return f"# Spec 001: Export\n\n## Requirements\n| ID | Requirement | Test |\n| --- | --- | --- |\n{rows}\n\n## Size\n{size}\n"


def plan(tasks, count=2):
    """Return a plan that covers R1..Rcount by ID with this many tasks."""
    rows = "\n".join(f"| R{n} | src/export.py | unit: case {n} |" for n in range(1, count + 1))
    body = "\n".join(
        f"### T{n:02d}: part {n}\n- Requirements: R1-R{count} · Approach sections: none · After: none\n"
        f"- Test files: tests/test_{n}.py · Interfaces: none\n"
        f"- Sizing: files [2: src/a{n}.py, tests/test_{n}.py] · module [src] · public interface [no] · "
        "data or migration [no] · config or CI [no] → [small]\n- Risk: normal · Checks: none\n"
        for n in range(1, tasks + 1))
    return f"# Plan 001\n\n## Requirement coverage\n| ID | Where | Tests |\n| --- | --- | --- |\n{rows}\n\n## Tasks\n{body}"


class Classes(unittest.TestCase):
    """The class comes from the requirement and task counts, never from the writer's say-so."""

    def test_the_limits_of_each_class(self):
        cases = ((1, 1, "small"), (3, 1, "small"), (4, 1, "normal"), (3, 2, "normal"), (20, 8, "normal"),
                 (21, 8, "large"), (20, 9, "large"), (22, 5, "large"))
        for requirements, tasks, expected in cases:
            self.assertEqual(check_size.class_of(requirements, tasks), expected, (requirements, tasks))

    def test_the_size_line_is_read_in_every_form_the_spec_stage_allows(self):
        cases = {"small · 1 task · tiny": ("small", 1, 1), "[normal] · [4] tasks · why": ("normal", 4, 4),
                 "normal · two tasks": ("normal", 2, 2), "large · 5-6 tasks · big": ("large", 5, 6),
                 "normal · five or six tasks · the trial's line": ("normal", 5, 6),
                 "quick · 1 task · the word before the classes": ("small", 1, 1)}
        for line, expected in cases.items():
            self.assertEqual(check_size.parse_size(line), expected, line)

    def test_number_words_past_twelve_and_an_em_dash_range_are_read(self):
        """C-6: 'thirteen tasks' read as no count, and '5\u20146 tasks' read as 6."""
        cases = {"large \u00b7 thirteen tasks \u00b7 big": ("large", 13, 13),
                 "large \u00b7 twenty tasks \u00b7 big": ("large", 20, 20),
                 "large \u00b7 fourteen to sixteen tasks \u00b7 big": ("large", 14, 16),
                 "large \u00b7 5\u20146 tasks \u00b7 big": ("large", 5, 6),
                 "large \u00b7 5\u20136 tasks \u00b7 big": ("large", 5, 6),
                 "large \u00b7 5-6 tasks \u00b7 big": ("large", 5, 6)}
        for line, expected in cases.items():
            self.assertEqual(check_size.parse_size(line), expected, line)

    def test_a_hyphenated_number_word_is_one_number_not_a_range(self):
        """The review of C-6: 'twenty-one tasks' was read as the range twenty to one and refused."""
        cases = {"large \u00b7 twenty-one tasks \u00b7 big": ("large", 21, 21),
                 "large \u00b7 Thirty-five tasks \u00b7 big": ("large", 35, 35),
                 "large \u00b7 twenty-one to twenty-five tasks \u00b7 big": ("large", 21, 25),
                 "large \u00b7 21-25 tasks \u00b7 big": ("large", 21, 25),
                 "large \u00b7 five-six tasks \u00b7 big": ("large", 5, 6)}
        for line, expected in cases.items():
            self.assertEqual(check_size.parse_size(line), expected, line)

    def test_a_number_that_is_still_no_number_or_a_backwards_em_dash_range_is_refused(self):
        for line in ("large \u00b7 twentyish tasks \u00b7 big", "large \u00b7 6\u20145 tasks \u00b7 big",
                     "large \u00b7 many tasks \u00b7 big"):
            self.assertIn("names no task count", check_size.parse_size(line), line)

    def test_a_size_line_with_no_class_or_no_task_count_is_refused_with_what_to_write(self):
        self.assertIn("write small, normal or large", check_size.parse_size("medium · 3 tasks"))
        for line in ("normal · one line on why", "normal", "normal · 0 tasks", "normal · 6-4 tasks"):
            self.assertIn("names no task count", check_size.parse_size(line), line)

    def test_findings_on_a_size_line_that_cannot_be_read_returns_the_same_four_values(self):
        """Review C-S, S-T1: a 2-tuple on this path crashed the caller's unpacking with a ValueError."""
        for line in ("medium · 3 tasks · x", "normal · one line on why"):
            found, name, requirements, tasks = check_size.findings(spec(2, line))
            self.assertEqual((len(found), name, requirements, tasks), (1, None, 0, 0), line)


class Findings(unittest.TestCase):
    """The Size line against the spec's requirements and the plan's tasks."""

    def test_the_trials_mismatch_is_caught_five_or_six_tasks_and_a_plan_of_four(self):
        found, _, _, tasks = check_size.findings(spec(16, "normal · five or six tasks · three modules"), plan(4))
        self.assertEqual(tasks, 4)
        self.assertEqual(len(found), 1)
        self.assertIn("plan.md has 4 task(s) but the spec's Size line says 5-6", found[0])

    def test_a_plan_inside_the_stated_range_passes(self):
        for tasks in (5, 6):
            found, name, requirements, counted = check_size.findings(spec(16, "normal · 5-6 tasks · x"), plan(tasks))
            self.assertEqual((found, name, requirements, counted), ([], "normal", 16, tasks))

    def test_a_class_the_counts_do_not_make_is_refused_both_ways(self):
        understated, _, _, _ = check_size.findings(spec(22, "normal · 5 tasks · x"))
        self.assertIn("says normal, but 22 requirement(s) and 5 task(s) make it large", understated[0])
        overstated, _, _, _ = check_size.findings(spec(2, "large · 1 task · x"))
        self.assertIn("says large, but 2 requirement(s) and 1 task(s) make it small", overstated[0])

    def test_the_plans_real_task_count_decides_the_class_after_planning(self):
        found, _, _, _ = check_size.findings(spec(3, "small · 1-2 tasks · x"), plan(2, count=3))
        self.assertEqual(len(found), 1)
        self.assertIn("says small, but 3 requirement(s) and 2 task(s) make it normal", found[0])

    def test_a_spec_with_no_size_line_is_refused_at_the_spec_stage(self):
        found, name, _, _ = check_size.findings("# Spec\n\n## Requirements\n| ID | R | T |\n| --- | --- | --- |\n"
                                                "| R1 | x | unit |\n")
        self.assertIn("spec.md has no Size line", found[0])
        self.assertIsNone(name)


class Script(unittest.TestCase):
    """check_size.py and the plan-stage coverage check it runs inside."""

    def folder(self, spec_text, plan_text=None):
        """Return a spec folder holding the given files."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "spec.md", spec_text)
        if plan_text is not None:
            write(folder.name, "plan.md", plan_text)
        return folder.name

    def test_the_spec_stage_prints_the_class_and_what_it_decides(self):
        code, out, _ = run_script("check_size.py", self.folder(spec(16, "normal · 4 tasks · x")), "--stage", "spec")
        self.assertEqual(code, 0, out)
        self.assertIn("size: pass (normal: 16 requirement(s), 4 task(s))", out)
        self.assertIn("spec critic: up to 2 fix round(s), then stop; a round with no blocking finding ends the review",
                      out)
        self.assertIn("plan challenger: up to 2 fix round(s); a round with no blocking finding ends it", out)
        self.assertIn("never skipped by size: tests first, red records, the security review, the plan reviewer, "
                      "the verifier", out)

    def test_check_coverage_runs_the_spec_stage_size_check_item_sessions_can_use(self):
        good = self.folder(spec(16, "normal · 4 tasks · x"))
        code, out, _ = run_script("check_coverage.py", good, "--stage", "spec", cwd=good)
        self.assertEqual(code, 0, out)
        self.assertIn("size: pass (normal: 16 requirement(s), 4 task(s))", out)
        bad = self.folder(spec(22, "normal · 4 tasks · x"))
        code, out, _ = run_script("check_coverage.py", bad, "--stage", "spec", cwd=bad)
        self.assertEqual(code, 1)
        self.assertIn("says normal, but 22 requirement(s) and 4 task(s) make it large", out)

    def test_the_small_class_gets_one_fix_round_and_skips_only_the_challenger_for_a_small_task(self):
        code, out, _ = run_script("check_size.py", self.folder(spec(2, "small · 1 task · x"), plan(1)))
        self.assertEqual(code, 0, out)
        self.assertIn("spec critic: up to 1 fix round(s)", out)
        self.assertIn("plan challenger: skipped (small class, one small task)", out)
        full = plan(1).replace("→ [small]", "→ [full]")
        out = run_script("check_size.py", self.folder(spec(2, "small · 1 task · x"), full))[1]
        self.assertIn("plan challenger: up to 1 fix round(s)", out)
        high = plan(1).replace("Risk: normal", "Risk: high")
        out = run_script("check_size.py", self.folder(spec(2, "small · 1 task · x"), high))[1]
        self.assertIn("plan challenger: up to 1 fix round(s)", out)

    def test_a_size_line_it_cannot_read_exits_1_with_what_to_write_and_no_traceback(self):
        for stage in ("spec", "plan"):
            for size in ("medium · 3 tasks · x", "normal · why only"):
                code, out, err = run_script("check_size.py", self.folder(spec(2, size), plan(2)), "--stage", stage)
                self.assertEqual(code, 1, out + err)
                self.assertNotIn("Traceback", out + err)
                self.assertIn("size: fail (1 finding(s))", out)

    def test_a_mismatch_exits_1_and_says_what_to_change(self):
        code, out, _ = run_script("check_size.py", self.folder(spec(16, "normal · 5-6 tasks · x"), plan(4)))
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("size: fail (1 finding(s))"), out)
        self.assertIn("change the Size line (spec.md then changes, as the rules say) or the plan", out)

    def test_the_plan_stage_coverage_check_refuses_the_mismatch_and_passes_the_match(self):
        bad = self.folder(spec(2, "normal · 5 tasks · x"), plan(4))
        code, out, _ = run_script("check_coverage.py", bad, "--stage", "plan", cwd=bad)
        self.assertEqual(code, 1)
        self.assertIn("plan.md has 4 task(s) but the spec's Size line says 5", out)

    def test_a_spec_with_no_size_section_is_reported_not_checked_at_the_plan_stage(self):
        old = self.folder(spec(2, "x").replace("\n## Size\nx\n", ""), plan(1))
        review_plan(old)
        code, out, _ = run_script("check_coverage.py", old, "--stage", "plan", cwd=old)
        self.assertEqual(code, 0, out)
        self.assertIn("size: not checked (spec.md has no Size section)", out)
        ok = self.folder(spec(2, "small · 1 task · x"), plan(1))
        review_plan(ok)
        out = run_script("check_coverage.py", ok, "--stage", "plan", cwd=ok)[1]
        self.assertIn("size: pass (small)", out)
        self.assertIn("plan challenger: skipped (small class, one small task)", out)


class Wording(unittest.TestCase):
    """The plan and verify tables name requirements by ID and refuse a copy of the spec's wording."""

    def test_a_plan_that_copies_the_wording_is_refused_and_an_ids_only_plan_is_not(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "spec.md", spec(2, "small · 1 task · x").replace("small · 1 task", "normal · 1 task"))
        copied = plan(1).replace("| R1 | src/export.py |", "| R1 | When thing 1 happens, the system answers within 1 seconds |")
        write(folder.name, "plan.md", copied)
        out = run_script("check_coverage.py", folder.name, "--stage", "plan", cwd=folder.name)[1]
        self.assertIn("plan.md: R1 copies the spec's wording; name a requirement by its ID only", out)
        write(folder.name, "plan.md", plan(1))
        out = run_script("check_coverage.py", folder.name, "--stage", "plan", cwd=folder.name)[1]
        self.assertNotIn("copies the spec's wording", out)


class SkillText(unittest.TestCase):
    """The skills, templates and agents hold the rules in place."""

    def test_the_plan_template_is_the_format_and_the_planner_is_told_to_read_it_not_the_scripts(self):
        template = text("rules", "templates", "plan.md")
        self.assertIn("this is the whole contract, so never read scripts/*.py", template)
        self.assertIn("| ID | Where (files / modules) | Tests to write (kind: case) |", template)
        self.assertNotIn("exact wording from the spec", template)
        self.assertLess(len(template.encode()), 4096)
        planner = text("plan", "agents", "planner-agent.md")
        self.assertIn("read it, never the scripts' source", planner)
        self.assertIn("Copy a requirement's wording into the plan", planner)
        self.assertIn("never `scripts/*.py`", text("plan", "SKILL.md"))

    def test_plan_and_verify_name_requirements_by_id(self):
        self.assertIn("requirement IDs only, never their wording", text("plan", "SKILL.md"))
        self.assertIn("a copy is refused", text("plan", "agents", "planner-agent.md"))
        self.assertIn("by ID only, and no ID the spec does not have", text("plan", "agents", "plan-reviewer-agent.md"))
        self.assertIn("`-` in the wording column", text("verify", "agents", "verifier-agent.md"))
        self.assertIn("`-` in its wording column", skill_text("verify"))
        self.assertIn("write `-` in the second column", text("rules", "templates", "verify.md"))

    def test_no_critic_or_challenger_round_follows_a_round_with_no_blocking_finding(self):
        self.assertIn("A round with no blocking finding is the last: start no further critic round",
                      text("spec", "SKILL.md"))
        self.assertIn("A round with no blocking finding is the last: start no further challenger round",
                      text("plan", "SKILL.md"))
        self.assertIn("a round with no blocking finding is the last critic or challenger round",
                      text("rules", "references", "fix-rounds.md"))

    def test_the_size_class_never_removes_a_safety_check(self):
        rules = text("rules", "references", "agent-runs.md")
        self.assertIn("it never skips the tests-first rule, red records, the security review when the plan or the diff "
                      "names it, the plan reviewer or the verifier", rules)
        self.assertIn("The class never skips the critic, the plan reviewer, the tests-first rule or the verifier",
                      text("spec", "SKILL.md"))
        self.assertIn("it prints what the size class decides", text("plan", "SKILL.md"))
        self.assertIn("check_coverage.py\" [spec-folder] --stage spec", text("spec", "SKILL.md"))
        self.assertIn("never skipped by size", "\n".join(check_size.report("small")))


if __name__ == "__main__":
    unittest.main()
