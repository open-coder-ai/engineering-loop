"""Tests that the readers of agent- and author-written text finish in bounded time and read what they read before."""
import random
import re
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


OLD_OUTCOME = r"[0-9]+\s+(?:tests?\s+)?[a-z]+(?:\s+[a-z]+)?"
OLD_PASS_CLAUSE = re.compile(
    rf"(?:{OLD_OUTCOME}\s*,\s*)*[0-9]+\s+(?:tests?\s+)?(?:passed|passing|pass)\b(?:\s*,\s*{OLD_OUTCOME})*")
PASS_PIECES = ("1", "2", "10", "0", "7", "\u0663", "\uff13", " ", " ", " ", "  ", "\t", "\n", "\u00a0", "\u2003",
               ",", ",", ", ", " ,", "passed", "passing", "pass", "failed", "skipped", "tests", "test", "ok", "ran",
               "a", "b", "word", "Passed", "PASS", "s", "x", ":", ".", "-", "(", ")", "\x1c")


def _pass_cell(rng, limit):
    return "".join(rng.choice(PASS_PIECES) for _ in range(rng.randint(0, limit)))


class PassClause(unittest.TestCase):
    """The pass-count clauses are stripped in linear time, with the spans the old one-regex substitution cut."""

    def test_100000_generated_cells_are_cut_as_the_old_pattern_cut_them(self):
        rng, differences = random.Random(20261207), []
        for count in range(100_000):
            cell = _pass_cell(rng, (6, 14, 30, 60)[count % 4])
            if verify_record.strip_pass_clauses(cell) != OLD_PASS_CLAUSE.sub(" ", cell):
                differences.append(cell)
        self.assertEqual(differences[:3], [])

    def test_long_generated_cells_and_boundary_mutations_are_cut_as_before(self):
        rng, lines = random.Random(7), [
            "Ran 3 tests in 0.1s OK", "1 passed, 2 skipped", "5 tests passed, 1 skipped, 2 xfailed",
            "3 failed, 4 passed, 1 error", "Tests: 2 skipped, 7 passed, 9 total", "ran 12 tests ok 4 passing, 1 pending",
            "10 skipped, 1 test passed 2 deselected", "1 pass, 1 pass, 1 pass", "2 tests pass,3 skipped"]
        cells = [_pass_cell(rng, 600) for _ in range(300)]
        for line in lines:
            for at in range(len(line) + 1):
                for piece in ("", " ", ",", "\u00a0", "\u0663", "5", "x", "passed"):
                    cells += [line[:at] + piece + line[at:], line[:at] + piece + line[at + 1:]]
        for cell in cells:
            with self.subTest(cell=cell[:40]):
                self.assertEqual(verify_record.strip_pass_clauses(cell), OLD_PASS_CLAUSE.sub(" ", cell))

    def test_digits_are_ascii_and_spaces_are_unicode_as_before(self):
        for cell in ("\u0663 passed", "\uff13 tests passed, 1 skipped", "1\u00a0passed", "1 passed,\u20032 skipped",
                     "1 skipped, 2 passed", "1 passedx", "1 passed_", "1 pass2", "1 TESTS passed"):
            with self.subTest(cell=cell):
                self.assertEqual(verify_record.strip_pass_clauses(cell), OLD_PASS_CLAUSE.sub(" ", cell))

    def test_the_quadratic_input_finishes_quickly(self):
        cell = "ran 1 test ok " + "1 a b, " * 4_000 + "x"
        best = None
        for _ in range(2):
            started = time.monotonic()
            verify_record.ran_verdict(cell)
            taken = time.monotonic() - started
            best = taken if best is None else min(best, taken)
        self.assertLess(best, 0.2)

    def test_adversarial_reading_scales_linearly(self):
        shapes = (lambda n: "ran 1 test ok " + "1 a b, " * n + "x", lambda n: "ran 1 test ok " + "1\ta,\t" * n + "x",
                  lambda n: "ran 1 test ok " + "1 passed " * n)

        def timed(shape, repeats):
            best = None
            for _ in range(5):
                started = time.monotonic()
                verify_record.ran_verdict(shape(repeats))
                taken = time.monotonic() - started
                best = taken if best is None else min(best, taken)
            return best

        for shape in shapes:
            with self.subTest(cell=shape(1)[:20]):
                # 4x the size: a linear reader gives about 4x (measured 2.8 to 5.8), a quadratic one 16x; 12x fails that
                self.assertLess(timed(shape, 160_000), timed(shape, 40_000) * 12)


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

    def test_lines_that_cannot_make_a_separator_have_no_cells_read(self):
        """Work is counted, not timed: a header's cells are read only when the next line could be its separator."""
        calls = []
        real = loop_md.row_cells
        loop_md.row_cells = lambda line: calls.append(line) or real(line)
        try:
            self.assertEqual(loop_md.table_rows(["<!-- x"] * 1000 + ["text"] * 1000), [])
            self.assertEqual(len(calls), 0)
            self.assertEqual(loop_md.table_rows(["| a | b |", "| --- | --- |", "| R1 | x |"]), [["R1", "x"]])
            self.assertEqual(len(calls), 3)  # header, separator, body row
        finally:
            loop_md.row_cells = real

    def test_a_table_after_junk_and_a_second_table_are_both_read(self):
        lines = ["<!-- x"] * 50 + ["| a | b |", "|:-|-:|", "| R1 | x |", "", "c | d", "--|--", "R2 | y", "> quote", "R3 | z"]
        self.assertEqual(loop_md.table_rows(lines), [["R1", "x"], ["R2", "y"]])


if __name__ == "__main__":
    unittest.main()
