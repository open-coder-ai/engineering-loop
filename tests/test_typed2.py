"""TYPED-2: no skill sends a person to a terminal for a step the app's prompt can carry; `folder_backend.py snapshot`
is a person's step (an Allow prompt), refused with no person, and the skills' commands are the ones the hook reads."""
import glob
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, own_scripts, run_script

sys.path.insert(0, SCRIPTS)
import person_step  # noqa: E402
import person_step_lead  # noqa: E402
from helpers import person_only  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "plugins", "engineering-loop", "skills")
IN_SCOPE = tuple(sorted(  # setup/SKILL.md keeps the Chock block typed, on purpose
    os.path.relpath(path, SKILLS).replace(os.sep, "/") for pattern in
    ("dry-run/**/*.md", "run/**/*.md", "project-lead/**/*.md", "rules/SKILL.md", "rules/project-split.md",
     "rules/project-mode.md", "rules/folder-mode.md", "rules/references/*.md")
    for path in glob.glob(os.path.join(SKILLS, pattern), recursive=True)))
ALLOWED_TYPED = "setup/SKILL.md"  # the Chock repo block, typed on purpose (ES-8)
# These two sentences, and no other: each is read after a refusal where the app's prompt cannot carry the step (it was
# refused again, or the permission mode assures no prompt), so the person's terminal is what is left.
NO_PROMPT_LEFT = {"rules/references/gate-person.md": (
    "If it is refused again, ask the person to run it in their own terminal.",
    'call to one": the person switches to default, acceptEdits, auto or plan mode, or runs it in their own terminal.')}
MODES_THAT_ASK = ("auto", "default", "acceptEdits", "plan")
MODES_WITHOUT_PROMPT = ("bypassPermissions", "dontAsk", None, "")
AGENT = {"CLAUDECODE": "1", person_step.SESSION_ENV: "s-1"}
PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}


def text_of(name):
    """Return a skill file's text, line breaks folded to spaces."""
    with open(os.path.join(SKILLS, *name.split("/")), encoding="utf-8") as handle:
        return re.sub(r"\s+", " ", handle.read())


def beyond_the_exception(name):
    """Return the terminal sentences of a skill file that the exception for a refused prompt does not name."""
    return [sentence for sentence in terminal_sentences(text_of(name)) if sentence not in NO_PROMPT_LEFT.get(name, ())]


def terminal_sentences(text):
    """Return each sentence that sends a person to a terminal to do something (their own, a terminal, their shell).

    A sentence that only says where a control is not an instruction ("Only the person's own terminal and the final pull
    request a person merges are the control"), so a terminal needs a verb of doing beside it.
    """
    doing = r"\b(?:run|runs|type|types|open|give|approve|approves|take|start|starts)\b.{0,160}?"
    where = r"\bin (?:their |your |a |the person's |a person's )?(?:own )?terminal"
    return [sentence for sentence in re.split(r"(?<=\.)\s", re.sub(r"\s+", " ", text))
            if "person's shell" in sentence or re.search(doing + where, sentence, re.IGNORECASE)]


class TheScan(unittest.TestCase):
    """The check that finds a terminal sentence finds one, and passes the form that says the prompt carries the step."""

    def test_a_sentence_that_sends_a_person_to_a_terminal_is_found(self):
        for bad in ("A person runs `project_run.py unpark --feature x` in their own terminal.",
                    "Give the person the command to run in their own terminal; do not run it yourself.",
                    "Run it in a terminal.", "written as one command in the person's shell."):
            self.assertTrue(terminal_sentences(bad), bad)

    def test_a_sentence_that_only_says_where_the_control_is_passes(self):
        self.assertEqual(terminal_sentences("Only the person's own terminal and the final pull request a person merges "
                                            "are the control."), [])

    def test_the_form_that_names_the_prompt_passes(self):
        for good in ("A person allows `project_run.py unpark --feature x` at the app's permission prompt.",
                     "Run `folder_backend.py snapshot` with your Bash tool; the person's Allow is the snapshot.",
                     "When the person says to go ahead, run the command yourself as a background command."):
            self.assertEqual(terminal_sentences(good), [], good)

    def test_no_in_scope_skill_file_sends_a_person_to_a_terminal(self):
        for name in IN_SCOPE:
            self.assertEqual(beyond_the_exception(name), [], name)

    def test_each_sentence_of_the_exception_still_stands_and_nothing_else_passes_by_it(self):
        for name, sentences in NO_PROMPT_LEFT.items():
            self.assertEqual(tuple(terminal_sentences(text_of(name))), sentences, name)

    def test_no_skill_and_no_rules_file_sends_a_person_to_a_terminal_but_the_chock_block_of_setup(self):
        names = sorted(os.path.relpath(path, SKILLS).replace(os.sep, "/")
                       for path in glob.glob(os.path.join(SKILLS, "**", "*.md"), recursive=True))
        self.assertIn("rules/folder-mode.md", names)
        self.assertIn("setup/SKILL.md", names)
        for name in names:
            found = beyond_the_exception(name)
            if name == ALLOWED_TYPED:
                self.assertTrue(found, "the one allowed block is gone: drop the exception")
            else:
                self.assertEqual(found, [], name)

    def test_a_run_records_its_models_with_run_models_not_on_the_settings_line(self):
        text = text_of("run/references/full.md")
        self.assertNotRegex(text, r"record the answers on the settings file's \"Models\" line")
        self.assertIn("record the answers with `run_models.py record`", text)


