"""A refusal of a secret-like name or value says the way out: by name, or for a test value by the fixture marker."""
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_base  # noqa: E402
from guard_checks.base import ChangedFile  # noqa: E402
from guard_checks.secrets import secret_file_name, secret_pattern  # noqa: E402

WAY_OUT = "a person may commit (one outside the loop|it themselves), or it gets a name not on the list"


class NameRefused(unittest.TestCase):
    """A file refused for its name stays refused, and the refusal says how to get on."""

    def test_the_gates_refusal_says_the_way_out(self):
        self.assertRegex(gate_base.secret_refusal([".env.test"], "would be added")[0], WAY_OUT)

    def test_the_guards_finding_says_the_way_out(self):
        for path in (".env.test", "src/i18n/en.key", "certs/public.pem"):
            with self.subTest(path=path):
                found = secret_file_name([ChangedFile(path, None, "a\n", "added")])
                self.assertEqual(len(found), 1)
                self.assertRegex(found[0].message, WAY_OUT)


class MarkerNamed(unittest.TestCase):
    """A refused value in a test file says how a made-up one is cleared; elsewhere it does not."""

    def message(self, path):
        """Return the finding's message for a secret-shaped value added to path."""
        value = "AK" + "IA" + "Q" * 16
        found = secret_pattern([ChangedFile(path, None, f'key = "{value}"\n', "added")])
        self.assertEqual(len(found), 1)
        return found[0].message

    def test_in_a_test_file_the_message_names_the_fixture_marker(self):
        self.assertIn("`guard-scan: fixture`", self.message("tests/test_login.py"))
        self.assertIn("`guard-scan: fixture-file`", self.message("tests/test_login.py"))

    def test_outside_a_test_file_it_does_not(self):
        self.assertNotIn("fixture", self.message("src/login.py"))


if __name__ == "__main__":
    unittest.main()
