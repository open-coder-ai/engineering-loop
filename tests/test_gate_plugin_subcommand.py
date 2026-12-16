"""GATE-FP-1: a bare word after a plugin script's name is a subcommand, not a path into the plugin.

With the cwd in the plugin's scripts folder, `python3 dry_run.py preflight` must pass, while a word that names an
existing plugin file, one with a separator that reaches the plugin, and any script outside the plugin stay judged.
"""
import os
import sys
import tempfile
from unittest import mock

from helpers import SCRIPTS, write
from test_gate_trust import TrustBase

sys.path.insert(0, SCRIPTS)
import gate_trust  # noqa: E402

MARK = "engineering-loop plugin this gate runs from"


class PluginSubcommand(TrustBase):
    """A plugin root in a folder of its own, with a script, a data file and a hooks file in it."""

    def setUp(self):
        """Make the plugin root and a script outside it; the gate's plugin root is the made one."""
        super().setUp()
        holder, outside = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.addCleanup(outside.cleanup)
        self.root = os.path.join(os.path.realpath(holder.name), "plugins", "engineering-loop")
        self.scripts = os.path.join(self.root, "scripts")
        self.outside = os.path.realpath(outside.name)
        write(self.root, "scripts/dry_run.py",
              "commands.add_parser(\"start\")\ncommands.add_parser('preflight')\n")
        write(self.root, "scripts/folder_backend.py", "sub.add_parser('checkout')\n")
        write(self.root, "scripts/import_spec_publish.py", "sub.add_parser(\"publish\")\n")
        write(self.root, "scripts/notes.txt", "x\n")
        write(self.root, "hooks/claude-hooks.json", "{}\n")
        write(self.outside, "other.py", "print('other')\n")
        patch = mock.patch.object(gate_trust, "PLUGIN_ROOT", self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def refused(self, command, cwd=None):
        """Say whether the gate refuses a command as a write to the plugin."""
        return any(MARK in item for item in self.refusals(command, cwd or self.scripts))

    def test_a_subcommand_word_of_a_plugin_script_passes(self):
        for command in ("python3 dry_run.py preflight", "python3 dry_run.py start",
                        "python3 dry_run.py start --dir /tmp/y", "python3 dry_run.py start --dir=/tmp/y",
                        "python3 -u dry_run.py preflight", "python3 ./dry_run.py preflight",
                        f"python3 {self.scripts}/dry_run.py preflight",
                        "python3 folder_backend.py checkout", "python3 import_spec_publish.py publish /tmp/stage"):
            self.assertFalse(self.refused(command), command)

    def test_only_the_word_right_after_the_script_is_skipped_and_only_a_declared_one(self):
        for command in ("python3 folder_backend.py --state=/tmp/st checkout 1 json",
                        "python3 import_spec_publish.py publish /tmp/stage --out=json",
                        "python3 import_spec_publish.py publish --out json", "python3 dry_run.py start json",
                        "python3 dry_run.py json", "python3 dry_run.py --x preflight json",
                        "python3 dry_run.py start --case x", "python3 dry_run.py Start"):
            self.assertTrue(self.refused(command), command)

    def test_a_word_that_names_an_existing_plugin_file_or_folder_is_still_refused(self):
        for command in ("python3 dry_run.py notes.txt", "python3 dry_run.py dry_run.py",
                        "python3 dry_run.py preflight notes.txt"):
            self.assertTrue(self.refused(command), command)

    def test_a_word_with_a_separator_that_reaches_the_plugin_is_still_refused(self):
        for command in ("python3 dry_run.py ../hooks/claude-hooks.json", "python3 dry_run.py ..",
                        "python3 dry_run.py .", "python3 dry_run.py ../hooks",
                        f"python3 dry_run.py {self.root}/hooks/claude-hooks.json",
                        "python3 dry_run.py start --dir ../hooks", "python3 dry_run.py *", "python3 dry_run.py note*"):
            self.assertTrue(self.refused(command), command)

    def test_a_script_outside_the_plugin_gets_no_subcommand_reading(self):
        other = os.path.join(self.outside, "other.py")
        for command in (f"python3 {other} preflight", "python3 /elsewhere/other.py preflight",
                        "python3 -c 'print(1)' preflight", "python3 ../hooks/missing.py preflight"):
            self.assertTrue(self.refused(command), command)

    def test_a_script_that_is_not_in_the_scripts_folder_runs_nothing_so_its_words_are_not_a_write(self):
        """F-EL-FINDCMD: python stops at a missing file, so a guessed script name with a subcommand is not refused."""
        for command in ("python3 missing.py preflight", "python3 -u missing.py preflight --help"):
            self.assertFalse(self.refused(command), command)

    def test_only_an_interpreter_running_a_plugin_script_is_read_that_way(self):
        for command in ("rm preflight", "cp dry_run.py preflight", "mv preflight x", "chmod +x preflight",
                        "sh dry_run.py preflight"):
            self.assertTrue(self.refused(command), command)
