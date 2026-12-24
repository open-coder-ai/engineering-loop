"""SKILLS-TEXT: the skills say what the code does. Each test pins a sentence of a skill against the script it names."""
import os
import re
import sys
import tempfile
import unittest

import test_loop_gate_blind_spots as base
from helpers import SCRIPTS, run_script, write
from test_gate_named_records import bashed

SKILLS = os.path.join(os.path.dirname(SCRIPTS), "skills")
sys.path.insert(0, SCRIPTS)
import check_tests_locked_approved  # noqa: E402
import folder_backend  # noqa: E402
import gate_seen  # noqa: E402
import model_choice  # noqa: E402
import onboard_make  # noqa: E402
import person_step  # noqa: E402
import project_run  # noqa: E402
from project_run_base import Refused  # noqa: E402

ITEM = "ENGINEERING_LOOP_ITEM_SESSION"


def read(*parts):
    """Return a skill file's text with each line break and its indentation collapsed to one space."""
    with open(os.path.join(SKILLS, *parts), encoding="utf-8") as handle:
        return re.sub(r"\s*\n\s*", " ", handle.read())


class RulesAgree(unittest.TestCase):
    """L3-n7: a planner choice is a question only before the plan stage; the line it leaves is written the allowed way."""

    def test_the_planner_choice_is_not_called_a_question_to_ask_from_the_plan_stage_on(self):
        text = read("rules", "references", "autonomy.md")
        self.assertIn("is a question, and from the plan stage on it is answered by the next rule", text)
        self.assertIn("A decision already made is never a question.", text)

    def test_the_assumed_line_is_written_by_reading_the_file_first_not_by_a_plain_write(self):
        text = read("rules", "references", "autonomy.md")
        self.assertNotIn("with a plain write", text)
        self.assertIn("read the file first when it exists", text)
        self.assertIn("`[stage]: [question] -> [recommendation taken]`", text)  # the form of the line is unchanged

    def test_plan_names_the_file_the_rule_names_and_ship_still_reads_it(self):
        self.assertIn("[spec-folder]/.run/assumed.md", read("plan", "SKILL.md"))
        self.assertIn("[spec-folder]/.run/assumed.md", read("ship", "references", "pull-request.md"))


class ModelsAreAnInstruction(unittest.TestCase):
    """L3-n9 and C-S-n8: record checks a name, not who gave it; every no-answer word of the code is in the text."""

    def test_the_text_and_the_script_say_record_does_not_check_the_person_gave_the_answer(self):
        self.assertIn("not that the person gave it", read("rules", "models.md"))
        self.assertIn("not something the plugin enforces", read("rules", "models.md"))
        with open(os.path.join(SCRIPTS, "run_models.py"), encoding="utf-8") as handle:
            self.assertIn("not that the person gave it", re.sub(r"\s*\n\s*", " ", handle.read()))

    def test_record_in_fact_takes_any_model_name_with_no_question_on_record(self):
        with tempfile.TemporaryDirectory() as folder:
            args = ("--model-explore", "a", "--model-write", "b", "--model-review", "c", "--model-lead", "d")
            code, out, err = run_script("run_models.py", "record", folder, *args)
            self.assertEqual(code, 0, out + err)  # nothing asks for a run-log question or a person's step
            self.assertNotIn("run_models.py", person_step.STEPS)
        with tempfile.TemporaryDirectory() as folder:
            code, _, _ = run_script("run_models.py", "record", folder, *args[:-2], "--model-lead", "inherit")
            self.assertEqual(code, 1)  # a placeholder is still no answer

    def test_every_word_the_code_reads_as_no_answer_is_named_in_models_md(self):
        text = read("rules", "models.md")
        for word in model_choice.UNANSWERED:
            if word:
                self.assertIn(f"`{word}`", text, word)
            self.assertEqual(model_choice.clean({"explore": word}), {}, word)

    def test_a_real_model_name_is_still_an_answer(self):
        self.assertEqual(model_choice.clean({"explore": "opus", "write": "none"}), {"explore": "opus"})


