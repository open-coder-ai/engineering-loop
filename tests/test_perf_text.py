"""PERF-TEXT: the human-check readers (comment removal, comment-free lines) take linear time and read what they read."""
import gc
import random
import re
import sys
import tempfile
import time
import unittest

from helpers import SCRIPTS, growth, write

sys.path.insert(0, SCRIPTS)
import hidden_text  # noqa: E402
import loop_md  # noqa: E402
import loop_md_text  # noqa: E402
import project_verify_judged  # noqa: E402

HEAD = "## Human checks still to do\n\n| ID | Check | Items |\n| --- | --- | --- |\n"
ROW = "| H1 | Open the export | W001 |\n"
OLD_PART = re.compile(r"(`+)(?:(?!\1)[\s\S])*?\1(?!`)|<!--")  # loop_md_text's pattern before PERF-TEXT


def old_uncommented(line, in_comment):
    """Return what loop_md_text._uncommented returned before PERF-TEXT (a regex that took cubic time)."""
    kept, at = [], 0
    while True:
        if in_comment:
            end = line.find("-->", at)
            if end < 0:
                return "".join(kept), True
            at, in_comment = end + 3, False
            continue
        for found in OLD_PART.finditer(line, at):
            if found.group(0) == "<!--":
                kept.append(line[at:found.start()])
                at, in_comment = found.end(), True
                break
        else:
            kept.append(line[at:])
            return "".join(kept), False


def old_drop(text):
    """Return the text as project_verify_judged read it before PERF-TEXT: COMMENT.sub (quadratic)."""
    return hidden_text.COMMENT.sub(lambda found: found.group("code") or found.group("even"), text)


def growing(size):
    """Return one line of backtick runs of length 1, 2, 3 ... (each closed by a letter), about `size` characters."""
    runs, total, count = [], 0, 1
    while total < size:
        runs.append("`" * count + "a")
        total += count + 1
        count += 1
    return "".join(runs)


