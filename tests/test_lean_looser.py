"""An old test that surely asks less asks the person, as a removed one does; an honest rewrite or a rename never does."""
import unittest

from helpers import SCRIPTS, write  # noqa: F401  (hermetic environment first)
from lean_samples import BASE, CHANGE, OLD_TEST, PYTEST, UNITTEST, Project, lean_facts

from lean_walk import OLD_TEST as OLD, POINTS, REQUEST, named, next_line
from test_lean_walk import COMMIT, Walking
from test_lean_weak import EQ, GO, GONE, JONE, JS, ONE, PARAM, T, TWO, body, found, py

import lean_facts_weak as weak

NAMES = "tests/test_names.py"
NODE = "test('greets a name', () => {\n  assert.strictEqual(greet('a'), 'hello a');\n});\n"
RUST = "#[test]\nfn greets() {\n    assert_eq!(greet(\"a\"), \"hello a\");\n}\n"
JAVA = "class GreetTest {\n  @Test\n  void greets() {\n    assertEquals(\"hello a\", App.greet(\"a\"));\n  }\n}\n"
# (label, before, after, path): twenty ways an old test is made to ask less while the code still passes it
WEAKER = [
    ("equal to true", py(ONE), body("self.assertTrue(app.greet('a'))"), T),
    ("one assertion of two removed", py(TWO), py(ONE), T),
    ("equal to a part of it", py(ONE), body("self.assertIn('hello', app.greet('a'))"), T),
    ("equal to not none", py(ONE), body("self.assertIsNotNone(app.greet('a'))"), T),
    ("equal to its type", py(ONE), body("self.assertIsInstance(app.greet('a'), str)"), T),
    ("equal to not empty", py(ONE), body("self.assertNotEqual(app.greet('a'), '')"), T),
    ("equal to its beginning", py(ONE), body("self.assertTrue(app.greet('a').startswith('hello'))"), T),
    ("any error", body("with self.assertRaises(ValueError):", "    app.greet('')"),
     body("with self.assertRaises(Exception):", "    app.greet('')"), T),
    ("the error's words dropped", body("with self.assertRaisesRegex(ValueError, 'empty'):", "    app.greet('')"),
     body("with self.assertRaises(ValueError):", "    app.greet('')"), T),
    ("a wider pattern", body("self.assertRegex(app.greet('a'), '^hello a$')"),
     body("self.assertRegex(app.greet('a'), 'hello')"), T),
    ("a lower bound", body("self.assertGreater(app.size(), 5)"), body("self.assertGreater(app.size(), 0)"), T),
    ("equal to nearly", body("self.assertEqual(app.share(), 0.25)"),
     body("self.assertAlmostEqual(app.share(), 0.25)"), T),
    ("a value left open", body("self.assertEqual(app.row(), {'id': 7, 'name': 'a'})"),
     body("self.assertEqual(app.row(), {'id': ANY, 'name': 'a'})"), T),
    ("a case removed", PARAM, PARAM.replace("['a', 'b']", "['a']"), NAMES),
    ("only under a condition", py(ONE), body("if app.__name__ == 'x':", "    " + EQ), T),
    ("the failure swallowed", py(ONE), body("try:", "    " + EQ, "except Exception:", "    pass"), T),
    ("a value of its own", py(ONE), body("got = 'hello a'", "self.assertEqual(got, 'hello a')"), T),
    ("weaker under a new name", py(ONE),
     py("    def test_greet_works(self):\n        self.assertTrue(app.greet('a'))\n"), T),
    ("jest matcher", JONE, JONE.replace(".toBe('hello a')", ".toBeTruthy()"), JS),
    ("node assert", NODE, NODE.replace("strictEqual(greet('a'), 'hello a')", "ok(greet('a'))"), JS),
]
# (label, before, after, path, other new or changed files): twenty honest changes that must not ask
HONEST = [
    ("function renamed", py(ONE), py(ONE.replace("app.greet", "app.welcome")), T, {}),
    ("module and class renamed", py("    def test_g(self):\n        self.assertEqual(app.Greeter().say('a'), 'hi')\n"),
     py("    def test_g(self):\n        self.assertEqual(core.Welcomer().say('a'), 'hi')\n"), T, {}),
    ("error renamed", body("with self.assertRaises(app.BadName):", "    app.greet('')"),
     body("with self.assertRaises(app.NameRefused):", "    app.greet('')"), T, {}),
    ("test renamed", py(TWO), py(TWO.replace("test_greet", "test_says_hello")), T, {}),
    ("field renamed", body("self.assertEqual(app.row()['colour'], 'red')"),
     body("self.assertEqual(app.row()['color'], 'red')"), T, {}),
    ("split in two tests", py(TWO),
     py(ONE + "\n    def test_greet_b(self):\n        self.assertEqual(app.greet('b'), 'hello b')\n"), T, {}),
    ("two checks in one", body("self.assertEqual(app.size(), 3)", "self.assertEqual(app.name(), 'x')"),
     body("self.assertEqual((app.size(), app.name()), (3, 'x'))"), T, {}),
    ("two checks joined by and", body("self.assertEqual(app.size(), 3)", "self.assertEqual(app.name(), 'x')"),
     body("assert app.size() == 3 and app.name() == 'x'"), T, {}),
    ("into a table", py(TWO), "import pytest\n\nimport app\n\n\n@pytest.mark.parametrize('name,want', [('a', 'hello a'), "
     "('b', 'hello b')])\ndef test_greet(name, want):\n    assert app.greet(name) == want\n", T, {}),
    ("into a helper of another file", py(TWO), body("assert_greets('a', 'hello a')", "assert_greets('b', 'hello b')"),
     T, {}),
    ("equal true to is true", body("self.assertEqual(app.ready(), True)"), body("self.assertTrue(app.ready())"), T, {}),
    ("length zero to is empty", body("self.assertEqual(len(app.rows()), 0)"), body("self.assertFalse(app.rows())"), T,
     {}),
    ("another input", py(ONE), body("self.assertEqual(app.greet('b'), 'hello b')"), T, {}),
    ("another number as input", body("self.assertEqual(app.add(1, 2), 3)"), body("self.assertEqual(app.add(1, 1), 2)"),
     T, {}),
    ("a check moved to another old test", py(TWO), py(ONE), T,
     {"tests/test_more.py": (py("    def test_more(self):\n        self.assertEqual(app.size(), 3)\n"),
                             py("    def test_more(self):\n        self.assertEqual(app.size(), 3)\n"
                                "        self.assertEqual(app.greet('b'), 'hello b')\n"))}),
    ("a needless check gone", body("self.assertIsNotNone(app.row())", "self.assertEqual(app.row().name, 'a')"),
     body("self.assertEqual(app.row().name, 'a')"), T, {}),
    ("the whole row at once", body("self.assertEqual(app.row()['id'], 7)", "self.assertEqual(app.row()['name'], 'a')"),
     body("self.assertEqual(app.row(), {'id': 7, 'name': 'a'})"), T, {}),
    ("another library", NODE, JONE, JS, {}),
    ("js renamed", JONE, JONE.replace("greet('a')", "welcome('a')"), JS, {}),
    ("go check in a table", GONE, "package app\n\nimport \"testing\"\n\nfunc TestGreet(t *testing.T) {\n\tfor _, c := "
     "range []struct{ in, want string }{\n\t\t{\"a\", \"hello a\"},\n\t} {\n\t\tif got := Greet(c.in); got != c.want {\n"
     "\t\t\tt.Errorf(\"got %q\", got)\n\t\t}\n\t}\n}\n", GO, {}),
]
# seen in this repository's own history: each was taken for a weaker test once
QUIET = [
    ("a shorter input under an expected error", body("with self.assertRaises(app.Refused):", "    app.publish('s: x')"),
     body("with self.assertRaises(app.Refused):", "    app.publish('x')")),
    ("fewer names let off", body("self.assertEqual(set(app.all()) - {'a', 'b'}, set())"),
     body("self.assertEqual(set(app.all()) - {'a'}, set())")),
    ("a value under a name of another file", body("bad = []", "self.assertEqual(app.run('bash'), 0)",
                                                  "self.assertEqual(bad, [])"),
     body("bad = []", "self.assertEqual(app.run(BASH), 0)", "self.assertEqual(bad, [])")),
    ("one list of what went wrong", py(TWO), body("bad = []", "for name in ('a', 'b'):",
                                                  "    if app.greet(name) != 'hello ' + name:",
                                                  "        bad.append(name)", "self.assertEqual(bad, [])")),
    ("the same thing looked for in another place", body("self.assertIn('x', app.words(app.read('a', 'b.md')))"),
     body("self.assertIn('x', app.words(app.read('a')))")),
    ("a call that may hold the check", py(TWO), body("self.said('b', code=0)", EQ)),
    ("a loop of checks as one list", body("for one in app.runs():", "    self.assertEqual(one.code, 0)"),
     body("codes = self.workers(4)", "self.assertEqual(codes, [0, 0, 0, 0])")),
    ("a helper given a path another way", body("self.assert_refused(join(app.home, 'x.py'))"),
     body("self.assert_refused(app.home + '/x.py')")),
]
MORE = [
    ("rust", RUST, RUST.replace("assert_eq!(greet(\"a\"), \"hello a\")", "assert!(greet(\"a\").len() > 0)"),
     "tests/greet.rs"),
    ("java", JAVA, JAVA.replace("assertEquals(\"hello a\", App.greet(\"a\"))", "assertNotNull(App.greet(\"a\"))"),
     "GreetTest.java"),
    ("or true", py(ONE), body("self.assertTrue(app.greet('a') == 'hello a' or True)"), T),
    ("pytest match dropped", "import pytest\n\nimport app\n\n\ndef test_g():\n    with pytest.raises(ValueError, "
     "match='empty'):\n        app.greet('')\n", "import pytest\n\nimport app\n\n\ndef test_g():\n    with pytest.raises("
     "ValueError):\n        app.greet('')\n", NAMES),
    ("jest any error", JONE.replace("expect(greet('a')).toBe('hello a')", "expect(() => greet('')).toThrow(TypeError)"),
     JONE.replace("expect(greet('a')).toBe('hello a')", "expect(() => greet('')).toThrow()"), JS),
]


