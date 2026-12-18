"""F-EL-AGENT-SETUP: setup detects the agent and the OS, shows the native settings, the Chock offer and what the loop
relies on, writes native settings only at a yes, installs nothing, and refuses nothing a correct setup needs."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import helpers
from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import agent_setup
import process_ancestry

AGENTS = ("claude", "codex", "cursor", "copilot", "gemini", "droid", "kimi", "opencode", "devin")
KINDS = ("native", "chock", "loop", "relies", "gap")


def none_found():
    """A parent-process walk that finds no agent."""
    return None, None


class Table(unittest.TestCase):
    """The data file: every agent, every guarantee, unverified cells marked."""

    def test_nine_agents_each_with_every_guarantee(self):
        data = agent_setup.table()
        self.assertEqual(set(data["agents"]), set(AGENTS))
        self.assertEqual(len(data["guarantees"]), 17)
        for key, agent in data["agents"].items():
            self.assertEqual(set(agent["guarantees"]), set(data["guarantees"]), key)
            self.assertTrue(agent["fail_mode"] and agent["native_windows"] and agent["chock_offer"]["commands"], key)
            for number, cells in agent["guarantees"].items():
                self.assertTrue(cells, (key, number))
                for cell in cells:
                    self.assertIn(cell["kind"], KINDS)
                    self.assertEqual(cell["kind"] == "chock", bool(cell.get("ids")), (key, number))

    def test_unverified_cells_stay_marked(self):
        cells = agent_setup.table()["agents"]["codex"]["guarantees"]["1"]
        self.assertTrue(any(cell.get("unverified") for cell in cells))
        verified = agent_setup.table()["agents"]["claude"]["guarantees"]["3"]
        self.assertFalse(any(cell.get("unverified") for cell in verified))


class Detect(unittest.TestCase):
    """The agent is read from what runs, never guessed."""

    def test_claude_from_its_marker(self):
        self.assertEqual(agent_setup.detect({agent_setup.CLAUDE_MARKER: "1"}, none_found)[0], "claude")

    def test_nothing_found_is_none_never_a_guess(self):
        self.assertIsNone(agent_setup.detect({}, none_found)[0])

    def test_repo_folders_do_not_pick_an_agent(self):
        with tempfile.TemporaryDirectory() as repo:
            for folder in (".codex", ".cursor", ".gemini", ".factory"):
                os.makedirs(os.path.join(repo, folder))
            old = os.getcwd()
            os.chdir(repo)
            try:
                self.assertIsNone(agent_setup.detect({}, none_found)[0])
            finally:
                os.chdir(old)

    def test_parent_process_names_map_to_table_keys(self):
        self.assertEqual(agent_setup.detect({}, lambda: ("agent", "cursor-agent"))[0], "cursor")
        self.assertEqual(agent_setup.detect({}, lambda: ("agent", "codex"))[0], "codex")

    def test_unreadable_parents_are_none(self):
        key, how = agent_setup.detect({}, lambda: ("unreadable", 7))
        self.assertIsNone(key)
        self.assertIn("could not be read", how)

    def test_walker_error_is_none(self):
        def broken():
            raise process_ancestry.Unreadable("no /proc")
        self.assertIsNone(agent_setup.detect({}, broken)[0])

    def test_os_kind(self):
        self.assertEqual(agent_setup.os_kind("win32"), "windows")
        self.assertEqual(agent_setup.os_kind("darwin"), "macos")
        self.assertEqual(agent_setup.os_kind("linux"), "linux")


class Native(unittest.TestCase):
    """The native settings: Claude Code only; no sandbox where the OS has none."""

    def test_linux_and_macos_get_the_sandbox(self):
        for osk in ("linux", "macos"):
            found = agent_setup.native_settings("claude", osk)
            self.assertEqual(found["sandbox"], {"enabled": True})
            self.assertIn("Bash(git push --force*)", found["permissions"]["deny"])
            self.assertEqual(found["permissions"]["disableBypassPermissionsMode"], "disable")

    def test_windows_gets_deny_rules_and_no_sandbox(self):
        found = agent_setup.native_settings("claude", "windows")
        self.assertNotIn("sandbox", found)
        self.assertIn("Read(./.env*)", found["permissions"]["deny"])

    def test_other_agents_and_unknown_get_none(self):
        for agent in ("codex", "cursor", "devin", None):
            self.assertIsNone(agent_setup.native_settings(agent, "linux"))

    def test_merge_adds_and_keeps_what_the_person_set(self):
        wanted = agent_setup.native_settings("claude", "linux")
        mine = {"permissions": {"deny": ["Bash(curl*)"], "disableAutoMode": "allow"}, "model": "x"}
        found, changes = agent_setup.merged(mine, wanted)
        self.assertIn("Bash(curl*)", found["permissions"]["deny"])
        self.assertIn("Bash(rm -rf*)", found["permissions"]["deny"])
        self.assertEqual(found["permissions"]["disableAutoMode"], "allow")
        self.assertEqual(found["model"], "x")
        self.assertTrue(any(line.startswith("kept permissions.disableAutoMode") for line in changes))
        self.assertEqual(mine["permissions"]["deny"], ["Bash(curl*)"])  # the input is not touched

    def test_merge_twice_adds_nothing(self):
        wanted = agent_setup.native_settings("claude", "linux")
        once, _ = agent_setup.merged({}, wanted)
        again, changes = agent_setup.merged(once, wanted)
        self.assertEqual(again, once)
        self.assertEqual([line for line in changes if line.startswith("add ")], [])


class Apply(unittest.TestCase):
    """What apply writes, and what it never does."""

    def setUp(self):
        self.repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.repo, True)
        self.settings = os.path.join(self.repo, ".claude", "settings.json")

    def record(self):
        with open(os.path.join(self.repo, agent_setup.RECORD), encoding="utf-8") as handle:
            return json.load(handle)

    def test_yes_writes_the_settings_and_the_record(self):
        lines = agent_setup.apply(self.repo, True, False, "claude", "linux")
        with open(self.settings, encoding="utf-8") as handle:
            found = json.load(handle)
        self.assertIn("Bash(gh pr merge *)", found["permissions"]["deny"])
        self.assertTrue(found["sandbox"]["enabled"])
        self.assertEqual((self.record()["native_settings"], self.record()["chock_offer"]), ("applied", "no"))
        self.assertTrue(any("recorded" in line for line in lines))

    def test_no_writes_no_settings_but_records_the_answer(self):
        agent_setup.apply(self.repo, False, True, "claude", "linux")
        self.assertFalse(os.path.exists(self.settings))
        self.assertEqual((self.record()["native_settings"], self.record()["chock_offer"]), ("declined", "yes"))

    def test_unknown_agent_writes_no_native_settings(self):
        agent_setup.apply(self.repo, True, True, None, "linux")
        self.assertFalse(os.path.exists(self.settings))
        self.assertEqual(self.record()["native_settings"], "none for this agent")

    def test_windows_writes_deny_rules_without_the_sandbox(self):
        agent_setup.apply(self.repo, True, False, "claude", "windows")
        with open(self.settings, encoding="utf-8") as handle:
            found = json.load(handle)
        self.assertNotIn("sandbox", found)
        self.assertTrue(found["permissions"]["deny"])

    def test_unreadable_settings_are_refused_and_nothing_is_written(self):
        os.makedirs(os.path.dirname(self.settings))
        with open(self.settings, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        with self.assertRaises(agent_setup.Refused):
            agent_setup.apply(self.repo, True, True, "claude", "linux")
        with open(self.settings, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "{not json")
        self.assertFalse(os.path.exists(os.path.join(self.repo, agent_setup.RECORD)))

    def test_an_existing_correct_file_is_left_byte_for_byte(self):
        agent_setup.apply(self.repo, True, False, "claude", "linux")
        with open(self.settings, "rb") as handle:
            first = handle.read()
        agent_setup.apply(self.repo, True, False, "claude", "linux")
        with open(self.settings, "rb") as handle:
            self.assertEqual(handle.read(), first)

    def test_nothing_is_installed(self):
        with mock.patch.object(subprocess, "run") as run, mock.patch.object(subprocess, "Popen") as popen:
            agent_setup.apply(self.repo, True, True, "claude", "linux")
            agent_setup.show_lines("claude", "named", "linux", self.repo)
        run.assert_not_called()
        popen.assert_not_called()


class Show(unittest.TestCase):
    """What the person is shown."""

    def lines(self, agent, osk):
        with tempfile.TemporaryDirectory() as repo:
            return "\n".join(agent_setup.show_lines(agent, "named", osk, repo))

    def test_windows_says_no_sandbox_and_offers_egress(self):
        text = self.lines("claude", "windows")
        self.assertIn("no sandbox on native Windows", text)
        self.assertIn("block-unapproved-egress", text)
        self.assertNotIn("sandbox.enabled", text)

    def test_linux_adds_the_sandbox_and_no_windows_notes(self):
        text = self.lines("claude", "linux")
        self.assertIn("add sandbox.enabled = true", text)
        self.assertNotIn("no sandbox on native Windows", text)
        self.assertNotIn("block-unapproved-egress", text)

    def test_chock_offer_has_the_exact_install_command(self):
        self.assertIn("/plugin marketplace add open-coder-ai/chock-claude-plugins", self.lines("claude", "linux"))
        self.assertIn("chock add <id> --ref <catalog-commit> --verify-sha <sha256>", self.lines("kimi", "linux"))

    def test_relies_block_is_always_printed(self):
        for agent in ("claude", "devin", None):
            text = self.lines(agent, "linux")
            self.assertIn("builds, configures and enforces none of it", text)
            self.assertIn("required status check", text)

    def test_unknown_agent_gets_every_gate_and_no_offer(self):
        text = self.lines(None, "linux")
        self.assertIn("not detected", text)
        for number in range(1, 18):
            self.assertIn(f"  {number}. ", text)
        self.assertNotIn("Chock is an opt-in", text)
        self.assertNotIn("Native settings for", text)

    def test_loop_gates_stay_listed_for_the_cells_marked_loop(self):
        text = self.lines("claude", "linux")
        for needle in ("2. No agent pull-request merge", "7. Write-protect loop state files",
                       "17. Verify exact commit"):
            self.assertIn(needle, text)


class Cli(unittest.TestCase):
    """A correct setup on each OS draws no refusal."""

    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = agent_setup.main(list(argv))
        return code, out.getvalue()

    def test_show_and_apply_exit_zero_on_every_os(self):
        for osk in agent_setup.OSES:
            with tempfile.TemporaryDirectory() as repo:
                code, _ = self.run_main("show", "--repo", repo, "--agent", "claude", "--os", osk)
                self.assertEqual(code, 0, osk)
                code, _ = self.run_main("apply", "--repo", repo, "--agent", "claude", "--os", osk,
                                        "--native", "yes", "--chock", "no")
                self.assertEqual(code, 0, osk)
                self.assertTrue(os.path.exists(os.path.join(repo, ".claude", "settings.json")), osk)

    def test_bad_settings_exit_one_with_the_fix(self):
        with tempfile.TemporaryDirectory() as repo:
            os.makedirs(os.path.join(repo, ".claude"))
            with open(os.path.join(repo, ".claude", "settings.json"), "w", encoding="utf-8") as handle:
                handle.write("[]")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code, _ = self.run_main("apply", "--repo", repo, "--agent", "claude", "--os", "linux",
                                        "--native", "yes", "--chock", "no")
        self.assertEqual(code, 1)
        self.assertIn("nothing was written", err.getvalue())


if __name__ == "__main__":
    unittest.main()
