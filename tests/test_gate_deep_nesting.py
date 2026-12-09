"""W3-20d: a command nested past what the gate can read is refused, in any folder, as one that runs out of time is.

A command substitution nested 1500 or 5000 deep makes the judge run past Python's recursion limit. The hook used to
treat that error as one more failure in a folder the loop does not watch, and allowed the command. A command the gate
cannot read is refused in one line wherever the folder; the nesting of ordinary work (a few levels) is untouched."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from gate_patch import patch_gate
from helpers import SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)
import gate_gitrepo  # noqa: E402
import gate_shell  # noqa: E402


def nested(depth, opener="$("):
    """Return an echo whose argument is a command substitution `depth` levels deep."""
    return "echo " + opener * depth + "x" + ")" * depth


def hook_answer(command, watched):
    """Return the real hook's refusal text for a Bash command, or "". It runs in a process of its own, as in use, so
    the stack is as shallow as the hook's; the folder is a plain one, or a dry run's sandbox the loop's home records."""
    with tempfile.TemporaryDirectory() as root:
        folder, home = os.path.realpath(os.path.join(root, "work")), os.path.join(root, "home")
        os.makedirs(folder)
        os.makedirs(home)
        if watched:
            with open(os.path.join(home, "dry-run-sandboxes.json"), "w", encoding="utf-8") as record:
                json.dump({folder: {}}, record)
        payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": folder,
                              "tool_input": {"command": command}})
        _, said, _ = run_script("loop_gate.py", "hook", cwd=folder, stdin=payload,
                                env={"ENGINEERING_LOOP_HOME": home})
    return json.loads(said)["permissionDecisionReason"] if said.strip() else ""


class TooDeepToRead(unittest.TestCase):
    """A substitution nested past the recursion limit is refused in one line, in a watched folder and in any other."""

    def refused(self, command, watched):
        """Assert the hook refuses the command in one line, in a folder the loop watches or one it does not."""
        said = hook_answer(command, watched)
        self.assertIn("refused", said)
        self.assertNotIn("\n", said)

    def test_1500_deep_is_refused_in_a_plain_folder(self):
        self.refused(nested(1500), False)

    def test_5000_deep_is_refused_in_a_plain_folder(self):
        self.refused(nested(5000), False)

    def test_1500_deep_is_refused_in_a_watched_folder(self):
        self.refused(nested(1500), True)

    def test_5000_deep_is_refused_in_a_watched_folder(self):
        self.refused(nested(5000), True)

    def test_nested_process_substitutions_are_refused(self):
        self.refused("cat " + "<(" * 1500 + "x" + ")" * 1500, False)

    def test_watching_command_is_true_for_a_deep_command_in_any_folder(self):
        for depth in (1500, 5000):
            self.assertTrue(gate_gitrepo.watching_command(nested(depth), tempfile.mkdtemp()), depth)

    def test_watching_command_is_true_when_reading_overflows(self):
        with patch_gate("programs", mock.Mock(side_effect=RecursionError)):
            self.assertTrue(gate_gitrepo.watching_command("echo hi", tempfile.mkdtemp()))


class OrdinaryNesting(unittest.TestCase):
    """What ordinary work nests (the deepest the corpus and fixtures hold is 4 levels) is read as before."""

    def test_ordinary_depths_are_allowed_in_a_plain_folder(self):
        for depth in (1, 2, 4, 20, gate_shell.NEST_LIMIT):
            self.assertEqual(hook_answer(nested(depth), False), "", depth)

    def test_nesting_depth_counts_the_deepest_open_parenthesis(self):
        self.assertEqual(gate_shell.nesting_depth("echo hi"), 0)
        self.assertEqual(gate_shell.nesting_depth("echo $(a) $(b)"), 1)
        self.assertEqual(gate_shell.nesting_depth(nested(7)), 7)
        self.assertEqual(gate_shell.nesting_depth("case x in a) echo;; esac"), 0)

    def test_the_limit_is_far_above_ordinary_work_and_below_the_overflow(self):
        self.assertGreaterEqual(gate_shell.NEST_LIMIT, 50)
        self.assertLessEqual(gate_shell.NEST_LIMIT, 400)


if __name__ == "__main__":
    unittest.main()
