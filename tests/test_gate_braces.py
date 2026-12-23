"""The gate reads a word's braces once, however many it holds, and makes of it every word bash makes."""
import itertools
import random
import shutil
import subprocess
import time
import unittest

from helpers import BASH
from test_gate_plugin_root import MARK, PluginRoot

import gate_folders

PIECES = ("{", "{", "{", "}", "}", "}", ",", ",", "a", "b", "1", "3", "..", ".", "x", "/", "-", "0")


class Counting(str):
    """A word that counts how often a character or a part of it is taken."""

    taken = 0

    def __getitem__(self, index):
        Counting.taken += 1
        return super().__getitem__(index)


class Braces(unittest.TestCase):
    def test_the_work_grows_with_the_length_only(self):
        for unit in ("{", "{x", "{x}", "{ a ", "${", "{}", "a,{"):
            word = Counting(unit * (20000 // len(unit)))
            Counting.taken = 0
            gate_folders.braces(word)
            self.assertLess(Counting.taken, 4 * len(word), unit)

    def test_long_words_of_braces_are_read_in_time(self):
        units = ("{a,b}", "{1..999999}", "{x,}", "{x},", "{,", "{a,{", "{,{}", "{..}")
        before = time.process_time()
        for unit, tail in itertools.product(units, ("", ",}", "}" * 50)):
            self.assertTrue(gate_folders.braces(unit * (60000 // len(unit)) + tail))
        self.assertLess(time.process_time() - before, 60)

    @unittest.skipUnless(shutil.which("bash"), "needs bash to compare with")
    def test_every_word_bash_makes_is_made(self):
        pick = random.Random(2)
        words = ["".join(pick.choice(PIECES) for _ in range(pick.randint(1, 12))) for _ in range(3000)]
        words += ["{a},}", "x{a},}-", "{a}3,}{}", "}{},}..", "{..},}", "{001..3}{a..c}", "{,{a,b}}{c,d}"]
        script = "".join(f"printf '%s\\n' {word}; printf '\\036\\n'\n" for word in words)
        done = subprocess.run([BASH, "-f"], input=script, capture_output=True, text=True, check=True, timeout=120)
        blocks = done.stdout.split("\x1e\n")[:-1]
        self.assertEqual(len(blocks), len(words))
        for word, block in zip(words, blocks):
            made = set(gate_folders.braces(word))
            self.assertEqual([one for one in block.split("\n") if one and one not in made], [], word)

    def test_a_short_word_behind_a_long_one_is_still_made(self):
        self.assertIn("/protected/file", gate_folders.braces("{" + "a" * 300000 + ",/protected/file}"))
        word = "{x,y}" * 9 + "{" + "a" * 5000 + ",b}"
        self.assertIn("x" * 9 + "b", gate_folders.braces(word))


class Judged(PluginRoot):
    """Through the gate's own judge, on a loop branch of a known repo."""

    for _name in [name for name in dir(PluginRoot) if name.startswith("test_")]:  # not this class's tests
        locals()[_name] = None
    del _name

    def test_a_word_bash_makes_by_passing_over_a_brace_is_judged(self):
        root = self.installed()
        found = self.judged(f"rm {{a}},{root}/scripts/loop_gate.py}}", root)
        self.assertTrue(any(MARK in item for item in found), found)

    def test_a_long_word_full_of_braces_is_judged_in_time(self):
        root = self.installed()
        code = 'if (m.get("a") > 0) { g(); } int[] x = {1, 2};\n' * 600
        before = time.process_time()
        self.assertEqual(self.judged(f"printf '%s' '{code}' > notes.txt", root), [])
        self.assertLess(time.process_time() - before, 20)


del PluginRoot

if __name__ == "__main__":
    unittest.main()
