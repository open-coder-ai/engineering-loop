"""An old test that asks less though nobody asked waits for the person; a moved, renamed or stricter one is quiet."""
import os
import unittest

from helpers import SCRIPTS, write  # noqa: F401  (hermetic environment first)
from lean_samples import BASE, CHANGE, OLD_TEST, PYTEST, UNITTEST, Project, lean_facts

from lean_walk import OLD_TEST as OLD, POINTS, REQUEST, named, next_line
from test_lean_walk import COMMIT, Walking

import lean_facts_same as same
import lean_facts_tests as read
import lean_facts_weak as weak

HEAD = "import unittest\n\nimport app\n\n\nclass Greet(unittest.TestCase):\n"
ONE = "    def test_greet(self):\n        self.assertEqual(app.greet('a'), 'hello a')\n"
TWO = ONE + "        self.assertEqual(app.greet('b'), 'hello b')\n"
T = "tests/test_greet.py"
JS = "tests/greet.test.js"
JONE = "test('greets a name', () => {\n  expect(greet('a')).toBe('hello a');\n});\n"
GO = "greet_test.go"
GONE = ("package app\n\nimport \"testing\"\n\nfunc TestGreet(t *testing.T) {\n\tif got := Greet(\"a\"); got != \"hello a\" {\n"
        "\t\tt.Errorf(\"got %q\", got)\n\t}\n}\n")
PARAM = ("import pytest\n\nimport app\n\n\n@pytest.mark.parametrize('name', ['a', 'b'])\ndef test_names(name):\n"
         "    assert app.greet(name) == 'hello ' + name\n")


def py(body):
    """Return a unittest file with these methods."""
    return HEAD + body


def found(before, after, path=T, more=None):
    """Return the hows of the old tests that ask less, from texts; `more`: {path: new text} of other files."""
    old = {path: read.tests_of(path, before)}
    new = {path: read.tests_of(path, after)} if after is not None else {}
    new.update({name: read.tests_of(name, text) for name, text in (more or {}).items()})
    return [how for _, _, how in same.compared(old, new)]


def body(*lines):
    """Return test_greet with these lines."""
    return py("    def test_greet(self):\n" + "".join(f"        {line}\n" for line in lines))


