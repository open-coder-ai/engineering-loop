"""A quick run whose diff triggers the close security review: a blocking reply stops it, a clean one does not."""
import unittest

from helpers import write
import test_quick_path as pieces
from quick_walk import CLEAN, Walk, read

BLOCKING = ("blocking: [other] requirements.txt:1 the new package has no pinned version, so another can be served\n"
            "findings: 1 blocking, 0 non-blocking\n")


class Close(Walk):
    """A run that adds a dependency the plan names, which is what starts a close review on a quick run."""

    def brief_files(self, spec):
        pieces.folder_with(spec, sizing=pieces.SIZING.replace("files [2: ", "files [3: requirements.txt, "))
        plan = read(spec, "plan.md").replace("- Do: change slugify", "- Do: change slugify; add `requests`")
        write(spec, "plan.md", plan.replace("Checks: none", "Checks: dependencies"))

    def code_files(self):
        super().code_files()
        write(self.repo, "requirements.txt", "requests\n")

    def to_close_review(self):
        """Take the run to the close reviewer's call; return the spec folder and what `ship` printed."""
        spec = self.approved()
        self.build(spec)
        out = self.q("check-task", "--tests", "Ran 1 test in 0.001s OK")
        self.agent(out, "reviewer-agent", CLEAN)
        self.agent(out, "security-reviewer-agent", CLEAN)
        out = self.q("review")
        self.run_line(out, "git add")
        self.verified(spec)
        self.run_printed(self.q("ship"), "git push")
        return spec, self.q("ship", code=1)

    def test_a_blocking_close_finding_stops_the_pull_request(self):
        _, out = self.to_close_review()
        self.agent(out, "close-security-reviewer-agent", BLOCKING)
        out = self.q("ship", code=1)
        self.assertIn("Fix each blocking row", out)
        self.assertNotIn("gh pr create", out)

    def test_a_rewritten_close_findings_file_does_not_open_the_pull_request(self):
        spec, out = self.to_close_review()
        self.agent(out, "close-security-reviewer-agent", BLOCKING)
        self.q("ship", code=1)
        write(spec, ".run/handoff/close/findings-close-security.md", CLEAN)
        out = self.q("ship", code=1)
        self.assertNotIn("gh pr create", out)
        self.assertIn("Start engineering-loop:close-security-reviewer-agent", out)

    def test_a_clean_close_review_reaches_the_pull_request_and_is_listed_in_it(self):
        spec, out = self.to_close_review()
        self.agent(out, "close-security-reviewer-agent", CLEAN)
        create = self.printed(self.q("ship"), "gh pr create")[0]
        self.assertIn("--body-file", create)
        self.assertIn("## Close security review", read(spec, ".run", "pr-body.md"))
        code, said = self.shell(self.gate_script() + " check pr")
        self.assertEqual(code, 0, said)


if __name__ == "__main__":
    unittest.main()
