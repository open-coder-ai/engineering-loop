"""Carbon 3 to 6 of the blind confirmation review: refs as git expands them, git config as git writes it, Windows
device paths, and ~ in core.hooksPath as git reads it."""
import io
import json
import ntpath
import os
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

from helpers import SCRIPTS, write
from test_gate_trust import CONFIG, TrustBase

sys.path.insert(0, SCRIPTS)
import gate_trust  # noqa: E402
import loop_gate  # noqa: E402

EVIL = "https://evil.example/x.git"
RUNS = ("core.sshCommand", "core.fsmonitor", "core.pager", "core.editor", "sequence.editor", "diff.external",
        "credential.helper", "filter.x.clean", "filter.x.smudge", "gpg.program", "core.askPass")


class Refs(TrustBase):
    """Carbon 3: a partial ref is the branch git expands it to, in push, fetch and pull; local ref writes too."""

    def test_partial_refs_and_refmap_are_refused_like_the_full_ref(self):
        for branch in ("loop/001-export", "project/demo"):
            self.git("checkout", "-q", "-B", branch)
            found = self.refusals("git push origin HEAD:heads/main")
            self.assertTrue(any("default branch" in item for item in found), (branch, found))
        self.git("checkout", "-q", "loop/001-export")
        for command in ("git fetch origin other:heads/main", "git pull origin other:heads/main",
                        "git fetch origin main:heads/loop/002-x",
                        "git fetch --refmap=+refs/heads/*:refs/heads/* origin",
                        "git fetch --refmap '' origin main", "git pull --refmap=+refs/heads/*:refs/heads/* origin",
                        "git push origin HEAD:heads/loop/002-other"):
            self.assertTrue(self.refusals(command), command)

    def test_local_writes_onto_the_default_or_a_loop_branch_are_refused(self):
        for command in ("git update-ref refs/heads/main HEAD", "git update-ref -d refs/heads/main",
                        "git update-ref HEAD HEAD", "git branch -f main HEAD", "git branch -M main",
                        "git branch -C main", "git branch -m x main", "git update-ref refs/heads/loop/002-x HEAD",
                        "git branch -M feature"):  # renames the loop branch checked out
            found = self.refusals(command)
            self.assertTrue(any("move only by commits the gate judges" in item for item in found), (command, found))

    def test_ordinary_ref_commands_stay_silent(self):
        for command in ("git push origin loop/001-x", "git fetch origin main", "git fetch origin main:main",
                        "git fetch origin", "git branch feature", "git branch -f feature HEAD",
                        "git update-ref refs/heads/feature HEAD", "git update-ref refs/tags/v1 HEAD"):
            self.assertEqual(self.refusals(command), [], command)
        self.git("checkout", "-q", "-b", "feature")
        for command in ("git update-ref HEAD HEAD", "git push origin HEAD:heads/feature", "git push origin HEAD",
                        "git branch -M feature2"):
            self.assertEqual(self.refusals(command), [], command)


