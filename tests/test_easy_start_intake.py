"""ES-2: intake leaves a folder that passes preflight, and a person can record one accepted preflight fail."""
import json
import os
import sys
import tempfile
import unittest

from helpers import SCRIPTS, bashed, run_script, write

sys.path.insert(0, SCRIPTS)
import check_backlog_consistency  # noqa: E402
import person_step  # noqa: E402
import person_step_text  # noqa: E402
import preflight_accept  # noqa: E402
import test_preflight  # noqa: E402
from helpers import person_only  # noqa: E402

PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}
AGENT = {**PERSON, "CLAUDECODE": "1"}
MISSING = "no-such-program-for-es2 1.0"


class Folder(test_preflight.Case):
    """A passing project folder, and the commands run against it."""

    def env(self, **more):
        """Return the environment for a run: the stand-in gh first on PATH, and a person's shell."""
        return {"PATH": self.tools + os.pathsep + os.environ["PATH"], **PERSON, **more}

    def preflight(self, *words, env=None):
        """Run preflight.py in the production repo and return (exit code, stdout, stderr)."""
        extra = ["--gh", self.gh, "--agent-command", self.agent_command(), "--specs", self.specs]
        return run_script("preflight.py", *words, *extra, cwd=self.repo, env=env or self.env())

    def sync(self):
        """Run sync_settings.py on the project folder; return (exit code, stdout, stderr)."""
        return run_script("sync_settings.py", self.folder, env=PERSON)

    def settings_text(self):
        """Return the settings file's text."""
        return test_preflight.read(os.path.dirname(self.settings), os.path.basename(self.settings))

    def accept(self, *words, env=None, check="7", by="Ana", reason="installed in CI only"):
        """Run accept-check for the folder; return (exit code, stdout)."""
        flags = ["--check", check, "--by", by, "--reason", reason]
        code, out, err = run_script("preflight_accept.py", "accept-check", self.folder, *flags, *words,
                                    cwd=self.repo, env=env or {**os.environ, **PERSON})
        return code, out + err


class Sensitive(Folder):
    """Intake writes the settings file's Sensitive paths from the rules.md it wrote (finding 12 of the first start)."""

    def settings_with(self, value):
        """Set the settings file's Sensitive paths line."""
        text = self.settings_text().replace("- Sensitive paths: secrets/**, .github/**\n", f"- Sensitive paths: {value}\n")
        write(os.path.dirname(self.settings), os.path.basename(self.settings), text)

    def test_sync_copies_the_list_so_check_12_passes_without_a_hand_edit(self):
        write(self.folder, "rules.md", "# Rules\n## Sensitive paths\nsrc/auth/**, infra/**\n")
        self.settings_with("none")
        self.approve()
        self.assertRegex(self.preflight("check", self.folder)[1], r"fail\s+12 sensitive")  # as the owner met it
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertIn("- Sensitive paths: src/auth/**, infra/**", self.settings_text())
        code, out, err = self.preflight("check", self.folder)
        self.assertRegex(out, r"pass\s+12 sensitive paths")

    def test_sync_keeps_the_template_placeholder_from_blocking(self):
        write(self.folder, "rules.md", "# Rules\n## Sensitive paths\nsecrets/**\n")
        self.settings_with("[globs, or none]   <!-- any change -->")
        self.assertEqual(self.sync()[0], 0)
        self.assertIn("- Sensitive paths: secrets/**\n", self.settings_text())

    def test_sync_writes_none_for_an_empty_list(self):
        write(self.folder, "rules.md", "# Rules\n## Sensitive paths\n[globs, or none]\n")
        self.settings_with("none")
        self.assertEqual(self.sync()[0], 0)
        self.assertIn("- Sensitive paths: none\n", self.settings_text())

    def test_sync_never_drops_a_path_the_settings_file_lists(self):
        write(self.folder, "rules.md", "# Rules\n## Sensitive paths\nsecrets/**\n")
        before = self.settings_text()
        code, out, _ = self.sync()
        self.assertEqual(code, 1)
        self.assertIn(".github/**", out)
        self.assertEqual(self.settings_text(), before)

    def test_check_names_a_difference_and_passes_when_they_match(self):
        self.assertEqual(check_backlog_consistency.sensitive_findings(self.folder), [])
        write(self.folder, "rules.md", "# Rules\n## Sensitive paths\nsecrets/**, .github/**, infra/**\n")
        found = check_backlog_consistency.sensitive_findings(self.folder)
        self.assertEqual(len(found), 1)
        self.assertIn("infra/**", found[0])
        self.assertIn("sync_settings.py", found[0])


