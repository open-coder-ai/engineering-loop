"""A reader ordered for a reason never lapses by calling the next step again: the person is asked, once."""
import unittest

from helpers import SCRIPTS, write  # noqa: F401  (hermetic environment first)
from lean_walk import CLEAN, next_line
from test_lean_new_code import HELPER, Moving
from test_lean_walk import COMMIT

QUESTION = "Nobody but the author has read this change"


class Walk(Moving):
    """Whole runs whose reader's reply never comes, or never reads."""

    def test_it_does_not_lapse_until_the_person_says_so(self):
        out = self.step(next_line(self.moved_not_fixed()))
        self.assertIn("No reply was seen.", out)
        early = self.step(self.first("--unread"))
        for _ in range(3):  # however often: only the person's word goes on
            out = self.step(next_line(out))
            self.assertIn(QUESTION, out)
            self.assertIn("P1 is shown only by a test of new code", out)
            self.assertNotIn(COMMIT, out)
        self.assertIn(QUESTION, early, "the flag says nothing before the question was put")
        self.assertIn(COMMIT, self.step(self.first("--unread")))
        reader = self.record()["reader"]
        self.assertEqual((reader["state"], reader["why"]), ("not-read", "no reply of the reader was seen"))

    def test_a_reply_after_the_question_counts(self):
        out = self.step(next_line(self.moved_not_fixed()))
        out = self.step(next_line(out))
        self.assertIn(QUESTION, out)
        self.reply(out, CLEAN)
        self.assertIn(COMMIT, self.step(next_line(out)))
        self.assertEqual(self.record()["reader"]["state"], "read")

    def test_replies_that_do_not_read_lead_to_the_question_and_a_later_one_counts(self):
        out = self.reader_step()  # what others build on
        for _ in range(2):
            self.reply(out, "I could not.")
            out = self.step(next_line(out))
        self.assertIn(QUESTION, out)
        self.assertIn("it changes what others build on", out)
        self.reply(out, CLEAN)
        self.assertIn(COMMIT, self.step(next_line(out)))
        self.assertEqual(self.record()["reader"]["state"], "read")

    def test_data_and_security_ask_too(self):
        for touches, why in (("data", "it touches stored data"), ("security", "security")):
            with self.subTest(touches):
                if touches == "security":
                    self.doCleanups()
                    self.setUp()
                out = self.reader_step(touches)
                out = self.step(next_line(self.step(next_line(out))))
                self.assertIn(QUESTION, out)
                self.assertIn(why, out)

    def test_the_person_is_asked_once_for_the_same_reason(self):
        out = self.step(next_line(self.step(next_line(self.moved_not_fixed()))))
        self.assertIn(QUESTION, out)
        self.assertIn(COMMIT, self.step(self.first("--unread")))
        write(self.repo, "slug.py", HELPER + "# repaired\n")
        out = self.step(self.first())
        self.assertIn("Reader: P1 is shown only by a test of new code.", out, "the changed code is to be read again")
        out = self.step(next_line(self.step(next_line(out))))
        self.assertIn(COMMIT, out)

    def test_a_reader_ordered_as_usual_lapses_as_before(self):
        out = self.reader_step("none")
        out = self.step(next_line(self.step(next_line(out))))
        self.assertIn(COMMIT, out)
        self.assertEqual(self.record()["reader"]["state"], "not-read")


if __name__ == "__main__":
    unittest.main()
