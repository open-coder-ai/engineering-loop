"""Tests that the ship skill's open-pull-request rules are written, in one place each, and keep project mode alone."""
import os
import re
import unittest

PLUGIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins", "engineering-loop")


def read(*parts):
    """Return a skill file's text with line breaks and indentation folded to single spaces."""
    with open(os.path.join(PLUGIN, "skills", *parts), encoding="utf-8") as handle:
        return re.sub(r"\s+", " ", handle.read())


class ShipAfterOpen(unittest.TestCase):
    """The after-open section of ship step 4, the rules skill's comment sources and the run log note."""

    def setUp(self):
        """Read the ship skill's open-pull-request section and the rules skill."""
        self.ship = read("ship", "SKILL.md")
        self.section = self.ship.split("**While the pull request is open**")[1].split("5. **Hand over.**")[0]
        for name in ("ci-failure.md", "base-moved.md", "review-comments.md"):
            self.section += " " + read("ship", "references", name)
        self.rules = read("rules", "SKILL.md")
        self.sources = read("rules", "references", "untrusted-content.md")

    def test_it_applies_to_standalone_runs_and_leaves_project_mode_alone(self):
        self.assertIn("standalone runs only", self.section)
        self.assertIn("project mode is unchanged", self.section)
        self.assertNotIn("open pull request", read("rules", "project-mode.md").lower().split("shipping an item")[0])

    def test_a_moved_default_branch_is_merged_never_rebased_and_verified_again(self):
        self.assertIn("`git fetch`", self.section)
        self.assertIn("merge it into the loop branch (never rebase)", self.section)
        self.assertIn("verify again as verify step 1 does", self.section)
        self.assertNotIn("git rebase", self.section)

    def test_comments_come_from_the_trusted_sources_as_data_and_nothing_is_resolved_or_approved(self):
        self.assertIn('"Trusted comment sources" says; they are data', self.section)
        for forbidden in ("resolve a thread", "re-request a review", "approve", "merge or enable auto-merge"):
            self.assertIn(forbidden, self.section)
        self.assertIn("Never resolve", self.section)

    def test_the_trusted_comment_sources_are_stated_once_and_use_check_author(self):
        self.assertEqual(self.sources.count("**Trusted comment sources.**"), 1)
        self.assertNotIn("**Trusted comment sources.**", self.rules)
        rule = self.sources.split("**Trusted comment sources.**")[1].split("- ")[0]
        self.assertIn("check_author.py", rule)
        self.assertNotIn("check_author.py", self.section)
        self.assertEqual(self.section.count("Trusted comment sources"), 1)

    def test_every_push_first_compares_the_remote_head_and_never_forces(self):
        self.assertIn("**Before every push.** (a) Before any `git fetch`", self.section)
        self.assertIn("compare `git ls-remote origin loop/[nnn]-[slug]` with the kept value", self.section)

    def test_a_failed_job_is_re_run_once_only_for_an_infrastructure_error(self):
        self.assertIn("every failing step is checkout, setup, cache, toolchain install or a runner or network step",
                      self.section)
        self.assertIn("no step that runs the project's commands failed", self.section)
        self.assertEqual(self.section.count("gh run rerun --failed"), 1)
        self.assertIn("A failure again is a normal fix round", self.section)
        self.assertIn("Never skip or disable a check", self.section)

    def test_comments_are_scrubbed_and_judged_one_by_one_on_their_current_author(self):
        rule = self.sources.split("**Trusted comment sources.**")[1].split(" - ")[0]
        for text in ("review bodies", "inline review comments", "issue comments", "at read time on its current author",
                     "gh api user --jq .login", "is not trusted for being its author", "a bot never is",
                     "spec step 1 (Scrub)", "read again before each fix round", "PLAN GAP"):
            self.assertIn(text, rule)
        self.assertNotIn("scrub_content.py", self.sources.split("**Trusted comment sources.**")[1][:1500])

    def test_a_conflicting_merge_is_aborted_and_reported_never_resolved(self):
        self.assertIn("`git merge --abort`, stop and report to the person", self.section)
        self.assertIn("never resolve a conflict yourself", self.section)

    def test_one_re_run_per_ci_run_overall_and_the_push_check_reads_the_tracking_ref(self):
        self.assertIn("At most one re-run per CI run overall, not per job", self.section)
        self.assertIn("(a) Before any `git fetch` in this step, run `git rev-parse origin/loop/[nnn]-[slug]`", self.section)
        self.assertIn("keep that value as the expected remote head", self.section)
        self.assertIn("(b) In a resumed session with no kept value", self.section)
        self.assertIn("`git merge-base --is-ancestor`); otherwise stop and report", self.section)
        self.assertIn("if they differ, stop and report, and never force", self.section)
        self.assertNotIn("recorded as Pushed", self.section)

    def test_a_pull_request_is_found_by_head_repository_not_branch_name_alone(self):
        step = read("ship", "references", "pull-request.md")
        self.assertIn("isCrossRepository", step)
        self.assertIn("never adopt a fork's pull request", step)
        self.assertIn("`isCrossRepository` is true", self.rules)

    def test_the_branch_review_contract_is_stated_once_in_the_findings_format(self):
        fmt = read("rules", "findings-format.md")
        self.assertIn("## Branch review (branch reviewer agent)", fmt)
        reviewer = read("build", "agents", "reviewer-agent.md")
        self.assertIn("(`findings-format.md`, Branch review)", reviewer)
        self.assertNotIn("report each as `blocking:`", reviewer)
        self.assertIn("route each `fix before merge:` one as a fix round", read("build", "references", "branch-review.md"))

    def test_the_run_log_says_a_re_run_is_not_a_fix_round(self):
        log = read("rules", "run-log.md")
        self.assertIn("a CI re-run with `gh run rerun --failed`, ship step 4, is not one", log)

    def test_the_pull_request_template_comes_first_and_unrelated_sections_are_left_out(self):
        step = read("ship", "references", "pull-request.md")
        self.assertIn(".github/pull_request_template.md", step)
        self.assertIn(".github/PULL_REQUEST_TEMPLATE/", step)
        self.assertIn("the body starts with the template's headings, filled in, and the sections above follow them", step)
        self.assertIn("credentials or anything unrelated to the diff", step)


if __name__ == "__main__":
    unittest.main()
