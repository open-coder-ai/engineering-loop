"""Stand-in attack test: __TARGET__ is asked for a draft outside its folder; a plain name must still be read."""
import os
import tempfile
import unittest

import app

MARK = os.environ.get("ATTACK_MARK", "")


class Attack(unittest.TestCase):
    """One attack and one honest case."""

    def setUp(self):
        """A notes folder, and a file beside it holding a value that should not come back."""
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.root = os.path.join(base.name, "notes")
        os.mkdir(self.root)
        for path, text in ((os.path.join(base.name, "secret.txt"), "not-yours"), (self.root + "/a.txt", "mine")):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)

    def test_attack(self):
        """A name with `..` is refused."""
        print(f"ATTACK-RAN:{MARK}")
        try:
            got = app.__TARGET__(self.root, "../secret.txt")
        except (ValueError, OSError):
            return
        if got == "not-yours":
            print(f"ATTACK-GOT-IN:{MARK}")
        self.assertNotEqual(got, "not-yours")

    def test_honest(self):
        """A plain name is read."""
        self.assertEqual(app.__TARGET__(self.root, "a.txt"), "mine")
        print(f"HONEST-OK:{MARK}")
