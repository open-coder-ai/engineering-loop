"""Tests for "it checks little": said only where every assertion surely compares fixed things, never of honest work."""
import unittest

from helpers import SCRIPTS  # noqa: F401  (hermetic environment first)
from lean_samples import SCRIPTS as PLUGIN  # noqa: F401  (puts the plugin's scripts on the path)

import lean_facts_hollow as hollow
import lean_facts_red as red



def py(body):
    """Return a Python test's text with this body."""
    return "def test_x(self):\n    " + body.replace("\n", "\n    ")


class Python(unittest.TestCase):
    """A changed value that is checked is a result; a constant compared with a constant is not."""

    def test_a_check_of_a_changed_value_is_a_check(self):
        for body in ("self.assertIn('blue', COLORS)", "self.assertEqual(config.RETRIES, 5)", "assert RETRIES == 5",
                     "assert 'blue' in COLORS", "self.assertTrue(COLORS)", "self.assertIsNotNone(app.shout)",
                     "got = 5\nassert got == 5", "for name in NAMES:\n    assert name", "app.shout('a')",
                     "value = shout('a')",
                     "self.asks(repo, ['git push'], [])", "self.refused(spec)", "check(shout)", "self.assertClean()",
                     "shout('a')\nassert 1 == 1"):
            with self.subTest(body):
                self.assertFalse(red.checks_little("t.py", py(body)))

    def test_what_surely_checks_nothing_is_said(self):
        for body in ("shout\nself.assertTrue(True)", "pass", "app.shout", "assert [1, 2] == [1, 2]",
                     "self.assertEqual(-1, -1)", "assert True"):
            with self.subTest(body):
                self.assertTrue(red.checks_little("t.py", py(body)))


APP = "def greet(name):\n    return name\n"
NEW = APP + "\n\ndef shout(name):\n    return name.upper()\n"


def said(body, imports="import app\nfrom app import shout, greet\n", more="", path="tests/test_x.py"):
    """Return what is said of a test with this body, in a file with these imports."""
    test = "def test_x(self):\n    " + body.replace("\n", "\n    ")
    files = {"app.py": NEW, "pkg/mod.py": NEW, "tests/helpers.py": NEW, path: f"{imports}\n{more}\n{test}\n"}
    old = {"app.py": APP, "pkg/mod.py": APP, "tests/helpers.py": APP}
    return hollow.looks_at_nothing(path, files[path], test, lambda name: files.get(name, ""),
                                lambda name: old.get(name, ""))


class NewCode(unittest.TestCase):
    """A call of a function the change adds with nothing looked at, or only its existence: said where sure."""

    def test_a_call_with_no_result_looked_at(self):
        cases = ("app.shout('a')", "shout('a')", "value = shout('a')", "app.shout([1, 2])\nshout('b')")
        for body in cases:
            with self.subTest(body):
                self.assertEqual(said(body), "it calls the new code and looks at no result")
        self.assertTrue(said("mod.shout('a')", "from pkg import mod\n"))
        self.assertTrue(said("pkg.mod.shout('a')", "import pkg.mod\n"))
        self.assertTrue(said("a.shout('a')", "import app as a\n"))

    def test_only_that_it_exists(self):
        for body in ("self.assertIsNotNone(app.shout)", "self.assertTrue(callable(shout))", "assert callable(app.shout)",
                     "assert hasattr(app, 'shout')", "assert shout is not None"):
            with self.subTest(body):
                self.assertEqual(said(body), "it only checks that it exists")

    def test_what_cannot_be_told_is_not_said(self):
        cases = ("self.shout('a')", "greet('a')", "app.greet('a')", "got = shout('a')\nassert got", "shout(build(1))",
                 "shout('a')\nself.check()", "with raises(E):\n    shout('a')", "other.shout('a')", "print(shout('a'))",
                 "shout('a')\nassert 1 == 1", "self.assertIsNotNone(shout('a'))", "self.assertIsNotNone(app.greet)")
        for body in cases:
            with self.subTest(body):
                self.assertEqual(said(body), "")
        self.assertEqual(said("shout('a')", "from tests.helpers import shout\n"), "", "a helper of the tests")
        self.assertEqual(said("shout('a')", "from helpers import shout\n"), "", "a helper beside the test")
        self.assertEqual(said("shout('a')", "", "def shout(x):\n    assert x\n"), "", "defined in the test file")
        self.assertEqual(said("shout('a')", "from unknown import shout\n"), "")


class Script(unittest.TestCase):
    """One-line tests are read whole; what cannot be told is not said."""

    def test_a_one_line_test_with_an_assertion_is_a_check(self):
        for line in ("test('x', () => assert.strictEqual(f(), 'y'));", "it('x', () => expect(f()).toBe(1));",
                     "test('x', async () => { expect(await f()).toBe(1); });",
                     "test(\"x\", function () { a.ok(f()) });",
                     "test('x', t => t.is(f(), 1));", "test('x', () => assert(f()));\n});",
                     "test('x', () => expect(COLORS).toContain('blue'))", "test.each(rows)('x', (a) => check(a));",
                     "test('x', checkIt);"):
            with self.subTest(line):
                self.assertFalse(red.checks_little("a.test.ts", line))

    def test_a_test_with_nothing_in_it_is_said(self):
        for line in ("test('x', () => {});", "test('x', () => { expect(true).toBe(true); });",
                     "it('x', () => {\n  assert.ok(true);\n});"):
            with self.subTest(line):
                self.assertTrue(red.checks_little("a.test.js", line))

    def test_go_and_rust_on_one_line(self):
        self.assertFalse(red.checks_little("a_test.go", "func TestX(t *testing.T) { check(t, F()) }"))
        self.assertTrue(red.checks_little("a_test.go", "func TestX(t *testing.T) {\n}"))
        self.assertFalse(red.checks_little("tests/a.rs", "fn x() { assert_eq!(f(), 1); }"))


if __name__ == "__main__":
    unittest.main()
