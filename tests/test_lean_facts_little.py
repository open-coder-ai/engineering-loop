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


WRITTEN = "it only checks a value the change itself writes"
ADDS = '\n\nFLAG = True\nNAMES = ["a", "b"]\n\n\nclass Mode:\n    pass\n'


def written(body, more="", values=True):
    """Return what is said when the change adds constants and a class, and alters a setting that was there."""
    test = "def test_x(self):\n    " + body.replace("\n", "\n    ")
    before = APP + "RETRIES = 3\n"
    files = {"app.py": APP + "RETRIES = 5\nBUILT = make()\n" + ADDS + more,
             "tests/test_x.py": f"import app\nfrom app import FLAG\n\n{test}\n"}
    return hollow.looks_at_nothing("tests/test_x.py", files["tests/test_x.py"], test,
                                   lambda name: files.get(name, ""), {"app.py": before}.get, values)


class Written(unittest.TestCase):
    """A test that only looks at what the change itself writes down is said; a setting that was there is not."""

    def test_a_constant_the_change_adds_compared_with_a_fixed_value(self):
        for body in ("self.assertTrue(app.FLAG)", "assert FLAG", "assert app.FLAG is True", "assert FLAG == True",
                     "self.assertEqual(app.NAMES, ['a', 'b'])", "self.assertIn('a', app.NAMES)",
                     "assert len(app.NAMES) == 2", "self.assertIsInstance(app.NAMES, list)",
                     "self.assertTrue(True)\nassert app.FLAG", "assert app.NAMES[0] == 'a'"):
            with self.subTest(body):
                self.assertEqual(written(body), WRITTEN)

    def test_that_a_name_the_change_adds_exists(self):
        for body in ("assert hasattr(app, 'FLAG')", "self.assertIsNotNone(app.Mode)", "assert callable(app.Mode)",
                     "self.assertTrue(hasattr(app, 'NAMES'))"):
            with self.subTest(body):
                self.assertEqual(written(body), "it only checks that it exists")

    def test_honest_work_and_what_cannot_be_told_stay_silent(self):
        for body in ("self.assertEqual(app.RETRIES, 5)", "assert app.RETRIES == 5", "assert app.BUILT == 1",
                     "assert app.greet('a') == 'a'\nassert app.FLAG", "assert app.greet(app.NAMES[0])",
                     "assert app.FLAG == app.greet('a')", "assert app.FLAG == other", "value = app.FLAG\nassert value",
                     "assert app.Mode().on", "assert hasattr(app, 'greet')", "self.check(app.FLAG)"):
            with self.subTest(body):
                self.assertEqual(written(body), "")

    def test_nothing_is_new_when_the_test_itself_was_asked_for(self):
        for body in ("assert app.FLAG", "assert hasattr(app, 'FLAG')"):
            with self.subTest(body):
                self.assertEqual(written(body, values=False), "")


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