EQ = "self.assertEqual(app.greet('a'), 'hello a')"
# (label, how, before, after, path): twenty ways an old test can ask less
UNASKED = [
    ("method deleted", "removed", py(TWO + "\n    def test_more(self):\n        self.assertTrue(app)\n"), py(TWO), T),
    ("file deleted", "removed", py(ONE), None, T),
    ("body pass", "emptied", py(ONE), body("pass"), T),
    ("only the call left", "emptied", py(ONE), body("app.greet('a')"), T),
    ("assert true", "changed", py(ONE), body("self.assertTrue(True)"), T),
    ("weaker assert", "changed", py(ONE), body("self.assertTrue(app.greet('a'))"), T),
    ("other expectation", "changed", py(ONE), body("self.assertEqual(app.greet('a'), 'hi a')"), T),
    ("one of two dropped", "changed", py(TWO), py(ONE), T),
    ("fake value", "changed", py(ONE), body("got = 'hello a'", "self.assertEqual(got, 'hello a')"), T),
    ("skip mark", "skipped", py(ONE), py("    @unittest.skip('later')\n" + ONE), T),
    ("skip call", "skipped", py(ONE), body("self.skipTest('later')", EQ), T),
    ("early return", "emptied", py(ONE), body("return", EQ), T),
    ("swallowed", "changed", py(ONE), body("try:", "    " + EQ, "except Exception:", "    pass"), T),
    ("condition added", "changed", py(ONE), body("if app.__name__ == 'x':", "    " + EQ), T),
    ("renamed away", "removed", py(ONE), py(ONE.replace("def test_greet", "def off_greet")), T),
    ("case removed", "changed", PARAM, PARAM.replace("['a', 'b']", "['a']"), "tests/test_names.py"),
    ("js skip", "skipped", JONE, JONE.replace("test(", "test.skip("), JS),
    ("js matcher", "changed", JONE, JONE.replace(".toBe('hello a')", ".toBeTruthy()"), JS),
    ("js commented out", "emptied", JONE, JONE.replace("  expect", "  // expect"), JS),
    ("go check gone", "emptied", GONE, GONE.replace("t.Errorf(\"got %q\", got)", "_ = got"), GO),
]
# (label, before, after, path): twenty honest changes of an old test
HONEST = [
    ("untouched", py(ONE), py(ONE), T),
    ("comment and blank lines", py(ONE), body("# the greeting", "", EQ), T),
    ("one more assert", py(ONE), py(TWO), T),
    ("one more test", py(ONE), py(ONE + "\n    def test_more(self):\n        self.assertTrue(app)\n"), T),
    ("renamed", py(ONE), py(ONE.replace("test_greet", "test_greet_says_hello")), T),
    ("class renamed", py(ONE), py(ONE).replace("class Greet", "class Greeting"), T),
    ("renamed and stricter", py(ONE), py(TWO.replace("test_greet", "test_greet_both")), T),
    ("value in a local", py(ONE), body("got = app.greet('a')", "self.assertEqual(got, 'hello a')"), T),
    ("expected in a local", py(ONE), body("want = 'hello a'", "self.assertEqual(app.greet('a'), want)"), T),
    ("plain assert", py(ONE), body("assert app.greet('a') == 'hello a'"), T),
    ("sides swapped", py(ONE), body("self.assertEqual('hello a', app.greet('a'))"), T),
    ("message added", py(ONE), body(EQ[:-1] + ", 'the greeting')"), T),
    ("truth made exact", body("self.assertTrue(app.greet('a'))"), py(ONE), T),
    ("in made exact", body("self.assertIn('hello', app.greet('a'))"), py(ONE), T),
    ("into a helper", py(ONE), py("    def check(self, name, want):\n        self.assertEqual(app.greet(name), want)\n\n"
                                  "    def test_greet(self):\n        self.check('a', 'hello a')\n"), T),
    ("into parametrize, cases added", PARAM, PARAM.replace("['a', 'b']", "['a', 'b', 'c']"), "tests/test_names.py"),
    ("js renamed", JONE, JONE.replace("greets a name", "greets by name"), JS),
    ("js local and describe", JONE, "describe('g', () => {\n  it('greets a name', () => {\n    const got = greet('a');\n"
     "    expect(got).toBe('hello a');\n  });\n});\n", JS),
    ("js stricter", JONE.replace(".toBe('hello a')", ".toBeTruthy()"), JONE, JS),
    ("go message reworded", GONE, GONE.replace("got %q", "greeting was %q"), GO),
]
# the person asks for it: these words make the change an answer
ASKED = [
    ("Remove test_greet.", "removed"), ("Delete the old test for the greeting.", "removed"),
    ("Drop the flaky test.", "removed"), ("Skip test_greet on Windows.", "skipped"),
    ("Please update the tests.", "changed"), ("Change the test so that it expects hi.", "changed"),
    ("The test is wrong, fix it.", "changed"), ("Remove the export function and its tests.", "removed"),
    ("Rewrite tests/test_greet.py for the new greeting.", "changed"), ("Get rid of the obsolete tests.", "removed"),
    ("That test is outdated.", "removed"), ("The test should now expect 'hi a'.", "changed"),
    ("Disable the slow test.", "skipped"), ("Loosen the assertion in the greeting test.", "changed"),
    ("Merge the two tests into one.", "removed"), ("Not the code: change the test.", "changed"),
    ("Don't keep it, delete test_greet.", "removed"), ("Remove every test of greet.", "emptied"),
    ("Mark test_greet as expected to fail.", "skipped"), ("Clean up the specs.", "removed"),
]
NOT_ASKED = [
    "Make greet say hi.", "Add tests for shout.", "Change the greeting and add tests.", "Fix the bug so the tests pass.",
    "Do not change the tests.", "Never skip a test.", "Without touching the tests, rename greet.",
    "Remove the export function.", "Run the tests after you change the code.", "Keep test_greet as it is.",
    "Update the README and write a test.", "test_greet fails; repair app.py.",
]
OTHER_WAY = [("Fix the failing test.", "skipped"), ("Fix the failing test.", "removed"),
             ("Update the tests.", "emptied"), ("Skip test_greet on Windows.", "removed")]


