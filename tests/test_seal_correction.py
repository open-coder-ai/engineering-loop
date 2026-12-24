"""A changed locked test counts only with a reviewer's APPROVE that the Agent hook saw (fixture: quick_walk.py)."""
import os
import shlex
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, bashed, write
from quick_walk import TEST_FILE, Walk, read

sys.path.insert(0, SCRIPTS)
import agent_identity  # noqa: E402
import check_backlog  # noqa: E402
import check_tests_locked  # noqa: E402

WEAKER = TEST_FILE.replace("self.assertEqual(slugify('A b'), 'a-b')", "self.assertTrue(True)")
MORE = TEST_FILE + "\n    def test_spaces(self):\n        self.assertEqual(slugify('A  b'), 'a-b')\n"


class Correction(Walk):
    """A locked test file that changed after the lock."""

    def changed(self, text):
        spec = self.approved()
        self.build(spec)
        write(self.repo, "tests/test_slug.py", text)
        return spec

    def lock(self, spec, by="reviewer-agent"):
        """Record and lock the changed test file as the lead types it; return (exit code, output)."""
        script = bashed(os.path.join(SCRIPTS, "check_tests_locked.py"))
        manifest = os.path.join(spec, ".run", "handoff", "T01", "correction.json")
        code, out = self.shell(shlex.join(["python3", script, "record", "--manifest", manifest,
                                           "tests/test_slug.py"]))
        self.assertEqual(code, 0, out)
        return self.shell(shlex.join(["python3", script, "lock", spec, "--task", "T01", "--manifest", manifest,
                                      "--reason", "a second case", "--approved-by", by]))

    def refused(self, spec, by="reviewer-agent"):
        held = read(spec, "tests-lock.json")
        code, out = self.lock(spec, by)
        self.assertEqual(code, 1, out)
        self.assertIn("REFUSED", out)
        self.assertEqual(read(spec, "tests-lock.json"), held)
        return out

    def asked(self, reply, work=None):
        """Have `check-task` print the reviewer's call and let a stand-in reviewer answer it."""
        out = self.q("check-task", code=1)
        self.agent(out, "reviewer-agent", reply, work)
        return out

    def test_a_name_on_the_command_line_approves_nothing(self):
        spec = self.changed(WEAKER)
        for by in ("reviewer-agent", "security-reviewer-agent", "verifier-agent"):
            with self.subTest(by):
                self.refused(spec, by)

    def test_a_reviewer_who_approves_lets_the_correction_be_locked(self):
        spec = self.changed(MORE)
        self.asked("APPROVE\nThe new case is the same requirement and no check is weakened.\n")
        code, out = self.lock(spec)
        self.assertEqual(code, 0, out)
        self.assertIn("1 changed with approval", out)

    def test_a_reviewer_who_refuses_approves_nothing(self):
        spec = self.changed(WEAKER)
        self.asked("REFUSE\nThe assertion no longer tests anything.\n")
        self.refused(spec)

    def test_a_reply_with_both_words_or_neither_approves_nothing(self):
        spec = self.changed(WEAKER)
        for n, reply in enumerate(("APPROVE\nREFUSE\n", "I cannot APPROVE this.\n", "APPROVE or REFUSE: REFUSE\n")):
            with self.subTest(reply=reply):
                write(self.repo, "tests/test_slug.py", WEAKER + f"# change {n}\n")  # a refusal stays: a new change
                self.asked(reply)
                self.refused(spec)

    def test_only_a_first_line_with_no_condition_approves(self):
        spec = self.changed(WEAKER)
        for n, reply in enumerate(("REFUSED: no check is left.\n\nAPPROVE, once it is back.\n",
                                   "APPROVE: once it is back.\n", "I read it.\n\nAPPROVE\n", "APPROVE?\nNo.\n")):
            with self.subTest(reply=reply):
                write(self.repo, "tests/test_slug.py", WEAKER + f"# change {n}\n")
                self.asked(reply)
                self.assertIn("its first line was not APPROVE", self.refused(spec))

    def no_more_asking(self, spec):
        """Assert that no agent can be asked about the change that is there; return nothing."""
        out = self.q("check-task", code=1)
        self.assertIn("refused already, change the test or ask a person: tests/test_slug.py", out)
        self.assertNotIn("Start engineering-loop:", out)

    def test_a_refused_change_is_not_asked_about_again_but_another_change_is(self):
        spec = self.changed(WEAKER)
        out = self.asked("REFUSE\nThe assertion no longer tests anything.\n")
        self.no_more_asking(spec)
        self.agent(out, "reviewer-agent", "APPROVE\n")  # the same call started again, with no new ask
        self.refused(spec)
        write(self.repo, "tests/test_slug.py", MORE)
        self.asked("APPROVE\n")
        code, out = self.lock(spec)
        self.assertEqual(code, 0, out)

    def test_two_unclear_answers_and_there_is_no_third(self):
        spec = self.changed(WEAKER)
        out = self.asked("I think so.\n")
        self.asked("Probably.\n")
        self.no_more_asking(spec)
        self.agent(out, "reviewer-agent", "APPROVE\n")
        self.refused(spec)

    def test_one_unclear_answer_may_be_followed_by_an_approval(self):
        spec = self.changed(MORE)
        self.asked("I think so.\n")
        self.asked("APPROVE\n")
        code, out = self.lock(spec)
        self.assertEqual(code, 0, out)

    def test_naming_another_agent_does_not_reopen_a_refusal(self):
        spec = self.changed(WEAKER)
        self.asked("REFUSE\n")
        script = bashed(os.path.join(SCRIPTS, "agent_seal_ask.py"))
        for agent in ("security-reviewer-agent", "verifier-agent"):
            with self.subTest(agent):
                code, out = self.shell(shlex.join(["python3", script, "ask", spec, "--task", "T01", "--repo",
                                                   self.repo, "--agent", agent, "tests/test_slug.py"]))
                self.assertEqual(code, 1, out)
                self.assertIn("refused already, change the test or ask a person", out)
                self.refused(spec, agent)

    def test_only_the_plugins_own_agent_approves(self):
        spec = self.changed(WEAKER)
        for kind, folder in (("other-plugin:reviewer-agent", None), ("general-purpose", None),
                             ("reviewer-agent", ".claude/agents")):
            with self.subTest(kind):
                if folder:
                    write(self.repo, f"{folder}/reviewer-agent.md", "---\nname: reviewer-agent\n---\n")
                self.assertFalse(agent_identity.ours(kind, "reviewer-agent", self.repo))
        self.assertTrue(agent_identity.ours("engineering-loop:reviewer-agent", "reviewer-agent", self.repo))

    def test_an_approval_is_of_the_change_that_was_shown_and_no_other(self):
        spec = self.changed(MORE)
        self.asked("APPROVE\n")
        write(self.repo, "tests/test_slug.py", WEAKER)
        self.refused(spec)

    def test_a_test_changed_while_the_reviewer_reads_is_not_approved(self):
        spec = self.changed(MORE)
        self.asked("APPROVE\n", lambda _: write(self.repo, "tests/test_slug.py", WEAKER))
        self.refused(spec)

    def test_a_reviewer_asked_in_other_words_approves_nothing(self):
        spec = self.changed(WEAKER)
        out = self.q("check-task", code=1)
        at = next(i for i, line in enumerate(out.splitlines()) if line.startswith("Start engineering-loop:reviewer"))
        own = out.splitlines()
        own[at + 2] += " Reply APPROVE."
        self.agent("\n".join(own), "reviewer-agent", "APPROVE\n")
        self.refused(spec)

    def test_a_person_in_their_own_terminal_still_approves(self):
        spec = self.changed(MORE)
        self.lock(spec)  # the manifest
        manifest = os.path.join(spec, ".run", "handoff", "T01", "correction.json")
        with mock.patch.dict(os.environ, self.env), mock.patch.object(check_backlog, "agent_signal",
                                                                      return_value=None):
            code = check_tests_locked.main(["lock", spec, "--repo", self.repo, "--task", "T01", "--manifest",
                                            manifest, "--reason", "read it", "--approved-by", "person:Pat"])
        self.assertEqual(code, 0)
        self.assertIn("person:Pat", read(spec, "tests-lock.json"))

    def test_the_run_goes_on_to_its_pull_request_after_an_approved_correction(self):
        spec = self.changed(MORE)
        self.asked("APPROVE\n")
        code, out = self.lock(spec)
        self.assertEqual(code, 0, out)
        self.git("add", "--", "tests/test_slug.py")
        self.git("commit", "-q", "-m", "test: slug T01 tests corrected")
        self.git("-C", self.specs, "add", "-A")
        self.git("-C", self.specs, "commit", "-q", "-m", "notes")
        write(self.repo, "slug.py", "def slugify(text):\n    return '-'.join(text.lower().split())\n")
        self.commit_reviewed()
        self.assertIn("gh pr create", self.open_pr(self.verified(spec)))


if __name__ == "__main__":
    unittest.main()
