"""The gate reads nested quotes as bash does: of random nestings, bash runs no command the gate did not see."""
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest

from helpers import BASH, SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_shell  # noqa: E402

LINES = 3000
DEPTH = 4
MARK = re.compile(r"MARK\d+")
EXPANDED = re.compile(r"\$\{[^{}]*\}|\$\([^()]*\)|`[^`]*`|\$\$")
# Run by bash before the line: PATH names no folder, so a word that is no builtin only writes its own name down.
PRELUDE = 'command_not_found_handle() { printf "%s\\n" "$1" >&9; }\n'
ATOMS = ("a", " ", " ", "; ", "#", " #", "\\'", '\\"', "\\`", "\\$", "\\\\", "}", "{", ")")


class Lines:
    """Random command lines built from ' \" ` $( ) ${ } and the backslash around numbered marker commands."""

    def __init__(self, seed):
        self.random, self.marks = random.Random(seed), 0

    def mark(self):
        self.marks += 1
        return f"MARK{self.marks}"

    def word(self, depth, quoted):
        kinds = ["atom", "atom"] + (["double", "single", "tick", "paren", "brace"] if depth < DEPTH else [])
        kinds += ["case"] if depth < DEPTH else []
        kind = self.random.choice(kinds)
        if kind == "case":
            body = self.command(depth + 1)
            pattern = self.random.choice(("a)", "(a)", "a|b)"))
            return f"$(case a in {pattern} {body};; esac; {self.mark()})"
        if kind == "atom":
            return self.random.choice(ATOMS if quoted else ("a", "\\'", '\\"', "\\`", "\\\\"))
        if kind == "single":
            return "'" + "".join(self.random.choice(('"', "a", "`", "$(", ")", "}", ";", "${")) for _ in range(2)) + "'"
        if kind == "double":
            return '"' + self.words(depth + 1, True) + '"'
        if kind == "tick":
            return "`" + self.command(depth + 1).replace("`", "\\`") + "`"
        if kind == "paren":
            return "$(" + self.command(depth + 1) + ")"
        return "${unset:-" + self.words(depth + 1, quoted) + "}"

    def words(self, depth, quoted):
        return "".join(self.word(depth, quoted) for _ in range(self.random.randint(1, 3)))

    def command(self, depth):
        if self.random.random() < 0.3:
            return self.mark()
        first = self.random.choice(("echo ", ": ", "x="))
        tail = "; " + self.mark() if self.random.random() < 0.4 else ""
        return first + self.words(depth, False) + tail

    def line(self):
        self.marks = 0
        parts = [self.command(0) for _ in range(self.random.randint(1, 3))]
        return "; ".join([*parts, self.mark()])


def ran_by_bash(line, folder):
    """Return the markers bash runs for a line, in an empty folder with no program on PATH."""
    log = os.path.join(folder, "log")
    with open(log, "w", encoding="utf-8"):
        pass
    script = os.path.join(folder, "script")  # a file: Git Bash on Windows rewrites backslashes of a -c argument
    with open(script, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(f"exec 9>>'{log.replace(os.sep, '/')}'\n{PRELUDE}PATH=/nowhere\n{line}\n")
    subprocess.run([BASH, "--norc", "--noprofile", "script"], cwd=folder, capture_output=True, timeout=30)
    with open(log, encoding="utf-8", errors="replace") as handle:
        return {name for name in handle.read().split("\n") if MARK.fullmatch(name)}


def seen_by_gate(line, folder):
    """Return the markers the gate reads as the program of a command, past words that are only expansions (bash drops
    such a word when it is empty; what the gate says of a program it cannot name is another rule's)."""
    found = set()
    for tokens, _, _ in gate_shell.programs(line, folder):
        words = EXPANDED.sub(" ", " ".join(tokens)).split()
        found.update(word for word in words[:1] if MARK.fullmatch(word))
    return found


class Nesting(unittest.TestCase):
    def test_bash_runs_no_marker_the_gate_did_not_see(self):
        lines, missed, ran_total = Lines(20261224), [], 0
        with tempfile.TemporaryDirectory() as folder:
            for _ in range(LINES):
                line = lines.line()
                ran = ran_by_bash(line, folder)
                ran_total += len(ran)
                hidden = ran - seen_by_gate(line, folder)
                if hidden:
                    missed.append((line, sorted(hidden)))
        self.assertGreater(ran_total, LINES)  # the lines do run their markers, so the comparison says something
        self.assertEqual(missed[:5], [], f"{len(missed)} of {LINES} lines hide a command")

    def test_a_quote_that_never_closes_hides_nothing(self):
        for opened in ("'", '"', "`", "${x:-", '"$('):
            with self.subTest(opened=opened):
                self.assertIn("MARK1", seen_by_gate(f"echo {opened}; MARK1", tempfile.gettempdir()))

    def test_a_substitution_that_starts_with_a_subshell_is_no_sum(self):
        for line in ('echo "$((true) && MARK1)"', "echo $((true) && MARK1)", "echo $( (true) && MARK1)"):
            with self.subTest(line=line):
                self.assertIn("MARK1", seen_by_gate(line, tempfile.gettempdir()))

    def test_a_text_read_again_takes_no_command_for_a_heredoc_body(self):
        for line in ('z=$(true # a "\ncat <<E\nsay "\nE\n)x\nMARK1', 'echo "$(cat <<E\nsay "\nE\nMARK1)"',
                     'true $(true # a )\ncat <<\'E\'\n# b\nE\nMARK1)x'):
            with self.subTest(line=line):
                self.assertIn("MARK1", seen_by_gate(line, tempfile.gettempdir()))

    def test_the_bracket_of_a_case_pattern_closes_no_substitution(self):
        for line in ('echo "$(case a in a) :;; esac; MARK1)"', 'echo "$(case a in (a) :;; b|c) :;; esac; MARK1)"',
                     'echo "$(case a in a) case b in b) :;; esac;; esac; MARK1)"',
                     'echo "$(case "$(echo a)" in a) MARK1;; esac)"', 'echo "$(echo case in)"; MARK1; echo ")"'):
            with self.subTest(line=line):
                self.assertIn("MARK1", seen_by_gate(line, tempfile.gettempdir()))

    def test_a_word_glued_to_an_assigned_value_hides_no_command(self):
        for line in ("x=()\\; MARK1", "x=(a b)\\; MARK1", "x=$()\\; MARK1", "x=()y MARK1"):
            with self.subTest(line=line):
                self.assertIn("MARK1", seen_by_gate(line, tempfile.gettempdir()))


if __name__ == "__main__":
    unittest.main()
