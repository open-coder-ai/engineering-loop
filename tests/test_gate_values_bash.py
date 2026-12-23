"""The written-out reading of a call against bash: whatever bash runs, the written-out text runs too.

Lines come from a generator in the reading's grammar, with a fixed seed. Bash runs each with a PATH of its own that
holds only logging stand-ins, once as typed and once as written out.
"""
import collections
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)

import gate_values  # noqa: E402

BASH = shutil.which("bash")
SEED, LINES = 20261223, 300  # LINES: how many written-out lines are run
NAMES = ("A", "B", "C", "Ab")
TEXTS = ("main", "b/c", "x", "d1", "v-2", "/s")
# Each stand-in writes its name and every word it gets to the log.
STAND_IN = """#!/bin/sh
line=${0##*/}
for word in "$@"; do line="$line [$word]"; done
printf '%s\\n' "$line" >> "$STANDIN_LOG"
"""


def word(pick, inside):
    """Return a word: plain text, one or two uses of a name or an argument, joined or quoted."""
    def piece():
        kind = pick.randrange(6 if inside else 5)
        if kind == 0:
            return pick.choice(TEXTS)
        if kind < 3:
            return "$" + pick.choice(NAMES)
        if kind < 5:
            return "${" + pick.choice(NAMES) + "}"
        return "$1"

    made = "".join(piece() for _ in range(pick.choice((1, 1, 2, 3))))
    return pick.choice((made, made, f'"{made}"', f"'{made}'", f"{made}/y"))


def simple(pick, inside, functions):
    """Return one command: an assignment, a stand-in, a call, or in a body a local."""
    kind = pick.randrange(8)
    if kind < 3:
        return f"{pick.choice(NAMES)}={word(pick, inside).replace(chr(39), '')}"
    if kind == 3 and functions:
        return f"{pick.choice(functions)} {word(pick, False)}" + pick.choice(("", "", " > out", " 2>&1"))
    if kind == 4 and inside:
        name = pick.choice(NAMES)
        return pick.choice((f"local {name}", f"local {name}={word(pick, inside)}"))
    if kind == 5:
        return pick.choice(("true", "false", "p end", "p a # $A"))
    return " ".join([pick.choice(("p", "q")), *(word(pick, inside) for _ in range(pick.choice((1, 2, 3))))])


def chain(pick, inside, functions, count):
    """Return commands joined by ;, newlines, && and, between two stand-ins, |."""
    made = simple(pick, inside, functions)
    for _ in range(count):
        following = simple(pick, inside, functions)
        joint = pick.choice(("; ", "; ", "\n", " && "))
        if made.split(";")[-1].split("\n")[-1].strip().startswith("p ") and following.startswith("q "):
            joint = pick.choice((joint, " | "))
        made += joint + following
    return made


def line(pick):
    """Return one call: a value for each name, some functions, then commands that may call them."""
    head, functions = "".join(f"{name}={pick.choice(TEXTS)}; " for name in NAMES), []
    for name in ("f", "g")[:pick.choice((0, 1, 1, 2))]:
        head += f"{name}() {{ {chain(pick, True, [], pick.randrange(3))}; }}; "
        functions.append(name)
    return head + chain(pick, False, functions, pick.randrange(1, 6))


@unittest.skipUnless(BASH and os.name != "nt", "needs bash and stand-ins with a shebang")
class AgainstBash(unittest.TestCase):
    """What bash runs of a line is in what it runs of the line written out."""

    def setUp(self):
        """Make the stand-ins' folder and a folder to run in."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.bin, self.work = os.path.join(folder.name, "bin"), os.path.join(folder.name, "work")
        self.log = os.path.join(folder.name, "log")
        os.makedirs(self.bin)
        os.makedirs(self.work)
        for name in ("p", "q"):
            path = os.path.join(self.bin, name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(STAND_IN)
            os.chmod(path, 0o755)

    def ran(self, text):
        """Return how often bash ran each stand-in with each list of words."""
        with open(self.log, "w", encoding="utf-8"):
            pass
        subprocess.run([BASH, "--noprofile", "--norc", "-c", text], cwd=self.work, capture_output=True, check=False,
                       timeout=30, env={"PATH": self.bin, "STANDIN_LOG": self.log})
        with open(self.log, encoding="utf-8") as handle:
            return collections.Counter(handle.read().splitlines())

    def test_the_written_out_text_runs_all_that_bash_runs(self):
        pick, written, drawn = random.Random(SEED), 0, 0
        while written < LINES and drawn < 10 * LINES:
            typed = line(pick)
            drawn += 1
            plain = gate_values.written_out(typed)
            if plain is None:
                continue
            written += 1
            with self.subTest(number=drawn, line=typed):
                self.assertEqual(self.ran(typed) - self.ran(plain), collections.Counter(), plain)
        self.assertEqual(written, LINES)


class Text(unittest.TestCase):
    """How the written-out text is spelled."""

    def test_a_name_that_stays_never_runs_into_what_follows(self):
        self.assertIn("p ${A}b/c", gate_values.written_out("A=main; B=b/c; B=$B; p $A$B"))
        self.assertIn("p ${A}x", gate_values.written_out("D=x; f() { p $A$1; }; f $D"))

    def test_a_command_that_leaves_nothing_is_written_as_the_null_command(self):
        self.assertEqual(gate_values.written_out("f() { local C; }; f && p x"), ": && p x")

    def test_a_calls_redirect_does_not_hang_on_how_its_body_ended(self):
        plain = gate_values.written_out("f() { false; }; p x && f 2>&1 | q y")
        self.assertEqual(plain, "p x && :\nfalse\n: 2>&1 | q y")

    def test_an_unbraced_use_that_zsh_would_change_is_not_read(self):
        for tail in ("$F:h", "$F[1]", '"$F:"', "$F: x", "$F:", '"$F[1]"'):
            with self.subTest(tail=tail):
                self.assertIsNone(gate_values.written_out(f"S=/s; F=$S/a; p {tail}"))
        self.assertIsNone(gate_values.written_out("f() { p $1:h; }; f a"))
        self.assertIn("p /s/a:h", gate_values.written_out("S=/s; F=$S/a; p ${F}:h"))


if __name__ == "__main__":
    unittest.main()
