"""Tests for pr_text_check.py: a commit message line that credits a model or links an agent session."""
import subprocess
import sys
import time
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import pr_text_check  # noqa: E402


ATTRIBUTION = pr_text_check.ATTRIBUTION_RULE


def named(text):
    """Return the numbers of the lines the commit rule would name."""
    lines = text.split("\n")
    return [number + 1 for number in range(len(lines))
            if pr_text_check.attribution_hit(pr_text_check.folded(lines, number))]


def model_trailer():
    """Return a trailer naming a model, built at run time so the whole line is not in the source."""
    return "Co-Authored" + "-By: " + "Clau" + "de Son" + "net 5 <noreply@" + "anthro" + "pic.com>"


def session_link():
    """Return a link to an agent session with an all-zero id, built at run time."""
    return "https://" + "claude" + ".ai/code/" + "session_" + "0" * 24


TRAILER = "Co-Authored" + "-By"
WORDS = ["Claude", "Gemini", "Opus", "Haiku", "Sonnet", "Copilot", "Codex", "GPT"]
SURNAMES = ["Monet", "Smith", "Jones", "Tanaka", "Okafor", "Lindqvist", "Reyes", "Park"]
PEOPLE = ["Claude Monet", "Gemini Smith", "Opus Jones", "Haiku Tanaka", "Ada Lovelace", "Sonnet Park", "Fable Reyes"]
CAUGHT = [
    TRAILER + ": Clau" + "de Son" + "net 5.5 <noreply@" + "anthropic.com>",
    TRAILER + ": Pat Doe <noreply@" + "ANTHROPIC.COM>",
    TRAILER + ": Pat Doe <noreply@" + "openai.com>",
    TRAILER + ": Clau" + "de",
    TRAILER + ": Clau" + "de Op" + "us 4.5 (1M context) <x@example.org>",
    TRAILER + ": GP" + "T-5 <x@example.org>",
    TRAILER + ": Gemi" + "ni Pro <x@example.org>",
    TRAILER + ": Cop" + "ilot",
    TRAILER + ": Son" + "net 5 <x@example.org>",
    "claude" + ".ai/code/" + "session_" + "0" * 24,
    "www." + "claude" + ".com/code/" + "cse_" + "0" * 24,
    "https://" + "claude" + ".ai/code/" + "0" * 24,
    "https://" + "claude" + ".ai/share/" + "0" * 24,
    "https://" + "claude" + ".ai/chat/" + "0" * 24,
    "chatgpt" + ".com/share/" + "0" * 24,
    "https://" + "chatgpt" + ".com/c/" + "0" * 24,
    TRAILER + ": GP" + "T-4o <x@example.org>",
    TRAILER + ": gp" + "t-4o-mini",
    TRAILER + ": Git" + "Hub Cop" + "ilot <x@example.org>",
    TRAILER + ": GITHUB COP" + "ILOT",
    "https://chat." + "openai" + ".com/share/" + "0" * 24,
    "https://" + "claude" + ".ai/chat/" + "0123abcd-4567-89ef-0123-456789abcdef",  # a real id is a UUID
    "https://" + "claude" + ".com/share/" + "0123abcd-4567-89ef-0123-456789abcdef",
    TRAILER + ": " + "Clau" + "de AI",  # a model named without the vendor's address
    TRAILER + ": " + "Clau" + "de Agent <x@example.org>",
    TRAILER + ": " + "Clau" + "de Code Agent",
    TRAILER + ": " + "Anthro" + "pic Clau" + "de <x@example.org>",
    TRAILER + ": " + "anthro" + "pic-code-agent[bot]",
    TRAILER + ": " + "Gemi" + "ni Assistant",
    "https://" + "claude" + ".ai/session_" + "01AbC",  # a short session id is still refused, as on base
    "https://" + "claude" + ".ai/session/" + "01AbC",
]
# A trailer folded over two lines: the value starts on an indented line after the trailer word.
FOLDED_CAUGHT = [
    TRAILER + ":\n  " + "Clau" + "de Son" + "net 5 <noreply@" + "anthropic.com>",
    TRAILER + ": " + "Clau" + "de Son" + "net 5\n\t<noreply@" + "anthropic.com>",
    TRAILER + ":\n " + "Clau" + "de AI",
    # refused on the trailer line alone; a continuation must never lift the refusal
    TRAILER + ": <Clau" + "de Son" + "net 5> <noreply@" + "anthropic.com>\n  see below",
    TRAILER + ": Clau" + "de Son" + "net 5 <noreply@" + "anthropic.com>\n  - a nested list line",
    TRAILER + ": Clau" + "de Son" + "net 5 <noreply@" + "anthropic.com>\n    * another item",
]
FOLDED_PASSING = [
    TRAILER + ":\n  Ada Lovelace <ada@example.org>",
    TRAILER + ": Ada Lovelace\n  <ada@example.org>",
    TRAILER + ":\n",  # nothing folded under it
    TRAILER + ":\nThe model of the order is a state machine.",  # next line is not indented: not a continuation
]


