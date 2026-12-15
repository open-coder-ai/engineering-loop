"""Tests that the project-lead skill leads every item through project_step.py and never does an item's or a person's step."""
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
SKILL = os.path.join(PLUGIN, "skills", "project-lead", "SKILL.md")
sys.path.insert(0, os.path.join(PLUGIN, "scripts"))
import dry_run_agent  # noqa: E402
import person_step  # noqa: E402
import helpers  # noqa: F401  (sets the suite's own HOME and git config)
STEP = 'project_step.py" '


def read(path):
    """Return a file's text."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def flat(path):
    """Return a file's text with its line breaks and runs of spaces made single spaces."""
    return " ".join(read(path).split())


class ProjectLead(unittest.TestCase):
    """The skill that leads a project from the person's session."""

    def setUp(self):
        """Read the skill once."""
        self.text = flat(SKILL)

    def test_its_name_is_its_folder(self):
        self.assertIn("name: project-lead", read(SKILL).split("---\n", 2)[1].splitlines())

    def test_it_checks_then_starts_then_runs_each_item_then_finishes(self):
        order = ['check_backlog.py" verify-approval [project]', 'preflight.py" check [project]', STEP + "start",
                 STEP + "tip", STEP + "run --item [W00N]", STEP + "resume", STEP + "finish",
                 'project_verify.py" check [project folder]']
        places = [self.text.index(step) for step in order]
        self.assertEqual(places, sorted(places))

    def test_a_dry_run_says_which_preflight_the_lead_runs_in_place_of_the_real_one(self):
        """Dry run 3's lead ran the generic preflight, got 6 FAILs and carried on."""
        self.assertIn("In a dry run, which says it is a sandbox and names its preflight "
                      "(`dry_run.py preflight [project]`), run that preflight in place of `preflight.py check`",
                      self.text)
        self.assertLess(self.text.index('preflight.py" check [project]'), self.text.index("In a dry run"))
        self.assertLess(self.text.index("In a dry run"), self.text.index(STEP + "start"))
        named = dry_run_agent.lead_prompt("/specs/p", "/prod")
        self.assertIn("the preflight here is `python", named)
        self.assertIn('dry_run.py" preflight', named)

    def test_the_layout_2_prompt_names_every_feature_of_the_split_in_an_order_its_after_lines_allow(self):
        """R4c's lead asked 'which feature?': the skill never chooses for the person, so the sandbox names them."""
        with tempfile.TemporaryDirectory() as folder:
            for name, after in (("alpha", "zeta"), ("zeta", "none")):
                os.makedirs(os.path.join(folder, "tally", name))
                with open(os.path.join(folder, "tally", name, "feature.md"), "w", encoding="utf-8") as handle:
                    handle.write(f"# Feature: {name}\n- After: {after}\n- Kind: feature\n")
            with open(os.path.join(folder, "tally", "split.md"), "w", encoding="utf-8") as handle:
                handle.write("kind: project\n")
            prompt = dry_run_agent.lead_prompt(folder, "/prod", ["tally"])
            self.assertTrue(prompt.endswith(
                " The person names every feature of each split to run, listed by name in an order their After lines "
                "allow: split tally: zeta, alpha."), prompt[-200:])
            self.assertNotIn("__FEATURES__", prompt)
            self.assertNotIn("The person names", dry_run_agent.lead_prompt(folder, "/prod"))

    def test_the_tip_is_checked_before_the_first_item_after_each_delivery_and_after_a_resume(self):
        first_run = self.text.index(STEP + "run --item [W00N]")
        self.assertLess(self.text.index(STEP + "tip` before the first item, and again after every `resume`"), first_run)
        self.assertIn("exit 0: delivered. Run `python \"${CLAUDE_SKILL_DIR}/../../scripts/project_step.py\" tip`",
                      self.text)
        self.assertIn("Then run `tip` and carry on at step 2", self.text)

    def test_every_step_named_is_a_command_of_the_step_script(self):
        script = os.path.join(PLUGIN, "scripts", "project_step.py")
        named = set(re.findall(r'project_step\.py" (\w+)', self.text))
        self.assertEqual(named, {"start", "tip", "run", "resume", "finish"})
        for command in sorted(named):
            done = subprocess.run([sys.executable, script, command, "-h"], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("130 interrupted", done.stdout)
        self.assertNotIn('project_run.py" finish', self.text)

    def test_the_exit_codes_are_the_step_scripts_four(self):
        self.assertIn("0 done, 1 a stop (its output names it), 2 refused (or an internal error, which it says), "
                      "130 interrupted", self.text)
        self.assertIn("exit 130: interrupted", self.text)

    def test_a_persons_stop_and_a_stuck_launch_are_the_persons_to_clear(self):
        self.assertIn("project_run.py resume --lift-stop --repo [production repo]", self.text)
        self.assertIn("is lifted only by the person", self.text)
        self.assertIn("project_run.py clear-session --item [W00N] --repo [production repo]", self.text)
        self.assertIn("only the person clears it", self.text)
        self.assertIn("never delete a file in the loop's home", self.text)
        for words in (["unpark", "--item", "W001"], ["clear-session", "--item", "W001"], ["resume", "--lift-stop"]):
            self.assertIsNotNone(person_step.step_of(["python", "project_run.py", *words]), words)
        self.assertIsNone(person_step.step_of(["python", "project_run.py", "resume"]))

    def test_each_item_runs_as_a_background_step_not_as_a_sub_agent(self):
        flat = " ".join(self.text.split())
        self.assertIn("as a background command whose limit is longer than the item's own time limit in preflight.md",
                      flat)
        self.assertIn("in Claude Code, `run_in_background` with a timeout of 7200000 ms. "
                      "A foreground limit is too short", flat)
        self.assertNotIn("the longest timeout your tool allows", self.text)
        self.assertNotIn("item-worker", self.text)
        self.assertFalse(os.path.exists(os.path.join(PLUGIN, "agents")))

    def test_items_run_one_at_a_time_and_a_failed_item_does_not_stop_the_others(self):
        self.assertIn("Run one item at a time, also when several are ready", self.text)
        self.assertIn('is parked ("project branch moved")', self.text)
        self.assertNotIn("parallel", self.text)
        self.assertNotIn("at once", self.text)
        self.assertIn("exit 1 with the item failed and no stop named", self.text)
        self.assertIn("take the next ready item; the items after the failed one stay blocked", self.text)
        with open(os.path.join(PLUGIN, "scripts", "project_run.py"), encoding="utf-8") as handle:
            self.assertIn('return "parked", "project branch moved"', handle.read())

    def test_the_park_step_is_named_as_the_figures_name_it(self):
        self.assertIn("lift a park (the prompt)", self.text)
        self.assertNotIn("approve a park", self.text)
        for name in ("hero.json", "overview.json"):
            with open(os.path.join(ROOT, "docs", "assets", name), encoding="utf-8") as handle:
                self.assertIn("lift a park", handle.read(), name)

    def test_it_handles_each_exit_and_puts_unpark_to_the_person(self):
        for exit_line in ("exit 0: delivered", "exit 1, a stop it names", "exit 2: refused"):
            self.assertIn(exit_line, self.text)
        self.assertIn("project_run.py unpark --item [W00N] --repo [production repo]", self.text)
        self.assertIn("so the person allows it at the prompt", self.text)
        self.assertIn("run --item [R00N]", self.text)

    def test_it_never_moves_a_branch_runs_an_item_or_opens_the_final_pull_request(self):
        self.assertIn("never move the project branch yourself", self.text)
        self.assertIn("never run an item's work", self.text)
        self.assertIn("Only a person opens and merges the final pull request; you run neither", self.text)
        for command in ("git merge", "git push", "gh pr create", "gh pr merge", "claude -p",
                        "project_run.py\" start", "project_run.py\" resume"):
            self.assertNotIn(command, self.text)
        self.assertIsNone(re.search(r"project_step\.py\"? \w+ [^`]*--(?:gate-check|preflight|backlog-check)",
                                    self.text))

    def test_it_ends_with_the_four_never_rules_of_the_split_runs(self):
        """EL-DRIFT: dry run 003 started a feature from a desktop task, merged three items into one spec, ran past
        its approved 2 h and let an output style write TODO(human) into a spec."""
        self.assertTrue(self.text.endswith(
            "## Never - Never start a feature through a desktop task, `start_session` or any session other than the "
            "driver's `project_step.py run`. - Never merge several items into one spec. - Never run past an approved "
            "time limit without a new approval from the person. - Never let an output style write `TODO(human)` or a "
            "similar placeholder into an approved spec."), self.text[-600:])


if __name__ == "__main__":
    unittest.main()
