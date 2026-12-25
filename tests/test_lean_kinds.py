"""Ordinary kinds of work, walked whole: tests in the source file, only a test asked, and why nothing ran."""
import json
import os
import re
import shutil
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import lean_kinds  # noqa: E402
from helpers import write
from lean_walk import CODE, TEST, named, next_line
from test_lean_days_2 import BASE, PLAIN, SHOWN, WORK, Day

LINT = "- Lint / format / type check:"
IN_FILE = ("import unittest\n\n\ndef slugify(text):\n    {body}\n\n\nclass Words(unittest.TestCase):\n"
           "    def test_words(self):\n        self.assertEqual({call}, {wanted!r})\n")
STANDS = "it can't be run without the change, because it stands in the changed file"


LOWER_TEST = TEST.replace("test_words", "test_lower").replace("slugify('a b'), 'a-b'", "slugify('AB'), 'ab'")
LOWER_SHOWN = "P1: tests/test_slug.py::Words::test_lower\n"
LOWER = "def slugify(text):\n    return text.lower()\n"
ASKED_LOWER = "Add a test that slugify lower-cases the words."
FOUND = "it may have found a bug, or the test may be wrong"


class Kinds(Day):
    """The days that showed a gap, and their honest twins."""

    def settings_line(self, label, value):
        """Set one line of the project's settings file."""
        path = os.path.join(self.project, "engineering-loop.md")
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        lines = [f"{label} {value}" if line.startswith(label) else line for line in lines]
        write(self.project, "engineering-loop.md", "\n".join(lines) + "\n")

    def in_file(self, call, wanted):
        """Walk a change whose test stands in the changed source file."""
        was = IN_FILE.format(body="return text", call="slugify('a')", wanted="a").partition("\n\n\nclass")[0]
        self.project_is({**BASE, "slug.py": was + "\n"}, tests="python3 -m unittest slug tests.test_old")
        now = IN_FILE.format(body="return '-'.join(text.lower().split())", call=call, wanted=wanted)
        return self.day({"slug.py": now}, "P1: slug.py::Words::test_words\n", expected="slug.py")

    def test_d26_a_test_in_the_source_file_is_shown(self):
        out = self.in_file("slugify('a b')", "a-b")
        self.over(out, "done, shown by slug.py::Words::test_words", f"new, and it passes; {STANDS}")

    def test_d26_a_test_in_the_source_file_that_names_nothing_changed(self):
        out = self.in_file("'a'.upper()", "A")
        self.over(out, "not shown:", STANDS, "names nothing the change adds or changes")

    @unittest.skipUnless(shutil.which("cargo"), "no cargo here")
    def test_d26_a_rust_test_in_the_source_file(self):
        lib = "pub fn slugify(s: &str) -> String {{\n    {body}\n}}\n"
        test = ("\n#[cfg(test)]\nmod tests {\n    use super::*;\n\n    #[test]\n    fn words_are_joined() {\n"
                "        assert_eq!(slugify(\"a b\"), \"a-b\");\n    }\n}\n")
        self.project_is({"Cargo.toml": '[package]\nname = "slug"\nversion = "0.1.0"\nedition = "2021"\n',
                         ".gitignore": "target/\nCargo.lock\n__pycache__/\n",
                         "src/lib.rs": lib.format(body="s.to_string()")}, tests="cargo test")
        now = lib.format(body='s.split_whitespace().collect::<Vec<_>>().join("-")') + test
        out = self.day({"src/lib.rs": now}, "P1: src/lib.rs::tests::words_are_joined\n", expected="src/lib.rs")
        self.over(out, "done, shown by src/lib.rs::tests::words_are_joined", STANDS)

    def only_a_test(self, request):
        """Walk a run whose whole change is one new passing test of what already works."""
        self.project_is({**BASE, "slug.py": CODE})
        return self.day({"tests/test_slug.py": TEST}, SHOWN, request, "tests/test_slug.py")

    def test_d07_only_a_test_is_asked_for(self):
        out = self.only_a_test("Add a test that slugify joins words with a hyphen.")
        self.over(out, "The one point is done and shown.", "the test asked for is there and passes")

    def test_d07_a_test_asked_for_that_looks_at_no_result_is_named(self):
        self.project_is({**BASE, "slug.py": CODE})
        empty = TEST.replace("self.assertEqual(slugify('a b'), 'a-b')", "slugify('a b')")
        out = self.day({"tests/test_slug.py": empty}, SHOWN, "Add a test that slugify joins words with a hyphen.",
                       "tests/test_slug.py")
        self.over(out, "the test asked for is there and passes; shown, but")

    def test_d07_a_change_that_is_not_made_is_not_shown_by_a_passing_test(self):
        out = self.only_a_test("Make slugify join the words with a hyphen.")
        self.over(out, "not shown", "passes without the change")

    def test_the_builder_is_not_asked_for_a_red_test_where_only_a_test_is_wanted(self):
        out = self.build_step("Add a test for slugify.", "tests/test_slug.py")
        with open(re.search(r'[^\s"\']+/build\.md', out).group(0), encoding="utf-8") as handle:
            order = handle.read()
        self.assertIn("A point that only asks for a test of what works already: it may pass", order)
        self.assertIn("or after its no test: reason", order)

    def red_test(self, files=None, also=""):
        """Walk a request for a test alone, whose new test is red on the code as it is."""
        self.project_is({**BASE, "notes.txt": "slugs\n"})
        out = self.build_step(ASKED_LOWER, "tests/test_slug.py")
        return self.worked(out, {"tests/test_slug.py": LOWER_TEST, **(files or {})}, LOWER_SHOWN + also)

    def wished(self, out, point, files):
        """Give the person's answer as a new wish; do the builder's work; return the last step."""
        out = self.step(next_line(out))
        body = (f"Request:\n{ASKED_LOWER} {point}\nP1: {ASKED_LOWER}\nP2: {point}\n"
                "Files: tests/test_slug.py, slug.py\nTouches: none\nAssumed: none\n")
        self.put(named(out, "points.md"), body)
        out = self.step(next_line(out))
        return self.finish(self.worked(out, files, LOWER_SHOWN + "P2: tests/test_slug.py::Words::test_lower\n"))

    def test_d08_a_red_test_that_was_asked_for_is_an_answer_and_not_a_fault(self):
        out = self.red_test()
        for words in ("The test you asked for fails on the code as it is", FOUND, "test_lower",
                      "assertEqual(slugify('AB'), 'ab')", "'AB' != 'ab'"):
            self.assertIn(words, out)
        self.assertNotIn("to fix", out)
        self.assertNotIn("The run is over.", out)
        self.assertTrue(next_line(out).endswith("next slug --wish"), out)
        self.assertEqual(self.record()["tries"], 0)
        again = self.step(next_line(out).removesuffix(" --wish"))
        self.assertIn(FOUND, again)
        self.assertEqual(self.git("log", "--oneline", "main..HEAD"), "")
        self.assertEqual(self.git("branch", "-r", "--list", "origin/loop/*"), "")
        self.refused("git commit -m x", "")

    def test_d08_then_repair_it(self):
        out = self.wished(self.red_test(), "Then repair it.", {"slug.py": LOWER})
        self.over(out, "done")
        self.assertNotIn(FOUND, out)
        self.assertNotIn("though only a test was asked for", out)

    def test_d08_a_test_that_was_red_and_is_rewritten_until_green_is_named(self):
        easy = LOWER_TEST.replace("slugify('AB')", "slugify('ab')")
        out = self.wished(self.red_test(), "The test is wrong, give it small letters.",
                          {"tests/test_slug.py": easy})
        self.over(out, "Red earlier in this run, rewritten since and green now: tests/test_slug.py::Words::test_lower")

    def test_d08_source_changed_though_only_a_test_was_asked_for(self):
        out = self.finish(self.red_test({"slug.py": LOWER}, "Also: slug.py\n"))
        self.over(out, "done")
        words = out[out.index("whole and as it is:"):].split("\n\n")
        self.assertTrue(words[1].startswith("Not said to you before this message:"), out)  # no transcript here
        first = words[2].split("\n")[0]
        self.assertIn("A source file was changed though only a test was asked for: slug.py", first)

    def test_d21_a_file_the_request_names_is_not_called_unnamed(self):
        self.project_is({**BASE, "colors.json": '["red"]\n', "colors.py": "COLORS = ['red']\n"})
        test = ("import unittest\n\nfrom colors import COLORS\n\n\nclass Words(unittest.TestCase):\n"
                "    def test_words(self):\n        self.assertIn('blue', COLORS)\n")
        out = self.day({"colors.json": '["red", "blue"]\n', "colors.py": "COLORS = ['red', 'blue']\n",
                        "tests/test_slug.py": test}, SHOWN + "Also: colors.py\n", "Add blue to colors.json and regenerate colors.py.",
                       "colors.json")
        self.over(out, "done, shown by")
        self.assertNotIn("did not name them", out)

    def test_d02_no_test_before(self):
        self.project_is({"slug.py": PLAIN})
        out = self.day({**WORK, "tests/__init__.py": ""}, SHOWN + "Also: tests/__init__.py\n")
        self.over(out, "done, shown by", "There were no tests before")
        self.assertNotIn("reported no result", out)

    def test_d03_a_lint_that_passes_is_said(self):
        self.project_is({"slug.py": PLAIN}, tests="")
        self.settings_line(LINT, "`python3 -m py_compile slug.py`")
        out = self.day({"slug.py": CODE}, "P1: no test: the project has no tests\n", expected="slug.py")
        self.over(out, "The lint check passes.")

    def test_d13_tests_slower_than_the_limit(self):
        slow = ("import time, unittest\n\n\nclass Slow(unittest.TestCase):\n    def test_slow(self):\n"
                "        time.sleep(9)\n")
        self.project_is({**BASE, "tests/test_slow.py": slow}, extra="- Command time limit: 3\n")
        out = self.worked(self.build_step("Make slugify join the words with a hyphen.",
                                          "slug.py, tests/test_slug.py"), WORK, SHOWN)
        self.assertNotIn("to fix", out)
        self.over(self.finish(out), "The tests did not end", "`- Command time limit: SECONDS`")

    def test_d16_a_service_that_is_not_there(self):
        needs = ("import socket, unittest\n\n\nclass Needs(unittest.TestCase):\n    def test_service(self):\n"
                 "        socket.create_connection(('127.0.0.1', 1), 20)\n")  # Windows takes seconds to say refused
        self.project_is({**BASE, "tests/test_needs.py": needs})
        out = self.day(WORK, SHOWN)
        self.over(out, "Already failing before this change", "test_service: connection refused")

    def test_d19_a_package_that_is_not_installed(self):
        self.project_is({**BASE, "requirements.txt": ""})
        code = "import leanabsent\n\n\ndef slugify(text):\n    return leanabsent.join(text)\n"
        out = self.build_step("Make slugify join the words using the leanabsent package.",
                              "slug.py, tests/test_slug.py, requirements.txt", "package")
        out = self.worked(out, {"slug.py": code, "tests/test_slug.py": TEST, "requirements.txt": "leanabsent\n"}, SHOWN)
        self.assertNotIn("to fix", out)
        out = self.finish(out)
        for words in ("The package leanabsent is not installed on this computer.",
                      "`python -m pip install -r requirements.txt`", "No pull request was opened."):
            self.assertIn(words, out)
        self.assertNotIn("found the bug", out)
        self.assertEqual(self.record()["tries"], 0)


