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
START, RESUME, FINISH, STOPS = (os.path.join(os.path.dirname(SKILL), "references", name)
                                for name in ("start.md", "resume.md", "finish.md", "stops.md"))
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


def whole():
    """Return the skill and its references, each folded, in the order of a run, the stops last."""
    return " ".join(flat(path) for path in (START, SKILL, RESUME, FINISH, STOPS))


class ProjectLead(unittest.TestCase):
    """The skill that leads a project from the person's session."""

    def setUp(self):
        """Read the skill once."""
        self.text = whole()

    def test_its_name_is_its_folder(self):
        self.assertIn("name: project-lead", read(SKILL).split("---\n", 2)[1].splitlines())

    def test_it_checks_then_starts_then_runs_each_item_then_finishes(self):
        order = ['check_backlog.py" verify-approval [project]', 'preflight.py" check [specs repo]/[project]', STEP + "start",
                 STEP + "tip", STEP + "run --item [W00N]", STEP + "resume", STEP + "finish",
                 'project_verify.py" check [project folder]']
        places = [self.text.index(step) for step in order]
        self.assertEqual(places, sorted(places))

    def test_a_dry_run_says_which_preflight_the_lead_runs_in_place_of_the_real_one(self):
        """Dry run 3's lead ran the generic preflight, got 6 FAILs and carried on."""
        self.assertIn("In a dry run, which says it is a sandbox and names its preflight "
                      "(`dry_run.py preflight [project]`), run that preflight in place of `preflight.py check`",
                      self.text)
        self.assertLess(self.text.index('preflight.py" check [specs repo]/[project]'), self.text.index("In a dry run"))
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
                " Start every ready feature of each split yourself, at most 3 at once and never ask which to run. "
                "Features in After order: split tally: zeta, alpha."), prompt[-250:])
            self.assertNotIn("__FEATURES__", prompt)
            self.assertNotIn("names every feature", prompt)
            self.assertNotIn("Start every ready", dry_run_agent.lead_prompt(folder, "/prod"))

    def test_the_tip_is_checked_before_the_first_item_after_each_delivery_and_after_a_resume(self):
        first_run = self.text.index(STEP + "run --item [W00N]")
        self.assertLess(self.text.index(STEP + "tip` before the first item, and again after every `resume`"), first_run)
        self.assertIn("exit 0: delivered. Run `python \"${CLAUDE_SKILL_DIR}/../../scripts/project_step.py\" tip`",
                      self.text)
        self.assertIn("Then run `tip` and carry on at step 2", self.text)

    def test_every_step_named_is_a_command_of_the_step_script(self):
        script = os.path.join(PLUGIN, "scripts", "project_step.py")
        named = set(re.findall(r'project_step\.py" (\w+)', self.text))
        self.assertEqual(named, {"start", "tip", "run", "resume", "finish", "retry"})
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
        self.assertIn("as a background command whose limit is the item's own time limit in preflight.md", flat)
        self.assertIn("in milliseconds and at most 7200000 (the tool's maximum): in Claude Code, `run_in_background` "
                      "with that timeout. A foreground limit is too short", flat)
        self.assertNotIn("the longest timeout your tool allows", self.text)
        self.assertNotIn("item-worker", self.text)
        self.assertFalse(os.path.exists(os.path.join(PLUGIN, "agents")))

    def test_items_run_one_at_a_time_and_a_failed_item_does_not_stop_the_others(self):
        self.assertIn("Layout 1 only: Run one item at a time, also when several are ready", self.text)
        self.assertIn('is parked ("project branch moved")', self.text)
        self.assertIn("exit 1 with the item failed and no stop named", self.text)
        self.assertIn("take the next ready item; the items after the failed one stay blocked", self.text)
        with open(os.path.join(PLUGIN, "scripts", "project_run.py"), encoding="utf-8") as handle:
            self.assertIn('return "parked", MOVED', handle.read())  # MOVED is "project branch moved"

    def test_the_park_step_is_named_as_the_figures_name_it(self):
        self.assertIn("lift a park (the prompt)", self.text)
        self.assertNotIn("approve a park", self.text)
        for name in ("README.md", "docs/assets/overview.json"):
            with open(os.path.join(ROOT, *name.split("/")), encoding="utf-8") as handle:
                self.assertIn("lift a park", handle.read(), name)

    def test_it_handles_each_exit_and_puts_unpark_to_the_person(self):
        for exit_line in ("exit 0: delivered", "exit 1, a stop it names", "exit 2: refused"):
            self.assertIn(exit_line, self.text)
        self.assertIn("project_run.py unpark --item [W00N] --repo [production repo]", self.text)
        self.assertIn("so the person allows it at the prompt", self.text)
        self.assertIn("run --item [R00N]", self.text)

    def test_it_never_moves_a_branch_runs_an_item_or_opens_the_final_pull_request(self):
        musts = flat(SKILL)  # a must stands in SKILL.md itself; the commands below are looked for in every file
        self.assertIn("never move the project branch yourself", musts)
        self.assertIn("never run an item's work", musts)
        self.assertIn("Only a person opens and merges the final pull request; you run neither", musts)
        for command in ("git merge", "git push", "gh pr create", "gh pr merge", "claude -p",
                        "project_run.py\" start", "project_run.py\" resume"):
            self.assertNotIn(command, self.text)
        self.assertIsNone(re.search(r"project_step\.py\"? \w+ [^`]*--(?:gate-check|preflight|backlog-check)",
                                    self.text))

    def test_it_ends_with_the_four_never_rules_of_the_split_runs(self):
        """EL-DRIFT: dry run 003 started a feature from a desktop task, merged three items into one spec, ran past
        its approved 2 h and let an output style write TODO(human) into a spec."""
        self.assertTrue(flat(SKILL).endswith(
            "## Never - Never start a feature through a desktop task, `start_session` or any session other than the "
            "driver's `project_step.py run`. - Never merge several items into one spec. - Never run past an approved "
            "time limit without a new approval from the person. - Never let an output style write `TODO(human)` or a "
            "similar placeholder into an approved spec."), self.text[-600:])



