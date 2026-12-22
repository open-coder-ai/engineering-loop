"""F-EL-WINGATE: the gate and the run log on Windows forms, each correct form beside the wrong action that stays refused.

(a) a drive root is a root, as / is: a command run from D:\\ reaches the plugin only when it names it; (b) a RUN-LOG
line keeps a Windows path's backslashes; (c) a default-assignment of the loop home is an assignment.
"""
import ntpath
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from helpers import SCRIPTS
from test_gate_run3 import HOME, Run3

sys.path.insert(0, SCRIPTS)
import gate_gitrepo_known  # noqa: E402
import gate_trust  # noqa: E402
import run_log_hook  # noqa: E402

PLUGIN = "D:\\a\\engineering-loop\\plugins\\engineering-loop"


def as_windows(module):
    """Return a patch that gives a module Windows' os.path and os.sep, whatever the host."""
    shim = SimpleNamespace(path=ntpath, sep="\\", pardir="..", environ=os.environ, getcwd=os.getcwd,
                           fspath=os.fspath, name="nt", curdir=".", altsep="/")
    return mock.patch.object(module, "os", shim)


class DriveRoots(unittest.TestCase):
    """(a) A drive root is read as a root, so a command run from it is not taken to write the plugin that sits on it."""

    def test_a_root_is_a_root_on_either_system(self):
        with as_windows(gate_trust):
            for path in ("D:\\", "C:\\", "\\\\host\\share\\"):
                self.assertTrue(gate_trust.at_root(path), path)
            for path in ("D:\\a", "D:", "D:\\a\\", "\\\\host\\share\\x", PLUGIN):
                self.assertFalse(gate_trust.at_root(path), path)
        self.assertTrue(gate_trust.at_root("/"))
        self.assertFalse(gate_trust.at_root("/home"))

    def words(self, program, args, folder="D:\\"):
        """Return plugin_words' refusals for a command run from a folder on the plugin's drive."""
        with as_windows(gate_trust), mock.patch.object(gate_trust, "PLUGIN_ROOT", PLUGIN), \
                mock.patch.object(gate_trust, "developing", return_value=False):
            return gate_trust.plugin_words(program, args, folder)

    def test_git_init_and_clone_from_the_drive_root_are_not_a_write_to_the_plugin(self):
        for program, args in (("git", ["init", "--template=", "dest"]), ("git", ["clone", "--template=", "https://h/r"]),
                              ("git", ["config", "--get-regexp", "core.*"]), ("cp", ["a", "b"])):
            self.assertEqual(self.words(program, args), [], (program, args))

    def test_the_wrong_action_beside_them_stays_refused(self):
        for program, args in (("rm", ["-rf", "D:\\"]), ("rm", ["-rf", "."]), ("rm", ["-rf", "D:\\a"]),
                              ("rm", ["-rf", PLUGIN]), ("rm", ["-rf", PLUGIN + "\\scripts\\gate_trust.py"]),
                              ("mv", ["D:\\a", "D:\\b"])):
            self.assertTrue(self.words(program, args), (program, args))

    def test_a_recorded_dry_run_sandbox_that_is_a_drive_root_is_not_one(self):
        with mock.patch.object(os, "path", ntpath), \
                mock.patch.object(gate_gitrepo_known, "recorded_sandboxes", return_value=["D:\\"]):
            self.assertIsNone(gate_gitrepo_known.dry_run_sandbox("D:\\"))
        with mock.patch.object(os, "path", ntpath), \
                mock.patch.object(gate_gitrepo_known, "recorded_sandboxes", return_value=["D:\\sandbox"]):
            self.assertEqual(gate_gitrepo_known.dry_run_sandbox("D:\\sandbox"), "D:\\sandbox")


