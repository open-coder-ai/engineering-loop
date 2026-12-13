"""Tests that each non-Claude headless.json entry renders its documented argv and strict never auto-approves."""
import json
import os
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(SCRIPTS)))
HEADLESS = os.path.join(SCRIPTS, "headless.json")
# Flags and mode words that approve every call without asking, across the agents named in the plan.
AUTO_APPROVE_FLAGS = (
    "--yolo", "-y", "--dangerously-bypass-approvals-and-sandbox", "--allow-all-tools", "--allow-all", "--force",
    "--auto", "--approve-for-me", "--not-so-yolo", "--dangerously-skip-permissions", "--full-auto")
AUTO_APPROVE_MODES = ("yolo", "bypassPermissions", "auto", "acceptEdits", "dangerously-bypass", "full-auto")
# Documented argv, per agent and mode, for the prompt "P" and the commands ["git status"].
EXPECTED = {
    "gemini": {
        "strict": ["gemini", "-p", "P", "--approval-mode", "default", "--output-format", "json", "--allowed-tools",
                   "read_file,glob,grep_search,list_directory,replace,write_file,activate_skill"],
        "auto": ["gemini", "-p", "P", "--approval-mode", "auto_edit", "--output-format", "json", "--allowed-tools",
                 "read_file,glob,grep_search,list_directory,replace,write_file,activate_skill"]}}
# Agents asked for and left without an entry: the vendor text read does not document all three of a prompt argument,
# a deny-by-default mode and a way to restrict tools or commands. Each reason is the evidence (read 2026-12-13).
NO_ENTRY = {
    "codex": "codex exec takes the prompt and --sandbox read-only|workspace-write, but the source read (openai/codex "
             "codex-rs/exec, utils/cli) has no per-run flag that restricts tools or commands (execpolicy rules are "
             "files) and no text that an approval is refused in exec; the docs site was unreachable",
    "opencode": "opencode run takes the prompt and --auto approves what is not denied, but the permissions page only "
                "says non-interactive clients decide how to treat an ask, and rules live in a config file, not a flag",
    "copilot": "copilot -p, --allow-tool, --deny-tool and --available-tools exist in the changelog, but no text read "
               "says a call that would prompt is refused in -p; the docs site was unreachable",
    "cursor": "the Cursor CLI docs were unreachable from the session's network, so nothing is documented to rely on"}


def entries():
    """Return headless.json's entries."""
    with open(HEADLESS, encoding="utf-8") as handle:
        return json.load(handle)


def vendors_headless():
    """Return the agents tools/vendors.json carries headless entries for."""
    with open(os.path.join(ROOT, "tools", "vendors.json"), encoding="utf-8") as handle:
        return {name for name, vendor in json.load(handle).items() if "headless" in vendor}


class DocumentedArgv(unittest.TestCase):
    """Each agent beyond Claude renders the argv its vendor's text documents."""

    def test_every_other_entry_has_an_expected_argv_in_both_modes(self):
        self.assertEqual(sorted(set(entries()) - {"claude"}), sorted(EXPECTED))

    def test_each_entry_renders_the_documented_argv(self):
        for agent, modes in EXPECTED.items():
            for mode, argv in modes.items():
                with self.subTest(agent=agent, mode=mode):
                    self.assertEqual(project_run.session_argv(agent, "P", ["git status"], permissions=mode), argv)

    def test_the_project_commands_are_not_passed_in_a_list_that_has_no_bash_form(self):
        for agent in EXPECTED:
            argv = project_run.session_argv(agent, "P", ["git status"], permissions="strict")
            self.assertNotIn("Bash", " ".join(argv), agent)
            self.assertNotIn("git status", " ".join(argv), agent)

    def test_a_limit_the_vendor_has_no_flag_for_is_refused(self):
        for agent in EXPECTED:
            for unit in ("turns", "usd"):
                with self.subTest(agent=agent, unit=unit), self.assertRaises(project_run.Refused):
                    project_run.session_argv(agent, "P", ["git status"], limits={unit: 3}, permissions="strict")

    def test_an_unknown_permission_is_refused(self):
        for agent in EXPECTED:
            with self.assertRaises(project_run.Refused):
                project_run.session_argv(agent, "P", ["git status"], permissions="loose")


class StrictNeverApproves(unittest.TestCase):
    """strict is a deny-by-default word, never a flag or mode that approves everything."""

    def test_no_entry_carries_an_auto_approve_flag_in_its_command_or_limits(self):
        for agent, entry in entries().items():
            words = list(entry["command"]) + [word for flag in entry.get("limits", {}).values() for word in flag]
            for flag in AUTO_APPROVE_FLAGS:
                self.assertNotIn(flag, words, f"{agent} command carries {flag}")

    def test_strict_maps_to_no_auto_approve_mode_and_differs_from_auto(self):
        for agent, entry in entries().items():
            strict = entry["permission_modes"]["strict"]
            self.assertNotIn(strict, AUTO_APPROVE_MODES, agent)
            self.assertNotIn(strict, AUTO_APPROVE_FLAGS, agent)
            self.assertNotEqual(strict, entry["permission_modes"]["auto"], agent)

    def test_a_rendered_strict_session_has_no_auto_approve_word(self):
        for agent in entries():
            argv = project_run.session_argv(agent, "P", ["git status"], permissions="strict")
            for word in argv:
                self.assertNotIn(word, AUTO_APPROVE_FLAGS, f"{agent}: {word}")
                self.assertNotIn(word.lower(), ("yolo", "bypasspermissions"), f"{agent}: {word}")

    def test_the_auto_mode_of_a_new_entry_is_not_a_full_approve_either(self):
        for agent, entry in entries().items():
            if agent != "claude":
                self.assertNotIn(entry["permission_modes"]["auto"], ("yolo", "bypassPermissions"), agent)

    def test_the_known_list_catches_a_flag_added_to_a_strict_command(self):
        argv = project_run.session_argv("gemini", "P", [], permissions="strict") + ["--yolo"]
        self.assertTrue(set(argv) & set(AUTO_APPROVE_FLAGS))


class BasisAndSource(unittest.TestCase):
    """Each new entry names its source, its date and that it was not run; the others have a reason."""

    def test_each_new_entry_basis_names_a_source_a_date_and_not_run(self):
        for agent in EXPECTED:
            basis = entries()[agent]["basis"]
            self.assertIn("github.com/", basis, agent)
            self.assertRegex(basis, r"read 20\d\d-\d\d-\d\d", agent)
            self.assertIn("not run", basis, agent)

    def test_the_agents_without_an_entry_have_none_and_a_reason(self):
        for agent, reason in NO_ENTRY.items():
            self.assertNotIn(agent, entries())
            self.assertGreater(len(reason), 40)

    def test_the_extra_source_does_not_repeat_a_vendors_json_agent(self):
        with open(os.path.join(ROOT, "tools", "headless_agents.json"), encoding="utf-8") as handle:
            extra = json.load(handle)
        self.assertEqual(set(extra) & vendors_headless(), set())
        self.assertEqual({name: entries()[name] for name in extra}, extra)


if __name__ == "__main__":
    unittest.main()
