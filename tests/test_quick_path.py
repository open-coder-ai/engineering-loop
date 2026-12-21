"""Tests for the quick path's pieces: the critic's seal, the enforced sizing, the new-dependency check, the writer."""
import json
import os
import re
import unittest

from helpers import SCRIPTS, RepoCase, review_plan, run_script, write

SPEC = """# Spec 001: Slug

Read: slug.py

## Requirements
| ID | Requirement | How it is tested |
| --- | --- | --- |
| R1 | When a title has several words, the system joins them with hyphens in lower case | unit |
| R2 | When the title is empty, the system returns an empty slug | unit |

## Not doing
- Unicode folding

## Size
small · 1 task · one function and its tests
"""
SIZING = ("files [2: slug.py, tests/test_slug.py] · module [.] · public interface [no] · data or migration [no] "
          "· config or CI [no] → [small]")
PLAN = """# Plan 001: Slug
<!-- template: rollback-line -->

## How it works today
`slug.py` has the one function.

## Approach
1. Change it.

## Decisions
| # | Decision | Options rejected | Why | Confidence | Architectural impact |
| --- | --- | --- | --- | --- | --- |
| D1 | one function | a class | smaller | high | no |

## Requirement coverage
| ID | Where | Tests to write |
| --- | --- | --- |
| R1 | slug.py | unit: three words |
| R2 | slug.py | unit: empty title |

## Risks and failure cases
- None beyond the tests.

## Guardrail forecast
| Task | What it will meet (policy) | Cleared by | Asked at plan stage |
| --- | --- | --- | --- |
| T01 | none | none | no |

## Tasks
### T01: slugify
- Requirements: R1, R2 · Approach sections: [1] · After: [none]
- Do: change slugify
- Reuse: grep slug; none found
- Smallest: one function
- Done when: python3 -m unittest
- Test files: [tests/test_slug.py] · Interfaces: none
- Sizing: {sizing}
- Risk: normal · Checks: none
- Type: feat
"""


def folder_with(root, spec=SPEC, plan=None, sizing=SIZING):
    """Write spec.md and plan.md under root and return root."""
    write(root, "spec.md", spec)
    write(root, "plan.md", (plan or PLAN).replace("{sizing}", sizing))
    return root


def critic(root, tasks=("T01",), findings=(), verdict="ok"):
    """Write the critic's review the way the agent returns it, and seal it; return the seal's exit code."""
    write(root, ".run/critic-review.json", json.dumps({
        "stage": "quick", "tasks": [{"id": task} for task in tasks],
        "findings": [{"where": "T01", "text": text} for text in findings], "verdict": verdict}))
    return run_script("check_coverage.py", root, "--seal-critic")[0]


class QuickCase(RepoCase):
    """A spec folder in self.folder."""

    def setUp(self):
        """Make the folder."""
        super().setUp()
        self.folder = self.specs_repo()[1]

    def quick(self):
        """Run the quick plan check; return (exit code, output)."""
        code, out, err = run_script("check_coverage.py", self.folder, "--quick")
        return code, out + err