class NoTypedCommandsForThePerson(unittest.TestCase):
    """H-TYPED-2-10.4: the skills no longer hand a person a command the agent may run."""

    def test_folder_mode_runs_diff_and_changed_itself_and_they_are_not_a_persons_step(self):
        text = read("rules", "folder-mode.md")
        self.assertNotIn("ask the person for the diff", text)
        self.assertNotIn("the person saves into the spec folder", text)
        self.assertIn("with `diff [base snapshot] [latest snapshot]` in place of `snapshot [project folder]`", text)
        for word in ("diff", "changed"):
            args = folder_backend.parser().parse_args(["--state", "store", word, "1", "2"])
            self.assertEqual((args.a, args.b), ("1", "2"))
            self.assertIn(f"{word}", text)
            self.assertIsNone(person_step.step_of(["python", "folder_backend.py", "--state", "s", word, "1", "2"]), word)

    def test_a_snapshot_is_still_the_persons_step(self):
        self.assertIsNotNone(person_step.step_of(["python", "folder_backend.py", "--state", "s", "snapshot", "dir"]))
        self.assertIn("`snapshot` is a person's step", read("rules", "folder-mode.md"))

    def test_migrate_is_run_by_the_agent_with_apply_only_after_the_person_agrees(self):
        text = read("rules", "references", "specs-repo.md")
        self.assertNotIn("tell the person to run `loop_migrate.py", text)
        self.assertIn("run `loop_migrate.py --repo [production repo]` yourself", text)
        self.assertIn("you add only when the person agrees to the plan: an instruction, not something the plugin "
                      "enforces", text)
        self.assertNotIn("loop_migrate.py", person_step.STEPS)
        code, out, err = run_script("loop_migrate.py", "--help")
        self.assertEqual(code, 0, err)
        self.assertIn("--apply", out)
        self.assertIn("a dry run unless --apply", out.replace("\n", " "))


class SetupWritesTheModels(unittest.TestCase):
    """C-S-n3: onboard.py run writes the named models into the settings line, so setup says so."""

    def test_the_settings_line_holds_the_named_models_not_unset(self):
        template = open(os.path.join(SKILLS, "rules", "templates", "config.md"), encoding="utf-8").read()
        models = {"explore": "haiku", "write": "sonnet", "review": "opus", "lead": "opus"}
        plan = {"name": "p", "key": "k", "branch": "main", "guardrails": "none", "chock": "declined", "runs": 5,
                "tokens": 1000, "models": models}
        line = [row for row in onboard_make.settings_text(template, plan).splitlines() if row.startswith("- Models:")][0]
        self.assertIn("explore [haiku] · write [sonnet] · review [opus] · lead [opus]", line)
        self.assertNotIn("[unset]", line)

    def test_models_md_names_onboard_as_the_one_writer_of_the_line_so_it_agrees_with_setup(self):
        text = read("rules", "models.md")
        self.assertNotIn("an agent never writes it", text)
        self.assertIn("an agent never edits it by hand (the one writer is `onboard.py run`, once, when it makes a new "
                      "settings file from the models the person named at setup)", text)
        self.assertIn("`onboard.py run` writes the four models", read("setup", "SKILL.md"))

    def test_the_setup_text_says_that_and_no_longer_says_to_write_unset(self):
        text = read("setup", "SKILL.md")
        self.assertNotIn("write `explore [unset]", text)
        self.assertNotIn("Do not ask here", text)
        self.assertIn("`onboard.py run` writes the four models the person named in step 1", text)
        self.assertIn("never pick a model for them", text)


class SkeletonAgrees(unittest.TestCase):
    """C-S-n4: the challenger and the intake skill agree on when a first feature is a skeleton."""

    def test_the_challenger_does_not_say_an_empty_repos_first_feature_is_a_skeleton(self):
        text = read("idea-to-pr", "agents", "backlog-challenger-agent.md")
        self.assertNotIn("In an empty repo the first feature is a skeleton", text)
        self.assertIn("no skeleton feature; only a repo with no working test command has one", text)
        self.assertIn("skeleton of a repo with no working test command", text)

    def test_the_intake_skill_still_says_the_same(self):
        text = read("idea-to-pr", "references", "new-repository.md")
        self.assertIn("no skeleton feature (only a repo with no working test command needs one)", text)


class LeadTextMatchesTheCode(unittest.TestCase):
    """C-S-n9 and C-S-n10: the overlap fetch is named as the one exception, and a deleted status.json is a refusal."""

    def test_the_overlap_fetch_is_the_named_exception_to_run_nothing_else(self):
        text = read("project-lead", "SKILL.md")
        self.assertIn("run `git fetch origin` in the production repo", text)
        self.assertIn("run nothing else in the production or specs repo while a `run` is going, except "
                      "`project_step.py tip` (step 2; it takes the project lock) and the overlap check's "
                      "`git fetch origin` below", text)
        self.assertIn("is unmeasured", text)  # whether two fetches collide was not measured, and the text says so

    def test_a_deleted_status_file_is_a_refusal_and_the_skill_calls_it_one(self):
        with self.assertRaisesRegex(Refused, "no status file"):
            project_run.load_status({"status": os.path.join(tempfile.gettempdir(), "no-such-folder", "status.json")},
                                    guard=False)
        text = read("project-lead", "references", "resume.md")
        self.assertIn('the refusal ("no status file") names `project_run.py accept`', text)
        self.assertNotIn("the stop names `project_run.py accept`", text)
        self.assertIn("It is a refusal, not a recorded stop.", text)


