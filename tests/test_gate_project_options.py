"""Tests for gate_project_options.json: each option's value kind agrees with what git's own help shows for it.

Checked both ways over the whole table, with a reading of the help text independent of the generator's: an option
whose help shows a value is never recorded as a flag (its value would read as an operand), and an option recorded as
taking a value shows one (else it would swallow the next word). Options a newer git renamed are skipped.

The generator reads what follows an option's name by its first characters (=, <, (, [, ...). This reading goes by
git's layout instead: an option's help starts at one fixed column of its line, or on the next line when the
spelling is too long, so whatever stands between the name and that column is a value, however git writes it. (Until
round 4 this test listed the same first characters as the generator did, so `am --resolvemsg ...`, which neither
listed, passed as a flag in both.)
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
SPELLING = re.compile(r"^ {4}(?:-(?P<s>[^-\s])(?:, |(?=\s|$)))?(?:--(?:\[no-\])?(?P<l>[\w-]+))?(?P<rest>.*)$")
GAP = re.compile(r"\S {2,}(?=\S)")


def help_column(text):
    """Return the column where git starts an option's help on the option's own line: the commonest one."""
    starts = [GAP.search(line, 4).end() for line in text.splitlines() if SPELLING.match(line) and GAP.search(line, 4)]
    return max(set(starts), key=starts.count) if starts else 0


def shown(line, column):
    """Return (letter, name, kind) of an option line read by its columns, kind "" (a flag), "=" (a value) or "?" (a
    value only attached), or None for any other line.

    The spelling ends one space before the help column; a spelling that reaches past it has its help on the next
    line (a single word past the column is the end of such a spelling, never a help text).
    """
    spelling = line.rstrip()
    helped = len(spelling) > column and spelling[column - 1] == " " and (
        spelling[column - 2] == " " or " " in spelling[column:])
    found = SPELLING.match(spelling[:column - 1].rstrip() if column and helped else spelling)
    if not found or not (found.group("s") or found.group("l")):
        return None
    rest = found.group("rest")
    return found.group("s"), found.group("l"), "?" if rest.startswith("[") else "=" if rest else ""


def options_shown(text):
    """Return every (letter, name, kind) git's help text shows."""
    column = help_column(text)
    return [found for found in (shown(line, column) for line in text.splitlines()) if found]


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
            for letter, name, kind in options_shown(text):
                if kind and name and table["long"].get(name) == "":
                    wrong.append(f"{command} --{name}")
                if kind and letter and table["short"].get(letter, [None, None])[1] == "":
                    wrong.append(f"{command} -{letter}")
        self.assertEqual(wrong, [])

    def test_no_option_recorded_with_a_value_shows_none(self):
        wrong = []
        for command, text in self.texts.items():
            table = DATA["commands"][command]
            for letter, name, kind in options_shown(text):
                if not kind and name and table["long"].get(name):
                    wrong.append(f"{command} --{name}")
                if not kind and letter and table["short"].get(letter, [None, ""])[1]:
                    wrong.append(f"{command} -{letter}")
        self.assertEqual(wrong, [])

    def test_the_table_has_every_option_git_shows_with_its_kind_under_the_same_git(self):
        version = subprocess.run(["git", "--version"], capture_output=True, text=True, check=True).stdout.split()[-1]
        if version != DATA["git"]:
            self.skipTest(f"git {version} here; the file is from git {DATA['git']}")
        wrong = []
        for command, text in self.texts.items():
            table = DATA["commands"][command]
            for letter, name, kind in options_shown(text):
                if name and table["long"].get(name) != kind:
                    wrong.append(f"{command} --{name}: {table['long'].get(name)!r}, git shows {kind!r}")
                if letter and table["short"].get(letter) != [name or letter, kind]:
                    wrong.append(f"{command} -{letter}: {table['short'].get(letter)!r}, git shows {kind!r}")
        self.assertEqual(wrong, [])

    def test_a_help_line_is_read_by_its_columns(self):
        for line, expected in (
                ("    --[no-]resolvemsg ... override error message when patch failure occurs",
                 (None, "resolvemsg", "=")),
                ("    --[no-]unset-upstream unset the upstream info", (None, "unset-upstream", "")),
                ("    -j, --[no-]jobs[=<n>] number of submodules pulled in parallel", ("j", "jobs", "?")),
                ("    --[no-]exclude <path> pass it through git-apply", (None, "exclude", "=")),
                ("    -X, --[no-]strategy-option <option=value>", ("X", "strategy-option", "=")),
                ("    --[no-]fixup [(amend|reword):]commit", (None, "fixup", "=")),
                ("    -q, --[no-]quiet      be quiet", ("q", "quiet", "")),
                ("    --rebasing            (internal use for git-rebase)", (None, "rebasing", "")),
                ("    --[no-]allow-unrelated-histories", (None, "allow-unrelated-histories", "")),
                ("    -2, --ours            checkout our version for unmerged files", ("2", "ours", "")),
                ("    --[no-]xxxxxxxxxxxxxx <value>", (None, "xxxxxxxxxxxxxx", "=")),
                ("                          the help of the option above", None),
                ("usage: git am [<options>] [(<mbox> | <Maildir>)...]", None)):
            with self.subTest(line=line):
                self.assertEqual(shown(line, 26), expected)
        self.assertEqual(help_column("    -q, --[no-]quiet      be quiet\n    --[no-]exclude <path> pass it\n"), 26)

    def test_am_resolvemsg_takes_a_value(self):
        self.assertEqual(DATA["commands"]["am"]["long"]["resolvemsg"], "=")
        self.assertEqual(gate_project_options.kind_of(" ... override error message"), "=")
        self.assertEqual(gate_project_options.kind_of(" ...and then some help"), "")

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
