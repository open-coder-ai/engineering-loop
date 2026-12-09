"""Tests that literal_files does not stop silently at SCRIPT_DEPTH: a script nested past the limit is a command the gate
cannot read (the unreadable refusal), and ordinary work nested 0 to 3 deep is not refused by this path.

The walk is run with the other layers stubbed off: programs reads only the line it is given (so the walk's own recursion
is the only way to reach an inner script), the rules that judge a word are one stub that names the protected file, and
the loop knows the folder."""
import json
import os
import shlex
import sys
import unittest
from unittest import mock

from gate_patch import patch_gate
from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "gate_plain_corpus.json")
DEEP = "scripts nest too deep"
PROTECTED = ".git/hooks/pre-push"
FOLDER = "/work"


def nest(command, levels):
    """Return the command inside this many `bash -c '...'` scripts."""
    for _ in range(levels):
        command = "bash -c " + shlex.quote(command)
    return command


def flat(command, folder, *_):
    """Return programs' answer with no recursion: the one simple command of the line."""
    return [(shlex.split(command), folder, command)]


def named(program, args, folder):
    """Return a refusal when a word names the protected file."""
    return ["PROTECTED"] if any(PROTECTED in word for word in args) else []


class LiteralDepth(unittest.TestCase):

    def walk(self, command, stubbed=True):
        """Return what literal_files finds for the command in a folder the loop knows."""
        judge = loop_gate.Judge()
        with patch_gate("known", lambda folder: True):
            if not stubbed:
                return judge.literal_files(command, FOLDER)
            with patch_gate("programs", flat), \
                    mock.patch.object(loop_gate.Judge, "hook_files", side_effect=named), \
                    mock.patch.object(loop_gate.Judge, "layout2_words", return_value=[]), \
                    mock.patch.object(loop_gate.Judge, "home_git", return_value=[]):
                return judge.literal_files(command, FOLDER)

    def test_nesting_to_the_limit_is_read(self):
        """Depth 1 to 3 reaches the protected file and says nothing about depth."""
        for levels in range(0, 4):
            found = self.walk(nest(f"rm {PROTECTED}", levels))
            self.assertIn("PROTECTED", found, levels)
            self.assertFalse([text for text in found if DEEP in text], levels)

    def test_nesting_past_the_limit_is_unreadable(self):
        """Depth 4, 5 and 6 writing a protected file is refused as a command the gate cannot read."""
        for levels in (4, 5, 6):
            found = self.walk(nest(f"rm {PROTECTED}", levels))
            self.assertTrue([text for text in found if DEEP in text], levels)

    def test_unknown_folder_is_not_refused(self):
        """A folder the loop does not judge is not refused for depth."""
        judge = loop_gate.Judge()
        with patch_gate("known", lambda folder: False), patch_gate("programs", flat), \
                mock.patch.object(loop_gate.Judge, "layout2_words", return_value=[]):
            self.assertEqual(judge.literal_files(nest("echo hi", 6), "/nowhere"), [])

    def test_plain_corpus_nested_to_the_limit_is_not_refused(self):
        """Each command of the gate's plain corpus, bare and nested 1 to 3 deep, is never refused for depth."""
        with open(DATA, encoding="utf-8") as handle:
            data = json.load(handle)
        commands = [command for group in data["commands"].values() for command in group]
        self.assertGreaterEqual(len(commands) * 4, 200)
        tried = 0
        for command in commands:
            for levels in range(0, 4):
                found = self.walk(nest(command, levels), stubbed=False)
                tried += 1
                self.assertFalse([text for text in found if DEEP in text], (levels, command))
        self.assertEqual(tried, len(commands) * 4)


if __name__ == "__main__":
    unittest.main()
