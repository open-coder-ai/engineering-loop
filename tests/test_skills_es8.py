"""ES-8: the skills say what the README says: one message of questions, no typed commands, the 7 commands the session
fills, the offline path and the refusal text, and one interpreter rule."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import helpers
from helpers import SCRIPTS, run_script
import test_onboard
from test_onboard import Onboard

sys.path.insert(0, SCRIPTS)
import onboard_make
import onboard_remote
import person_step

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "plugins", "engineering-loop", "skills")


def skill(name):
    """Return a skill's SKILL.md text, line breaks folded to spaces."""
    with open(os.path.join(SKILLS, name, "SKILL.md"), encoding="utf-8") as handle:
        return re.sub(r"\s+", " ", handle.read())


def between(text, start, end):
    """Return the text from the start marker up to the end marker (or to the end)."""
    first = text.index(start)
    last = text.find(end, first) if end else -1
    return text[first:last if last != -1 else len(text)]


def asks_split_before_setup(text):
    """Say whether an idea-to-pr text asks the split as its own question ahead of setup's one message."""
    return bool(re.search(r"First ask which split", text))


def terminal_for_a_person_step(text):
    """Return each sentence that sends a person's step (amend, approve, resume --approval) to their own terminal."""
    return [sentence for sentence in re.split(r"(?<=\.)\s", re.sub(r"\s+", " ", text))
            if re.search(r"own terminal|in a terminal", sentence)
            and re.search(r"\bamend\b|\bapprove\b|resume --approval|--cancel", sentence)]


def bare_python_commands(text):
    """Return each printed `python3 "` or `py -3 "` script command: one spelling is `python`."""
    return re.findall(r"\b(?:python3|py -3)\s+\"", text)


