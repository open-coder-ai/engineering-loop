"""After a later commit the run summary says no pass: not for verify, not for a typed CI result."""
import os
import unittest

from helpers import RepoCase, run_script, write

ROW = "| R1 | - | tests/test_export.py: header | 1 passed | src/export.py | pass | |"


class LaterCommit(RepoCase):
    """A spec folder whose verify.md names the commit the branch was at."""

    def setUp(self):
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-export")
        write(self.spec, "spec.md", "# Spec 001: export\n\n## Requirements\n| ID | Requirement |\n| --- | --- |\n"
                                    "| R1 | Export writes a header |\n")
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs}
        code, out, err = run_script("collect_run_summary.py", "record", self.spec, "stage", "--stage", "ship",
                                    env=self.env)
        self.assertEqual(code, 0, out + err)
        self.verified()

    def verified(self):
        """Write verify.md for the commit the branch is at, as a fresh verifier does."""
        write(self.spec, "verify.md", "# Verify\n\n- Commit verified: " + self.git("rev-parse", "HEAD")
              + "\n\n## Every requirement\n| ID | Spec | Tests | Ran | Code | Result | Reason |\n"
              "| --- | --- | --- | --- | --- | --- | --- |\n" + ROW + "\n")

    def later_commit(self):
        """Commit once more on the branch."""
        write(self.repo, "README.md", "more\n")
        self.git("add", "README.md")
        self.git("commit", "-q", "-m", "docs: more")

    def summary(self, repo=None):
        """Write the summary with a typed CI pass; return its Verify and CI lines."""
        code, out, err = run_script("collect_run_summary.py", "write", self.spec, "--repo", repo or self.repo,
                                    "--ci-state", "passed", "--ci-detail", "run 1", env=self.env)
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(self.spec, "run-summary.md"), encoding="utf-8") as handle:
            text = handle.read().splitlines()
        return (next(line for line in text if line.startswith("- Verify:")),
                next(line for line in text if line.startswith("- CI:")))

    def assert_no_pass(self, lines):
        verify, ci = lines
        self.assertNotIn("pass", verify)
        self.assertTrue(ci.startswith("- CI: unknown, not confirmed passing"), ci)

    def test_at_the_verified_commit_the_summary_says_pass(self):
        verify, ci = self.summary()
        self.assertIn("- Verify: pass · 1 pass, 0 fail", verify)
        self.assertIn("- CI: passed (run 1)", ci)

    def test_after_a_later_commit_nothing_says_pass(self):
        self.summary()
        self.later_commit()
        lines = self.summary()
        self.assert_no_pass(lines)
        self.assertIn("- Verify: stale", lines[0])

    def test_a_verify_done_again_after_the_later_commit_says_pass(self):
        self.later_commit()
        self.verified()
        verify, ci = self.summary()
        self.assertIn("- Verify: pass", verify)
        self.assertIn("- CI: passed", ci)

    def test_a_folder_whose_branch_git_cannot_name_says_no_pass(self):
        lines = self.summary(repo=self.project + "-absent")
        self.assert_no_pass(lines)

    def test_progress_does_not_call_a_passed_over_record_current(self):
        for moved, said in ((False, "current"), (True, "stale")):
            if moved:
                self.later_commit()
            code, out, err = run_script("collect_run_summary.py", "progress", self.spec, "--render", "--repo",
                                        self.repo, "--set-verification", "current", env=self.env)
            self.assertEqual(code, 0, out + err)
            with open(os.path.join(self.spec, ".run", "progress.md"), encoding="utf-8") as handle:
                self.assertIn(f"- Verification: {said} ·", handle.read())


if __name__ == "__main__":
    unittest.main()
