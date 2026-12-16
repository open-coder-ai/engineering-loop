"""EL-GATE2 and EL-GATE3: Monitor is judged exactly as Bash is, and the gate refuses every gh write no agent makes (a review, a
comment, a close or reopen, a pull request edit past title and body, an api write to pulls, issues, comments, reviews,
merges or git refs) while every gh call the loop's own skills make still passes."""
import json
import os
import re
import tempfile
import unittest

from helpers import SCRIPTS, RepoCase, fake_gh, run_script

PLUGIN = os.path.dirname(SCRIPTS)
POLL = ("while ! gh pr view 5 --repo o/r --json state --jq .state | grep -qxE 'MERGED|CLOSED'; do sleep 240; done; "
        "echo merged")

# Ship step 4's CI watch: a background command that prints once, when no check is pending.
CI_POLL = ("while gh pr checks 5 --json bucket --jq '.[].bucket' | grep -qx pending; do sleep 60; done; "
           "gh pr checks 5")

# Every gh call the skills and scripts make, with their placeholders filled: each must pass.
SKILL_CALLS = [
    "gh pr view 5 --repo o/r --json state,mergedAt",
    "gh pr view 5 --repo o/r --json state --jq .state",
    "gh pr view 5 --comments",
    "gh pr list --json number,title",
    "gh pr list --head loop/001-export --state all --json number,state,isCrossRepository",
    "gh pr list --repo o/r --head project/demo --state all --json number,state",
    "gh issue list --json number,title",
    "gh issue view 7 --json title,body",
    "gh api repos/o/r/pulls/5",
    "gh api repos/o/r/pulls/5/comments --jq length",
    "gh api repos/o/r/issues/5/comments?since=2026-01-01T00:00:00Z",
    "gh api -X GET repos/o/r/issues -f state=open",
    "gh api user --jq .login",
    'gh api "repos/o/r" --jq .full_name',
    "timeout 1800 gh pr checks --watch",
    "gh pr checks 5",
    "gh pr checks 5 --json bucket --jq '.[].bucket'",
    CI_POLL,
    "gh run rerun --failed",
    "gh run view 9 --log-failed",
    "gh run list --branch loop/001-export",
    "gh pr edit 5 --body-file body.md",
    "gh pr edit 5 --body 'new body'",
    "gh pr edit 5 --title 'a title'",
    "gh pr edit 5 --title t --body b",
    "gh pr edit 5 --body=-x",
    "gh pr edit --body-file body.md",
    "gh pr edit 5 -R o/r --body-file body.md",
    "gh pr edit 5 -t t -b b -F body.md",
    "gh api -X PATCH repos/o/r/pulls/5 -f title=t -f body=b",  # RUN2-B: ship's update of title and body
    "gh api -X PATCH repos/o/r/pulls/5 -f body=b",
    "gh api -X PATCH repos/o/r/pulls/5 -f title=t",
    "gh api --method PATCH repos/o/r/pulls/5 --field title=t --raw-field body=b",
    "gh api -XPATCH repos/o/r/pulls/5 -ftitle=t -fbody=b",
    "gh api repos/o/r/pulls/5 -X PATCH -f title=t -f body=b",
    "gh pr create --title t --body b",
    "gh pr create --title t --body-file b.md",
    "gh repo create demo --template o/t --private --clone",
    "gh auth status",
    POLL,
]

