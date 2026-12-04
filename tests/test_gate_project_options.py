"""Tests for gate_project_options.json: each option's value kind agrees with what git's own help shows for it.

Checked both ways over the whole table, with a reading of the help text independent of the generator's: an option
whose help shows a value is never recorded as a flag (its value would read as an operand), and an option recorded as
taking a value shows one (else it would swallow the next word). Options a newer git renamed are skipped.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import gate_project_options  # noqa: E402

with open(os.path.join(SCRIPTS, "gate_project_options.json"), encoding="utf-8") as handle:
    DATA = json.load(handle)
# Independent of the generator: a long option followed by =, [=, [, or one space and <, ( or [( takes a value.
LONG_VALUE = re.compile(r"^ {4}(?:-[\w#], )?--(?:\[no-\])?([\w-]+)(?:\[?=|\[| <| \(| \[\()")
LONG_ANY = re.compile(r"^ {4}(?:-[\w#], )?--(?:\[no-\])?([\w-]+)")
SHORT_VALUE = re.compile(r"^ {4}-([\w#])(?: <|\[)")


def help_texts():
    """Return {command: git's --help-all text}, read in a throwaway repo."""
    with tempfile.TemporaryDirectory() as repo:
        subprocess.run(["git", "init", "-q", repo], check=True, capture_output=True)
        texts = {}
        for command in DATA["commands"]:
            done = subprocess.run(["git", "-C", repo, *command.split(), "--help-all"], capture_output=True,
                                  text=True, check=False)
            texts[command] = done.stdout + "\n" + done.stderr
        return texts


class Options(unittest.TestCase):
    """The committed tables read option values as git's help shows them."""

    @classmethod
    def setUpClass(cls):
        """Read git's help once."""
        cls.texts = help_texts()

    def test_no_option_that_shows_a_value_is_recorded_as_a_flag(self):
        wrong = []
        for command, text in self.texts.items():
            table = DATA["commands"][command]
            for line in text.splitlines():
                found = LONG_VALUE.match(line)
                if found and table["long"].get(found.group(1)) == "":
                    wrong.append(f"{command} --{found.group(1)}")
                found = SHORT_VALUE.match(line)
                if found and table["short"].get(found.group(1), [None, None])[1] == "":
                    wrong.append(f"{command} -{found.group(1)}")
        self.assertEqual(wrong, [])

    def test_no_option_recorded_with_a_value_shows_none(self):
        wrong = []
        for command, text in self.texts.items():
            shown = {LONG_ANY.match(line).group(1): bool(LONG_VALUE.match(line)) for line in text.splitlines()
                     if LONG_ANY.match(line)}
            wrong += [f"{command} --{name}" for name, kind in DATA["commands"][command]["long"].items()
                      if kind and name in shown and not shown[name]]
        self.assertEqual(wrong, [])

    def test_the_four_value_forms_the_round_3_review_found(self):
        commands = DATA["commands"]
        self.assertEqual([commands["rebase"]["long"]["empty"], commands["am"]["long"]["empty"],
                          commands["commit"]["long"]["fixup"], commands["push"]["long"]["recurse-submodules"]],
                         ["="] * 4)
        self.assertEqual(gate_project_options.kind_of(" (drop|keep|ask)"), "=")
        self.assertEqual(gate_project_options.kind_of(" [(amend|reword):]commit"), "=")
        self.assertEqual(gate_project_options.kind_of("[=<key-id>]"), "?")
        self.assertEqual(gate_project_options.kind_of(" unset the upstream info"), "")

    def test_the_generator_reproduces_the_committed_file_with_the_same_git(self):
        version = subprocess.run(["git", "--version"], capture_output=True, text=True, check=True).stdout.split()[-1]
        if version != DATA["git"]:
            self.skipTest(f"git {version} here; the file is from git {DATA['git']}")
        with tempfile.TemporaryDirectory() as repo:
            subprocess.run(["git", "init", "-q", repo], check=True, capture_output=True)
            done = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "gate_project_options.py")], cwd=repo,
                                  capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(done.stdout), DATA)


if __name__ == "__main__":
    unittest.main()
