"""WIN-E: gate_records_base.plain reads a drive-relative name whole, and a plain name is read as before."""
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
from gate_records_base import plain  # noqa: E402
from gate_records_where import named  # noqa: E402

HOME = "/home/someone/.engineering-loop"


class DriveRelativeName(unittest.TestCase):
    """C:x.state.json is x.state.json on drive C: the gate must not read it as the name `c`."""

    def test_the_drive_relative_name_is_read_whole(self):
        for part, want in (("C:x.state.json", "x.state.json"), ("d:Y.STOP", "y.stop"), ("C:.git", ".git"),
                           ("C:x.state.json:stream", "x.state.json")):
            self.assertEqual(plain(part), want, part)

    def test_a_record_named_that_way_is_a_protected_name(self):
        for word in ("C:x.state.json", "C:x.lock", "C:..\\x.state.json", "C:.git", "C:\\run\\C:x.stop"):
            self.assertTrue(named(word, HOME), word)

    def test_a_drive_relative_name_that_is_no_record_is_not_named(self):
        for word in ("C:notes.txt", "C:src\\main.py", "C:x.txt:stream"):
            self.assertFalse(named(word, HOME), word)


class PlainNameIsUnchanged(unittest.TestCase):
    """The reading of every other name stays as it was: case, trailing dots and spaces, a stream, a lone colon."""

    def test_names_that_are_not_drive_relative(self):
        for part, want in (("x.state.json", "x.state.json"), ("X.State.JSON", "x.state.json"),
                           ("x.state.json:stream", "x.state.json"), ("x.stop. .", "x.stop"), ("abc:def", "abc"),
                           ("C:", "c"), ("c", "c"), ("C::x", "c"), (":x", ":x"), ("", "")):
            self.assertEqual(plain(part), want, part)


if __name__ == "__main__":
    unittest.main()
