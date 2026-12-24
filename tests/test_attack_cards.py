"""Tests for every attack card and its signals: the fixed form, the size, and words that stay fast and honest."""
import glob
import json
import os
import re
import sys
import time
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import select_attacks_cards
import select_attacks_scan

MOST_TOKENS = 340
MOST_HANDED = 160  # the title and one reader's lines
HOSTILE_NAMES = tuple(name[:1000] for name in ("a/" * 500, "." * 1000, "-" * 1000, ".github/" * 130,
                                                "requirements" * 90, "Dockerfile." * 90))
SLOWEST = 0.05
LABELS = ("How they get in", "Build so", "Attack test", "Reviewer asks", "In plain words")
SECOND = re.compile(r"([a-z0-9][a-z0-9-]*) \| CWE-\d+(?:/\d+)* \| [^|]+, read \d{4}-\d{2}-\d{2}")
# a group repeated without limit that holds an unlimited repeat: the shape that can run for ever
NESTED = re.compile(r"\((?:\\.|[^()\\])*(?<!\\)[*+](?:\\.|[^()\\])*\)(?:[*+]|\{\d*,\})")


def tokens(text):
    """Return context-report's estimate: words and marks, and half as much again."""
    return int(len(re.findall(r"\w+|[^\w\s]", text)) * 1.5 + 0.5)


def card_files(folder):
    """Return {id: its card's text}."""
    found = {}
    for path in sorted(glob.glob(os.path.join(folder, "*.md"))):
        with open(path, encoding="utf-8") as handle:
            found[os.path.basename(path)[:-3]] = handle.read()
    return found


def signal_entries(folder):
    """Return (file name, group, entry) of every signals entry."""
    found = []
    for path in sorted(glob.glob(os.path.join(folder, "*.json"))):
        with open(path, encoding="utf-8") as handle:
            group = json.load(handle)
        found += [(os.path.basename(path), group["group"], entry) for entry in group["cards"]]
    return found


def hostile(pattern):
    """Return long lines made to tire one pattern: single marks, and its own letters over and over."""
    letters = "".join(re.findall(r"(?<!\\)[A-Za-z_]", pattern)) or "a"
    units = ["a", " ", "(", ")", "'", '"', "\\", "/", ".", "=", "$", "{", "a ", "a.", "=(", letters, letters + " ",
             letters + "(", pattern[:40]]
    return [(unit * select_attacks_scan.MAX_LINE)[:select_attacks_scan.MAX_LINE - 1] + "!" for unit in units if unit]


def form_problems(folder):
    """Return every card that is not in the fixed form or is over its size."""
    problems = []
    for ident, text in card_files(folder).items():
        rows = text.rstrip("\n").split("\n")
        second = SECOND.fullmatch(rows[1]) if len(rows) > 1 else None
        if len(rows) != 2 + len(LABELS) or not rows[0].startswith("# "):
            problems.append(f"{ident}: not the title, the id line and the five labelled lines")
            continue
        if not second or second.group(1) != ident:
            problems.append(f"{ident}: second line is not `{ident} | CWE-n | source, read YYYY-MM-DD`")
        problems += [f"{ident}: line {number} does not start `{label}:`" for number, (label, row) in
                     enumerate(zip(LABELS, rows[2:]), 3) if not row.startswith(label + ": ")]
        if not rows[5].endswith("?"):
            problems.append(f"{ident}: `Reviewer asks` is not one question")
        if tokens(text) > MOST_TOKENS:
            problems.append(f"{ident}: {tokens(text)} tokens, over {MOST_TOKENS}")
        for reader, labels in select_attacks_cards.FIELDS.items():
            handed = "\n".join([rows[0], *(row for row in rows[2:] if row.split(":")[0] in labels)])
            if tokens(handed) > MOST_HANDED:
                problems.append(f"{ident}: {tokens(handed)} tokens for the {reader}, over {MOST_HANDED}")
    return problems


def signal_problems(signals, cards):
    """Return every id that is not written once with its card, and every entry that breaks the signals' form."""
    problems, seen, written = [], {}, set(card_files(cards))
    for name, group, entry in signal_entries(signals):
        ident = entry.get("id", "")
        if ident in seen:
            problems.append(f"{ident}: in {seen[ident]} and in {name}")
        seen[ident] = name
        if group != name[:-5]:
            problems.append(f"{name}: its group is named {group}")
        if set(entry) - {"id", "weight", "paths", "words", "honest"} or entry.get("weight") not in (1, 2, 3):
            problems.append(f"{ident}: an entry holds id, weight 1 to 3, paths, words and honest")
        if not entry.get("words") and not entry.get("paths"):
            problems.append(f"{ident}: nothing can pick it")
        if not entry.get("honest"):
            problems.append(f"{ident}: no honest look-alike")
    problems += [f"{ident}: signals but no card" for ident in sorted(set(seen) - written)]
    problems += [f"{ident}: a card but no signals" for ident in sorted(written - set(seen))]
    return problems


def word_problems(signals):
    """Return every word that does not compile, can run for ever, is slow on a hostile line or hits an honest one."""
    problems = []
    for _, _, entry in signal_entries(signals):
        for word in [*entry.get("paths", []), *entry.get("words", [])]:
            try:
                pattern = re.compile(word)
            except re.error as error:
                problems.append(f"{entry['id']}: {word!r} is no regular expression: {error}")
                continue
            if NESTED.search(word):
                problems.append(f"{entry['id']}: {word!r} repeats a group that repeats")
                continue
            for line in [*hostile(word), *HOSTILE_NAMES]:
                started = time.perf_counter()
                pattern.search(line)
                if time.perf_counter() - started > SLOWEST:
                    problems.append(f"{entry['id']}: {word!r} takes over {SLOWEST}s on {line[:12]!r}...")
                    break
            if word in entry.get("words", []):
                problems += [f"{entry['id']}: {word!r} matches the honest line {line!r}"
                             for line in entry.get("honest", []) if pattern.search(line)]
    return problems


class EveryCard(unittest.TestCase):
    """The cards and signals the plugin ships."""

    def test_form_and_size(self):
        self.assertEqual(form_problems(select_attacks_cards.CARDS), [])

    def test_each_id_is_written_once_with_its_card(self):
        self.assertEqual(signal_problems(select_attacks_cards.SIGNALS, select_attacks_cards.CARDS), [])

    def test_words_are_fast_and_miss_the_honest_lines(self):
        self.assertEqual(word_problems(select_attacks_cards.SIGNALS), [])


class TheChecksThemselves(unittest.TestCase):
    """The checks above fire on a bad card and stay quiet on the stand-ins."""

    STANDIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "attack_standin")

    def test_the_stand_ins_pass(self):
        cards = os.path.join(self.STANDIN, "cards")
        self.assertEqual(form_problems(cards), [])
        self.assertEqual(word_problems(os.path.join(self.STANDIN, "signals")), [])

    def test_a_signals_entry_without_a_card_is_named(self):
        found = signal_problems(os.path.join(self.STANDIN, "signals"), os.path.join(self.STANDIN, "cards"))
        self.assertIn("card-not-written: signals but no card", found)

    def test_a_nested_repeat_is_named_without_being_run(self):
        self.assertTrue(NESTED.search(r"(a+)+$"))
        self.assertTrue(NESTED.search(r"(\s*\w)*x"))
        self.assertFalse(NESTED.search(r"open\([^)]*\)"))
        self.assertFalse(NESTED.search(r"(?:get|post)\s*\("))


if __name__ == "__main__":
    unittest.main()