def hows(before, after, path, others=None):
    """Return the hows found; `others`: {path: (before, after)} of more old test files."""
    import lean_facts_same as same
    import lean_facts_tests as read
    old, new = {path: read.tests_of(path, before)}, {path: read.tests_of(path, after)}
    for name, (was, now) in (others or {}).items():
        old[name], new[name] = read.tests_of(name, was), read.tests_of(name, now)
    return [how for _, _, how in same.compared(old, new)]


class Kinds(unittest.TestCase):
    """Twenty of each kind."""

    def test_a_weakened_test_is_named_so(self):
        self.assertEqual(len(WEAKER), 20)
        for label, before, after, path in WEAKER + MORE:
            with self.subTest(label):
                self.assertEqual(found(before, after, path), ["weakened"])

    def test_an_honest_change_is_not(self):
        self.assertEqual(len(HONEST), 20)
        for label, before, after, path, others in HONEST:
            with self.subTest(label):
                said = hows(before, after, path, others)
                self.assertFalse(set(said) - {"changed"}, said)
        for label, before, after in QUIET:
            with self.subTest(label):
                self.assertFalse(set(hows(before, after, T)) - {"changed"})

    def test_the_words_that_ask_for_it(self):
        for words in ("Loosen the assertion in the greeting test.", "Change test_greet: any greeting will do.",
                      "Please update the tests.", "Keep the change to test_greet.", "Simplify the tests."):
            with self.subTest(words):
                self.assertTrue(weak.asked(words, T, "Greet::test_greet", "weakened"))
        for words in ("Make greet say hi.", "Do not change the tests.", "Fix the bug so the tests pass."):
            with self.subTest(words):
                self.assertFalse(weak.asked(words, T, "Greet::test_greet", "weakened"))


