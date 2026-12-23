import unittest

from server.app import user


class UserTest(unittest.TestCase):
    def test_a_user_is_found(self):
        self.assertEqual(user("/users/1")[0], 200)
