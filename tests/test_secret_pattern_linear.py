"""Tests that the copied secret pattern is linear on a key name followed by white space, with the matches it had."""
import os
import random
import re
import sys
import unittest

from guard_fixtures import guard_scan
from helpers import CPU

sys.path.insert(0, __import__("helpers").SCRIPTS)
from guard_checks import secrets  # noqa: E402

# The group of the key-name rule that was quadratic, as the catalog's copy wrote it, and as it is written now.
OLD = r"(?:\s*:\s*[\w.|\[\], ]{1,40}?(?=\s*=))?"
NEW = r"(?:\s*:(?:(?=[^\S ]*[ ]\s*=)\s*(?!\s)|\s*(?!\s)[\w.|\[\], ]{1,40}?(?=\s*=)))?"
PASSWORD, KEY = "pass" + "word", "api" + "_key"
FAMILIES = {
    "name, colon, spaces": lambda n: PASSWORD + ":" + " " * n,
    "name, colon, spaces, equals": lambda n: KEY + ":" + " " * n + "=",
    "name, colon, spaces, a word": lambda n: "pass" + "wd:" + " " * n + "a",
    "name, colon, a word, spaces": lambda n: PASSWORD + ": str" + " " * n,
    "name, spaced colon, tabs": lambda n: PASSWORD + " :" + "\t" * n,
    "name, colon, spaces and tabs": lambda n: PASSWORD + ":" + " \t" * (n // 2),
    "name, colon, spaces, walrus": lambda n: "secret" + "_key:" + " " * n + ":=",
    "name, equals, spaces": lambda n: PASSWORD + " =" + " " * n,
    "many names, each with spaces": lambda n: ("pass" + "wd:" + " " * 60) * (n // 67),
}


def pattern(group=NEW):
    """Return the copied pattern, compiled with the given text in place of the group that this change rewrote."""
    text = "\n".join(guard_scan.data("secret_patterns.json")["pattern_lines"])
    assert text.count(NEW) == 1, "the rewritten group is not in the pattern once"
    return re.compile(text.replace(NEW, group))


def ratio(function, small, large, repeats=15):
    """Return the least CPU of the large input over the least of the small one, timed in turn on the same inputs."""
    least = {"small": [], "large": []}
    for _ in range(repeats):
        for key, text in (("small", small), ("large", large)):
            start = CPU()
            function(text)
            least[key].append(CPU() - start)
    return min(least["large"]) / max(min(least["small"]), 1e-4)


def generated():
    """Return made-up lines around the group: a name, a colon, white space of every kind, a type, a sign, a value."""
    names = [PASSWORD, "pass" + "wd", KEY, "apiKey", "secret" + "_key", "auth" + "_token", "client" + "_secret",
             "DB_PASS"]
    spaces = ["", " ", "  ", "\t", " \t", "\t ", "   ", "  ", " ", " 　 "]
    types = ["", ": ", ":", ":str", " :int", "  : Optional[str]", "  :  dict[str, int] ", "  :a b c", "  : x.y|z, w"]
    signs = [":", "=", ":=", "=>", "?=", "==", "= =", ""]
    made = "Abcdefgh" + "1234XyZkkk"
    values = ["", f'"{made}"', f"'{made}'", made + "QQ", "your_key", "$VAR", "<x>", "{{x}}", '"short"',
              "abcdefghijklmnopqrstuvwxyz" + "0123", "a b"]
    chance, lines = random.Random(7), []
    for name in names:
        for quote in ("", '"', "'", "`", '"]'):
            for one in spaces:
                for type_ in types:
                    for two in spaces:
                        for sign in signs:
                            if chance.random() < 0.04:
                                lines.append(name + quote + one + type_ + two + sign + chance.choice(spaces)
                                             + chance.choice(values))
    pieces = [" ", "\t", "  ", ":", "=", "a", "bc", "str", "[]", ".", "|", ",", '"', "'", " "]
    for _ in range(20000):
        parts = [chance.choice(names), chance.choice(("", '"', "'"))]
        parts += [chance.choice(pieces) for _ in range(chance.randint(1, 5))]
        lines.append("".join(parts) + chance.choice(values))
    return lines


class Linear(unittest.TestCase):
    """A hostile line costs about four times as much CPU for four times the input, never about sixteen times."""

    def test_four_times_the_input_costs_under_eight_times_the_cpu_for_every_family(self):
        found = pattern()
        for name, make in FAMILIES.items():
            small, large = make(2000), make(8000)
            self.assertGreater(len(large), 3 * len(small), name)
            found_ratio = ratio(found.search, small, large)
            self.assertLess(found_ratio, 8, (name, round(found_ratio, 1)))

    def test_the_secret_check_of_a_file_costs_under_eight_times_the_cpu_for_four_times_the_line(self):
        def scan(text):
            return secrets.secret_lines(guard_scan.ChangedFile("a.txt", None, text))

        for name, make in FAMILIES.items():
            small, large = make(2000) + "\n", make(8000) + "\n"
            scan_ratio = ratio(scan, small, large)
            self.assertLess(scan_ratio, 8, (name, round(scan_ratio, 1)))


class SameMatches(unittest.TestCase):
    """The pattern with the old group in place of the new one matches the same text, to the character, as this one."""

    def test_the_old_and_the_new_group_find_the_same_span_on_every_generated_line(self):
        old, new, lines = pattern(OLD), pattern(), generated()
        self.assertGreaterEqual(len(lines), 1000)
        wrong = [line for line in lines if (old.search(line) and old.search(line).span()) != (
            new.search(line) and new.search(line).span())]
        self.assertEqual(wrong, [])
        self.assertGreaterEqual(sum(bool(new.search(line)) for line in lines), 1000)

    def test_the_two_groups_agree_on_the_ordinary_fixtures_and_on_each_shape_the_pattern_reports(self):
        old, new, fixtures = pattern(OLD), pattern(), []
        folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
        for name in sorted(name for name in os.listdir(folder) if name.endswith(".txt") and "ordinary" in name):
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                fixtures += handle.read().splitlines()
        self.assertEqual(len(fixtures), 563)
        for line in fixtures:
            self.assertIsNone(new.search(line), line[:20])
            self.assertIsNone(old.search(line), line[:20])
        value = "Abcdefgh" + "1234XyZkkk" + "QQ"
        for line in (f'{PASSWORD} = "{value}"', f"{PASSWORD}: {value}", f'{PASSWORD}  : str = "{value}"',
                     f"{PASSWORD}:\t{value}", f"{KEY}:   {value}", f"{PASSWORD} :   str  = {value}",
                     f"{KEY} :\tdict[str, int]\t= '{value}'", f"{PASSWORD}: {value}{' ' * 9000}"):
            self.assertEqual(new.search(line).span(), old.search(line).span(), line[:30])
            self.assertTrue(guard_scan.compiled("secret_patterns.json").search(line), line[:30])

    def test_the_data_file_holds_the_new_group_once_and_the_old_one_nowhere(self):
        lines = guard_scan.data("secret_patterns.json")["pattern_lines"]
        self.assertEqual(sum(NEW in line for line in lines), 1)
        self.assertEqual(sum(OLD in line for line in lines), 0)
