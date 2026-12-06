"""Tests that the readers of agent- and author-written text finish in bounded time and read what they read before."""
import sys
import time
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import import_spec_common  # noqa: E402
import loop_md  # noqa: E402
import verify_record  # noqa: E402


class Headings(unittest.TestCase):
    """The importer reads a heading line in linear time, with the same title as before."""

    def test_a_long_heading_line_is_read_in_bounded_time(self):
        line = "## a" + " " * 1_000_000 + "b"
        started = time.monotonic()
        found = import_spec_common.sections(line + "\nbody\n", 2)
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual([(title[:1], title[-1:], lines) for title, lines in found], [("a", "b", ["body"])])

    def test_titles_are_read_as_before(self):
        cases = {"## Goals": "Goals", "## Goals ##": "Goals", "##   Spaced   title  ": "Spaced   title",
                 "## Decision: D1 #": "Decision: D1", "##\tTabbed": "Tabbed", "## ": ""}
        for line, title in cases.items():
            with self.subTest(line=line):
                self.assertEqual(import_spec_common.sections(line + "\nx\n", 2), [(title, ["x"])])
        self.assertEqual(import_spec_common.sections("####### seven\nx\n", 2), [])
        self.assertEqual(import_spec_common.sections("##nospace\nx\n", 2), [])


def _adversarial_pass_clause_suffix(repeats):
    """Build text that used to make PASS_CLAUSE quadratic before a trailing junk token."""
    return "ran 1 test ok " + "1 a b, " * repeats + "x"


class PassClause(unittest.TestCase):
    """Pass-count clauses in a unittest remainder are stripped in linear time, as before."""

    def test_quadratic_input_finishes_quickly(self):
        repeats = 4_000
        started = time.monotonic()
        verify_record.ran_verdict(_adversarial_pass_clause_suffix(repeats))
        self.assertLess(time.monotonic() - started, 0.2)

    def test_adversarial_reading_scales_linearly(self):
        def timed(repeats):
            cell = _adversarial_pass_clause_suffix(repeats)
            best = None
            for _ in range(2):
                started = time.monotonic()
                verify_record.ran_verdict(cell)
                taken = time.monotonic() - started
                best = taken if best is None else min(best, taken)
            return best

        one = timed(1_000)
        four = timed(4_000)
        self.assertLess(four, one * 8)


class CasePasses(unittest.TestCase):
    """A 'path::name passed' line is counted in linear time, as the old pattern counted it."""

    def test_a_long_cell_is_judged_in_bounded_time(self):
        for cell in (":" * 2_000_000, "a::" * 600_000, "x" * 2_000_000 + " passed"):
            with self.subTest(cell=cell[:6]):
                started = time.monotonic()
                verify_record.ran_verdict(cell)
                self.assertLess(time.monotonic() - started, 2)

    def test_a_long_cell_reading_scales_linearly(self):
        def timed(size):
            cell = "x" * size + " passed"
            best = None
            for _ in range(2):
                started = time.monotonic()
                verify_record.ran_verdict(cell)
                taken = time.monotonic() - started
                best = taken if best is None else min(best, taken)
            return best

        one = timed(2_000_000)
        four = timed(8_000_000)
        self.assertLess(four, one * 8)

    def test_case_lines_still_count_as_passes(self):
        self.assertIsNone(verify_record.ran_verdict("tests/test_a.py::test_one PASSED"))
        self.assertIsNone(verify_record.ran_verdict("a.py::t1 passed a.py::t2 passed"))
        self.assertIsNotNone(verify_record.ran_verdict("a.py::t1 failed"))
        self.assertIsNotNone(verify_record.ran_verdict("::t1 passed"))


class TableRows(unittest.TestCase):
    """Table body rows are read as GitHub reads them: the header and separator need no outer pipes."""

    def test_a_header_without_pipes_and_a_short_separator_make_a_table(self):
        self.assertEqual(loop_md.table_rows("ID | W\n--- | ---\nR1 | x".splitlines()), [["R1", "x"]])
        self.assertEqual(loop_md.table_rows("|a|b|\n|-|-|\n|R1|x|".splitlines()), [["R1", "x"]])
        self.assertEqual(loop_md.table_rows("ID\n|---|\n|R1|".splitlines()), [["R1"]])

    def test_a_separator_that_does_not_match_its_header_makes_no_table(self):
        self.assertEqual(loop_md.table_rows("a | b\n--- | --- | ---\nR1 | x".splitlines()), [])
        self.assertEqual(loop_md.table_rows("# h\n|---|\n|R1|".splitlines()), [])
        self.assertEqual(loop_md.table_rows("|---|\n|R1|".splitlines()), [])


if __name__ == "__main__":
    unittest.main()