TRAPS = [f"{TRAILER}: {first} {last}" for first in WORDS for last in ("Monet", "Smith", "3rd", "Team", "Weber", "Park")] + [
    TRAILER + ": Claude 2 Smith", TRAILER + ": Claude Max Weber", TRAILER + ": GitHub", TRAILER + ": GitHub Smith",
    TRAILER + ": Opus 5 Jones", TRAILER + ": Sonnet", TRAILER + ": Ada Lovelace <ada@" + "claude" + ".example.org>",
    TRAILER + ": Clau" + "de Dupont <clau" + "de@example.com>", TRAILER + ": Clau" + "de Monet",
    TRAILER + ": Anthro" + "pic Smith", TRAILER + ": Agent Smith", TRAILER + ": Clau" + "de Aiello",
    TRAILER + ": Gemi" + "ni Botha"]
NOT_SESSIONS = [  # links to the product's chat page, not to a session
    "https://" + "claude" + ".com/chat/new",
    "https://" + "claude" + ".ai/chat/new?q=hello",
    "https://" + "claude" + ".ai/chat/",
    "https://" + "claude" + ".ai/share/new",
    "https://" + "claude" + ".ai/chat/recents",
]
HOSTILE = {  # name: line of 100 KB meant to make a pattern or the name parser slow
    "versions after a family word": TRAILER + ": Gemi" + "ni" + " 1.1.1." * 14300,
    "tier words after a family word": TRAILER + ": Gemi" + "ni" + " Pro" * 25000,
    "a long name": TRAILER + ": " + "x" * 100000,
    "an open angle bracket": TRAILER + ": " + "<" * 100000,
    "a long run of spaces then an address": TRAILER + ":" + " " * 100000 + "<>",
    "markers before the trailer word": ">" * 100000 + TRAILER,
    "a long id": "claude" + ".ai/code/" + "a" * 100000,
    "repeated scheme and host starts": "https://" * 12500 + "claude" + ".ai",
    "repeated www": "www." * 25000,
    "a long share id": "chatgpt" + ".com/share/" + "a" * 100000,
}
PROBE = "import sys, pr_text_check; pr_text_check.attribution_hit(sys.stdin.read())"


