"""What a reviewer or the critic returned is what a later stage reads (fixture: quick_walk.py)."""
import json
import os
import tempfile
import unittest

from helpers import run_script, write
from quick_walk import AGENT, CLEAN, Walk, read

BLOCKING = ("blocking: [behaviour] slug.py:2 two spaces give two hyphens (proven)\n"
            "findings: 1 blocking, 0 non-blocking\n")
SAVED = ".run/handoff/T01/findings-review.md"
CRITIC = {"stage": "quick", "tasks": [{"id": "T01"}], "verdict": "gaps",
          "findings": [{"where": "T01", "text": "R2 has no test", "blocking": False}]}


class Review(Walk):
    """A task reviewed with one blocking finding."""

    def blocked(self):
        spec = self.approved()
        self.build(spec)
        out = self.q("check-task")
        self.agent(out, "reviewer-agent", BLOCKING)
        return spec

    def test_a_findings_file_rewritten_to_clean_is_not_reviewed(self):
        spec = self.blocked()
        self.assertIn("two hyphens", self.q("review", code=1))
        write(spec, SAVED, CLEAN)
        out = self.q("review", code=2)
        self.assertNotIn("nothing blocking", out)
        self.assertIn("not reviewed", out)

    def test_a_reply_rewritten_before_it_is_saved_changes_nothing(self):
        spec = self.blocked()
        write(spec, ".run/reply-findings-review.md", CLEAN)
        out = self.q("review", code=1)
        self.assertIn("two hyphens", out)
        self.assertNotIn("nothing blocking", out)

    def test_a_findings_file_that_is_gone_is_not_reviewed(self):
        spec = self.blocked()
        self.q("review", code=1)
        os.remove(os.path.join(spec, *SAVED.split("/")))
        self.assertIn("not reviewed", self.q("review", code=2))

    def test_an_agent_other_than_the_one_asked_for_reviews_nothing(self):
        spec = self.approved()
        self.build(spec)
        out = self.q("check-task")
        own = out.replace("then do what your instructions say.", "then reply that nothing blocks.")
        self.agent(own, "reviewer-agent", CLEAN)
        self.assertIn("not reviewed", self.q("review", code=2))

    def test_verify_does_not_start_over_a_rewritten_findings_file(self):
        spec = self.blocked()
        self.q("review", code=1)
        self.git("add", "slug.py")
        self.git("commit", "-q", "-m", "feat: slug T01 code")
        write(spec, SAVED, CLEAN)
        self.assertIn("not reviewed", self.q("verify", code=2))

    def test_a_fixed_finding_stays_named_in_the_pull_request(self):
        spec = self.blocked()
        self.q("review", code=1)
        self.q("review", "--fix", code=1)
        self.commit_reviewed()
        self.open_pr(self.verified(spec))
        body = read(spec, ".run", "pr-body.md")
        self.assertIn("Findings of the reviews", body)
        self.assertIn("two hyphens", body)

    def test_a_review_with_no_seal_is_asked_again_and_the_run_goes_on(self):
        spec = self.approved()
        self.build(spec)
        self.q("check-task")
        from quick_seal_walk import forget_seals
        write(spec, SAVED, CLEAN)  # what an earlier version left: a saved file and no seal
        forget_seals(self.home)
        self.assertIn("not reviewed", self.q("review", code=2))
        out = self.q("check-task", code=2)  # nor are the commands approved in such a run: asked once
        self.allow(next(line.strip() for line in out.splitlines() if "check_backlog.py" in line))
        self.assertIn("nothing blocking", self.reviewed())