class TheRefusalsTheDriverPrints(unittest.TestCase):
    """The driver's own refusal text offers the prompt, not a terminal."""

    def test_a_person_stop_is_lifted_at_the_prompt_in_both_refusals(self):
        for name in ("project_run.py", "project_run_stop.py"):
            with open(os.path.join(SCRIPTS, name), encoding="utf-8") as handle:
                text = re.sub(r"\s+", " ", handle.read())
            self.assertIn("--lift-stop {WHERE}", text, name)
            self.assertNotIn("{WHERE} in their own terminal", text, name)
            self.assertNotIn("in their own terminal, or", text, name)


class TheCommandsTheSkillsGive(unittest.TestCase):
    """What the skills now tell the agent to run itself, and the snapshot command they print."""

    def test_dry_run_runs_the_driver_itself_after_the_person_says_go(self):
        text = text_of("dry-run/references/project-case.md")
        self.assertNotIn("do not run it yourself", text)
        self.assertNotIn("Then tell them to run `dry_run.py report`", text)
        self.assertIn("then, when the person says to go ahead, run the command yourself as a background command", text)
        self.assertIn("approved by a person's Allow at the app's permission prompt (`check_backlog.py approve`)", text)

    def test_run_runs_the_preflight_check_itself_as_project_lead_does(self):
        text = text_of("run/references/full.md")
        self.assertNotRegex(text, r"a person runs `[^`]*preflight\.py")
        self.assertRegex(text, r"Project mode: run `[^`]*preflight\.py\" check \[project folder\]` yourself")
        self.assertRegex(text_of("project-lead/references/start.md"),
                         r"`python \"[^`]*preflight\.py\" check \[specs repo\]/\[project\]/\[split\]`; report each `fail`")

    def test_every_stop_and_reopen_a_lead_meets_is_run_at_the_prompt(self):
        lead = text_of("project-lead/SKILL.md")
        self.assertIn("until they have allowed `python [plugin scripts path]/project_run.py resume --lift-stop",
                      text_of("project-lead/references/stops.md"))
        self.assertIn("`onboard.py doctor --fix`, `folder_backend.py snapshot` and `specs_remote.py add`, run the same way.", lead)
        self.assertIn("`project_step.py reopen`, run at the permission prompt", text_of("project-lead/references/finish.md"))
        self.assertIn("allows the agent's call to `project_run.py unpark", text_of("rules/references/loop-rules.md"))

    def test_the_split_and_project_mode_files_name_no_terminal_step(self):
        split, mode = text_of("rules/project-split.md"), text_of("rules/project-mode.md")
        self.assertIn("a person runs `project_run.py amend --cancel --split S --repo R` (a person's step like `amend`)", split)
        self.assertIn("resume --approval HASH", split)
        self.assertIn("which you run as a background command once the person says to start", mode)

    def test_folder_mode_defines_the_snapshot_step_once_and_every_stage_points_at_it(self):
        text = text_of("rules/folder-mode.md")
        self.assertEqual(text.count("folder_backend.py\" --state"), 1)
        self.assertNotIn("only a person runs it", text)
        self.assertIn("It is a person's step", text)
        self.assertGreaterEqual(text.count("(Snapshot, above)"), 4)

    def test_the_snapshot_command_the_skill_prints_is_the_step_the_hook_reads(self):
        text = text_of("rules/folder-mode.md")
        shown = re.search(r"Run `(python \"\[plugin scripts path\]/folder_backend\.py\"[^`]*)`", text)
        line = shown.group(1).replace("[plugin scripts path]", "/p/skills/rules/../../scripts").replace(
            "[state folder]", "/s").replace("[project folder]", "/r")
        step = person_step.step_of(shlex.split(line))
        self.assertEqual(step[0], "folder_backend.py")
        self.assertEqual(step[1][0], "snapshot")
        self.assertEqual(person_step.step_of(shlex.split(line.replace(" snapshot ", " head ").replace(" /r", ""))), None)


