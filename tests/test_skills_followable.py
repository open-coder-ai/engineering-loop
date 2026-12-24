"""F-EL-SKILLS: what ship, the project lead and intake tell an agent to do can be done: no 30-minute foreground wait, CI
watched again after every push, a lead whose allow rules carry what its skill runs, and no two skills sending the
reader to each other for one step."""
import json
import os
import shutil
import sys
import tempfile
import unittest

from helpers import SCRIPTS

PLUGIN = os.path.dirname(SCRIPTS)
SKILLS = os.path.join(PLUGIN, "skills")
sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402


def flat(stage):
    """Return a skill's text with its white space folded."""
    with open(os.path.join(SKILLS, stage, "SKILL.md"), encoding="utf-8") as handle:
        return " ".join(handle.read().split())


def full_path():
    """Return run's full-path text with its white space folded."""
    with open(os.path.join(SKILLS, "run", "references", "full.md"), encoding="utf-8") as handle:
        return " ".join(handle.read().split())


def lead_step(name):
    """Return one of the project lead's references with its white space folded."""
    with open(os.path.join(SKILLS, "project-lead", "references", name), encoding="utf-8") as handle:
        return " ".join(handle.read().split())


def between(text, start, end):
    """Return the part of text from start up to end."""
    return text[text.index(start):text.index(end, text.index(start))]


class Ship(unittest.TestCase):
    """The CI wait of ship."""

    def test_ci_is_watched_in_the_background_and_never_with_a_foreground_command_past_the_ceiling(self):
        step = between(flat("ship"), "4. **Watch CI**", "**While the pull request is open**")
        self.assertIn("in the background, never in one foreground call", step)
        self.assertIn("Monitor tool, with a 30-minute timeout", step)
        self.assertIn("pending; do sleep 60; done; gh pr checks [N]", step)
        self.assertNotIn("timeout 1800", step)
        self.assertIn("exit 0: all passed, 1: one failed, 8: still pending", step)
        self.assertIn("`CI: not run`", step)  # a run that never had CI is still reported, not called green

    def test_ci_is_watched_again_for_every_new_head_and_the_handover_names_the_run_it_watched(self):
        text = flat("ship")
        self.assertIn("After every push in this step, step 5 included, watch CI again for the new head", text)
        self.assertIn("verify, push, watch CI for the new head (step 4)", text)
        self.assertIn("the CI line names the run you watched for that head", text)

    def test_ship_stops_with_progress_written_at_ship(self):
        self.assertIn("write progress.md one last time: stage ship", flat("ship"))


