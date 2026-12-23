"""F-EL-FINDCMD: a skill line that names `save-findings` names its script, so an agent never guesses one."""
import glob
import os
import re
import unittest

from helpers import SCRIPTS

SKILLS = os.path.join(os.path.dirname(SCRIPTS), "skills")
MENTION = re.compile(r"(?<![\w-])save-findings(?![\w-])")
NAMED = re.compile(r"collect_run_summary\.py")


class SaveFindingsMentions(unittest.TestCase):
    """Each mention has collect_run_summary.py on its line, in a skill, a rule or an agent file."""

    def files(self):
        return sorted(glob.glob(os.path.join(SKILLS, "**", "*.md"), recursive=True))

    def test_every_mention_names_the_script(self):
        bare = []
        for path in self.files():
            with open(path, encoding="utf-8") as handle:
                for number, line in enumerate(handle, 1):
                    bare += [f"{os.path.relpath(path, SKILLS)}:{number}" for found in MENTION.finditer(line)
                             if not NAMED.search(line)]
        self.assertEqual(bare, [], "name the script (collect_run_summary.py) on the line of each mention")

    def test_the_check_has_teeth(self):
        self.assertTrue(MENTION.search("`save-findings` drops a line"))
        self.assertFalse(NAMED.search("`save-findings` drops a line"))
        self.assertTrue(NAMED.search("`save-findings --file` (script `collect_run_summary.py`; full: run-log.md)"))

    def test_intake_findings_files_are_checked_with_findings_not_saved_with_save_findings(self):
        with open(os.path.join(SKILLS, "idea-to-pr", "references", "check.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("never with\n   `collect_run_summary.py save-findings`", text)
        self.assertEqual(text.count("collect_run_summary.py\" findings [project]/.intake/"), 1)


if __name__ == "__main__":
    unittest.main()
