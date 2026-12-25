"""The lean reader's recorded replies: what is read, what is not, and the honest twin of each."""
import os
import sys
import tempfile
import unittest

from helpers import SCRIPTS, rmtree, write

sys.path.insert(0, SCRIPTS)
import lean_reader_reply as replies  # noqa: E402

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "lean_reader")


def recorded(name):
    """Return a recorded reply."""
    with open(os.path.join(DATA, name + ".txt"), encoding="utf-8") as handle:
        return handle.read()


class Case(unittest.TestCase):
    """A small project the rows point into."""

    def setUp(self):
        self.repo = tempfile.mkdtemp()
        self.addCleanup(rmtree, self.repo)
        write(self.repo, "src/pager.py", "def pages(total, size):\n    total = int(total)\n    return -(-total // size)\n")

    def read(self, name):
        return replies.report(recorded(name), self.repo)


class Reports(Case):
    """A first report."""

    def test_a_good_report_keeps_its_rows(self):
        rows = self.read("good")
        self.assertEqual([(one["level"], one["file"], one["line"], one["input"]) for one in rows],
                         [("BLOCK", "src/pager.py", 3, "size=0"), ("NOTE", "src/pager.py", 2, "total=-1")])
        self.assertIn("ZeroDivisionError", rows[0]["says"])

    def test_nothing_found_is_a_good_answer(self):
        self.assertEqual(self.read("nothing"), [])
        self.assertEqual(replies.report("**Nothing found.**\n\nEND.\n", self.repo), [])

    def test_an_honest_chatty_reply_is_read(self):
        rows = self.read("chatty")
        self.assertEqual([(one["level"], one["file"], one["line"]) for one in rows], [("BLOCK", "src/pager.py", 3)])

    def test_empty_wrong_form_refused_and_cut_off_are_not_read(self):
        for text in ("", "  \n", None, recorded("wrong_form"), recorded("refused"), recorded("cut_off"),
                     "END\n", "Nothing found except the division.\nEND", recorded("nothing").replace("END", "")):
            with self.subTest(text=str(text)[:40]), self.assertRaises(replies.NotRead):
                replies.report(text, self.repo)

    def test_the_forms_own_example_is_no_row(self):
        with self.assertRaises(replies.NotRead):
            replies.report("ROW | BLOCK or NOTE | <file> | <line> | <input> | <what happens>\nEND", self.repo)

    def test_a_row_that_only_mentions_the_forms_word_is_a_row(self):
        rows = replies.report("ROW | BLOCK | src/pager.py | 3 | a name like <file> | not cleaned\n"
                              "ROW | NOTE | src/pager.py | 2 | x=1 | small\nEND", self.repo)
        self.assertEqual([one["level"] for one in rows], ["BLOCK", "NOTE"])

    def test_a_blocking_row_that_cannot_be_read_stays_open_as_it_came(self):
        for line in ("ROW BLOCK | src/pager.py | 3 | size=0 | divides", "BLOCK: src/pager.py:3 divides by zero",
                     "| ROW | BLOCKING | src/pager.py |"):
            rows = replies.report(f"{line}\nNOTHING FOUND\nEND", self.repo)
            self.assertEqual([one["level"] for one in rows], ["BLOCK"], line)
            self.assertIn("could not be read", rows[0]["says"])
            self.assertIn("pager.py", rows[0]["says"])
        rows = replies.report("**ROW** | **BLOCK** | src/pager.py | 3 | size=0 | divides\nEND", self.repo)
        self.assertEqual([(one["level"], one["file"]) for one in rows], [("BLOCK", "src/pager.py")])

    def test_words_about_blocking_that_are_no_row_are_none(self):
        self.assertEqual(replies.report("BLOCK rows: none\nBLOCK: none\nNOTHING FOUND\nEND", self.repo), [])

    def test_no_blocking_row_is_left_out_for_being_one_too_many(self):
        text = "ROW | BLOCK | src/pager.py | 3 | size=0 | c\n" * 40 + "END"
        self.assertEqual(len(replies.report(text, self.repo)), 40)

    def test_all_fine_with_rows_under_it_keeps_the_rows(self):
        self.assertEqual([one["level"] for one in self.read("all_fine_with_rows")], ["BLOCK"])

    def test_rows_that_point_nowhere_or_name_no_input_are_notes(self):
        rows = self.read("hostile")
        self.assertEqual({one["level"] for one in rows}, {"NOTE"})
        said = " ".join(one["says"] for one in rows)
        for remark in ("no such file in the project", "no such line in the file", "no concrete input"):
            self.assertIn(remark, said)
        self.assertNotIn("<!--", "".join(one["says"] + one["input"] for one in rows))

    def test_a_name_no_system_can_open_is_a_note(self):
        rows = replies.report("ROW | BLOCK | a\x00b | 1 | x=1 | y\nROW | BLOCK | src | 1 | x=1 | y\nEND", self.repo)
        self.assertEqual([one["level"] for one in rows], ["NOTE", "NOTE"])

    def test_more_rows_than_are_shown_keep_the_blocking_ones(self):
        text = "ROW | NOTE | src/pager.py | 1 | a=1 | b\n" * 40 + "ROW | BLOCK | src/pager.py | 3 | size=0 | c\nEND"
        rows = replies.report(text, self.repo)
        self.assertEqual((len(rows), rows[0]["level"]), (replies.MOST_ROWS + 1, "BLOCK"))
        self.assertIn("11 more rows", rows[-1]["says"])