class LockShapeAndSpecRead(unittest.TestCase):
    """C-S-n14 and C-S-n15: the lock's files are under tasks[task].files; the spec template holds its Read: line."""

    def test_the_lock_reads_its_test_files_from_tasks_task_files(self):
        lock = {"tasks": {"T01": {"files": {"tests/test_a.py": "h"}}}}
        self.assertEqual(check_tests_locked_approved.entries_of([lock]), {("T01", "tests/test_a.py")})
        with self.assertRaises((KeyError, TypeError)):  # a test file as a key of `tasks` is not the shape
            check_tests_locked_approved.entries_of([{"tasks": {"tests/test_a.py": "h"}}])

    def test_the_verifier_agent_names_that_shape(self):
        text = read("verify", "agents", "verifier-agent.md")
        self.assertIn("listed under `tasks[task].files` in the spec folder's `tests-lock.json`", text)
        self.assertNotIn("is a key under `tasks`", text)

    def test_the_template_has_the_read_line_directly_under_the_title_above_every_section(self):
        with open(os.path.join(SKILLS, "rules", "templates", "spec.md"), encoding="utf-8") as handle:
            rows = [row for row in handle.read().splitlines() if row.strip()]
        self.assertTrue(rows[0].startswith("# Spec "))
        self.assertTrue(rows[1].startswith("Read: "), rows[1])
        self.assertLess(rows.index(rows[1]), min(i for i, row in enumerate(rows) if row.startswith("## ")))

    def test_the_spec_skill_still_asks_for_that_line_where_the_template_puts_it(self):
        text = read("spec", "SKILL.md")
        self.assertIn("Put a `Read:` line directly under the title (above every `##` section, never in Size)", text)


class RetroListsEveryId(unittest.TestCase):
    """C-S-n17: the ids the hook records with no label are in retro's deny-zero list, read from the hook's own text."""

    def hook_ids(self):
        """Return each literal rule id loop_gate_hook.py hands to refuse() itself."""
        with open(os.path.join(SCRIPTS, "loop_gate_hook.py"), encoding="utf-8") as handle:
            calls = [row for row in handle.read().splitlines() if "refuse(" in row]
        return set(re.findall(r'\["([a-z-]+)"\]', "\n".join(calls)))

    def test_the_hook_records_these_four_ids_and_the_gate_seen_labels_hold_none_of_them(self):
        self.assertEqual(self.hook_ids(), {"moved-top", "powershell", "gate-refusal", "timeout"})
        for name in self.hook_ids():
            self.assertNotIn(name, gate_seen.LABELS)

    def test_retro_names_every_one_and_still_reads_the_labels_from_the_file(self):
        text = read("retro", "SKILL.md")
        for name in self.hook_ids():
            self.assertIn(f"`{name}`", text, name)
        self.assertIn("`LABELS` tuple of `scripts/gate_seen.py` read from the file (never from memory)", text)

    def test_the_gate_counts_an_id_it_has_no_label_for_under_other(self):
        self.assertEqual(gate_seen.rule_ids("- not a known label: x"), [gate_seen.OTHER])
        self.assertEqual(gate_seen.rule_ids("- secret files: .env"), ["secret files"])


class BuildNamesTheLayout(unittest.TestCase):
    """C-S-n18: run_in_worktree.py works only in a layout-2 item session, and build says so."""

    def test_the_script_stops_with_no_work_checkout_and_the_skill_names_that_stop(self):
        code, out, err = run_script("run_in_worktree.py", "echo", "hi", env={ITEM: "1", "CLAUDE_PROJECT_DIR": ""})
        self.assertNotEqual(code, 0)
        self.assertIn("no work checkout for this session (layout 1", out + err)
        text = read("build", "references", "before-first-task.md")
        self.assertIn("It works only in layout 2: in layout 1, or with no feature on the session, it stops with "
                      '"no work checkout for this session"', text)

    def test_the_session_that_is_not_an_item_session_is_still_named_as_refused(self):
        self.assertIn("any session that is not an item session", read("build", "references", "before-first-task.md"))


class ItemSessionsAreJudgedOnEveryBranch(base.Blind):
    """C-S-n20: the rules text says item sessions are judged on every branch, and the gate does so."""

    def test_a_secret_file_commit_on_a_plain_branch_is_refused_in_an_item_session_and_silent_in_a_persons(self):
        plain = bashed(self.plain)
        self.git("commit", "-q", "--allow-empty", "-m", "start", repo=plain)
        self.git("checkout", "-q", "-b", "work", repo=plain)
        write(plain, ".env", "TOKEN=x\n")
        command = f"git -C {plain} add .env && git -C {plain} commit -m s"
        person = {**self.env, ITEM: ""}
        self.assertIn("secret files", self.hook(command, env={**self.env, ITEM: "1"}) or "")
        self.assertIsNone(self.hook(command, env=person))

    def test_the_rules_text_no_longer_says_nowhere_else(self):
        text = read("rules", "SKILL.md")
        self.assertNotIn("on `loop/` branches and nowhere else", text)
        self.assertIn("on `loop/` branches and in every item session the driver starts (on any branch)", text)


if __name__ == "__main__":
    unittest.main()