class LeadWords(unittest.TestCase):
    """The command word is first, whichever way --state is written; any other first word is no step."""

    def test_state_moves_behind_the_command_in_both_spellings(self):
        self.assertEqual(person_step_lead.lead_words("folder_backend.py", ["--state", "/s", "snapshot", "/r"]),
                         ["snapshot", "/r", "--state", "/s"])
        self.assertEqual(person_step_lead.lead_words("folder_backend.py", ["--state=/s", "snapshot", "/r"]),
                         ["snapshot", "/r", "--state=/s"])
        self.assertEqual(person_step_lead.lead_words("onboard.py", ["doctor", "--fix"]), ["doctor", "--fix"])

    def test_an_abbreviation_or_another_word_first_is_no_step(self):
        for words in (["--sta", "/s", "snapshot", "/r"], ["--label", "x", "snapshot", "/r"], ["head"]):
            tokens = ["python3", "folder_backend.py", *words]
            self.assertIsNone(person_step.step_of(tokens), words)

    def test_only_snapshot_is_the_step(self):
        for command in ("head", "verify", "changed 1 2", "diff 1", "checkout 1 /d"):
            self.assertIsNone(person_step.step_of(["python3", "folder_backend.py", "--state", "/s", *command.split()]))
        self.assertIsNotNone(person_step.step_of(["python3", "folder_backend.py", "--state", "/s", "snapshot", "/r"]))