# Refused: each with the word its message must carry, so the message names what to do.
REFUSED = [
    "gh pr review 5 --comment --body hi",
    "gh pr review 5 -c -b hi",
    "gh pr review 5 --request-changes --body no",
    "gh pr review 5 -r -b no",
    "gh pr review 5 --approve",
    "gh pr review 5",
    "gh pr close 5",
    "gh pr close 5 --comment bye --delete-branch",
    "gh pr reopen 5",
    "gh pr comment 5 --body hi",
    "gh pr comment 5 -F body.md",
    "gh -R o/r pr comment 5 -b hi",
    "gh pr --repo o/r comment 5 -b hi",
    "gh issue comment 7 --body hi",
    "gh pr edit 5 --base main",
    "gh pr edit 5 -B main",
    "gh pr edit 5 --base=main --title t",
    "gh pr edit 5 --add-reviewer someone",
    "gh pr edit 5 --add-label bug",
    "gh pr edit 5 --body b --add-assignee @me",
    "gh pr edit 5 --milestone 1",
    "gh pr edit 5 --remove-reviewer x",
    "gh api -X POST repos/o/r/issues/5/comments -f body=hi",
    "gh api repos/o/r/issues/5/comments -f body=hi",
    "gh api --method POST repos/o/r/issues/5/comments -F body=@b.md",
    "gh api --method=POST repos/o/r/pulls/5/comments -f body=hi",
    "gh api -XPOST repos/o/r/issues/5/comments --input b.json",
    "gh api repos/o/r/pulls/5/comments/9/replies -f body=hi",
    "gh api -X PATCH repos/o/r/pulls/5 -f state=closed",
    "gh api -X PATCH repos/o/r/pulls/5 -f body=x -f state=closed",  # RUN2-B: title and body only
    "gh api -X PATCH repos/o/r/pulls/5 -f title=t -f base=main",
    "gh api -X PATCH repos/o/r/pulls/5 -f body=x -f draft=false",
    "gh api -X PATCH repos/o/r/pulls/5 -f body[]=x",
    "gh api -X PATCH repos/o/r/pulls/5",
    "gh api -X PATCH 'repos/o/r/pulls/5?state=closed' -f body=x",
    "gh api -X PATCH repos/o/r/pulls/5/comments -f body=x",
    "gh api -X PATCH repos/o/r/issues/5 -f body=x",
    "gh api -X POST repos/o/r/pulls/5 -f body=x",
    "gh api -X DELETE repos/o/r/pulls/5 -f body=x",
    "gh api -X DELETE repos/o/r/pulls/comments/9",
    "gh api -X DELETE repos/o/r/issues/comments/9",
    "gh api -X PATCH repos/o/r/issues/comments/9 -f body=x",
    "gh api -X PATCH repos/o/r/issues/5 -f state=closed",
    "gh api -X POST repos/o/r/pulls/5/requested_reviewers -f reviewers[]=x",
    "gh api -X POST repos/o/r/pulls/5/reviews -f event=COMMENT",
    "gh api -X POST repos/o/r/merges -f base=main -f head=x",
    "gh api -X POST repos/o/r/git/refs -f ref=refs/heads/x -f sha=abc",
    "gh api -X DELETE repos/o/r/git/refs/heads/x",
    "gh api -X PATCH repos/o/r/git/refs/heads/x -f sha=abc",
    "gh api -X PUT repos/o/r/pulls/5/update-branch",
    "gh api -X DELETE https://api.github.com/repos/o/r/issues/5/comments/9",
    "gh api graphql -f query='mutation { addComment(input: {subjectId: \"x\", body: \"b\"}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { closePullRequest(input: {pullRequestId: \"x\"}) { clientMutationId } }'",
]
# EL-GATE3: the rest of the pull request, issue, label and milestone writes. No skill or script of the loop makes any
# of them (grepped: plugins/, tools/, .github/), so no form is kept; each is refused in every spelling listed.
REFUSED_GATE3 = [
    "gh pr ready 5",
    "gh pr ready 5 --undo",
    "gh pr ready",
    "gh -R o/r pr ready 5",
    "gh pr --repo o/r ready 5",
    "gh pr lock 5",
    "gh pr lock 5 --reason resolved",
    "gh pr unlock 5",
    "gh pr update-branch 5",
    "gh pr update-branch 5 --rebase",
    "gh pr update-branch",
    "gh issue close 7",
    "gh issue close 7 --reason completed --comment done",
    "gh issue reopen 7",
    "gh issue edit 7 --title t",
    "gh issue edit 7 --add-label bug",
    "gh issue delete 7 --yes",
    "gh issue lock 7",
    "gh issue unlock 7",
    "gh issue transfer 7 o/other",
    "gh issue pin 7",
    "gh issue unpin 7",
    "gh issue create --title t --body b",
    "gh issue create -t t -F body.md",
    "gh -R o/r issue create -t t",
    "gh issue --repo o/r close 7",
    "gh api -X POST repos/o/r/issues -f title=t",
    "gh api repos/o/r/issues -f title=t",
    "gh api -X PATCH repos/o/r/issues/7 -f title=t",
    "gh api -X PUT repos/o/r/issues/7/lock -f lock_reason=resolved",
    "gh api -X DELETE repos/o/r/issues/7/lock",
    "gh api -X POST repos/o/r/issues/7/labels -f labels[]=bug",
    "gh api -X PUT repos/o/r/issues/7/labels -f labels[]=bug",
    "gh api -X DELETE repos/o/r/issues/7/labels/bug",
    "gh api -X POST repos/o/r/labels -f name=bug",
    "gh api -X PATCH repos/o/r/labels/bug -f color=ffffff",
    "gh api -X DELETE repos/o/r/labels/bug",
    "gh api -X POST repos/o/r/milestones -f title=m",
    "gh api -X PATCH repos/o/r/milestones/1 -f state=closed",
    "gh api -X DELETE repos/o/r/milestones/1",
    "gh api -X POST repos/o/r/issues/7/assignees -f assignees[]=x",
    "gh api -X POST repos/o/r/issues/7/sub_issues -f sub_issue_id=1",
    "gh api -X PUT repos/o/r/pulls/5/update-branch",
    "gh api graphql -f query='mutation { markPullRequestReadyForReview(input: {pullRequestId: \"x\"}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { updatePullRequestBranch(input: {pullRequestId: \"x\"}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { lockLockable(input: {lockableId: \"x\"}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { unlockLockable(input: {lockableId: \"x\"}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { createIssue(input: {repositoryId: \"x\", title: \"t\"}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { updateIssue(input: {id: \"x\", title: \"t\"}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { pinIssue(input: {issueId: \"x\"}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { unpinIssue(input: {issueId: \"x\"}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { addLabelsToLabelable(input: {labelableId: \"x\", labelIds: [\"y\"]}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { removeLabelsFromLabelable(input: {labelableId: \"x\", labelIds: [\"y\"]}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { createLabel(input: {repositoryId: \"x\", name: \"n\", color: \"fff\"}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { updateLabel(input: {id: \"x\", name: \"n\"}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { deleteLabel(input: {id: \"x\"}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { createMilestone(input: {repositoryId: \"x\", title: \"t\"}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { updateMilestone(input: {id: \"x\", title: \"t\"}) { clientMutationId } }'",
    "gh api graphql -f query='mutation { deleteMilestone(input: {id: \"x\"}) { clientMutationId } }'",
]
# Reads of the same things, and the loop's own writes next to them, that stay allowed.
PASSES_GATE3 = [
    "gh issue list --state all --json number,title",
    "gh issue view 7 --comments",
    "gh api repos/o/r/issues/7",
    "gh api repos/o/r/issues/7/labels",
    "gh api repos/o/r/labels --jq '.[].name'",
    "gh api repos/o/r/milestones",
    "gh api -X GET repos/o/r/milestones -f state=open",
    "gh api graphql -f query='query { viewer { login } }'",
    "gh pr view 5 --json isDraft,reviewDecision",
    "gh pr checks 5",
    "gh pr create --draft --title t --body b",
]


