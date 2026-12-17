"""C-S n7: nothing says `finish` prints the pull request command; it writes the record and the finish report names it."""
import os
import re
import sys
import unittest

from helpers import SCRIPTS

PLUGIN = os.path.dirname(SCRIPTS)
sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_step  # noqa: E402

PRINTS = re.compile(r"\bprints?\b[^.\n]{0,40}\b(pull request|PR)\b[^.\n]{0,20}\bcommand", re.IGNORECASE)


class FinishText(unittest.TestCase):
    """`finish` prints one line naming the record; the pull request command comes from the finish report."""

    def test_no_text_in_the_finish_path_says_it_prints_the_pull_request_command(self):
        with open(os.path.join(PLUGIN, "skills", "rules", "merge-policy.md"), encoding="utf-8") as handle:
            policy = " ".join(handle.read().split())
        self.assertIsNone(PRINTS.search(policy), policy)
        self.assertIsNone(PRINTS.search(" ".join(project_run.final.__doc__.split())), project_run.final.__doc__)
        for module in (project_run, project_step):
            with open(module.__file__, encoding="utf-8") as handle:
                text = handle.read()
            self.assertIsNone(PRINTS.search(" ".join(text.split())), module.__name__)

    def test_the_policy_still_says_only_a_person_opens_and_merges_the_final_pull_request(self):
        with open(os.path.join(PLUGIN, "skills", "rules", "merge-policy.md"), encoding="utf-8") as handle:
            policy = " ".join(handle.read().split())
        self.assertIn("final pull request to the default branch is opened and merged by a person", policy)
        self.assertIn("finish report names the command", policy)


if __name__ == "__main__":
    unittest.main()