class OneMessage(unittest.TestCase):
    """F-5: setup runs first and asks the split name in its one message; idea-to-pr does not ask it before."""

    def test_the_split_question_is_in_setups_one_message_with_release_1_recommended(self):
        text = skill("setup")
        step2 = between(text, "2. Ask **one message**", "3. Run `python")
        self.assertRegex(step2, r"which split this work belongs to, with `release-1` as the recommended answer")
        self.assertIn("never again", step2)

    def test_a_folder_in_the_request_goes_on_the_card_and_is_saved_by_nothing_before_the_yes(self):
        with open(os.path.join(SCRIPTS, "..", "skills", "run", "references", "flags.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertLess(text.index("--notes [folder]"), text.index("set --specs [folder]"))

    def test_idea_to_pr_does_not_ask_the_split_before_setup(self):
        text = skill("idea-to-pr")
        self.assertFalse(asks_split_before_setup(text))
        self.assertTrue(asks_split_before_setup("## Intake First ask which split this work belongs to"))
        step0 = between(text, "0. **Setup, the split and the models", "1. **The idea.**")
        self.assertIn("exactly one message of questions before the intake's own", step0)
        self.assertIn("`release-1`", step0)
        self.assertIn("Its one message carries the split question and the four models, so ask neither again", step0)
        intake = between(text, "## Intake", "0. **Setup")
        self.assertIn("asked it inside setup's one message", intake)

    def test_every_case_of_step_0_asks_the_split_in_one_message_at_most(self):
        step0 = between(skill("idea-to-pr"), "0. **Setup, the split and the models", "1. **The idea.**")
        for case in ("Exit 1 (setup has not run)", "Exit 0, and the settings file's", "Exit 0, models not named",
                     "Exit 2: stop with its line"):
            self.assertIn(case, step0)
        self.assertEqual(step0.count("`AskUserQuestion`"), 1)

    def test_status_names_the_split_in_the_questions_it_says_are_asked_together(self):
        top = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, top, True)
        env = helpers_env(top)
        helpers.fake_gh(self, env)  # status asks gh who is signed in: nobody, and never this machine's
        out = subprocess.run([sys.executable, os.path.join(SCRIPTS, "onboard.py"), "status", "--repo", top],
                             capture_output=True, text=True, check=False, env={**os.environ, **env}).stdout
        self.assertIn("release-1", out)


def helpers_env(top):
    """Return an environment with a loop home and a git identity inside the folder."""
    config = os.path.join(top, ".gitconfig")
    with open(config, "w", encoding="utf-8") as handle:
        handle.write("[user]\n\tname = Test Person\n\temail = person@example.com\n")
    return {"ENGINEERING_LOOP_HOME": os.path.join(top, "loop-home"), "GIT_CONFIG_GLOBAL": config, "HOME": top}


class NoTypedCommands(unittest.TestCase):
    """F-4: the amend flow and the approval are Allow prompts; the one terminal block left is named in the quick start."""

    def test_no_sentence_sends_a_person_step_of_idea_to_pr_to_a_terminal(self):
        folder = os.path.join(SKILLS, "idea-to-pr")  # SKILL.md and its references
        whole = []
        for part in (folder, os.path.join(folder, "references")):
            for name in sorted(os.listdir(part)):
                if name.endswith(".md"):
                    with open(os.path.join(part, name), encoding="utf-8") as handle:
                        whole.append(handle.read())
        text = re.sub(r"\s+", " ", " ".join(whole))
        self.assertEqual(terminal_for_a_person_step(text), [])
        self.assertTrue(terminal_for_a_person_step("Tell the person to run, in their own terminal: project_run.py amend"))
        self.assertTrue(terminal_for_a_person_step("They approve in their own terminal, as Intake step 10 says: "
                                                   "`approve [project]/[split] --by [name]`."))
        self.assertNotIn("run it in their own terminal", text)

    def test_the_amend_flow_runs_each_command_at_the_permission_prompt(self):
        with open(os.path.join(SKILLS, "idea-to-pr", "references", "amend.md"), encoding="utf-8") as handle:
            amend = between(re.sub(r"\s+", " ", handle.read()), "## Amend", "A feature-only change")
        for command in ("project_run.py amend", "project_run.py amend --cancel", "project_run.py resume --approval HASH",
                        "check_backlog.py approve"):
            self.assertIn(command, amend)
        self.assertGreaterEqual(amend.count("permission prompt"), 4)

    def test_what_the_skill_sends_to_the_prompt_is_a_person_step_the_hook_asks_for(self):
        self.assertIn("amend", person_step.STEPS["project_run.py"])
        self.assertIn("resume", person_step.STEPS["project_run.py"])
        self.assertIn("approve", person_step.STEPS["check_backlog.py"])
        self.assertIn("--approval", person_step.FLAGGED["resume"])
        for command in ("amend", "amend --cancel", "resume --approval", "approve"):
            self.assertIn(command, person_step.WHAT)

    def test_setup_says_a_failed_push_keeps_the_commit_and_is_finished_not_rerun(self):
        text = re.sub(r"\s+", " ", skill("setup"))
        self.assertIn("Exit 1 after \"nothing was kept\": it has removed everything it made", text)
        self.assertIn("Exit 1 after \"committed, not pushed\": the settings are committed and kept; tell the "
                      "person which push is left", text)
        self.assertIn("run it again with the same answers and it finishes the push", text)

    def test_the_chock_repo_block_is_the_one_typed_block_and_the_quick_start_says_why(self):
        setup = skill("setup")
        self.assertIn("the one block a person types in their own terminal in the whole first run", setup)
        with open(os.path.join(ROOT, "docs", "quick-start.md"), encoding="utf-8") as handle:
            text = re.sub(r"\s+", " ", handle.read())
        section = between(text, "**7. What you type, and why.**", None)
        for line in ("`gh auth login`", "`gh auth setup-git`", "The block of Chock guardrails at the repo level",
                     "The two `/plugin` lines"):
            self.assertIn(line, section)
        self.assertIn("only a person changes what is enforced", section)
        self.assertIn("Not `gh auth setup-git`", section)
        self.assertIn("at one Allow prompt", section)
        self.assertIn("what you type is listed in 7 below", text)
        self.assertIn("they are Allow prompts too", text)
        self.assertIn("`amend --cancel`", text)


class TheSevenCommands(unittest.TestCase):
    """F-3: the closing line of `onboard.py run` says the session fills the commands, and counts them right."""

    setUp, onboard = Onboard.setUp, Onboard.onboard

    def test_the_closing_line_names_the_session_and_the_count_of_the_settings_file(self):
        code, out, err = self.onboard("run", "--remote", "local", "--git-init")
        self.assertEqual(code, 0, out + err)
        settings = os.path.join(self.project, ".engineering-loop", "proj", "engineering-loop.md")
        with open(settings, encoding="utf-8") as handle:
            left = sum(onboard_make.TO_DETECT in row for row in handle.read().splitlines())
        self.assertEqual(left, 7)
        self.assertIn(f"onboard: next: the session fills the {left} commands marked [to detect]", out)
        self.assertIn("you edit nothing", out)
        self.assertNotIn("fill the commands marked", out.replace("fills the", ""))
        self.assertIn("the session fills the 7 commands", skill("setup"))
        self.assertIn("never an instruction to the person", skill("setup"))
        with open(os.path.join(ROOT, "docs", "quick-start.md"), encoding="utf-8") as handle:
            self.assertIn("fills the 7 commands", re.sub(r"\s+", " ", handle.read()))


class TheOfflinePath(unittest.TestCase):
    """F-2: `--remote local` is a labelled choice in the quick start; the refusal text names the right fix."""

    def test_the_quick_start_shows_remote_local_as_the_offline_choice(self):
        with open(os.path.join(ROOT, "docs", "quick-start.md"), encoding="utf-8") as handle:
            text = re.sub(r"\s+", " ", handle.read())
        self.assertRegex(text, r"the labelled offline choice is `--remote local`")
        self.assertIn("labelled offline choice", re.sub(r"\s+", " ", run_script("onboard.py", "run", "--help")[1]))

    def test_a_path_remote_gets_the_offline_choice_and_never_the_sign_in(self):
        for address in ("/srv/x.git", "../x.git", "file:///srv/x.git", "x.git"):
            said = onboard_remote.fix("<specs>", address)
            self.assertIn("--remote local", said, address)
            self.assertNotIn("gh auth setup-git", said, address)

    def test_a_github_remote_gets_ssh_or_a_person_step_never_a_typed_instruction(self):
        for address in ("https://github.com/o/r.git", "git@github.com:o/r.git", "ssh://git@github.com/o/r.git"):
            said = onboard_remote.fix("<specs>", address)
            self.assertIn("ssh remote", said, address)
            self.assertNotIn("--remote local", said, address)
            self.assertIn("onboard.py doctor --fix` does it at one Allow prompt", said, address)
            self.assertNotRegex(said, r"(?i)\brun `gh auth setup-git`|in your own terminal", address)


class OneInterpreterRule(unittest.TestCase):
    """F-6: the rules skill says once what `python` in a printed command means; no skill spells it another way."""

    def test_the_rules_skill_names_the_doctors_interpreter_and_every_printed_command(self):
        text = skill("rules")
        section = between(text, "## The interpreter", "## One run")
        self.assertIn("`onboard.py doctor` names on its `interpreter:` line", section)
        self.assertIn("in every command you print for a person", section)
        self.assertIn("This is the one place that says so", section)

    def test_every_skill_that_prints_python_commands_loads_the_rule(self):
        for name in sorted(os.listdir(SKILLS)):
            path = os.path.join(SKILLS, name, "SKILL.md")
            if name == "rules" or not os.path.isfile(path):
                continue
            text = skill(name)
            if re.search(r"\bpython\s+[\"\[<]", text):
                own = name == "run" and "py -3" in text  # run loads no rules skill and says the spellings itself
                self.assertTrue(own or "../rules/SKILL.md" in text, name)

    def test_no_skill_file_restates_the_rule(self):
        for folder, _, files in os.walk(SKILLS):
            for name in files:
                if not name.endswith(".md") or name == "SKILL.md" and os.path.basename(folder) == "rules":
                    continue
                with open(os.path.join(folder, name), encoding="utf-8") as handle:
                    text = re.sub(r"\s+", " ", handle.read())
                self.assertNotIn("is the interpreter that starts here", text, os.path.join(folder, name))

    def test_no_skill_prints_a_script_command_in_another_spelling(self):
        for folder, _, files in os.walk(SKILLS):
            for name in files:
                if not name.endswith(".md"):
                    continue
                with open(os.path.join(folder, name), encoding="utf-8") as handle:
                    self.assertEqual(bare_python_commands(handle.read()), [], os.path.join(folder, name))
        self.assertTrue(bare_python_commands('run python3 "${CLAUDE_SKILL_DIR}/x.py"'))
        self.assertEqual(bare_python_commands('run python "${CLAUDE_SKILL_DIR}/x.py"'), [])


if __name__ == "__main__":
    unittest.main()
