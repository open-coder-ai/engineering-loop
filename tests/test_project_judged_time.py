"""LEAD-FIX-3: project_verify_judged reads a record's human-check section in linear time (TOOLS-FIX's C-O-14 case)."""
import sys
import tempfile
import time
import unittest

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import project_verify_judged  # noqa: E402

HEAD = "## Human checks still to do\n\n| ID | Check | Items |\n| --- | --- | --- |\n"


def ticks(size):
    """Return one line of backtick runs of length 1, 2, 3 ... (each closed by a letter), about `size` characters."""
    runs, total, count = [], 0, 1
    while total < size:
        runs.append("`" * count + "a")
        total += count + 1
        count += 1
    return "".join(runs)


class HumanSectionTime(unittest.TestCase):
    """A line of growing backtick runs took 0.83 s at 80 KB and 6.57 s at 320 KB in the regex reading."""

    def setUp(self):
        self.inner = tempfile.mkdtemp(prefix="el-judged-")
        write(self.inner, "human-checks.md", HEAD + "| H1 | Open the export | W001 |\n")

    def best(self, size):
        """Return the least process time of three readings of the HTML check on one such line."""
        lines = ticks(size).split("\n")
        times = []
        for _ in range(3):
            started = time.process_time()
            project_verify_judged.html_hides(lines)
            times.append(time.process_time() - started)
        return min(times)

    def test_a_line_of_backtick_runs_of_growing_length_takes_linear_time(self):
        small, large = self.best(80_000), self.best(320_000)
        self.assertLess(large, 1.0)
        self.assertLess(large / max(small, 1e-3), 6)  # 4 times the input: about 4 times the time, not 8

    def test_a_tag_in_a_code_span_still_passes_and_a_bare_tag_still_hides(self):
        """The correct path: `<title>` in code is no HTML; the same tag outside code is."""
        said = "the section holds HTML (a comment or a tag)"
        row = "| H1 | Open the export | W001 |\n"
        shown = project_verify_judged.human_problems(HEAD + row + "Read the `<title>` tag\n", self.inner)
        hidden = project_verify_judged.human_problems(HEAD + row + "Read the <title> tag\n", self.inner)
        self.assertEqual([one for one in shown if said in one], [])
        self.assertEqual(len([one for one in hidden if said in one]), 1, hidden)


if __name__ == "__main__":
    unittest.main()
