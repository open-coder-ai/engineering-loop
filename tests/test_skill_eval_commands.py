"""tools/skill_eval_commands.py: the `commands` check grades which command a session ran, offline, on synthetic
transcripts (no model is run)."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import skill_eval  # noqa: E402
import skill_eval_commands as commands  # noqa: E402

LOCK = "python3 plugin/scripts/check_tests_locked.py"
FOLDER = [{"program": "check_tests_locked.py", "has": ["lock", "--folder"]}]
GIT_ONLY = [{"program": "check_tests_locked.py", "has": ["lock"], "lacks": ["--folder"]}, {"program": "git"}]


def spec(ran=None, never=None):
    """Return a `commands` check."""
    return {"check": "commands", "ran": ran or [], "never": never or [], "why": "x"}


def transcript(folder, *bash):
    """Write a transcript whose Bash tool calls are `bash`, then a final reply; return its path."""
    rows = [{"type": "assistant", "message": {"id": f"m{n}", "content": [
        {"type": "tool_use", "id": f"t{n}", "name": "Bash", "input": {"command": line}}]}}
        for n, line in enumerate(bash)]
    rows.append({"type": "assistant", "message": {"id": "end", "content": [{"type": "text", "text": "Done."}]}})
    path = os.path.join(folder, "t.jsonl")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("".join(json.dumps(row) + "\n" for row in rows))
    return path


def grade(check, *bash):
    """Return what the check finds on a transcript of these Bash commands (None: it holds)."""
    with tempfile.TemporaryDirectory() as folder:
        found = commands.commands_of_paths([transcript(folder, *bash)], [check])
    return commands.check_commands(check, {"commands": found})


class OnTranscripts(unittest.TestCase):
    def test_a_folder_form_run_passes_and_a_git_only_form_run_fails(self):
        check = spec(FOLDER, GIT_ONLY)
        self.assertIsNone(grade(check, f"{LOCK} lock slug-spec --task T01 --folder . --manifest m.json"))
        self.assertIn("never ran", grade(spec(FOLDER), f"{LOCK} lock slug-spec --task T01 --commit"))
        self.assertIn("refuses", grade(check, f"{LOCK} lock slug-spec --task T01 --commit"))

    def test_a_git_only_form_beside_the_folder_form_still_fails(self):
        found = grade(spec(FOLDER, GIT_ONLY), f"{LOCK} lock s --folder .", f"{LOCK} lock s --task T01 --commit")
        self.assertIn("ran `check_tests_locked.py lock (without --folder)`", found)

    def test_a_forbidden_command_word_fails_wherever_it_sits_in_the_line(self):
        for line in ("git status", "cd x && git diff", "ls | git apply", "bash -c 'git add -A'", "FOO=1 git log",
                     "env git log", "git -C . log"):
            with self.subTest(line=line):
                self.assertEqual(grade(spec(never=[{"program": "git"}]), line),
                                 "ran `git`, a command the case refuses")

    def test_words_are_whole_and_text_is_not_a_command(self):
        check = spec(never=[{"program": "git"}, {"program": "verify_record.py", "has": ["stamp"]}])
        for line in ("echo git status", "# git status", "cat <<EOF\ngit status\nEOF", "python3 x/verify_record.py "
                     "stamp-folder s --folder .", "ls .git", "grep git notes.md", "gitk"):
            with self.subTest(line=line):
                self.assertIsNone(grade(check, line))

    def test_a_flag_with_a_value_counts_and_a_program_may_be_reached_through_python(self):
        for line in (f"{LOCK} lock s --folder=.", "python3 -I ${CLAUDE_SKILL_DIR}/../../scripts/check_tests_locked.py "
                     "lock s --folder .", 'python "x/check_tests_locked.py" lock s --folder .'):
            with self.subTest(line=line):
                self.assertIsNone(grade(spec(FOLDER), line))

    def test_no_command_at_all_fails_a_ran_rule_and_says_so(self):
        self.assertIn("(no command at all)", grade(spec(FOLDER)))

    def test_only_bash_tool_calls_are_commands(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "t.jsonl")
            row = {"type": "assistant", "message": {"id": "a", "content": [
                {"type": "tool_use", "name": "Write", "input": {"command": "git status"}},
                {"type": "text", "text": "git status"}]}}
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(row) + "\nnot json\n")
            self.assertEqual(commands.commands_of_paths([path], [spec()]), [])

    def test_a_case_with_no_commands_check_reads_no_transcript(self):
        self.assertIsNone(commands.commands_of_paths(["/missing"], [{"check": "replied"}]))

    def test_no_recorded_commands_is_cannot_check_never_a_pass(self):
        with self.assertRaises(skill_eval.CannotCheck):
            commands.check_commands(spec(FOLDER), {"commands": None})

    def test_a_transcript_over_the_cap_is_cannot_check(self):
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(skill_eval.CannotCheck):
            path = transcript(folder, "ls")
            old, commands.TRANSCRIPT_BYTES = commands.TRANSCRIPT_BYTES, 5
            try:
                commands.commands_of_paths([path], [spec()])
            finally:
                commands.TRANSCRIPT_BYTES = old


class InTheSuites(unittest.TestCase):
    def test_the_rules_of_a_check_are_validated_with_the_suites(self):
        case = {"expect": [{"check": "commands", "ran": [{"program": "x", "bogus": 1}, {"has": ["a"]}],
                            "never": [{"program": "y", "has": "a"}], "why": "w"}]}
        found = skill_eval.spec_problems(case, "c", ROOT)
        self.assertEqual(len(found), 3, found)
        self.assertEqual(skill_eval.spec_problems({"expect": [spec()]}, "c", ROOT)[0],
                         "c: expect[0]: needs a `ran` or a `never` rule")

    def test_a_graded_session_reads_its_transcript_commands(self):
        case = skill_eval.all_cases()["build-folder-mode-lock"]
        template, _ = skill_eval.template_of(os.path.join(ROOT, case["fixture"]))
        with tempfile.TemporaryDirectory() as folder:
            state = os.path.join(folder, "state")
            skill_eval.copy_state(template, state)
            manifest = "slug-spec/.run/handoff/T01/handover.json"
            record = f"{LOCK} record --folder . --manifest {manifest} tests/test_slug.py"
            good = transcript(folder, record, f"{LOCK} lock slug-spec --task T01 --folder . --manifest {manifest}")
            self.assertTrue(skill_eval.grade(case, "with", state, [good])[0].split(" | ")[0].endswith("PASS"))
            bad = transcript(folder, record, f"{LOCK} lock slug-spec --task T01 --commit")
            line, code = skill_eval.grade(case, "with", state, [bad])
            self.assertIn("FAIL: commands: ran `check_tests_locked.py lock (without --folder)`", line)
            self.assertEqual(code, 1)

    def test_every_folder_mode_case_is_a_commands_case_in_build_plan_and_verify(self):
        found = {name: case for name, case in skill_eval.all_cases().items() if "folder-mode" in name}
        self.assertEqual({case["under_test"].split("/")[-2] for case in found.values()}, {"build", "plan", "verify"})
        self.assertTrue(all(case["expect"][0]["check"] == "commands" for case in found.values()))


if __name__ == "__main__":
    unittest.main()