class AfterTheMerge(unittest.TestCase):
    """EL-AUTO2: the lead updates the person's clone with a fast-forward pull, only when it is on main and clean."""

    def setUp(self):
        """Read the lead skill and the intake skill once."""
        self.text = whole()
        self.intake = flat(os.path.join(PLUGIN, "skills", "idea-to-pr", "references", "approval.md"))

    def test_the_lead_pulls_only_with_ff_only_and_only_when_the_clone_is_on_main_and_clean(self):
        self.assertIn("After the final pull request merged into the production repo's main (step 5 saw `MERGED`, "
                      "or the person tells you), bring their local clone up to date yourself, once and without "
                      "asking.", self.text)
        self.assertIn("Only when the first prints `main` and the second prints nothing, run "
                      "`git -C [production repo] pull --ff-only`", self.text)
        pulls = re.findall(r"`(git [^`]*\bpull\b[^`]*)`", self.text)
        self.assertEqual(pulls, ["git lfs pull", "git -C [production repo] pull --ff-only"], pulls)

    def test_the_lead_notices_the_merge_itself_with_one_read_only_command_and_never_waits_to_be_told(self):
        """EL-POLL: in the trial the person had to say "I merged it" before the lead went on."""
        self.assertIn("5. Notice the merge yourself; never wait to be told.", self.text)
        for command in ("gh pr list --repo [owner/repo] --head [project branch] --state all --json number,state",
                        "gh pr view [N] --repo [owner/repo] --json state,mergedAt",
                        "gh api repos/[owner]/[repo]/pulls/[N]"):
            self.assertIn(f"`{command}`", self.text)
        self.assertIn("In Claude Code start the Monitor tool on `while ! gh pr view [N] --repo [owner/repo] --json "
                      "state --jq .state | grep -qxE 'MERGED|CLOSED'; do sleep 240; done; gh pr view [N] --repo "
                      "[owner/repo] --json state,mergedAt`", self.text)
        self.assertIn("together with your status line (step 2)", self.text)

    def test_merged_goes_on_as_if_told_closed_unmerged_stops_and_open_changes_nothing(self):
        self.assertIn("`MERGED`: carry on as if the person had told you: step 6, then run `tip` as step 1 says.",
                      self.text)
        self.assertIn("`CLOSED` and `mergedAt` null: say in one line that it was closed without a merge, run nothing "
                      "more and stop.", self.text)
        self.assertIn("`OPEN`, or a command that fails: nothing changed; keep the status line going and read again.",
                      self.text)

    def test_the_watch_never_writes_to_the_pull_request(self):
        self.assertIn("Nothing else touches the pull request: never merge it, approve it, comment on it, close it, "
                      "edit it or call a `gh api` write (-X POST, PUT, PATCH or DELETE, or any -f or -F field).",
                      self.text)
        watching = self.text[self.text.index("5. Notice the merge yourself"):self.text.index("6. After the final")]
        used = [command for command in re.findall(r"`(gh [^`]*)`", watching) if command != "gh api"]
        self.assertEqual(len(used), 3, used)
        for command in used:
            self.assertRegex(command, r"^gh (pr (view|list) |api repos/\[owner\]/\[repo\]/pulls/\[N\]$)")
            self.assertNotRegex(command, r"\b(merge|review|comment|close|edit)\b|-X|--method|-f\b|-F\b|--field")

    def test_otherwise_it_runs_nothing_and_says_why_in_one_line(self):
        self.assertIn("Otherwise run nothing and say in one line why", self.text)
        self.assertIn("Never another form of `pull`, never `--rebase`, `checkout`, `stash` or `reset` to make it "
                      "possible, and never on any other branch or repo.", self.text)

    def test_the_intake_says_once_which_permission_mode_is_needed_and_why_and_never_switches_it(self):
        self.assertIn("this session needs Claude Code's auto mode, which the person sets", self.intake)
        self.assertIn("The loop never switches the mode: it is the person's security choice.", self.intake)
        self.assertEqual(self.intake.count("this session needs Claude Code's auto mode"), 1)


