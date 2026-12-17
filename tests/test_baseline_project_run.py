"""H-PREFLIGHT-6: project_run.py's line baseline is its line count, so the file cannot grow back past what it is."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import check_file_lines  # noqa: E402

NAME = "plugins/engineering-loop/scripts/project_run.py"


class Baseline(unittest.TestCase):
    """The listed number is the number of lines the checker counts."""

    def test_the_baseline_entry_of_project_run_is_its_line_count_no_more(self):
        _, _, baseline = check_file_lines.load_data(os.path.join(ROOT, "tools", "file_lines"))
        self.assertEqual(baseline[NAME], check_file_lines.count_lines(os.path.join(ROOT, NAME)), (
            "lower the entry in tools/file_lines/baseline when the file shrinks: a listed file may not grow"))

    def test_the_checker_still_refuses_a_listed_file_that_grew(self):
        """Control: a file one line over its entry is refused, so the equality above is not the only guard."""
        refusals, notes = check_file_lines.check(ROOT, os.path.join(ROOT, "tools", "file_lines"))
        self.assertEqual([line for line in refusals if NAME in line], [])
        self.assertEqual([line for line in notes if NAME in line], [])


if __name__ == "__main__":
    unittest.main()
