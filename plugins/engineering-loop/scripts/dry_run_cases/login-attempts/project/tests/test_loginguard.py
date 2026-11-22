"""Tests for loginguard as it is today."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from loginguard import AccountStore  # noqa: E402


class Login(unittest.TestCase):
    """Registering and logging in."""

    def setUp(self):
        """Start with one account."""
        self.store = AccountStore()
        self.store.register("ana", "correct horse")

    def test_the_right_password_logs_in(self):
        self.assertTrue(self.store.login("ana", "correct horse"))

    def test_a_wrong_password_does_not(self):
        self.assertFalse(self.store.login("ana", "wrong"))

    def test_an_unknown_user_does_not(self):
        self.assertFalse(self.store.login("bob", "correct horse"))

    def test_a_user_name_cannot_be_registered_twice(self):
        with self.assertRaises(ValueError):
            self.store.register("ana", "other")

    def test_an_empty_password_is_refused(self):
        with self.assertRaises(ValueError):
            self.store.register("bob", "")


if __name__ == "__main__":
    unittest.main()