class Outside(unittest.TestCase):
    """The Outside programs line is checked in the format the preflight reads."""

    def findings(self, value):
        """Return the findings for a preflight.md with this Outside programs value."""
        return check_backlog_consistency.outside_findings(f"- Outside programs: {value}\n")

    def test_an_entry_that_starts_with_no_program_name_is_found(self):
        self.assertEqual(len(self.findings("(python 3.11); node 20")), 1)
        self.assertEqual(len(self.findings("3.11 python")), 1)

    def test_correct_forms_and_placeholders_are_not_found(self):
        for value in ("python 3.11; node 20", "`python` 3.11", "git", "none", "python >=3.11; node 20.1+", "python, 3.9 or later; git, gh",
                      "[names only: name minimum-version, separated by semicolons, or none]",
                      "[to fill in]"):
            self.assertEqual(self.findings(value), [], value)

    def test_a_file_with_no_such_line_is_not_found(self):
        self.assertEqual(check_backlog_consistency.outside_findings("- Keys and accounts: none\n"), [])


class Draft(Folder):
    """preflight.py draft runs what intake can fix before it asks for the approval."""

    def test_draft_runs_the_gated_checks_with_no_approval_and_skips_the_three_that_need_one(self):
        os.remove(os.path.join(self.folder, "approval.json"))
        code, out, err = self.preflight("draft", self.folder)
        lines = {line.split()[1]: line.split()[0] for line in out.splitlines()[:13]}
        self.assertEqual((code, lines["1"], lines["11"], lines["13"]), (0, "skipped", "skipped", "skipped"), out + err)
        self.assertEqual([lines[n] for n in ("6", "7", "12")], ["pass", "skipped", "pass"])

    def test_draft_finds_a_fail_that_intake_wrote(self):
        os.remove(os.path.join(self.folder, "approval.json"))
        self.set_preflight(**{"Outside programs": MISSING})
        os.remove(os.path.join(self.folder, "approval.json"))
        code, out, _ = self.preflight("draft", self.folder)
        self.assertEqual(code, 1)
        self.assertRegex(out, r"fail\s+7 programs")

    def test_check_still_asks_for_the_approval(self):
        os.remove(os.path.join(self.folder, "approval.json"))
        code, out, _ = self.preflight("check", self.folder)
        self.assertEqual(code, 1)
        self.assertRegex(out, r"fail\s+1 approval")


