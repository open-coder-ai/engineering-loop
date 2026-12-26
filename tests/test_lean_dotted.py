"""A Python test written with dots, as unittest and pytest print it, is the test; a dot in anything else stays."""
import unittest

from helpers import SCRIPTS  # noqa: F401  (hermetic environment first)
from lean_samples import BASE, PYTEST, UNITTEST, Project

import lean_facts_titles as titles

SLUG = "def slug(t):\n    return t\n"
CODE = "def slug(t):\n    return '-'.join(t.split())\n"
NEW = """import unittest

from slug import slug


class SlugTest(unittest.TestCase):
    def test_join(self):
        self.assertEqual(slug('a b'), 'a-b')


class Twice(unittest.TestCase):
    def test_join(self):
        self.assertEqual(slug('c d'), 'c-d')
"""
FILE = "tests/test_slug.py"


def result(*names, file=FILE):
    return {"file": file, "path": list(names[:-1]), "name": names[-1]}


class Matching(unittest.TestCase):
    def test_what_unittest_and_pytest_print(self):
        ran = result("SlugTest", "test_join")
        for written in ("SlugTest.test_join", "test_slug.SlugTest.test_join", "tests.test_slug.SlugTest.test_join",
                        "test_join (tests.test_slug.SlugTest.test_join)", "test_join (test_slug.SlugTest)",
                        "`SlugTest.test_join`", "SlugTest::test_join", "test_join"):
            with self.subTest(written):
                self.assertTrue(titles.matches(f"{FILE}::{written}", ran))
        self.assertTrue(titles.matches(f"{FILE}::Outer.Inner.test_a", result("Outer.Inner", "test_a")))
        self.assertTrue(titles.matches(f"{FILE}::Outer.Inner.test_a", result("Outer", "Inner", "test_a")))
        self.assertTrue(titles.matches(f"{FILE}::test_slug.test_a", result("test_a")))

    def test_a_dot_inside_a_parameter_stays(self):
        ran = result("SlugTest", "test_join[1.5-a.b]")
        for written, same in (("SlugTest.test_join[1.5-a.b]", True), ("SlugTest.test_join", True),
                              ("SlugTest.test_join[1.6-a.b]", False), ("SlugTest.test_join[1.5-a::b]", False)):
            with self.subTest(written):
                self.assertEqual(titles.matches(f"{FILE}::{written}", ran), same)
        self.assertFalse(titles.matches(f"{FILE}::test_join[1.5]", result("test_join[1", "5]")))

    def test_another_name_is_another_test(self):
        ran = result("SlugTest", "test_join")
        for written in ("OtherTest.test_join", "SlugTest.test_cut", "other.SlugTest.test_join",
                        "test_slug.test_join", "tests.test_slug.test_join", "SlugTest..test_join", ".test_join",
                        "test_join (tests.test_slug.OtherTest)"):
            with self.subTest(written):
                self.assertFalse(titles.matches(f"{FILE}::{written}", ran))

    def test_a_dotted_name_that_two_results_fit_is_said_to(self):
        two = [result("A", "Inner", "test_a"), result("B", "Inner", "test_a")]
        rows = [result("A", "test_a[1]"), result("A", "test_a[2]")]
        for name, found, more in ((f"{FILE}::Inner.test_a", two, True), (f"{FILE}::A.test_a", rows, False),
                                  (f"{FILE}::Inner::test_a", two, False), (f"{FILE}::test_a", two, False),
                                  ("t/a.test.js::reads a.json", two, False)):
            with self.subTest(name):
                self.assertEqual(titles.several(name, found), more)

    def test_a_dot_in_another_runners_title_splits_nothing(self):
        for file, written, names, same in (
                ("t/a.test.js", "reads config.json", ("reads config.json",), True),
                ("t/a.test.js", "config.json", ("config", "json"), False),  # jest, vitest, node
                ("test/a.js", "Array.prototype.map", ("Array", "prototype", "map"), False),  # mocha
                ("spec/a_spec.rb", "Slug.call joins", ("Slug.call joins",), True),  # rspec
                ("test/a_test.rb", "SlugTest.test_b", ("SlugTest", "test_b"), False),  # minitest prints `#`
                ("test/a_test.rb", "SlugTest#test_b", ("SlugTest", "test_b"), True),
                ("tests/ATest.php", "ATest.testB", ("ATest", "testB"), False),  # phpunit prints `::`
                ("tests/ATest.php", "ATest::testB", ("ATest", "testB"), True),
                ("src/lib.rs", "a.b", ("a", "b"), False),  # cargo prints `::`
                ("src/lib.rs", "a::b", ("a", "b"), True)):
            with self.subTest(written, file=file):
                self.assertEqual(titles.matches(f"{file}::{written}", result(*names, file=file)), same)
        ran = {"file": "p", "path": ["TestA"], "name": "v1.2"}  # go prints `/`
        self.assertTrue(titles.matches("p/a_test.go::TestA/v1.2", ran))
        self.assertFalse(titles.matches("p/a_test.go::TestA.v1.2", ran))


class Shown(unittest.TestCase):
    def states(self, command, *names, new=NEW):
        base = {**BASE, "slug.py": SLUG}
        change = {"slug.py": CODE, FILE: new}
        points = "\n".join(f"P{at}: join words" for at in range(1, len(names) + 1))
        shown = "\n".join(f"P{at}: {FILE}::{name}" for at, name in enumerate(names, 1))
        facts = Project(self, base=base, change=change, points=points, shown=shown, commands=command).take()
        return [(row["state"], row["why"]) for row in facts["points"]]

    def test_both_runners_show_a_dotted_name_and_miss_a_missing_one(self):
        for command in (UNITTEST, PYTEST):
            with self.subTest(command):
                found = self.states(command, "SlugTest.test_join", "tests.test_slug.SlugTest.test_join",
                                    "SlugTest.test_gone")
                self.assertEqual([state for state, _ in found], ["shown", "shown", "not-shown"], found)
                self.assertIn("no such test", found[2][1])

    def test_a_dotted_name_that_fits_two_tests_shows_nothing(self):
        outer = ("\n\nclass {name}:\n    class TestIn:\n        def test_a(self):\n"
                 "            assert slug('e f') == 'e-f'\n")
        new = NEW + outer.format(name="TestLeft") + outer.format(name="TestRight")
        found = self.states(PYTEST, "TestIn.test_a", "TestLeft.TestIn.test_a", "test_slug.test_join", new=new)
        self.assertEqual([state for state, _ in found], ["not-shown", "shown", "not-shown"], found)
        self.assertIn("more than one test", found[0][1])

if __name__ == "__main__":
    unittest.main()