class TheHook(unittest.TestCase):
    """The hook asks for the snapshot where a prompt is assured, refuses it elsewhere, and ignores the other commands."""

    def setUp(self):
        """Give the hook its own loop folder."""
        home, work = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.addCleanup(work.cleanup)
        self.home, self.work = home.name, os.path.realpath(work.name)

    def answer(self, command, mode):
        """Send a pre-tool hook event and return its parsed answer, or None when the hook is silent."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.work, "session_id": "s-1",
                   "tool_use_id": "toolu_1", "tool_input": {"command": own_scripts(command)}}
        if mode is not None:
            payload["permission_mode"] = mode
        env = {"ENGINEERING_LOOP_HOME": self.home, "ENGINEERING_LOOP_SPECS": ""}
        code, out, err = run_script("loop_gate.py", "hook", env=env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out) if out.strip() else None

    def test_the_snapshot_asks_in_every_mode_that_asks_and_names_the_folder_and_the_store(self):
        for command in ("python3 ../scripts/folder_backend.py --state /work/store snapshot /work/proj",
                        "python3 ../scripts/folder_backend.py --state=/work/store snapshot /work/proj --label x"):
            for mode in MODES_THAT_ASK:
                said = self.answer(command, mode)
                self.assertEqual(said["hookSpecificOutput"]["permissionDecision"], "ask", (command, mode))
                self.assertIn("take a snapshot of /work/proj (store /work/store)", said["permissionDecisionReason"])

    def test_the_snapshot_is_refused_where_no_prompt_is_assured(self):
        for mode in MODES_WITHOUT_PROMPT:
            said = self.answer("python3 ../scripts/folder_backend.py --state /work/store snapshot /work/proj", mode)
            self.assertEqual(said["hookSpecificOutput"]["permissionDecision"], "deny", mode)

    def test_an_abbreviated_option_cannot_show_one_folder_and_snapshot_another(self):
        shown = self.answer("python3 ../scripts/folder_backend.py --state /s snapshot --lab /shown /real", "auto")
        self.assertIn("nothing: the script refuses these words", shown["permissionDecisionReason"])
        shown = self.answer("python3 ../scripts/folder_backend.py --state /s snapshot --max-e 5 /real", "auto")
        self.assertIn("nothing: the script refuses these words", shown["permissionDecisionReason"])

    def test_the_prompt_names_the_folder_the_parser_reads_and_the_correct_form_passes(self):
        said = self.answer("python3 ../scripts/folder_backend.py --state /s snapshot --label x --max-entries 5 /real",
                           "auto")
        self.assertIn("take a snapshot of /real (store /s)", said["permissionDecisionReason"])

    def test_the_other_commands_are_no_step(self):
        for command in ("head", "verify --anchor " + "a" * 64, "changed 1 2", "diff 1 2"):
            self.assertIsNone(self.answer(f"python3 ../scripts/folder_backend.py --state /work/store {command}", "auto"))


class TheScript(unittest.TestCase):
    """In an agent's shell the script snapshots only on the grant; in a person's terminal it always could."""

    def setUp(self):
        """A project folder, a store beside it, and a loop home of their own."""
        top = tempfile.mkdtemp(prefix="el-typed2-")
        self.addCleanup(shutil.rmtree, top, True)
        self.root, self.state = os.path.join(top, "proj"), os.path.join(top, "store")
        os.makedirs(self.root)
        with open(os.path.join(self.root, "a.txt"), "w", encoding="utf-8") as handle:
            handle.write("one\n")
        self.env = {"ENGINEERING_LOOP_HOME": os.path.join(top, "home")}
        self.words = ["--state", self.state, "snapshot", self.root]

    def grant(self, words=None):
        """Write the grant the hook writes for this line, as the prompt's Allow does."""
        with mock.patch.dict(os.environ, {**self.env, **AGENT}):
            person_step.write_grant("folder_backend.py", person_step_lead.lead_words("folder_backend.py",
                                    words or self.words), os.getcwd(), "python3 folder_backend.py", "toolu_1", "s-1")

    def stored(self):
        """Say whether the store holds a snapshot."""
        return os.path.exists(os.path.join(self.state, "log.jsonl"))

    def test_an_agents_shell_without_a_grant_is_refused_and_takes_no_snapshot(self):
        code, out, err = run_script("folder_backend.py", *self.words, env={**self.env, **AGENT})
        self.assertEqual(code, 2, out + err)
        self.assertIn("snapshot is for a person's own terminal, or the app's permission prompt", err)
        self.assertFalse(self.stored())

    def test_a_fresh_grant_for_its_own_line_lets_an_agents_shell_snapshot_once(self):
        self.grant()
        code, out, err = run_script("folder_backend.py", *self.words, env={**self.env, **AGENT})
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("snapshot 1: 1 files", out)
        code, out, err = run_script("folder_backend.py", *self.words, env={**self.env, **AGENT})
        self.assertEqual(code, 2, out + err)
        self.assertIn("no grant from the app's permission prompt is waiting", err)

    def test_a_grant_for_another_folder_does_not_serve(self):
        self.grant(["--state", self.state, "snapshot", os.path.join(self.root, "elsewhere")])
        code, _, err = run_script("folder_backend.py", *self.words, env={**self.env, **AGENT})
        self.assertEqual(code, 2, err)
        self.assertIn("no grant from the app's permission prompt is waiting", err)
        self.assertFalse(self.stored())

    def test_the_other_commands_need_no_grant_in_an_agents_shell(self):
        self.grant()
        run_script("folder_backend.py", *self.words, env={**self.env, **AGENT})
        for command in (["head"], ["verify"], ["changed", "1"]):
            code, out, err = run_script("folder_backend.py", "--state", self.state, *command, env={**self.env, **AGENT})
            self.assertEqual(code, 0, out + err)

    @person_only
    def test_an_abbreviated_snapshot_option_is_refused_by_the_script(self):
        for option in (["--lab", "x"], ["--max-e", "5"]):
            code, _, err = run_script("folder_backend.py", "--state", self.state, "snapshot", *option, self.root,
                                      env={**self.env, **PERSON})
            self.assertEqual(code, 2, err)
        self.assertFalse(self.stored())
        code, out, err = run_script("folder_backend.py", "--state", self.state, "snapshot", "--label", "x",
                                    "--max-entries", "5", self.root, env={**self.env, **PERSON})
        self.assertEqual((code, err), (0, ""), out)

    def test_an_abbreviated_option_is_not_accepted(self):
        code, _, err = run_script("folder_backend.py", "--sta", self.state, "snapshot", self.root,
                                  env={**self.env, **PERSON})
        self.assertEqual(code, 2, err)
        self.assertFalse(self.stored())

    @person_only
    def test_a_persons_own_terminal_snapshots_as_it_always_did(self):
        code, out, err = run_script("folder_backend.py", *self.words, env={**self.env, **PERSON})
        self.assertEqual((code, err), (0, ""), out)
        self.assertTrue(self.stored())


if __name__ == "__main__":
    unittest.main()