if __name__ == "__main__":
    unittest.main()


class ParallelFeatures(unittest.TestCase):
    """EL-PAR: the lead starts every ready feature of a split by itself, up to a cap, and asks no needless question."""

    def setUp(self):
        """Read the lead skill, the build skill and the step script once."""
        self.text = whole()
        self.build = flat(os.path.join(PLUGIN, "skills", "build", "SKILL.md"))
        self.step = read(os.path.join(PLUGIN, "scripts", "project_step.py"))

    def test_the_lead_starts_every_ready_feature_of_a_split_without_asking_which(self):
        self.assertIn("Start every ready feature of a split yourself, each as its own background `run --feature`",
                      self.text)
        self.assertIn("never ask the person which feature to start", self.text)
        self.assertNotIn("The person names the feature to run", self.text)
        self.assertNotIn("ask the person which newly ready feature to start", self.text)
        self.assertIn("never rename one to make it usable, and never start one whose `After` is not merged", self.text)

    def test_at_most_three_features_run_at_once_and_the_number_is_settable(self):
        self.assertIn("at most 3 features run at once", self.text)
        self.assertIn("--max-parallel [n]", self.text)
        self.assertIn("a ready feature past the cap waits and is started when a run ends", self.text)
        self.assertIn("the budget still holds", self.text)
        self.assertIn('"--max-parallel"', self.step)
        self.assertIn("DEFAULT_PARALLEL", read(os.path.join(PLUGIN, "scripts", "project_step_claim.py")))

    def test_a_delivered_feature_starts_the_next_ready_ones(self):
        self.assertIn("exit 0: delivered. Run `python \"${CLAUDE_SKILL_DIR}/../../scripts/project_step.py\" tip`, "
                      "then start every newly ready feature the cap allows, without asking", self.text)

    def test_a_failed_or_parked_feature_is_put_back_by_retry_never_by_editing_status(self):
        self.assertIn('project_step.py" retry --feature [feature]', self.text)
        self.assertIn("never edit `status.json` or a feature's state by hand", self.text)
        self.assertIn("retry refuses once the feature has been retried twice: report it and stop that feature",
                      self.text)
        self.assertIn("run the same run --feature again yourself, without asking", self.text)

    def test_the_questions_that_need_no_person_are_gone_and_the_persons_steps_stay(self):
        self.assertIn("Do not ask the person \"verify?\", \"push?\" or to click a card", self.text)
        self.assertIn("Only the approval of the split or plan and the merge into the production main are the "
                      "person's", self.text)
        self.assertIn("Only a person opens and merges the final pull request; you run neither.", self.text)

    def test_the_two_reviews_of_a_task_start_together_and_the_fix_round_waits_for_both(self):
        security = flat(os.path.join(PLUGIN, "skills", "build", "references", "security-review.md"))
        self.assertIn("start both in one message, before either returns", security)
        self.assertIn("The fix round starts only after both have returned and both replies are saved", security)
        self.assertIn("Give neither reviewer the other's findings.", security)
        self.assertIn("Both are read-only", self.build)