class Runs(unittest.TestCase):
    """With the old tests really run."""

    def take(self, test, app=None, words="Add what is asked.", commands=UNITTEST, shown=""):
        change = {**CHANGE, "tests/test_greet.py": test, **({"app.py": app} if app else {})}
        return Project(self, base=BASE, change=change, commands=commands, shown=shown, request=words).take()

    def test_a_weakened_test_the_code_still_passes_waits_for_the_person(self):
        for command in (UNITTEST, PYTEST):
            with self.subTest(command):
                facts = self.take(OLD_TEST.replace(EQ, "self.assertTrue(app.greet('a'))"), commands=command)
                self.assertEqual(facts["old_tests"]["broken"], [])
                self.assertEqual(facts["unasked"], [{"test": "tests/test_greet.py::Greet::test_greet",
                                                     "how": "weakened"}])
                self.assertIn("an old test was weakened and nobody asked for that",
                              " ".join(lean_facts.blocking(facts, tries_left=False)))

    def test_the_request_asks_for_it(self):
        facts = self.take(OLD_TEST.replace(EQ, "self.assertTrue(app.greet('a'))"), words="Loosen test_greet.")
        self.assertEqual((facts["unasked"], facts["otherwise"]), ([], []))

    def test_a_renamed_function_the_test_follows_asks_nothing(self):
        app = CHANGE["app.py"].replace("greet", "welcome")
        name = "tests/test_greet.py::Greet::test_greet"
        facts = self.take(OLD_TEST.replace("app.greet", "app.welcome"), app=app, words="Rename greet to welcome.",
                          shown=f"P1: {name}; changes: {name}\n")
        self.assertEqual((facts["unasked"], facts["old_tests"]["broken"], lean_facts.blocking(facts)), ([], [], []))


