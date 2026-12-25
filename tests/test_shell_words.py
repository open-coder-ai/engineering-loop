"""The gate's reading of a command line, held to what bash itself runs (tests/shell_words/bash_words.py)."""
import os
import shutil
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "shell_words"))
import bash_words  # noqa: E402

# each line: every stand-in bash runs must be read by the gate, with the same words
LINES = {
    "a here-string's substitution": 'cat t1 <<<"$(git t2)"',
    "a redirection word in backticks": "cat t1 <<<`git t2` t3",
    "a delimiter with a blank before it": "cat t1 <<E\n E\n'\nE\ngit t2 # '",
    "a comment after a body with one quote": 'cat t1 <<E\nsay "\nE\n# x \\\ngit t2',
    "a << in quotes inside a substitution": 'x="$(cat t1 "<<E"; git t2)"',
    "a delimiter and a ) on one line": "x=$(cat t1 <<E\nEOF\nE)\ngit t2",
    "a substitution over lines in a body": "cat t1 <<E\n$(\ngit t2 ')'\n)\nE",
    "a subshell that starts with two brackets": '((cat t1)<<E\n"\nE\n)\ngit t2 # "',
    "a case pattern before a << in quotes": 'x="$(case a in ?)"<<";; esac)"\ngit t2',
    "a comment inside backticks": "(true ` #`);\\\ngit t2",
    "a quoted | before a &": "cat t1 `true \\\\|&git t2`",
}
TWINS = {
    "a quoted body is text": "cat t1 <<'E'\n$(git t2)\ngit t3\nE\ngit t4",
    "a here-string is text": "cat t1 <<<'$(git t2)'",
    "a redirection to a quoted name": "cat t1 >'a b' 2>&1",
    "a |& pipe": "cat t1 |& git t2",
    "brackets and a # in quotes": "x=$(grep t1 ')' f.txt); git t2 '# x)'",
    "a comment with a bracket": "x=$(cat t1 # it's :)\n)\ngit t2",
    "a substitution inside a quoted one": 'cat t1 "$(grep t2 \')\' f.txt; git t3)"',
}


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "needs a POSIX bash")
class BashWords(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.box = bash_words.Sandbox()

    @classmethod
    def tearDownClass(cls):
        cls.box.close()

    def same(self, lines):
        for name, line in lines.items():
            with self.subTest(name):
                got = bash_words.compare(line, self.box)
                self.assertIsNotNone(got, "bash did not read the line")
                self.assertEqual(got[:3], ([], [], []))

    def test_what_bash_runs_is_read(self):
        self.same(LINES)

    def test_text_is_not_read_as_a_command(self):
        self.same(TWINS)