class Hooked(RepoCase):
    """A repository on a loop branch, and a plain folder, with the gate run as the hook runs it."""

    def setUp(self):
        """Branch from main for spec 001, with a specs repo outside the production repo and a stand-in gh."""
        super().setUp()
        self.git("checkout", "-q", "-b", "loop/001-export")
        self.specs, _ = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": home.name}
        fake_gh(self, self.env)
        plain = tempfile.TemporaryDirectory()
        self.addCleanup(plain.cleanup)
        self.plain = os.path.realpath(plain.name)

    def reason(self, tool, given, cwd=None):
        """Send a pre-tool event and return the refusal text, or "" when the gate says nothing."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": given, "cwd": cwd or self.repo}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else ""

    def shell(self, command, tool="Bash", cwd=None):
        """Return the refusal text for a shell command sent as this tool."""
        given = {"command": command}
        if tool == "Monitor":
            given.update(description="watch", timeout_ms=60000)
        return self.reason(tool, given, cwd)


class MonitorIsJudged(Hooked):
    """The Monitor tool runs a shell command, so the gate reads it as it reads a Bash command."""

    def test_a_refused_command_is_refused_through_monitor_exactly_as_through_bash(self):
        for command in ("git push --force origin loop/001-export", "git push origin main", "git commit --no-verify -m x",
                        "gh pr review 5 --approve", "gh pr comment 5 --body hi"):
            with self.subTest(command=command):
                bash = self.shell(command)
                self.assertIn("Engineering loop: refused", bash)
                self.assertEqual(self.shell(command, "Monitor"), bash)

    def test_the_poll_loop_of_el_poll_still_passes_through_monitor_and_bash(self):
        self.assertEqual(self.shell(POLL, "Monitor"), "")
        self.assertEqual(self.shell(POLL, "Bash"), "")

    def test_the_ci_watch_of_ship_step_4_passes_through_monitor_and_bash(self):
        self.assertEqual(self.shell(CI_POLL, "Monitor"), "")
        self.assertEqual(self.shell(CI_POLL, "Bash"), "")

    def test_a_read_only_loop_with_a_refused_command_inside_is_refused_through_monitor(self):
        looped = "while true; do gh pr comment 5 --body still-waiting; sleep 60; done"
        self.assertIn("gh pr comment", self.shell(looped, "Monitor"))

    def test_a_monitor_that_opens_a_websocket_runs_no_shell_and_passes(self):
        given = {"ws": {"url": "wss://events.example.com/stream"}, "description": "events", "timeout_ms": 60000}
        self.assertEqual(self.reason("Monitor", given), "")

    def test_a_monitor_with_no_command_and_no_websocket_is_refused_unread(self):
        for given in ({"description": "x"}, {"command": 5}, {"ws": "wss://x", "description": "x"}):
            with self.subTest(given=given):
                self.assertIn("could not read the hook input", self.reason("Monitor", given))


class GhWrites(Hooked):
    """The gh writes no agent makes are refused where the loop works (not in a plain repo), through Bash and Monitor."""

    def test_every_refused_form_is_refused_with_what_to_do_instead(self):
        for command in REFUSED:
            with self.subTest(command=command):
                found = self.shell(command, cwd=self.repo)
                self.assertIn("Engineering loop: refused", found)
                self.assertRegex(found, r"[Oo]nly a person|A person|person")

    def test_a_plain_folder_with_no_link_record_passes_every_write_that_is_not_an_approval(self):
        """ES-6: the writes no agent makes are refused only where the loop works; elsewhere they pass silently."""
        for command in [c for c in REFUSED + REFUSED_GATE3 if "--approve" not in c and "/reviews" not in c]:
            with self.subTest(command=command):
                self.assertEqual(self.shell(command, cwd=self.plain), "")

    def test_a_plain_repo_with_a_pull_request_write_by_api_passes(self):
        """ES-6: the orchestrator's own session in a repo the loop never ran in posts to a pull request."""
        for command in ("gh api -X POST repos/o/r/pulls/5/comments -f body=hi",
                        "gh api -X POST repos/o/r/issues/5/comments -f body=hi",
                        "gh pr comment 5 --body hi", "gh issue create --title t --body b",
                        "gh api graphql -f query='mutation { addComment(input: {subjectId: \"x\"}) { id } }'"):
            with self.subTest(command=command):
                self.assertEqual(self.shell(command, cwd=self.plain), "")
                self.assertIn("Engineering loop: refused", self.shell(command, cwd=self.repo))

    def test_an_approval_is_refused_in_a_plain_folder_too(self):
        self.assertIn("no agent approves a pull request", self.shell("gh pr review 5 --approve", cwd=self.plain))

    def test_el_gate3_refuses_the_rest_of_the_pull_request_and_issue_writes_and_says_what_to_do(self):
        for command in REFUSED_GATE3:
            with self.subTest(command=command):
                found = self.shell(command, cwd=self.repo)
                self.assertIn("Engineering loop: refused", found)
                self.assertRegex(found, r"[Pp]erson|your report|your own checkout")

    def test_el_gate3_refusals_are_the_same_through_monitor(self):
        for command in REFUSED_GATE3:
            with self.subTest(command=command):
                self.assertEqual(self.shell(command, "Monitor"), self.shell(command))

    def test_el_gate3_reads_and_the_loops_own_calls_still_pass(self):
        for command in PASSES_GATE3 + SKILL_CALLS:
            with self.subTest(command=command):
                self.assertEqual(self.shell(command, cwd=self.plain), "")

    def test_every_refused_form_is_refused_through_monitor_the_same(self):
        for command in REFUSED:
            with self.subTest(command=command):
                self.assertEqual(self.shell(command, "Monitor"), self.shell(command))

    def test_every_call_the_skills_make_still_passes(self):
        for command in SKILL_CALLS:
            for tool in ("Bash", "Monitor"):
                with self.subTest(command=command, tool=tool):
                    self.assertEqual(self.shell(command, tool, cwd=self.plain), "")

    def test_the_skills_calls_that_the_loop_judges_on_a_loop_branch_get_none_of_the_write_refusals(self):
        for command in SKILL_CALLS:
            with self.subTest(command=command):
                self.assertNotIn("no agent", self.shell(command))

    def test_run2_b_a_title_and_body_patch_passes_and_any_other_field_or_body_source_is_refused(self):
        """RUN2-B: the PATCH of a pull request passes for title and body, as gh pr edit does, and for nothing else."""
        with open(os.path.join(self.repo, "body.md"), "w", encoding="utf-8") as handle:
            handle.write("a body\n")
        with open(os.path.join(self.repo, "change.json"), "w", encoding="utf-8") as handle:
            handle.write('{"state": "closed"}\n')
        for command in ("gh api -X PATCH repos/o/r/pulls/5 -F body=@body.md -f title=t",
                        "gh api -X PATCH repos/o/r/pulls/5 -F body=@body.md"):
            with self.subTest(command=command):
                self.assertEqual(self.shell(command, cwd=self.repo), "")
        for command in ("gh api -X PATCH repos/o/r/pulls/5 --input change.json",
                        "gh api -X PATCH repos/o/r/pulls/5 -F body=@body.md --input change.json",
                        "gh api -X PATCH repos/o/r/pulls/5 --input -",
                        "gh api -X PATCH repos/o/r/pulls/5 -F body=@missing.md"):
            with self.subTest(command=command):
                self.assertIn("Engineering loop: refused", self.shell(command, cwd=self.repo))

    def test_an_approval_keeps_its_own_message(self):
        self.assertIn("no agent approves a pull request", self.shell("gh pr review 5 --approve"))

    def test_opening_a_pull_request_by_api_and_the_merge_rule_are_left_to_their_own_rules(self):
        found = self.shell("gh api -X POST repos/o/r/pulls -f head=loop/001-export -f base=main -f title=t")
        self.assertNotIn("no agent writes pull requests, issues", found)

    def test_a_pr_view_with_comments_and_an_api_read_of_comments_are_reads(self):
        for command in ("gh pr view 5 --comments", "gh api repos/o/r/issues/5/comments", "gh api -X GET repos/o/r/pulls/5"):
            with self.subTest(command=command):
                self.assertEqual(self.shell(command, cwd=self.plain), "")