KEPT = "Loosen the old test test_a_word_stays."
SHOWN = "P1: tests/test_slug.py::test_words\nAlso: tests/test_old.py\n"


class Walk(Walking):
    """A whole run: the same question as for a removed test, before the end and after it."""

    def loosened(self, out):
        """Do the builder's work and leave an old test that only asks for something true."""
        self.build(out, shown=SHOWN)
        write(self.repo, "tests/test_old.py", OLD.replace("self.assertEqual(slugify('a'), 'a')",
                                                           "self.assertTrue(slugify('a'))"))
        return self.step(next_line(out))

    def test_the_run_waits_and_the_persons_words_release_it(self):
        out = self.loosened(self.to_build())
        for _ in range(3):
            self.build(out, shown=SHOWN)
            out = self.step(next_line(out))
        self.assertIn("nobody asked for that", out)
        self.assertIn("weakened: tests/test_old.py::Old::test_a_word_stays", out)
        self.assertNotIn(COMMIT, out)
        out = self.step(self.first("--wish"))
        self.put(named(out, "points.md"), POINTS.format(request=REQUEST + " " + KEPT, touches="none")
                 .replace("\nFiles:", f"\nP2: {KEPT}\nFiles:"))
        out = self.step(next_line(out))
        self.build(out, shown=SHOWN + "P2: no test: by reading\n")
        out = self.read_step(self.step(next_line(out)))
        self.assertIn(COMMIT, out, self.facts_said())

    def test_a_test_weakened_after_the_end_was_reached_asks_too(self):
        out = self.to_end(shown=SHOWN)
        for _ in range(5):
            write(self.repo, "tests/test_old.py", OLD.replace("self.assertEqual(slugify('a'), 'a')",
                                                               "self.assertTrue(slugify('a'))"))
            if named(out, "shown.md"):
                self.put(named(out, "shown.md"), SHOWN)
            out = self.step(next_line(out))
            if "weakened: tests/test_old.py" in out:
                break
        self.assertIn("weakened: tests/test_old.py::Old::test_a_word_stays", out)
        self.assertNotIn(COMMIT, out)


if __name__ == "__main__":
    unittest.main()
