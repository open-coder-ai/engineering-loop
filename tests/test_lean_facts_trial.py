"""What a trial on kept results found: right work was not shown, and a slow suite hid a broken test."""
import unittest

from helpers import SCRIPTS  # noqa: F401  (hermetic environment first)
from lean_samples import ADDED, BASE, CHANGE, NEW_TEST, OLD_TEST, PY, PYTEST, SHOUT, SOURCE, UNITTEST, Project

WRITTEN = "only checks a value the change itself writes"


def test_of(body, name="test_new", imports="import app\n"):
    """Return a test file with one test of this body."""
    return (f"import unittest\n\n{imports}\n\nclass New(unittest.TestCase):\n    def {name}(self):\n"
            f"        {body}\n")


class NamedValue(unittest.TestCase):
    """A value the request names is what was asked; one it does not name is said."""

    def why(self, request, body="self.assertEqual(app.MAX_TRIES, 5)"):
        """Return the point's why for a change that adds the constant and a test with this body."""
        change = {"app.py": SOURCE + "MAX_TRIES = 5\n", "tests/test_new.py": test_of(body)}
        facts = Project(self, change=change, points=f"P1: {request}",
                        shown="P1: tests/test_new.py::New::test_new\n").take()
        self.assertEqual(facts["points"][0]["state"], "shown", facts)
        return facts["points"][0]["why"]

    def test_a_named_value_gets_no_remark(self):
        for request in ("add a setting MAX_TRIES = 5", "Add max tries, 5 by default"):
            with self.subTest(request):
                self.assertEqual(self.why(request), "a test of new code: before the change it failed only because "
                                                    "`MAX_TRIES` was not there")

    def test_a_value_the_request_does_not_name_is_said(self):
        for request in ("add a retry setting", "add a setting MAX_TRIES", "allow 5 attempts"):
            with self.subTest(request):
                self.assertIn(WRITTEN, self.why(request))


class Subfolder(unittest.TestCase):
    """A: settings in a subfolder give a test the same name as the point does."""

    def test_a_failed_import_below_a_settings_file_is_the_named_tests(self):
        base = {"pkg/pyproject.toml": "[tool.pytest.ini_options]\npythonpath = ['.']\n", "pkg/app.py": SOURCE,
                "pkg/tests/test_old.py": "import app\n\n\ndef test_old():\n    assert app.greet('a') == 'hello a'\n"}
        new = "from app import shout\n\n\ndef test_shout():\n    assert shout('a') == 'HELLO A'\n"
        for command in (f"{PY} -m pytest -q pkg", f"cd pkg && {PY} -m pytest -q"):
            with self.subTest(command):
                facts = Project(self, base=base, change={"pkg/app.py": ADDED, "pkg/tests/test_new.py": new},
                                commands=command, shown="P1: pkg/tests/test_new.py::test_shout\n").take()
                self.assertEqual(facts["points"][0]["state"], "shown", facts)


class NewImport(unittest.TestCase):
    """B: a new name imported at the top hides nothing about the file's other tests."""

    def facts(self, command, body, more=ADDED):
        """Return the facts of a file that imports the new name, with one test that does not use it."""
        test = test_of(body, imports="import app\nfrom app import shout\n")
        return Project(self, change={"app.py": more, "tests/test_new.py": test}, commands=command,
                       shown="P1: tests/test_new.py::New::test_new\n").take()

    def test_each_test_is_judged_for_itself(self):
        loud = ADDED.replace("'hello ' + name", "'hi ' + name")
        for command in (UNITTEST, PYTEST):
            with self.subTest(command):
                fixed = self.facts(command, "self.assertEqual(app.greet('a'), 'hi a')", loud)
                self.assertEqual(fixed["points"][0]["state"], "shown", fixed)
                before = self.facts(command, "self.assertEqual(app.greet('a'), 'hello a')")
                self.assertIn("passes without the change", before["points"][0]["why"], before)


class HandledError(unittest.TestCase):
    """C: an operating system error the change handles is the behaviour that was missing."""

    BASE = {**BASE, "app.py": "def read(path):\n    with open(path) as handle:\n        return handle.read()\n",
            "tests/test_greet.py": "import unittest\n"}
    RAISES = "def read(path):\n    raise PermissionError(13, 'denied')\n"

    def facts(self, after, body, base=None):
        """Return the facts of a change to app.py with one new test."""
        return Project(self, base=base or self.BASE,
                       change={"app.py": after, "tests/test_new.py": test_of(body)},
                       shown="P1: tests/test_new.py::New::test_new\n").take()

    def test_the_repair_of_a_missing_file_is_shown(self):
        handles = self.BASE["app.py"].replace(
            "    with open(path) as handle:\n        return handle.read()\n",
            "    try:\n        with open(path) as handle:\n            return handle.read()\n"
            "    except FileNotFoundError:\n        return ''\n")
        facts = self.facts(handles, "self.assertEqual(app.read('none.txt'), '')")
        self.assertEqual(facts["points"][0]["state"], "shown", facts)

    def test_an_error_raised_by_the_changed_code_is_shown(self):
        base = {**self.BASE, "app.py": self.RAISES}
        facts = self.facts("def read(path):\n    return ''\n", "self.assertEqual(app.read('x'), '')", base)
        self.assertEqual(facts["points"][0]["state"], "shown", facts)

    def test_a_broken_setup_stays_one(self):
        body = "open('/nonexistent/fixture')\n        self.assertEqual(app.read(__file__)[:6], 'import')"
        facts = self.facts(self.BASE["app.py"] + "\n\ndef other():\n    return 1\n",
                           body.replace("app.read(__file__)[:6], 'import'", "app.other(), 1"))
        self.assertEqual(facts["points"][0]["state"], "not-shown", facts)


class SlowAndBroken(unittest.TestCase):
    """D: what was seen red before the time ran out is named broken, and never a pass."""

    SLOW = OLD_TEST + "\n    def test_zz_slow(self):\n        import time\n        time.sleep(60)\n"

    def test_a_test_seen_red_before_the_limit_is_broken(self):
        broken = ADDED.replace("'hello ' + name", "'no ' + name")
        for command in (UNITTEST, PYTEST):
            with self.subTest(command):
                hang = self.SLOW.replace("time.sleep(60)", "import app\n        if hasattr(app, 'shout'):\n"
                                                           "            time.sleep(60)")
                facts = Project(self, base={**BASE, "tests/test_greet.py": hang},
                                change={**CHANGE, "app.py": broken}, commands=command, limit="4 s").take()
                old = facts["old_tests"]
                self.assertTrue(any("test_greet" in name for name in old["broken"]), facts)
                self.assertIn("did not end", old["why"])
                self.assertNotEqual(old["state"], "pass")


if __name__ == "__main__":
    unittest.main()