class EveryGhCallInTheSkills(unittest.TestCase):
    """A gh call a skill or rule file names must be one this file lists as passing or as refused."""

    CALL = re.compile(r"\bgh (pr|issue|api|run|repo|auth)\b(?: (?:-\S+ \S+ )*([a-z-]+))?")

    def test_each_gh_subcommand_in_the_skills_is_listed_here(self):
        listed = {tuple(re.findall(r"^gh (?:-\S+ \S+ )*(\w+)(?: (?:-\S+ \S+ )*([a-z-]+))?", command)[0])
                  for command in SKILL_CALLS if command.startswith("gh ")}
        listed = {(word, kind if word in ("pr", "issue", "run", "repo") else "") for word, kind in listed}
        found = set()
        for folder, _, names in os.walk(os.path.join(PLUGIN, "skills")):
            for name in names:
                if not name.endswith(".md") or name == "gate-layers.md":
                    continue
                with open(os.path.join(folder, name), encoding="utf-8") as handle:
                    for word, kind in self.CALL.findall(handle.read()):
                        found.add((word, kind if word in ("pr", "issue", "run", "repo") else ""))
        missing = sorted(found - listed - {("pr", ""), ("issue", ""), ("run", ""), ("repo", "")})
        self.assertEqual(missing, [], "a skill names a gh call this test does not list; add it to SKILL_CALLS")


if __name__ == "__main__":
    unittest.main()