class QuickSeal(QuickCase):
    """The critic's review is sealed to the spec and the plan, and a plan with none, or a stale one, is refused."""

    def test_a_good_pair_with_a_sealed_review_is_accepted(self):
        folder_with(self.folder)
        self.assertEqual(critic(self.folder), 0)
        code, out = self.quick()
        self.assertEqual(code, 0, out)
        self.assertIn("quick path: pass", out)

    def test_the_same_files_pass_the_full_path_with_the_plan_reviewers_seal(self):
        folder_with(self.folder)
        review_plan(self.folder)
        code, out, err = run_script("check_coverage.py", self.folder, "--stage", "plan")
        self.assertEqual(code, 0, out + err)

    def test_a_plan_with_no_review_is_refused(self):
        folder_with(self.folder)
        code, out = self.quick()
        self.assertEqual(code, 1)
        self.assertIn("the critic has not reviewed this spec and plan", out)

    def test_a_review_that_was_never_sealed_is_refused(self):
        folder_with(self.folder)
        write(self.folder, ".run/critic-review.json", json.dumps({"tasks": [{"id": "T01"}], "findings": [],
                                                                    "verdict": "ok"}))
        self.assertIn("the critic has not reviewed", self.quick()[1])

    def test_an_edit_of_plan_md_makes_the_seal_stale(self):
        folder_with(self.folder)
        critic(self.folder)
        write(self.folder, "plan.md", PLAN.replace("{sizing}", SIZING).replace("grep slug", "grep -r slug"))
        code, out = self.quick()
        self.assertEqual(code, 1)
        self.assertIn("the critic has not reviewed", out)

    def test_an_edit_of_spec_md_makes_the_seal_stale(self):
        folder_with(self.folder)
        critic(self.folder)
        write(self.folder, "spec.md", SPEC.replace("Unicode folding", "Unicode folding or transliteration"))
        code, out = self.quick()
        self.assertEqual(code, 1)
        self.assertIn("the critic has not reviewed", out)

    def test_a_sealed_review_with_findings_is_refused_and_ok_cannot_hide_them(self):
        folder_with(self.folder)
        critic(self.folder, findings=["R2 has no failure case"], verdict="gaps")
        code, out = self.quick()
        self.assertEqual(code, 1)
        self.assertIn("R2 has no failure case", out)
        critic(self.folder, findings=["R2 has no failure case"], verdict="ok")
        self.assertIn("says ok but lists findings", self.quick()[1])

    def test_a_review_that_leaves_out_the_task_is_refused(self):
        folder_with(self.folder)
        critic(self.folder, tasks=())
        self.assertIn("does not list task T01", self.quick()[1])

    def test_sealing_something_that_is_not_a_review_seals_nothing(self):
        folder_with(self.folder)
        write(self.folder, ".run/critic-review.json", '{"verdict": "fine"}')
        self.assertEqual(run_script("check_coverage.py", self.folder, "--seal-critic")[0], 2)
        with open(os.path.join(self.folder, ".run", "critic-review.json"), encoding="utf-8") as handle:
            self.assertNotIn("spec_sha256", handle.read())

    def test_the_full_paths_plan_review_is_not_a_critic_review_and_a_critic_review_does_not_pass_the_full_path(self):
        folder_with(self.folder)
        review_plan(self.folder)
        self.assertIn("the critic has not reviewed", self.quick()[1])
        os.remove(os.path.join(self.folder, ".run", "plan-review.json"))
        critic(self.folder)
        code, out, err = run_script("check_coverage.py", self.folder, "--stage", "plan")
        self.assertEqual(code, 1)
        self.assertIn("the plan reviewer has not reviewed this plan", out + err)

    def test_the_full_paths_checks_still_apply_on_the_quick_path(self):
        folder_with(self.folder, plan=PLAN.replace("R1, R2", "R1"))
        critic(self.folder)
        code, out = self.quick()
        self.assertEqual(code, 1)
        self.assertIn("R2: no task names it", out)


