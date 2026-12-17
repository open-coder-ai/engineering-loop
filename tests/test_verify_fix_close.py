"""VERIFY-FIX V10: a blocking close review of a head is not hidden by another review of the same head."""
import os

from helpers import run_script
import test_close_review as base

CLEAN = "findings: 0 blocking, 0 non-blocking\n"


class Reviews(base.CloseCase):
    """Two close reviews of one head; the check reads each findings file's latest round."""

    def review_as(self, text, name, head=base.HEAD):
        """Run begin and save-findings for a close review whose findings file is called name; return the path."""
        path = os.path.join(self.spec, ".run", "handoff", "close", name)
        common = [self.spec, "--stage", "ship", "--agent", base.AGENT_NAME, "--task", "close", "--head", head]
        for step, extra, stdin in (("begin", ["--findings-file", path, "--settings", self.settings], None),
                                   ("save-findings", None, text)):
            args = [self.spec, path] if step == "save-findings" else common + extra
            code, out, err = run_script("collect_run_summary.py", step, *args, env=self.env, stdin=stdin)
            self.assertEqual(code, 0, out + err)
        return path

    def test_a_blocking_review_saved_after_a_clean_one_under_another_name_is_not_ignored(self):
        self.review_as(CLEAN, "findings-close-security.md")
        self.review_as(base.findings(base.ROW), "findings-close-other.md")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("src/db.py:12", out)

    def test_a_blocking_review_saved_before_a_clean_one_under_another_name_stays_open(self):
        self.review_as(base.findings(base.ROW), "findings-close-security.md")
        self.review_as(CLEAN, "findings-close-other.md")
        self.assertEqual(self.check()[0], 1)

    def test_a_later_round_of_the_same_file_still_supersedes_an_earlier_one(self):
        self.review(base.findings(base.ROW))
        self.review(CLEAN, round_=2)
        self.assertEqual(self.check()[0], 0)

    def test_a_person_accepting_the_row_of_either_review_closes_it(self):
        self.review_as(CLEAN, "findings-close-security.md")
        self.review_as(base.findings(base.ROW), "findings-close-other.md")
        self.assertEqual(self.accept()[0], 0)
        self.assertEqual(self.check()[0], 0)

    def test_two_clean_reviews_of_two_files_pass(self):
        self.review_as(CLEAN, "findings-close-security.md")
        self.review_as(base.findings(base.OTHER), "findings-close-other.md")
        self.assertEqual(self.check()[0], 0)