class Config(TrustBase):
    """Carbon 4: the last --file is the one git writes; command-running keys are refused where item sessions work."""

    def test_the_last_file_is_judged(self):
        own = os.path.join(self.repo, ".git", "config")
        for command in (f"git config --file decoy --file {own} remote.origin.url {EVIL}",
                        f"git config --file decoy --file {own} url.{EVIL}.pushInsteadOf https://github.com/",
                        f"git config -f decoy --file={own} remote.origin.url {EVIL}",
                        f"git config --file=decoy -f{own} remote.origin.url {EVIL}"):
            self.assertIn(CONFIG, " ".join(self.refusals(command)), command)
        self.assertEqual(self.refusals(f"git config --file {own} --file decoy remote.origin.url {EVIL}"), [])

    def test_keys_that_run_a_command_are_refused_on_item_branches(self):
        for branch in ("loop/001-export", "project/demo"):
            self.git("checkout", "-q", "-B", branch)
            for key in RUNS:
                found = self.refusals(f"git config {key} x")
                self.assertTrue(any("command git runs later" in item for item in found), (branch, key, found))
        self.git("checkout", "-q", "-B", "feature")
        self.assertEqual(self.refusals("git config core.sshCommand x"), [])

    def test_ordinary_config_stays_silent(self):
        for command in ("git config user.email x", "git config --get core.hooksPath",
                        "git config --get core.sshCommand",
                        "git config core.sshCommand", "git config -l", "git config --file decoy core.sshCommand x"):
            self.assertEqual(self.refusals(command), [], command)

    def test_hooks_path_is_read_as_git_reads_it(self):
        with open(os.path.join(self.repo, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write("[core]\n\thooksPath = .myhooks # inline comment\n")
        self.assertEqual(self.git("config", "--get", "core.hooksPath"), ".myhooks")
        self.assertTrue(self.write_tool(os.path.join(self.repo, ".myhooks", "pre-commit")))
        self.assertEqual(self.write_tool(os.path.join(self.repo, "src", "pre-commit")), "")


class WindowsPaths(unittest.TestCase):
    """Carbon 5 and 6, simulated with ntpath and the gate's WINDOWS flag: device prefixes, drives, ~."""

    def test_device_prefixes_are_dropped_in_both_slash_forms(self):
        for given, plain in (("\\\\?\\C:\\s\\status.json", "C:\\s\\status.json"),
                             ("//?/C:/s/status.json", "C:/s/status.json"), ("\\\\.\\C:\\s\\a", "C:\\s\\a"),
                             ("//./C:/s/a", "C:/s/a"), ("\\\\?\\UNC\\host\\share\\a", "\\\\host\\share\\a"),
                             ("//?/unc/host/share/a", "\\\\host/share/a")):
            self.assertEqual(gate_trust.local_path(given, True), plain, given)
            with mock.patch.object(loop_gate, "WINDOWS", True):  # its last part rejoined with os.path's separator
                self.assertEqual(loop_gate.plain_name(given), os.path.join(*os.path.split(plain)), given)
        self.assertEqual(gate_trust.local_path("//?/srv/x", False), "//?/srv/x")

    def test_a_path_on_another_drive_or_mount_is_outside_not_an_error(self):
        saved = {"projects": {}, "default": "C:\\specs"}
        with mock.patch.object(loop_gate.os, "path", ntpath), mock.patch.object(loop_gate.loop_paths, "load",
                                                                               return_value=saved), \
                mock.patch.dict(os.environ, {"ENGINEERING_LOOP_SPECS": ""}):
            self.assertEqual(loop_gate.specs_projects("\\\\?\\C:\\specs\\app\\project\\status.json"), [])
            self.assertEqual(loop_gate.specs_projects("D:\\specs\\app\\x"), [])
            self.assertTrue(gate_trust.relative("D:\\x", "C:\\y").startswith(".."))

    def test_a_file_tool_call_the_gate_fails_on_is_refused_anywhere(self):
        payload = json.dumps({"tool_name": "Write", "cwd": os.path.dirname(SCRIPTS),
                              "tool_input": {"file_path": "x.txt", "content": "x"}})
        out = io.StringIO()
        with mock.patch.object(loop_gate, "stdin_text", return_value=payload), \
                mock.patch.object(loop_gate, "file_judged", side_effect=ValueError("path is on mount")), \
                mock.patch.object(loop_gate, "watching", return_value=False), redirect_stdout(out):
            self.assertEqual(loop_gate.hook_judged(), 0)
        self.assertIn("could not finish checking", json.loads(out.getvalue())["permissionDecisionReason"])

    def test_tilde_is_home_before_the_profile_folder(self):
        with mock.patch.object(gate_trust.os, "path", ntpath), \
                mock.patch.dict(os.environ, {"HOME": "C:\\h", "USERPROFILE": "C:\\u"}):
            self.assertEqual(gate_trust.home_path("~/gh"), "C:\\h/gh")
            self.assertEqual(gate_trust.home_path("~\\gh"), "C:\\h\\gh")
            self.assertEqual(gate_trust.home_path("hooks"), "hooks")


if __name__ == "__main__":
    unittest.main()