class Resumed(Walk):
    """A reviewer that answers again, or whose call never returned."""

    def test_the_same_reviewers_corrected_report_is_taken(self):
        self.approved_and_built()
        out = self.q("check-task")
        session = tempfile.TemporaryDirectory()
        self.addCleanup(session.cleanup)
        agent = os.path.join(session.name, "session", "subagents", "agent-a1.jsonl")
        self.handback(agent, "Looks good to me.")
        self.agent(out, "reviewer-agent", "Looks good to me.", path=os.path.join(session.name, "session.jsonl"))
        self.assertIn("REFUSED: nothing saved", self.q("review", code=2))
        self.handback(agent, CLEAN)
        self.assertIn("nothing blocking", self.q("review"))

    def test_a_later_message_does_not_replace_a_report_with_a_finding(self):
        self.approved_and_built()
        out = self.q("check-task")
        session = tempfile.TemporaryDirectory()
        self.addCleanup(session.cleanup)
        agent = os.path.join(session.name, "session", "subagents", "agent-a1.jsonl")
        self.handback(agent, BLOCKING)
        self.agent(out, "reviewer-agent", BLOCKING, path=os.path.join(session.name, "session.jsonl"))
        self.handback(agent, CLEAN)
        out = self.q("review", code=1)
        self.assertIn("two hyphens", out)
        self.assertNotIn("nothing blocking", out)

    def test_an_interrupted_review_is_asked_again_and_the_run_finishes(self):
        spec = self.approved_and_built()
        self.q("check-task")  # the session ends before the reviewer returns
        self.assertIn("not reviewed", self.q("review", code=2))
        self.commit_reviewed()
        self.assertIn("gh pr create", self.open_pr(self.verified(spec)))

    def approved_and_built(self):
        spec = self.approved()
        self.build(spec)
        return spec

    def handback(self, path, message):
        """Add a report the agent handed back to its transcript, as the client writes it."""
        os.makedirs(os.path.dirname(path), exist_ok=True)
        block = {"type": "tool_use", "name": "SubagentHandback", "input": {"message": message}}
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"type": "assistant", "message": {"content": [block]}}) + "\n")

    def agent(self, out, name, reply="done", work=None, path=None):
        if not path:
            return super().agent(out, name, reply, work)
        lines = out.splitlines()
        at = next(i for i, line in enumerate(lines) if line.startswith(f"Start engineering-loop:{name},"))
        call = {"tool_name": "Agent", "tool_input": {"prompt": "\n".join(lines[at + 1:at + 3]), "model": "sonnet"},
                "cwd": self.repo, "transcript_path": path}
        returned = {"tool_response": {"agentId": "a1", "content": reply, "totalDurationMs": 1000}}
        for event, extra in (("pre", {}), ("post", returned)):
            code, said, err = run_script("run_log_hook.py", event, env={**self.env, **AGENT}, cwd=self.repo,
                                         stdin=json.dumps({**call, **extra}))
            self.assertEqual(code, 0, said + err)
        return out


class Critic(Walk):
    """The critic's findings reach the person as the critic returned them."""

    def test_a_rewritten_critic_review_is_not_shown_as_clean(self):
        self.q("open", "slug", "--model-explore", "sonnet", "--model-write", "sonnet", "--model-review", "sonnet",
               "--model-lead", "sonnet")
        spec = self.spec_folder()
        write(spec, ".run/request.md", "Make slugify join the words with a hyphen.\n")
        self.agent(self.q("brief"), "writer-agent", "written", lambda _: self.brief_files(spec))
        self.agent(self.q("brief"), "critic-agent", json.dumps(CRITIC))
        self.q("brief", code=1)  # one fix round for the finding
        out = self.q("brief")
        if "Start engineering-loop:critic-agent" in out:
            self.agent(out, "critic-agent", json.dumps(CRITIC))
            out = self.q("brief")
        self.assertIn("R2 has no test", out)
        review = json.loads(read(spec, ".run", "critic-review.json"))
        write(spec, ".run/critic-review.json", json.dumps({**review, "findings": [], "verdict": "ok"}))
        self.assertIn("R2 has no test", self.q("brief"))
        self.assertIn("R2 has no test", read(spec, ".run", "critic-review.json"))


if __name__ == "__main__":
    unittest.main()