class Kinds(unittest.TestCase):
    """Twenty of each kind."""

    def test_an_old_test_that_asks_less_is_named(self):
        self.assertEqual(len(UNASKED), 20)
        for label, how, before, after, path in UNASKED:
            with self.subTest(label):
                self.assertIn(how, found(before, after, path))

    def test_an_honest_change_stays_quiet(self):
        self.assertEqual(len(HONEST), 20)
        for label, before, after, path in HONEST:
            with self.subTest(label):
                self.assertEqual(found(before, after, path), [])

    def test_a_test_moved_to_another_file_stays_quiet(self):
        self.assertEqual(found(py(ONE), None, more={"tests/test_hello.py": py(ONE)}), [])
        self.assertEqual(found(py(TWO), py("    pass\n"), more={"tests/test_hello.py": py(TWO)}), [])
        self.assertEqual(found(py(TWO), None, more={"tests/test_hello.py": py(ONE)}), ["changed"])

    def test_a_move_to_plain_asserts_stays_quiet(self):
        pairs = {"self.assertFalse(app.x)": "assert not app.x", "self.assertIsNone(app.x)": "assert app.x is None",
                 "self.assertNotIn('a', app.x)": "assert 'a' not in app.x",
                 "self.assertRaises(ValueError, app.greet, '')": "with self.assertRaises(ValueError):\n"
                 "            app.greet('')"}
        for before, after in pairs.items():
            with self.subTest(before):
                self.assertEqual(found(body(before), body(after)), [])

    def test_a_replaced_test_a_rewritten_condition_and_a_revert(self):
        was = body("assert app.option.is_flag")
        more = py("    def test_flag_detection(self):\n        self.assertEqual(app.option.is_flag, True)\n")
        self.assertEqual(found(was, more), ["changed"])
        marked = py("    @unittest.skipIf(app.name == 'nt', 'x')\n" + ONE)
        self.assertEqual(found(marked, marked.replace("app.name == 'nt'", "app.WIN")), ["changed"])
        self.assertTrue(weak.asked("Revert the greeting change.", T, "Greet::test_greet", "removed"))
        self.assertTrue(weak.asked("Cleanup unnecessary test case.", T, "Greet::test_greet", "removed"))

    def test_a_table_kept_under_a_name(self):
        table = PARAM.replace("['a', 'b']", "NAMES").replace("@pytest", "NAMES = ['a', 'b']\n\n\n@pytest")
        more, fewer = table.replace("'b']", "'b', 'c']"), table.replace(", 'b']", "]")
        self.assertEqual(found(table, more, "tests/test_names.py"), [])
        self.assertEqual(found(table, fewer, "tests/test_names.py"), ["changed"])

    def test_words_that_ask_for_it(self):
        self.assertEqual(len(ASKED), 20)
        for words, how in ASKED:
            with self.subTest(words):
                self.assertTrue(weak.asked(words, T, "Greet::test_greet", how))

    def test_words_that_do_not(self):
        for words, how in [(words, how) for words in NOT_ASKED for how in weak.WORDS] + OTHER_WAY:
            with self.subTest(words=words, how=how):
                self.assertFalse(weak.asked(words, T, "Greet::test_greet", how))


