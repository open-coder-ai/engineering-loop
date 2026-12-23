"""INTAKE-FIX: the commands the idea-to-pr and import-spec skills give run as written, and a person's step reaches the
person as an Allow prompt (review C-S, S-I1, S-I2, S-I3, S-I7, S-I8)."""
import glob
import json
import os
import re
import shlex
import sys
import tempfile
import unittest

from helpers import SCRIPTS, run_script, write
from import_spec_helpers import Case, read
from test_preflight_layout2 import Layout2

sys.path.insert(0, SCRIPTS)
import person_step  # noqa: E402
import preflight  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "plugins", "engineering-loop", "skills")
TEMPLATES = os.path.join(SCRIPTS, "import_spec_templates")
PLUGIN_PATH = "[plugin scripts path]"
FULL = "[specs repo]/[project]/[split]"
FOLDER_SCRIPTS = ("preflight.py", "sync_settings.py", "check_backlog.py", "preflight_accept.py")


def text_of(name):
    """Return a skill file's text, line breaks folded to spaces."""
    with open(os.path.join(SKILLS, *name.split("/")), encoding="utf-8") as handle:
        return re.sub(r"\s+", " ", handle.read())


def spans(text):
    """Return each inline code span of a skill file that runs python, as its words (the two placeholders made words)."""
    found = []
    for span in re.findall(r"`([^`]*python[^`]*)`", text):
        try:
            found.append(shlex.split(span.replace(PLUGIN_PATH, "SCRIPTS").replace("[specs repo]", "SPECS")))
        except ValueError:
            continue
    return found


class AcceptCheckIsAPrompt(unittest.TestCase):
    """S-I1: a person's step the skills give is written with no live `$`, which the hook refuses before it asks."""

    def test_no_skill_names_a_persons_step_with_a_live_dollar_word(self):
        bad = []
        for path in sorted(glob.glob(os.path.join(SKILLS, "*", "*.md")) + glob.glob(os.path.join(SKILLS, "*", "*", "*.md"))):
            with open(path, encoding="utf-8") as handle:
                text = re.sub(r"\s+", " ", handle.read())
            for words in spans(text):
                if person_step.step_of(words) and any(person_step.LIVE.search(word) for word in words):
                    bad.append(f"{os.path.relpath(path, SKILLS)}: {' '.join(words)}")
        self.assertEqual(bad, [])

    def test_the_scan_finds_the_form_the_hook_refuses_and_passes_the_one_it_asks_about(self):
        live = spans('`python "${CLAUDE_SKILL_DIR}/../../scripts/preflight_accept.py" accept-check x --check 7`')
        full = spans("`python [plugin scripts path]/preflight_accept.py accept-check x --check 7`")
        self.assertTrue(person_step.step_of(live[0]) and person_step.step_of(full[0]))
        self.assertTrue(any(person_step.LIVE.search(word) for word in live[0]))
        self.assertFalse(any(person_step.LIVE.search(word) for word in full[0]))

    def test_the_accept_check_line_of_the_intake_skill_is_the_plain_form(self):
        text = text_of("idea-to-pr/references/lead.md")
        self.assertIn(f"python {PLUGIN_PATH}/preflight_accept.py accept-check {FULL} --check [N] --by [name] --reason [why]",
                      text)
        self.assertNotIn("CLAUDE_SKILL_DIR}/../../scripts/preflight_accept.py", text)