class Lead(unittest.TestCase):
    """The project lead's waits, ready list and allow rules."""

    def test_the_background_limit_is_the_items_own_limit_and_a_longer_one_is_a_cut_off(self):
        text = flat("project-lead")
        self.assertIn('whose limit is the item\'s own time limit in preflight.md ("Time limit per item"), in '
                      "milliseconds and at most 7200000", text)
        self.assertIn("A time limit above 2 hours is longer than the tool's", text)
        self.assertIn("treat that end as a cut-off command (step 3)", text)

    def test_the_ready_list_has_a_source_the_lead_can_run_and_a_headless_lead_has_its_wait(self):
        text = flat("project-lead")
        self.assertIn("the `items ready:` line `tip` prints names the ready ones too", text)
        self.assertIn("A headless lead (print mode) waits the same way with the Monitor tool", text)
        self.assertIn("(unmeasured for a lead", text)

    def test_the_long_preflight_steps_are_run_in_the_background(self):
        self.assertIn("each for up to 15 minutes, and print nothing while one runs: start any of them that may run "
                      "long as a background command", flat("project-lead"))

    def settings_of(self, lead):
        """Return (allowed tools word, the rules of the session's settings file) for a session."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "s.json")
        argv = project_run.session_argv("claude", "p", ["git status"], settings=path, lead=lead)
        with open(path, encoding="utf-8") as handle:
            rules = json.load(handle)["permissions"]["allow"]
        return argv[argv.index("--allowedTools") + 1], rules

    def test_a_lead_session_may_list_features_and_use_monitor_and_an_item_session_may_do_neither(self):
        tools, rules = self.settings_of(True)
        self.assertIn("Monitor", tools.split(","))
        self.assertTrue(any("loop_features.py\" list *" in rule for rule in rules))
        tools, rules = self.settings_of(False)
        self.assertNotIn("Monitor", tools.split(","))
        self.assertFalse(any("loop_features.py" in rule for rule in rules))

    def test_the_lead_still_has_no_rule_for_a_persons_step_or_for_the_other_loop_features_commands(self):
        _, rules = self.settings_of(True)
        text = "\n".join(rules)
        for forbidden in ("loop_features.py\" ship", "loop_features.py\" add", "project_run.py", "approve"):
            self.assertNotIn(forbidden, text)


class NoCycle(unittest.TestCase):
    """Intake's finish and the lead's step 4 do not send the reader back and forth."""

    def test_the_finish_report_brief_is_in_the_lead_only_and_intake_points_at_it(self):
        lead = lead_step("finish.md")
        with open(os.path.join(SKILLS, "idea-to-pr", "references", "finish.md"), encoding="utf-8") as handle:
            intake = " ".join(handle.read().split())
        self.assertIn("as steps 1 to 3 of the idea-to-pr skill's `finish` section say (its step 4 is the sub-agent below)",
                      lead)
        self.assertIn("print the commands of the finish report (4.1) for them to run", lead)
        self.assertIn("finish-report sub-agent as `project-lead` step 4.1 describes it (its brief is only there)", intake)
        self.assertNotIn("finish step 4", lead)


class Settings(unittest.TestCase):
    """Step 0 and setup name the settings check."""

    def test_run_checks_the_settings_at_step_0_for_a_standalone_run_and_setup_checks_what_it_wrote(self):
        run = full_path()
        with open(os.path.join(PLUGIN, "skills", "setup", "references", "settings.md"), encoding="utf-8") as handle:
            setup = " ".join(handle.read().split())
        self.assertIn("check_settings.py\" check` before anything is written", run)
        self.assertIn("not with `--feature` or `--item`", run)
        self.assertIn("check_settings.py check`, and fix each line it names until it passes", setup)
        self.assertIn("check_settings.py template` prints it", setup)

    def test_the_check_is_for_a_standalone_run_so_an_item_session_gets_no_rule_for_it(self):
        _, rules = Lead.settings_of(self, False)
        self.assertFalse(any("check_settings.py" in rule for rule in rules))
        self.assertIn("not with `--feature` or `--item`", full_path())


class Permissions(unittest.TestCase):
    """The README lists what to pre-approve, and setup points at it."""

    def test_the_readme_lists_the_folders_and_commands_and_setup_points_at_it(self):
        with open(os.path.join(PLUGIN, "README.md"), encoding="utf-8") as handle:
            readme = handle.read()
        section = readme[readme.index("### Permissions to pre-approve"):]
        section = section[:section.index("Nothing here lets a session merge")]
        for needed in ("--add-dir <specs repo>", "--add-dir <plugin folder>", "Bash(python3 \"<plugin folder>",
                       "Bash(git -C * add *)", "Bash(git -C * commit *)", "Bash(git -C * push *)",
                       "Bash(gh pr checks *)", "cd <folder> && git"):
            self.assertIn(needed, section)
        self.assertNotIn("Bash(git push", section)  # nothing that pushes to the default branch or merges is listed
        self.assertNotIn("gh pr merge", section)
        self.assertIn("\"Permissions to pre-approve\"", flat("setup"))
        self.assertIn("Never write them into a settings file yourself", flat("setup"))

    def test_the_rules_say_git_dash_c_not_cd_and_git(self):
        text = flat("rules")
        self.assertIn("with its `-C` option (`git -C`), never by changing into the folder first (`cd`)", text)


class Refusals(unittest.TestCase):
    """A refusal sends the reader to the gate's index."""

    def test_build_and_ship_open_the_gate_index_on_a_refusal(self):
        for stage in ("build", "ship"):
            self.assertIn("If the gate refuses, open `gate-layers.md` (rules skill)", flat(stage))


if __name__ == "__main__":
    unittest.main()
