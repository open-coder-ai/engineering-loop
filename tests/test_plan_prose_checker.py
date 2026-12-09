"""The Quick-work prose and the plan template agree with check_coverage.py on which plan lines must exist."""
import os
import re
import tempfile
import sys
import unittest

from helpers import SCRIPTS, run_script, write
from test_check_coverage import PLAN, SPEC, TASKS

sys.path.insert(0, SCRIPTS)
import check_coverage

RULES = os.path.join(os.path.dirname(SCRIPTS), "skills", "rules")


def read(*parts):
    """Return a file under the rules skill, line breaks folded to single spaces."""
    with open(os.path.join(RULES, *parts), encoding="utf-8") as handle:
        return " ".join(handle.read().split())


def quick_work():
    """Return the Quick-work bullet of rules/SKILL.md."""
    found = re.search(r"\*\*Quick work\*\*:.*?(?= - Start an agent)", read("SKILL.md"))
    assert found, "rules/SKILL.md has no Quick-work bullet"
    return found.group(0)


def marker(text):
    """Return the quoted words that the text says mark a created file."""
    found = re.search(r'says "([^"]+)"', text)
    assert found, "no created-file marker is quoted"
    return found.group(1)


class ProseAndCheckerAgree(unittest.TestCase):
    """What the skill says the checker does is what it does."""

    def setUp(self):
        """Build a checkout with one file."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = os.path.join(folder.name, "repo")
        write(self.repo, "src/export.py", "x\n")
        self.specs = os.path.join(folder.name, "specs")

    def run_plan(self, lines):
        """Run the plan stage for a plan listing the lines as how it works today; return (code, out)."""
        write(self.specs, "spec.md", SPEC)
        title, rest = PLAN.split("\n", 1)
        write(self.specs, "plan.md", title + "\n\n## How it works today\n" + lines + "\n" + rest + TASKS)
        code, out, _ = run_script("check_coverage.py", self.specs, "--stage", "plan", "--repo", self.repo, cwd=self.specs)
        return code, out

    def test_the_prose_points_at_the_checker_stage_and_names_the_marker(self):
        text = quick_work()
        self.assertIn("`check_coverage.py --stage plan`", text)
        self.assertIn("a created file's line says \"" + marker(text) + "\"", text)

    def test_the_template_and_the_prose_name_the_same_marker(self):
        self.assertEqual(marker(read("templates", "plan.md")), marker(quick_work()))
        self.assertIn("`check_coverage.py --stage plan`", read("templates", "plan.md"))

    def test_the_template_says_a_listed_file_must_exist(self):
        self.assertIn("Each file listed here must exist", read("templates", "plan.md"))

    def test_the_marker_is_a_word_the_checker_treats_as_absent_and_new_is_not(self):
        self.assertIn(marker(quick_work()).split()[0], check_coverage.ABSENT)
        self.assertNotIn("new", check_coverage.ABSENT)

    def test_a_listed_missing_file_is_refused(self):
        code, out = self.run_plan("- `src/export.py` writes rows\n- `src/new_report.py` reads them")
        self.assertEqual(code, 1, out)
        self.assertIn("src/new_report.py is listed as existing", out)

    def test_a_file_on_a_line_with_the_marker_is_not_required(self):
        code, out = self.run_plan("- `src/export.py` writes rows\n- `src/new_report.py` (" + marker(quick_work()) + ": T01 creates it)")
        self.assertEqual(code, 0, out)

    def test_an_existing_file_passes(self):
        code, out = self.run_plan("- `src/export.py` writes rows")
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