class QuickSize(QuickCase):
    """The quick path refuses what is not one small, low-risk task; the default checks do not change."""

    def refused(self, why, **files):
        """Assert the quick check refuses the folder with a finding that contains why."""
        folder_with(self.folder, **files)
        critic(self.folder)
        code, out = self.quick()
        self.assertEqual(code, 1, out)
        self.assertIn(why, out)

    def test_more_than_three_requirements_is_refused(self):
        rows = "".join(f"| R{n} | When {n}, the system does it | unit |\n" for n in (3, 4))
        spec = SPEC.replace("\n## Not doing", rows + "\n## Not doing").replace("small · 1 task", "normal · 1 task")
        plan = PLAN.replace("| R2 | slug.py | unit: empty title |",
                            "| R2 | slug.py | u |\n| R3 | slug.py | u |\n| R4 | slug.py | u |")
        self.refused("not small: 4 requirements", spec=spec, plan=plan.replace("R1, R2", "R1-R4"))

    def test_two_tasks_are_refused(self):
        plan = PLAN + PLAN.split("## Tasks\n")[1].replace("T01", "T02").replace("tests/test_slug.py", "tests/b.py")
        self.refused("not small: 2 task(s)", spec=SPEC.replace("1 task", "2 tasks"), plan=plan)

    def test_each_reason_a_task_is_not_small_is_refused(self):
        for sizing, why in (
            (SIZING.replace("2: slug.py, tests/test_slug.py", "6: a.py, b.py, c.py, d.py, e.py, f.py"), "6 files"),
            (SIZING.replace("[.]", "[core, api]"), "one module"),
            (SIZING.replace("interface [no]", "interface [yes]"), "public interface"),
            (SIZING.replace("migration [no]", "migration [yes]"), "data or migration"),
            (SIZING.replace("CI [no]", "CI [yes]"), "config or CI"),
            (SIZING.replace("[small]", "[full]"), "path is full"),
        ):
            with self.subTest(why=why):
                self.refused(why, sizing=sizing)

    def test_a_high_risk_task_is_refused_whatever_else_it_says(self):
        self.refused("Risk: high", plan=PLAN.replace("Risk: normal", "Risk: high"))
        self.refused("Checks line names security", plan=PLAN.replace("Checks: none", "Checks: security"))
        self.refused("no 'Risk:' line", plan=PLAN.replace("Risk: normal · ", ""))

    def test_check_size_default_is_unchanged_and_quick_refuses(self):
        folder_with(self.folder, sizing=SIZING.replace("[small]", "[full]"))
        self.assertEqual(run_script("check_size.py", self.folder)[0], 0)
        self.assertEqual(run_script("check_size.py", self.folder, "--quick")[0], 1)
        folder_with(self.folder)
        self.assertEqual(run_script("check_size.py", self.folder, "--quick")[0], 0)
        self.assertEqual(run_script("check_size.py", self.folder, "--stage", "spec", "--quick")[0], 2)

    def test_check_sizing_quick_exits_nonzero_on_a_diff_larger_than_declared(self):
        plan = write(self.folder, "plan.md", PLAN.replace("{sizing}", SIZING))
        for name in ("a.py", "b.py", "c.py"):
            write(self.repo, name, "x = 1\n")
        head = self.commit("three files")
        args = (plan, "T01", "--base", self.base, "--head", head, "--repo", self.repo)
        code, out, _ = run_script("check_sizing.py", *args)
        self.assertEqual(code, 0)
        code, out, _ = run_script("check_sizing.py", *args, "--quick")
        self.assertEqual(code, 1)
        self.assertIn("quick path refused: the diff has 3 files, more than the 2 declared", out)

    def test_check_sizing_quick_passes_a_diff_the_block_declares(self):
        plan = write(self.folder, "plan.md", PLAN.replace("{sizing}", SIZING))
        write(self.repo, "slug.py", "x = 1\n")
        write(self.repo, "tests/test_slug.py", "x = 1\n")
        head = self.commit("the two files")
        code, out, _ = run_script("check_sizing.py", plan, "T01", "--base", self.base, "--head", head,
                                  "--repo", self.repo, "--quick")
        self.assertEqual(code, 0, out)


