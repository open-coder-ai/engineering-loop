"""GATE-FP-3b: four plugin writes hidden in a shell -c script's arguments are refused as writes to the plugin.

A nested shell, a positional inside a command substitution, a positional fed by a here-string to xargs, and a script
at the walk's depth limit each hid the argument from the rules every command gets. An ordinary -c script that never
names the plugin, and a plugin file only read, stay allowed.
"""
import sys

import test_gate_plugin_script_run as base
from helpers import BASH, SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_judge_core

SCRIPT = "{scripts}/gate_trust.py"


class PositionalHoles(base.PluginScriptRun):
    """The plugin root of its own that the gate runs from, an item checkout as the cwd."""

    def check(self, commands, refused):
        """Assert each command is refused (or allowed) with the variables set and unset."""
        for command in commands:
            for skill in (True, False):
                self.assertEqual(self.refused(command, skill=skill), refused, (command, skill))

    def test_a_write_through_a_positional_in_a_nested_shell_is_refused(self):
        self.check(("bash -c \"bash -c 'tee \\\"\\$1\\\"' _ " + SCRIPT + "\"",
                    "bash -c \"sh -c 'echo x > \\\"\\$1\\\"' _ " + SCRIPT + "\"",
                    "bash -c 'bash -c \"tee \\\"\\$1\\\"\" _ " + SCRIPT + "'"), True)

    def test_a_write_through_a_positional_in_a_command_substitution_is_refused(self):
        self.check(("bash -c 'echo x | tee \"$(echo $1)\"' _ " + SCRIPT,
                    "bash -c 'echo x | tee `echo $1`' _ " + SCRIPT), True)

    def test_a_write_through_a_positional_fed_by_a_here_string_to_xargs_is_refused(self):
        self.check(("bash -c 'echo x | xargs -I{{}} tee {{}} <<< \"$1\"' _ " + SCRIPT,), True)

    def test_a_script_at_the_depth_limit_keeps_the_reading_of_every_argument_by_every_writer(self):
        found = gate_judge_core.JudgeCore().positional(
            [BASH, "-c", 'echo x | tee "$1"', "_", SCRIPT.format(scripts=self.scripts)], self.repo,
            gate_judge_core.SCRIPT_DEPTH, 0)
        self.assertTrue(any(base.MARK in item for item in found), found)

    def test_a_script_that_only_reads_or_never_names_the_plugin_is_allowed(self):
        self.check(("bash -c 'cat \"$(echo $1)\"' _ " + SCRIPT,
                    "bash -c \"bash -c 'wc -l \\\"\\$1\\\"' _ /tmp/x\"",
                    "bash -c \"bash -c 'wc -l \\\"\\$1\\\"' _ " + SCRIPT + "\"",
                    "bash -c 'echo x | tee \"$(echo $1)\"' _ /tmp/x",
                    "bash -c 'echo x | xargs -I{{}} tee {{}} <<< \"$1\"' _ /tmp/x"), False)