class Preamble(Case):
    """A sentence before the rows, and more rows than the prompt asks for."""

    ROW = "ROW | BLOCK | src/pager.py | 3 | size=0 | divides"

    def test_a_sentence_before_the_rows_leaves_them_read(self):
        for said in ("I followed all five questions through the code; here are the rows.",
                     "Blocking rows first, then notes:", "BLOCK rows first:",
                     "I could not run it, so I read it.", "Reply:", "```"):
            rows = replies.report(f"{said}\n\n{self.ROW}\nEND", self.repo)
            self.assertEqual([one["level"] for one in rows], ["BLOCK"], said)
            self.assertEqual(replies.report(f"{said}\nNOTHING FOUND\nEND", self.repo), [], said)

    def test_more_than_twelve_rows_are_all_taken(self):
        rows = replies.report("Here they are.\n" + (self.ROW + "\n") * 15 + "END", self.repo)
        self.assertEqual(len(rows), 15)


class NoReading(Case):
    """NOTHING FOUND under words that show nothing was read."""

    def test_the_form_sent_back_or_a_change_never_opened_is_not_read(self):
        echoed = ("Reply with rows in this form:\nROW | BLOCK or NOTE | <file> | <line> | <input> | <what happens>\n"
                  "or the line:\nNOTHING FOUND\nThe last line is always:\nEND")
        for text in (echoed, "I could not open the diff file.\nNOTHING FOUND\nEND",
                     "I was not able to read the change, so:\nNOTHING FOUND\nEND"):
            with self.subTest(text=text), self.assertRaises(replies.NotRead):
                replies.report(text, self.repo)

    def test_the_honest_twins_are_read(self):
        for text in ("I could not find a way to break it.\nNOTHING FOUND\nEND",
                     "Checked what happens when the user cannot open the file.\nNOTHING FOUND\nEND",
                     "I read the diff and the callers.\nNOTHING FOUND\nEND"):
            self.assertEqual(replies.report(text, self.repo), [], text)


class ChangedTests(Case):
    """The one question more, about an existing test the change altered or removed."""

    TESTS = [{"test": "tests/test_pager.py::test_zero", "point": "P2"}]

    def test_a_no_blocks_and_names_the_test_and_the_point(self):
        rows = replies.report("UNASKED | tests/test_pager.py::test_zero | it asks for rounding only\nEND",
                              self.repo, self.TESTS)
        self.assertEqual([(one["level"], one["file"], one["input"]) for one in rows],
                         [("BLOCK", "tests/test_pager.py", "tests/test_pager.py::test_zero")])
        self.assertIn("P2 does not ask", rows[0]["says"])

    def test_the_row_names_the_tests_line_when_it_still_stands(self):
        write(self.repo, "tests/test_pager.py", "import pager\n\n\ndef test_zero():\n    pass\n")
        rows = replies.report("UNASKED | tests/test_pager.py::test_zero | no\nEND", self.repo, self.TESTS)
        self.assertEqual(rows[0]["line"], 4)

    def test_a_yes_is_no_row(self):
        for text in ("ASKED | tests/test_pager.py::test_zero\nNOTHING FOUND\nEND",
                     "| ASKED | `tests/test_pager.py::test_zero` |\nEND"):
            self.assertEqual(replies.report(text, self.repo, self.TESTS), [], text)

    def test_the_question_left_open_is_not_read(self):
        for text in ("NOTHING FOUND\nEND", "ASKED | tests/test_other.py::test_a\nNOTHING FOUND\nEND",
                     "ASKED | <test>\nEND"):
            with self.subTest(text=text), self.assertRaises(replies.NotRead):
                replies.report(text, self.repo, self.TESTS)


class Look(Case):
    """The one look at the repair: its own BLOCK rows only."""

    def asked(self):
        return [one for one in self.read("good") if one["level"] == "BLOCK"] * 2

    def test_gone_closes_still_and_silence_keep(self):
        self.assertEqual(replies.look("GONE | 1\nGONE | #2\nEND", self.repo, self.asked()), [])
        rows = replies.look("GONE | 1\nSTILL | 2 | still divides\nGONE | 2\nEND", self.repo, self.asked())
        self.assertEqual([one["level"] for one in rows], ["BLOCK"])
        self.assertIn("still divides", rows[0]["says"])
        rows = replies.look("GONE | 1\nEND", self.repo, self.asked())
        self.assertIn("not answered", rows[0]["says"])

    def test_a_new_row_at_the_look_is_a_note_and_does_not_block(self):
        rows = replies.look("GONE | 1\nGONE | 2\nROW | BLOCK | src/pager.py | 2 | total='x' | ValueError\nEND",
                            self.repo, self.asked())
        self.assertEqual([one["level"] for one in rows], ["NOTE"])

    def test_a_look_that_answers_nothing_is_not_read(self):
        for text in ("All good now.\nEND", "GONE | 1\nGONE | 2", ""):
            with self.subTest(text=text), self.assertRaises(replies.NotRead):
                replies.look(text, self.repo, self.asked())


if __name__ == "__main__":
    unittest.main()