FAMILIES = {
    "growing runs": growing,
    "one unclosed run": lambda size: "x" + "`" * size,
    "pairs": lambda size: "`a " * (size // 3),
    "tick and comment": lambda size: "`<!--" * (size // 5),
    "open comments": lambda size: "<!--" * (size // 4),
    "comments closed": lambda size: "a <!-- b --> `c` " * (size // 17),
}


def best(function, text):
    """Return the least process time of five runs of function on text, with no garbage collection in the timing."""
    times = []
    gc.disable()
    try:
        for _ in range(5):
            started = time.process_time()
            function(text)
            times.append(time.process_time() - started)
    finally:
        gc.enable()
    return min(times)


def ratio(function, small, large):
    """Return how many times longer function takes on large than on small (4 times the input), the two timed in turn
    by helpers.growth(), nine runs each, so a slow patch of the machine lands on both; no garbage collection."""
    texts = {1: small, 4: large}
    gc.disable()
    try:
        return growth(lambda size: function(texts[size]), 1, runs=9)
    finally:
        gc.enable()


def human(text):
    """Return what the human-check section's two readers do with one such line: remove comments, then read lines."""
    hidden_text.drop_comments(text)
    loop_md_text._uncommented(text, False)
    project_verify_judged.html_hides([text])


class LinearTime(unittest.TestCase):
    """The old readers took 7.6 s (the whole check) at 320 KB on growing runs, and 8.8 s at 8 KB on one run."""

    def check(self, name):
        small, large = FAMILIES[name](80_000), FAMILIES[name](320_000)
        self.assertLess(best(human, large), 1.0, name)
        self.assertLess(ratio(human, small, large), 6, name)  # 4 times the input: about 4 times the time, not 8 or 16

    def test_growing_backtick_runs(self):
        self.check("growing runs")

    def test_one_long_unclosed_run_of_ticks(self):
        self.check("one unclosed run")

    def test_the_other_shapes(self):
        for name in ("pairs", "tick and comment", "open comments", "comments closed"):
            with self.subTest(name):
                self.check(name)

    def test_the_whole_section_check_on_one_320_kb_line(self):
        inner = tempfile.mkdtemp(prefix="el-perf-text-")
        write(inner, "human-checks.md", HEAD + ROW)
        for name in ("growing runs", "one unclosed run"):
            text = HEAD + ROW + FAMILIES[name](320_000) + "\n"
            check = lambda one: project_verify_judged.human_problems(one, inner)  # noqa: E731
            self.assertLess(best(check, text), 1.0, name)
            self.assertLess(ratio(check, HEAD + ROW + FAMILIES[name](80_000), text), 6, name)

    def test_section_reads_a_long_line_in_linear_time(self):
        text = HEAD + ROW + FAMILIES["one unclosed run"](320_000) + "\n"
        self.assertLess(best(lambda one: loop_md.section(one, "Human checks still to do"), text), 1.0)


class RatioControl(unittest.TestCase):
    """The ratio check tells growth from a flake: work that grows with the square of its input fails the bound of 6,
    work that grows with the input passes it (a control that passed both, or failed both, would check nothing)."""

    def test_work_that_grows_with_the_square_of_its_input_is_over_the_bound(self):
        self.assertGreater(growth(lambda size: sum(1 for _ in range(size * size)), 300, runs=5), 6)

    def test_work_that_grows_with_its_input_is_under_the_bound(self):
        self.assertLess(growth(lambda size: sum(1 for _ in range(size)), 100_000, runs=5), 6)


class SameReading(unittest.TestCase):
    """The linear readers return what the regexes returned, on made-up lines and on the shapes a record has."""

    def test_uncommented_matches_the_old_pattern_on_random_lines(self):
        pieces = ["`", "`", "`", "a", "<!--", "-->", " ", "\\", "<", "!--", ">"]
        rng = random.Random(7)
        for _ in range(20000):
            line = "".join(rng.choice(pieces) for _ in range(rng.randint(0, 14)))
            for open_before in (False, True):
                self.assertEqual(loop_md_text._uncommented(line, open_before),
                                 old_uncommented(line, open_before), line)

    def test_drop_comments_matches_comment_sub_on_random_text(self):
        pieces = ["`", "`", "`", "a", "<!--", "-->", " ", "\\", "\\\\", "\n", "<", "|"]
        rng = random.Random(8)
        for _ in range(20000):
            text = "".join(rng.choice(pieces) for _ in range(rng.randint(0, 16)))
            self.assertEqual(hidden_text.drop_comments(text), old_drop(text), text)

    def test_the_cases_a_record_has(self):
        cases = ["a <!-- b --> c", "`<!-- not a comment -->` d", "<!-- one\ntwo -->", "``a`b`` <!-- c",
                 "`` ` `` <!-- d -->", "```x``` <!--", "a ```` b", "\\<!-- shown -->",
                 "\\\\<!-- gone -->", "`a` `b` <!--c--> `d"]
        for text in cases:
            self.assertEqual(hidden_text.drop_comments(text), old_drop(text), text)
            for line in text.split("\n"):
                self.assertEqual(loop_md_text._uncommented(line, False), old_uncommented(line, False), line)

    def test_a_comment_still_hides_a_row_and_code_still_shows_one(self):
        inner = tempfile.mkdtemp(prefix="el-perf-text-")
        write(inner, "human-checks.md", HEAD + ROW + "| H2 | Read the log | W002 |\n")
        row2 = "| H2 | Read the log | W002 |\n"
        hidden = project_verify_judged.human_problems(HEAD + ROW + "<!--\n" + row2 + "-->\n", inner)
        self.assertTrue(any("H2 is an approved human check but has no row" in one for one in hidden), hidden)
        shown = project_verify_judged.human_problems(HEAD + ROW + row2, inner)
        self.assertEqual([one for one in shown if "approved human check but has no row" in one], [])


if __name__ == "__main__":
    unittest.main()