class NewDependencies(QuickCase):
    """A dependency a diff adds must be named in the plan."""

    def run_check(self, plan_text, files, task="T01"):
        """Commit the files over the base, run the check against the plan text; return (exit code, output)."""
        plan = write(self.folder, "plan.md", plan_text.replace("{sizing}", SIZING))
        for name, text in files.items():
            write(self.repo, name, text)
        head = self.commit("change")
        code, out, err = run_script("check_new_dependencies.py", plan, "--task", task, "--base", self.base,
                                    "--head", head, "--repo", self.repo)
        return code, out + err

    def test_a_new_dependency_the_plan_names_passes(self):
        plan = PLAN.replace("- Do: change slugify", "- Do: change slugify and add `requests` to requirements.txt")
        code, out = self.run_check(plan, {"requirements.txt": "requests==2.32.0\n"})
        self.assertEqual(code, 0, out)
        self.assertIn("all named in the plan", out)

    def test_a_new_dependency_the_plan_does_not_name_is_refused(self):
        code, out = self.run_check(PLAN, {"requirements.txt": "requests==2.32.0\n"})
        self.assertEqual(code, 1)
        self.assertIn("NEW DEPENDENCY NOT NAMED IN THE PLAN: requests (added in requirements.txt)", out)

    def test_a_name_in_prose_without_backticks_does_not_count(self):
        plan = PLAN.replace("- Do: change slugify", "- Do: change slugify; the requests library is added")
        self.assertEqual(self.run_check(plan, {"requirements.txt": "requests==2.32.0\n"})[0], 1)

    def test_one_named_and_one_not_is_refused_naming_the_one(self):
        plan = PLAN.replace("- Do: change slugify", "- Do: change slugify, adding `Flask_Login`")
        code, out = self.run_check(plan, {"requirements.txt": "flask-login\nrequests\n"})
        self.assertEqual(code, 1)
        self.assertIn("requests", out)
        self.assertNotIn("flask-login (added", out)

    def test_a_package_json_dependency_is_checked_and_a_scoped_name_matches(self):
        manifest = json.dumps({"name": "x", "dependencies": {"@scope/pkg": "^1.0.0", "left-pad": "1.3.0"}})
        plan = PLAN.replace("- Do: change slugify", "- Do: change slugify; `npm install left-pad`")
        code, out = self.run_check(plan, {"package.json": manifest})
        self.assertEqual(code, 1)
        self.assertIn("@scope/pkg", out)

    def test_a_scoped_name_with_a_version_in_the_plan_matches(self):
        manifest = json.dumps({"name": "x", "dependencies": {"@scope/pkg": "^1.0.0"}})
        plan = PLAN.replace("- Do: change slugify", "- Do: change slugify; add `@scope/pkg@1.0.0`")
        self.assertEqual(self.run_check(plan, {"package.json": manifest})[0], 0)

    def test_a_diff_with_no_new_dependency_passes_and_a_removed_one_is_not_new(self):
        write(self.repo, "requirements.txt", "requests\n")
        self.base = self.commit("had it")
        self.assertEqual(self.run_check(PLAN, {"slug.py": "x = 1\n"})[0], 0)
        self.assertEqual(self.run_check(PLAN, {"requirements.txt": ""})[0], 0)


class WriterAgent(unittest.TestCase):
    """The writer agent file carries the format its two files must follow, and is registered."""

    def text(self):
        """Return the agent file's text."""
        path = os.path.join(SCRIPTS, "..", "skills", "spec", "agents", "writer-agent.md")
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def test_it_names_both_files_the_sizing_block_and_the_stop_conditions(self):
        text = self.text()
        for needle in ("`spec.md`", "`plan.md`", "small · 1 task", "→ [small]", "Risk: normal", "not quick:",
                       "<!-- template: rollback-line -->", "more than 5 files", "high risk"):
            self.assertIn(needle, text)

    def test_it_can_write_only_files_and_is_listed_in_the_plugin_manifest(self):
        text = self.text()
        self.assertRegex(text, r"(?m)^tools: Read, Grep, Glob, Write$")
        with open(os.path.join(SCRIPTS, "..", ".claude-plugin", "plugin.json"), encoding="utf-8") as handle:
            self.assertIn("./skills/spec/agents/writer-agent.md", json.load(handle)["agents"])

    def test_the_example_pair_in_these_tests_follows_the_templates_headings(self):
        template = os.path.join(SCRIPTS, "..", "skills", "rules", "templates", "plan.md")
        with open(template, encoding="utf-8") as handle:
            headings = re.findall(r"(?m)^## .+$", handle.read())
        for heading in headings:
            self.assertIn(heading, PLAN)


if __name__ == "__main__":
    unittest.main()
