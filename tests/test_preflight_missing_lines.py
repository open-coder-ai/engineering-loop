"""S1b-N2: a preflight.md with several lines missing is refused once, naming every one, not one per run."""
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402

LINES = {
    "Project branch": "project/demo", "Default branch": "main", "Time limit per item": "2 hours",
    "Budget": "per item 80 agent runs · project 400 sessions · none tokens · none hours",
    "Stop after": "3 items failed or parked in a row",
}


def preflight(**changes):
    """Return a preflight.md of the lines the driver needs, with any line replaced or (None) left out."""
    return "".join(f"- {name}: {value}\n" for name, value in {**LINES, **changes}.items() if value is not None)


class MissingLines(unittest.TestCase):
    """read_preflight names everything wrong with the lines it needs in one Refused."""

    def refusal(self, **changes):
        """Return the text of the refusal read_preflight raises for these changes."""
        with self.assertRaises(project_run.Refused) as caught:
            project_run.read_preflight(preflight(**changes))
        return str(caught.exception)

    def test_three_missing_lines_are_named_together(self):
        said = self.refusal(**{"Project branch": None, "Time limit per item": None, "Budget": None})
        for words in ("'Project branch:'", "'Time limit per item: [n] hours'", "'Budget: per item"):
            self.assertIn(words, said)
        self.assertEqual(said.count("preflight.md"), 3, said)

    def test_a_missing_line_and_a_wrong_budget_are_named_together(self):
        said = self.refusal(**{"Time limit per item": None, "Budget": "per item [80] agent runs"})
        self.assertIn("'Time limit per item: [n] hours'", said)
        self.assertIn("sessions", said)

    def test_a_bad_branch_and_a_missing_budget_are_named_together(self):
        said = self.refusal(**{"Project branch": "main", "Budget": None})
        self.assertIn("got 'main'", said)
        self.assertIn("'Budget: per item", said)

    def test_one_missing_line_is_refused_with_its_own_words_only(self):
        said = self.refusal(**{"Time limit per item": None})
        self.assertEqual(said, "preflight.md has no 'Time limit per item: [n] hours' line with a positive number "
                               "of hours")

    def test_a_complete_preflight_is_read(self):
        found = project_run.read_preflight(preflight())
        self.assertEqual((found["branch"], found["default"], found["hours"], found["stop_after"]),
                         ("project/demo", "main", 2.0, 3))


if __name__ == "__main__":
    unittest.main()