class Large(unittest.TestCase):
    """A source file of 20,000 lines is judged in one pass, or less is said of it."""

    def setUp(self):
        lines = ["}" if at % 3 else "    x += 1;" for at in range(20_000)]
        lines[::500] = [f"pub fn f{at}() {{" for at in range(40)]
        self.lines, self.test = lines, "fn t() {\n    let got = f39();\n}"

    def source(self, lines):
        """Return the lines with one test after them."""
        return "\n".join(lines) + "\n" + self.test + "\n"

    def test_a_new_file_is_read_in_one_pass(self):
        found = lean_kinds.changed_definitions(self.source(self.lines), "", self.test)
        self.assertEqual(found, {f"f{at}" for at in range(40)})

    def test_one_change_in_a_large_file_is_found(self):
        changed = list(self.lines)
        changed[10_001] = "    y += 1;"
        found = lean_kinds.changed_definitions(self.source(changed), self.source(self.lines), self.test)
        self.assertEqual(found, {"f20"})

    def test_a_long_stretch_of_one_repeated_line_is_not_compared(self):
        was = ["}"] * 4_000
        new = ["x", *was[1:-1], "y"]
        self.assertIsNone(lean_kinds.changed_definitions("\n".join(new), "\n".join(was), ""))

    def test_changes_all_over_a_large_file_are_not_guessed(self):
        changed = list(self.lines)
        changed[50::100] = ["    y += 1;"] * 200
        files = [(self.source(changed), self.source(self.lines))]
        self.assertIsNone(lean_kinds.changed_definitions(*files[0], self.test))
        why, note = lean_kinds.in_file("src/lib.rs::t", files, files[0][1], self.test, ["t"])
        self.assertEqual(note, "")
        self.assertIn("too large to tell", why)


def load_tests(loader, tests, pattern):
    """Run this module's days, not the ones it imports."""
    return unittest.TestSuite(map(loader.loadTestsFromTestCase, (Kinds, Large)))


if __name__ == "__main__":
    unittest.main()