class TheHook(unittest.TestCase):
    """The hook asks for the plain form and refuses the one with a live word (the cause of S-I1)."""

    def answer(self, command):
        """Return the hook's decision for a command run in a scratch folder in the default permission mode."""
        with tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory() as home:
            payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": os.path.realpath(work),
                       "session_id": "s-1", "tool_use_id": "toolu_1", "permission_mode": "default",
                       "tool_input": {"command": command}}
            code, out, err = run_script("loop_gate.py", "hook", env={"ENGINEERING_LOOP_HOME": home,
                                                                    "ENGINEERING_LOOP_SPECS": ""},
                                        stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out.strip() else None

    def test_accept_check_asks_written_out_and_is_refused_with_a_live_word(self):
        rest = "accept-check proj/split --check 7 --by Pat --reason fine"
        script = os.path.join(SCRIPTS, "preflight_accept.py")
        self.assertEqual(self.answer(f"python3 {script} {rest}"), "ask")
        self.assertEqual(self.answer(f'python3 "${{CLAUDE_SKILL_DIR}}/../../scripts/preflight_accept.py" {rest}'), "deny")


class TheFolderIsWrittenInFull(Layout2):
    """S-I2: `[project]/[split]` read from the production repo is the wrong folder; the skill names the specs repo."""

    def test_a_relative_project_and_split_from_the_production_repo_is_a_folder_that_is_not_there(self):
        relative = os.path.join(os.path.basename(self.repo), "release-1")
        before = os.getcwd()
        os.chdir(self.repo)
        try:
            with self.assertRaises(preflight.CouldNot) as caught:
                self.context(relative)
            self.assertIn("cannot read", str(caught.exception))
            self.assertIn("the specs repo", str(caught.exception))  # it says where the folder is looked for
            self.assertEqual(self.context(self.split)["folder"], self.split)  # the folder written out in full reads
        finally:
            os.chdir(before)

    def test_sync_settings_names_a_missing_folder_not_a_missing_setup(self):
        code, _, err = run_script("sync_settings.py", os.path.join("nowhere", "release-1"), cwd=self.repo)
        self.assertEqual(code, 2)
        self.assertNotIn("run setup first", err)
        self.assertIn("no folder", err)

    def test_sync_settings_in_full_from_the_production_repo_writes_the_line(self):
        write(self.project, "engineering-loop.md", "# engineering-loop.md: settings\n- Sensitive paths: none\n")
        code, out, err = run_script("sync_settings.py", self.split, cwd=self.repo)
        self.assertEqual(code, 0, out + err)

    def test_the_intake_skill_writes_each_folder_in_full(self):
        folder = os.path.join(SKILLS, "idea-to-pr")
        names = sorted(glob.glob(os.path.join(folder, "*.md")) + glob.glob(os.path.join(folder, "references", "*.md")))
        text = " ".join(text_of("idea-to-pr/" + os.path.relpath(path, folder).replace(os.sep, "/")) for path in names)
        bad = []
        for words in spans(text):
            for index, word in enumerate(words):
                script = os.path.basename(word)
                if script in FOLDER_SCRIPTS and index + 1 < len(words):
                    folder = next((one for one in words[index + 1:] if "[project]" in one or "SPECS" in one), "")
                    if folder and not folder.startswith("SPECS/"):
                        bad.append(f"{script}: {folder}")
        self.assertEqual(bad, [])
        self.assertIn("from the production repo", text)  # preflight's own commands still run from there
        self.assertIn(f"preflight.py\" repo {FULL}", text)
        self.assertIn(f"sync_settings.py\" {FULL}", text)


class ImportSpecDraftText(Case):
    """S-I7: an unfilled draft passes `check_backlog.py check` and `publish`; the skill and the draft say so."""

    def test_publish_writes_a_draft_full_of_to_fill_in_marks_and_check_passes_it(self):
        stage = self.stage("bmad")
        self.assertIn("[to fill in]", read(stage, "preflight.md"))
        code, out, err = run_script("import_spec_publish.py", "publish", stage, "--out", os.path.join(self.tmp, "p"),
                                    cwd=self.cwd)
        self.assertEqual(code, 0, out + err)
        code, out, err = run_script("check_backlog.py", "check", os.path.join(self.tmp, "p"), cwd=self.cwd)
        self.assertEqual(code, 0, out + err)
        self.assertIn("the safety checks pass", out)

    def test_the_skill_does_not_say_publish_or_check_refuses_an_unfilled_draft(self):
        text = text_of("import-spec/SKILL.md")
        self.assertNotIn("refuses any finding but the `[to fill in]` ones", text)
        self.assertNotIn("or any `check_backlog.py` finding other than the `[to fill in]` ones", text)
        self.assertNotIn("It refuses an unfilled draft", text)
        self.assertNotIn("the only findings expected are the `[to fill in]` ones", text)
        self.assertIn("passes a draft with `[to fill in]` marks", text)
        self.assertIn("any finding", text)  # publish still refuses every finding there is

    def test_the_draft_does_not_promise_that_check_backlog_refuses_it(self):
        names = [os.path.join(TEMPLATES, "preflight.md")] + glob.glob(os.path.join(ROOT, "tests", "fixtures",
                                                                                   "import_spec", "expected", "*",
                                                                                   "preflight.md"))
        for name in names:
            with open(name, encoding="utf-8") as handle:
                self.assertNotIn("check_backlog.py refuses the folder until they are filled", handle.read(), name)


class FinishText(unittest.TestCase):
    """S-I8: `finish` writes no record while a blocking close finding is open (tests/test_project_close_finish.py)."""

    def test_the_skill_says_what_finish_writes_and_when_it_writes_none(self):
        text = text_of("idea-to-pr/references/finish.md")
        self.assertNotIn("the record is still written when the branch is green, so carry on and say so", text)
        self.assertIn("the record is written when the branch is green and no blocking close finding is open", text)
        self.assertIn("`finish: refused`", text)
        self.assertIn("writes no record", text)


class SpecsRemote(unittest.TestCase):
    """S-I3, then SPECS-REMOTE-STEP: the specs repo gets its remote by a person's step, and the skill and the check
    name that step."""

    def test_the_skill_names_the_step_and_not_a_way_round_the_gate(self):
        text = text_of("idea-to-pr/references/repository-features.md")
        self.assertNotIn("Give the specs repo a remote the same way the person's prompts go", text)
        self.assertNotIn("no command of the loop adds a remote to the specs repo", text)
        self.assertIn("`python [plugin scripts path]/specs_remote.py add [specs repo] [address]`", text)
        self.assertIn("the gate refuses `git remote add` there", text)

    def test_check_3_does_not_send_a_person_to_type_a_command(self):
        with open(os.path.join(SCRIPTS, "preflight_repo.py"), encoding="utf-8") as handle:
            text = re.sub(r"\s+", " ", handle.read())
        self.assertNotIn("a person must add one: git remote add origin <url>", text)


if __name__ == "__main__":
    unittest.main()