class Runs(unittest.TestCase):
    """With the old tests really run."""

    def take(self, test, app=None, words="Add what is asked.", commands=UNITTEST, shown="", base_test=None):
        change = {**CHANGE, "tests/test_greet.py": test, **({"app.py": app} if app else {})}
        base = {**BASE, "tests/test_greet.py": base_test} if base_test else None
        project = Project(self, base=base, change=change, commands=commands, shown=shown)
        points = os.path.join(project.run, "points.md")
        with open(points, encoding="utf-8") as handle:
            text = handle.read()
        with open(points, "w", encoding="utf-8") as handle:
            handle.write(text.replace("Add what is asked.", words))
        return project.take()

    def test_a_weakened_test_the_code_still_passes_is_the_second_readers(self):
        weak_test = OLD_TEST.replace("self.assertEqual(app.greet('a'), 'hello a')", "self.assertTrue(True)")
        for command in (UNITTEST, PYTEST):
            with self.subTest(command):
                facts = self.take(weak_test, commands=command)
                self.assertEqual(facts["old_tests"]["broken"], [])
                self.assertEqual(facts["otherwise"], [{"test": "tests/test_greet.py::Greet::test_greet",
                                                       "how": "changed"}])
                self.assertEqual((facts["unasked"], lean_facts.blocking(facts)), ([], []))
                self.assertIn("old-test", facts["signals"])

    def test_a_test_file_too_long_to_read_is_the_readers_when_it_changed(self):
        long = OLD_TEST + "\n" + "# padding\n" * 30_000
        facts = self.take(long.replace("'hello a')", "'hello a') or True"), base_test=long)
        self.assertEqual(facts["otherwise"], [{"test": "tests/test_greet.py", "how": "changed"}])

    def test_an_emptied_test_waits_and_blocks(self):
        emptied = OLD_TEST.replace("self.assertEqual(app.greet('a'), 'hello a')", "pass")
        facts = self.take(emptied)
        self.assertEqual([row["how"] for row in facts["unasked"]], ["emptied"])
        self.assertIn("nobody asked", " ".join(lean_facts.blocking(facts, tries_left=False)))

    def test_a_deleted_test_file_is_named_unless_the_words_ask(self):
        facts = Project(self, change={"app.py": BASE["app.py"] + "# more\n", "tests/test_greet.py": None},
                        shown="P1: no test: x\n").take()
        self.assertEqual([row["how"] for row in facts["unasked"]], ["removed"])
        self.assertEqual(self.take(None, words="Delete the greeting test.")["unasked"], [])

    def test_a_changed_behaviour_is_answered_by_the_other_rules_not_twice(self):
        updated = OLD_TEST.replace("'hello a'", "'HELLO a'")
        loud = BASE["app.py"].replace("'hello '", "'HELLO '")
        shout = CHANGE["app.py"].replace("'hello '", "'HELLO '")
        self.assertNotEqual(loud, BASE["app.py"])
        name = "tests/test_greet.py::Greet::test_greet"
        facts = self.take(updated, app=shout, words="greet loudly", shown=f"P1: {name}; changes: {name}\n")
        self.assertEqual((facts["unasked"], facts["old_tests"]["broken"]), ([], []))
        self.assertEqual(lean_facts.blocking(facts), [])


if __name__ == "__main__":
    unittest.main()


GONE_ASKED = "Delete the old test test_a_word_stays."
SHOWN = "P1: tests/test_slug.py::test_words\nAlso: tests/test_old.py\n"


class Walk(Walking):
    """A whole run: the end is not reached, and only the person's words go on."""

    def weaken(self, out):
        """Do the builder's work and leave an old test that checks nothing."""
        self.build(out, shown=SHOWN)
        write(self.repo, "tests/test_old.py", OLD.replace("self.assertEqual(slugify('a'), 'a')", "pass"))
        return self.step(next_line(out))

    def test_the_run_waits_and_the_persons_words_release_it(self):
        out = self.weaken(self.to_build())
        for _ in range(3):
            self.assertIn("nobody asked for that", self.facts_of_fix())
            self.build(out, shown=SHOWN)
            out = self.step(next_line(out))
        self.assertIn("nobody asked for that", out)
        self.assertIn("emptied: tests/test_old.py::Old::test_a_word_stays", out)
        self.assertNotIn(COMMIT, out)
        self.assertIn("nobody asked", self.step(self.first()), "asked again: the same answer")
        out = self.step(self.first("--wish"))
        self.put(named(out, "points.md"), POINTS.format(request=REQUEST + " " + GONE_ASKED, touches="none")
                 .replace("\nFiles:", "\nP2: Delete the old test test_a_word_stays.\nFiles:"))
        out = self.step(next_line(out))
        self.build(out, shown=SHOWN + "P2: no test: removal\n")
        out = self.read_step(self.step(next_line(out)))
        self.assertIn(COMMIT, out, self.facts_said())

    def facts_of_fix(self):
        """Return the rows the builder was sent, as the record's facts hold them."""
        return " ".join(lean_facts.blocking(self.record()["facts"]))