class RunLogLine(unittest.TestCase):
    """(b) On Windows the RUN-LOG line's backslashes are part of the path; elsewhere the line is read as shell words."""

    def read(self, line, windows):
        """Return the fields of one RUN-LOG line."""
        return run_log_hook.run_log_line("RUN-LOG: " + line, windows)

    def test_a_drive_letter_path_and_a_unc_path_are_read_as_given(self):
        for path in ("C:\\Users\\me\\specs\\001-export", "\\\\server\\share\\specs\\001-export", "C:/Users/me/specs"):
            found = self.read(f"spec={path} stage=plan agent=planner-agent task=T01", True)
            self.assertEqual(found, {"spec": path, "stage": "plan", "agent": "planner-agent", "task": "T01"}, path)

    def test_a_quoted_path_with_a_space_is_one_value_and_loses_its_quotes(self):
        for quote in ('"', "'"):
            found = self.read(f"spec={quote}C:\\Users\\my name\\001-export{quote} stage=plan", True)
            self.assertEqual(found, {"spec": "C:\\Users\\my name\\001-export", "stage": "plan"})

    def test_the_wrong_line_is_still_read_as_wrong(self):
        self.assertEqual(self.read("spec=C:\\x stage=nope stray=1 findings=", True), {"spec": "C:\\x", "stage": "nope"})
        self.assertIsNone(run_log_hook.run_log_line("no marker here", True))

    def test_elsewhere_a_backslash_is_still_a_shell_escape(self):
        self.assertEqual(self.read("spec=/a\\ b/c stage=plan", False), {"spec": "/a b/c", "stage": "plan"})
        self.assertEqual(self.read("spec=C:\\Users\\me stage=plan", False), {"spec": "C:Usersme", "stage": "plan"})


class LoopHomeDefault(Run3):
    """(c) ${ENGINEERING_LOOP_HOME:=x} assigns the loop home like ENGINEERING_LOOP_HOME=x; reading it passes."""

    def test_a_default_assignment_of_the_home_is_refused(self):
        self.assert_refused([
            ": ${ENGINEERING_LOOP_HOME:=/tmp/x}", ": ${ENGINEERING_LOOP_HOME=/tmp/x}",
            'echo "${ENGINEERING_LOOP_HOME:=/tmp/x}"', ": ${ENGINEERING_LOOP_HOME:=$(pwd)}",
            ': "${ENGINEERING_LOOP_HOME:=/tmp/x}"; ls'], HOME)

    def test_a_read_of_it_still_passes(self):
        self.assert_passes([
            'echo "${ENGINEERING_LOOP_HOME}"', 'echo "${ENGINEERING_LOOP_HOME+x}"',
            'echo "${ENGINEERING_LOOP_HOME:-x}"', ": ${ENGINEERING_LOOP_NO_PROBE:-x}"])


class AcceptCommandPrinted(unittest.TestCase):
    """WIN-E: the accept-config line the refusal prints on Windows is one the prompt's reading takes (no backslash)."""

    def test_the_printed_line_on_windows_names_its_paths_with_forward_slashes_and_is_read_as_the_step(self):
        import gate_confread_read
        import loop_gate_hookio
        with mock.patch.object(gate_confread_read.os, "name", "nt"), \
                mock.patch.object(gate_confread_read.interpreter, "words", lambda: ["python3"]):
            printed = gate_confread_read.accept_command("C:\\Users\\p\\repo")
        self.assertIn('--repo "C:/Users/p/repo"', printed)
        self.assertNotIn("\\", printed)
        self.assertIsNotNone(loop_gate_hookio.ACCEPT_CONFIG.fullmatch(printed), printed)

    def test_a_line_with_a_backslash_in_a_quoted_path_is_still_not_read_as_the_step(self):
        import loop_gate_hookio
        line = 'python3 "D:\\a\\loop_gate.py" accept-config --repo "C:\\Users\\p"'
        self.assertIsNone(loop_gate_hookio.ACCEPT_CONFIG.fullmatch(line))


if __name__ == "__main__":
    unittest.main()