class Accepted(Folder):
    """A person accepts one named fail; start and resume pass it as accepted and stop on any other."""

    def setUp(self):
        """Make check 7 fail: an outside program that is not installed."""
        super().setUp()
        self.set_preflight(**{"Outside programs": MISSING})

    def test_the_fail_is_a_fail_with_the_command_that_accepts_it_until_a_person_accepts_it(self):
        code, out, _ = self.preflight("check", self.folder)
        self.assertEqual(code, 1)
        self.assertRegex(out, r"fail\s+7 programs")
        self.assertIn("preflight_accept.py accept-check", out)

    @person_only
    def test_after_the_accept_the_check_passes_as_accepted_by_the_name_and_reason(self):
        self.assertEqual(self.accept()[0], 0)
        code, out, err = self.preflight("check", self.folder)
        self.assertEqual(code, 0, out + err)
        self.assertRegex(out, r"pass\s+7 programs: accepted by Ana: installed in CI only")
        self.assertNotIn("preflight_accept.py accept-check", out)

    def test_another_fail_still_stops_the_run(self):
        self.accept()
        write(self.folder, "rules.md", "# Rules\n## Sensitive paths\nsecrets/**, .github/**, infra/**\n")
        self.approve()
        code, out, _ = self.preflight("check", self.folder)
        self.assertEqual(code, 1)
        self.assertRegex(out, r"fail\s+12 sensitive paths")

    def test_a_changed_approval_voids_it(self):
        self.accept()
        write(self.folder, "decisions.md", "# Decisions\n## Allowed dependencies\nnone\n\nedited\n")
        self.approve()
        code, out, _ = self.preflight("check", self.folder)
        self.assertEqual(code, 1)
        self.assertRegex(out, r"fail\s+7 programs")

    @person_only
    def test_it_holds_for_that_split_and_that_check_only(self):
        self.accept()
        self.assertIsNone(preflight_accept.accepted(self.folder, 8))
        self.assertIsNone(preflight_accept.accepted(os.path.join(self.specs, "other"), 7))
        self.assertEqual(preflight_accept.accepted(self.folder, 7)["by"], "Ana")

    @person_only
    def test_the_checks_that_protect_the_approval_cannot_be_accepted(self):
        for number in ("1", "9", "12", "13", "99"):
            code, out = self.accept(check=number)
            self.assertEqual(code, 2, out)
            self.assertIn("cannot be accepted", out)
        self.assertIsNone(preflight_accept.accepted(self.folder, 12))

    @person_only
    def test_it_needs_a_name_and_a_reason_and_an_approved_folder(self):
        for kwargs in ({"reason": "  "}, {"by": ""}, {"reason": "line\nbreak"}):
            self.assertEqual(self.accept(**kwargs)[0], 2, kwargs)
        os.remove(os.path.join(self.folder, "approval.json"))
        self.assertEqual(self.accept()[0], 2)
        self.assertIsNone(preflight_accept.accepted(self.folder, 7))

    def test_an_agent_shell_cannot_accept_without_the_prompts_grant(self):
        code, out = self.accept(env={**os.environ, **AGENT})
        self.assertEqual(code, 1, out)
        self.assertIn("permission prompt", out)
        self.assertIsNone(preflight_accept.accepted(self.folder, 7))

    def test_an_agent_shell_accepts_on_the_grant_once(self):
        env = {**os.environ, **AGENT, person_step.SESSION_ENV: "s-1"}
        words = ["accept-check", self.folder, "--check", "7", "--by", "Ana", "--reason", "installed in CI only"]
        person_step.write_grant("preflight_accept.py", words, self.repo, "x", "toolu_1", "s-1")
        self.assertEqual(self.accept(env=env)[0], 0)
        self.assertEqual(self.accept(env=env)[0], 1)  # the grant served once

    @person_only
    def test_the_record_is_in_the_loop_home_and_not_in_the_split_folder(self):
        self.accept()
        record = os.path.join(os.environ["ENGINEERING_LOOP_HOME"], "close-review-accepted.json")
        with open(record, encoding="utf-8") as handle:
            held = json.load(handle)
        self.assertEqual(held["preflight"][os.path.realpath(self.folder)][0]["check"], 7)
        self.assertEqual(self.accept()[0], 0)  # again: replaces, not repeats
        with open(record, encoding="utf-8") as handle:
            self.assertEqual(len(json.load(handle)["preflight"][os.path.realpath(self.folder)]), 1)


class Prompt(unittest.TestCase):
    """The permission prompt names exactly what is accepted."""

    def test_the_step_is_a_persons_and_the_prompt_names_the_check_the_split_the_name_and_the_reason(self):
        words = ["accept-check", "/specs/demo/project", "--check", "11", "--by", "Ana", "--reason", "hook text in CI"]
        self.assertEqual(person_step.step_of(["python3", "/p/preflight_accept.py", *words]), ("preflight_accept.py", words))
        reason = person_step_text.ask_reason("preflight_accept.py", words)
        for text in ("check 11 of /specs/demo/project", "by Ana", "hook text in CI", "Deny and it does not run"):
            self.assertIn(text, reason)


class HookAsks(unittest.TestCase):
    """The plugin's own hook sends the step to the permission prompt, and a Deny leaves nothing recorded."""

    def answer(self, command, mode="auto"):
        """Send a pre-tool hook event for a command; return the hook's answer, or None when it is silent."""
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as work:
            payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": work, "session_id": "s-1",
                       "tool_use_id": "toolu_1", "tool_input": {"command": command}, "permission_mode": mode}
            code, out, err = run_script("loop_gate.py", "hook", env={"ENGINEERING_LOOP_HOME": home,
                                                                       "ENGINEERING_LOOP_SPECS": ""},
                                        stdin=json.dumps(payload))
            self.assertEqual(code, 0, err)
            self.assertFalse(os.path.exists(os.path.join(home, "close-review-accepted.json")))  # Deny: nothing written
            return json.loads(out) if out.strip() else None

    def test_the_hook_asks_and_names_what_is_accepted(self):
        command = (f"python3 {bashed(SCRIPTS)}/preflight_accept.py accept-check /specs/demo/project --check 11 --by Ana "
                   "--reason 'hook text is not in the json'")
        said = self.answer(command)
        self.assertEqual(said["hookSpecificOutput"]["permissionDecision"], "ask")
        for text in ("preflight_accept.py accept-check", "check 11 of /specs/demo/project", "by Ana"):
            self.assertIn(text, said["permissionDecisionReason"])


if __name__ == "__main__":
    unittest.main()