class Attribution(unittest.TestCase):
    """The matcher the commit rule reads."""

    def test_each_form_of_model_trailer_and_agent_link_is_refused(self):
        for line in CAUGHT:
            with self.subTest(line=line):
                self.assertEqual(named(f"intro\n{line}\n"), [2])

    def test_a_near_identical_text_that_names_no_model_and_no_session_passes(self):
        for name, line in (("human co-author", TRAILER + ": Ada Lovelace <ada@example.org>"),
                           ("home page", "See https://" + "claude" + ".ai/ for the product."),
                           ("docs link", "Docs: https://" + "docs.claude" + ".com/en/home"),
                           ("code page without an id", "Open https://" + "claude" + ".ai/code to start."),
                           ("a longer host", "See https://" + "evilclaude" + ".ai/chat/abc"),
                           ("the word model in prose", "The model of the order is a state machine; no co-author here."),
                           ("trailer word in prose", "We no longer add a Co-Authored" + "-By line for tools."),
                           ("session word in prose", "The login session expires after an hour.")):
            with self.subTest(case=name):
                self.assertEqual(named(f"## Summary\n\n{line}\n"), [])

    def test_a_human_co_author_whose_name_or_address_holds_a_model_word_passes(self):
        lines = [f"{TRAILER}: {name} <{mail}>" for name in PEOPLE for mail in ("pat@example.org", "pat@" + "claude" + "-fans.org")]
        lines += [f"{TRAILER}: {first} {last} <{first.lower()}@example.org>" for first in WORDS for last in SURNAMES]
        lines += ["Reviewed " + "by Claude Monet", "Thanks to Gemini Smith for the review."]
        self.assertGreaterEqual(len(lines), 70)
        refused = [line for line in lines if pr_text_check.attribution_hit(line)]
        self.assertEqual(refused, [])

    def test_a_co_author_whose_first_name_alone_is_claude_and_has_an_own_address_is_a_person(self):
        name = "Clau" + "de"
        people = [f"{TRAILER}: {name} <{name.lower()}@example.com>", f"{TRAILER}:  {name}  <c.d@example.org>",
                  f"{TRAILER}: {name} <123+cdupont@users.noreply.github.com>"]
        self.assertEqual([line for line in people if pr_text_check.attribution_hit(line)], [])
        models = [f"{TRAILER}: {name}", f"{TRAILER}: {name} <>", f"{TRAILER}: {name} <noreply@" + "anthropic.com>",
                  f"{TRAILER}: {name} <" + name.lower() + "@anthropic.com>",
                  f"{TRAILER}: {name} <bot@" + "openai.com>", f"{TRAILER}: {name} (Opus 4.1) <x@example.org>",
                  f"{TRAILER}: {name}[bot] <1+x@users.noreply.github.com>",
                  f"{TRAILER}: {name} <1+{name.lower()}[bot]@users.noreply.github.com>",
                  f"{TRAILER}: {name} 4 <x@example.org>"]
        self.assertEqual([line for line in models if not pr_text_check.attribution_hit(line)], [])

    def test_a_link_to_the_chat_page_is_not_a_session_and_passes(self):
        refused = [line for line in NOT_SESSIONS if pr_text_check.attribution_hit(line)]
        self.assertEqual(refused, [])

    def test_a_model_trailer_folded_over_two_lines_is_refused_at_the_trailer_line(self):
        for folded in FOLDED_CAUGHT:
            with self.subTest(folded=folded):
                self.assertEqual(named(f"intro\n{folded}\ntail\n"), [2])
                self.assertTrue(pr_text_check.attribution_hit(folded))

    def test_a_human_trailer_folded_over_two_lines_passes(self):
        for folded in FOLDED_PASSING:
            with self.subTest(folded=folded):
                self.assertEqual(named(f"intro\n{folded}\ntail\n"), [])
                self.assertFalse(pr_text_check.attribution_hit(folded))

    def test_a_name_that_is_no_model_passes_whatever_words_it_holds(self):
        refused = [line for line in TRAPS if pr_text_check.attribution_hit(line)]
        self.assertGreaterEqual(len(TRAPS), 51)
        self.assertEqual(refused, [])

    def test_a_hostile_line_of_100_kb_is_read_in_under_a_second_by_every_pattern_and_the_name_parser(self):
        for name, line in HOSTILE.items():
            with self.subTest(case=name):
                started = time.monotonic()
                try:
                    subprocess.run([sys.executable, "-c", PROBE], input=line, text=True, cwd=SCRIPTS, timeout=10,
                                   capture_output=True, check=True)
                except subprocess.TimeoutExpired:
                    self.fail(f"{name}: still running after 10 s")
                self.assertLess(time.monotonic() - started, 1.0)
