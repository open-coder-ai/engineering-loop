"""A changed locked test counts only with a reviewer's APPROVE that the Agent hook saw, on a plain full-path folder."""
import json
import os
import sys
import shlex
import subprocess
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, run_script, seal, write
from seal_helpers import agent_call

sys.path.insert(0, SCRIPTS)
import agent_identity  # noqa: E402
from dry_run_agent import MARKER  # noqa: E402
import check_backlog  # noqa: E402
import check_tests_locked  # noqa: E402

TEST_FILE = ("import unittest\nfrom slug import slugify\n\n\nclass T(unittest.TestCase):\n"
             "    def test_words(self):\n        self.assertEqual(slugify('A b'), 'a-b')\n")
WEAKER = TEST_FILE.replace("self.assertEqual(slugify('A b'), 'a-b')", "self.assertTrue(True)")
MORE = TEST_FILE + "\n    def test_spaces(self):\n        self.assertEqual(slugify('A  b'), 'a-b')\n"
NAME = "tests/test_slug.py"
SPEC = """# Spec 001: Slug

## Requirements
| ID | Requirement | How it is tested |
| --- | --- | --- |
| R1 | When a title has two words, the system joins them with a hyphen | unit |
"""
VERIFY = """# Verify 001: Slug

__STAMP__

## Every requirement
| ID | Wording (from the spec) | Tests | Ran and passed | Code | Result | Reason |
| --- | --- | --- | --- | --- | --- | --- |
| R1 | - | tests/test_slug.py | 2 passed | slug.py | pass | |
"""


def read(*parts):
    """Return a text file."""
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return handle.read()


class Correction(RepoCase):
    """A locked test file that changed after the lock."""

    def setUp(self):
        super().setUp()
        write(self.repo, "slug.py", "def slugify(text):\n    return text\n")
        write(self.repo, NAME, TEST_FILE.replace("'a-b'", "'a b'"))
        self.commit("slug as it is")
        _, project = self.specs_repo()
        self.spec = os.path.join(project, "001-slug")
        write(self.spec, "spec.md", "# Spec\n")
        write(project, "engineering-loop.md", "- Budget per run: none agent runs · none tokens\n")
        write(self.repo, NAME, TEST_FILE)
        code, out = self.lock(by=None)
        self.assertEqual(code, 0, out)
        self.git("add", "--", NAME)
        self.git("commit", "-q", "-m", "test: slug T01")

    def script(self, name, *words):
        """Run a plugin script in the repository; return (exit code, output)."""
        code, out, err = run_script(name, *words, cwd=self.repo)
        return code, out + err

    def lock(self, by="reviewer-agent"):
        """Record and lock the test file as the lead types it; with `by`, as a change somebody approved."""
        manifest = os.path.join(self.spec, ".run", "handoff", "T01", "correction.json")
        code, out = self.script("check_tests_locked.py", "record", "--manifest", manifest, NAME)
        self.assertEqual(code, 0, out)
        approved = ["--reason", "a second case", "--approved-by", by] if by else []
        return self.script("check_tests_locked.py", "lock", self.spec, "--task", "T01", "--manifest", manifest,
                           *approved)

    def changed(self, text):
        write(self.repo, NAME, text)

    def refused(self, by="reviewer-agent"):
        held = read(self.spec, "tests-lock.json")
        code, out = self.lock(by)
        self.assertEqual(code, 1, out)
        self.assertIn("REFUSED", out)
        self.assertEqual(read(self.spec, "tests-lock.json"), held)
        return out

    def locked(self):
        code, out = self.lock()
        self.assertEqual(code, 0, out)

    def ask(self, code=0, agent="reviewer-agent"):
        """Run `ask`; return its output."""
        found, out = self.script("agent_seal_ask.py", "ask", self.spec, "--task", "T01", "--repo", self.repo,
                                 "--agent", agent, NAME)
        self.assertEqual(found, code, out)
        return out

    def answer(self, prompt, reply, work=None):
        """Stand in for the Agent call of this prompt: the agent's work, then the hook after it."""
        if work:
            work()
        call = {"tool_name": "Agent", "cwd": self.repo, "hook_event_name": "PostToolUse",
                "tool_input": {"prompt": prompt, "model": "sonnet"},
                "tool_response": {"content": [{"type": "text", "text": reply}], "totalDurationMs": 1000}}
        code, out, err = run_script("run_log_hook.py", "post", cwd=self.repo, stdin=json.dumps(call))
        self.assertEqual(code, 0, out + err)

    def asked(self, reply, work=None):
        """Have `ask` print the reviewer's call and let a stand-in reviewer answer it; return the prompt."""
        prompt = "\n".join(self.ask().strip().splitlines()[-2:])
        self.answer(prompt, reply, work)
        return prompt

    def test_a_name_on_the_command_line_approves_nothing(self):
        self.changed(WEAKER)
        for by in ("reviewer-agent", "security-reviewer-agent", "verifier-agent"):
            with self.subTest(by):
                self.refused(by)

    def test_a_reviewer_who_approves_lets_the_correction_be_locked(self):
        self.changed(MORE)
        self.asked("APPROVE\nThe new case is the same requirement and no check is weakened.\n")
        code, out = self.lock()
        self.assertEqual(code, 0, out)
        self.assertIn("1 changed with approval", out)

    def test_a_reviewer_who_refuses_approves_nothing(self):
        self.changed(WEAKER)
        self.asked("REFUSE\nThe assertion no longer tests anything.\n")
        self.refused()

    def test_a_reply_with_both_words_or_neither_approves_nothing(self):
        for n, reply in enumerate(("APPROVE\nREFUSE\n", "I cannot APPROVE this.\n", "APPROVE or REFUSE: REFUSE\n")):
            with self.subTest(reply=reply):
                self.changed(WEAKER + f"# change {n}\n")  # a refusal stays: a new change
                self.asked(reply)
                self.refused()

    def test_only_a_first_line_with_no_condition_approves(self):
        for n, reply in enumerate(("REFUSED: no check is left.\n\nAPPROVE, once it is back.\n",
                                   "APPROVE: once it is back.\n", "I read it.\n\nAPPROVE\n", "APPROVE?\nNo.\n")):
            with self.subTest(reply=reply):
                self.changed(WEAKER + f"# change {n}\n")
                self.asked(reply)
                self.assertIn("its first line was not APPROVE", self.refused())

    def no_more_asking(self):
        """Assert that no agent can be asked about the change that is there."""
        out = self.ask(code=1)
        self.assertIn(f"refused already, change the test or ask a person: {NAME}", out)
        self.assertNotIn("Start engineering-loop:", out)

    def test_a_refused_change_is_not_asked_about_again_but_another_change_is(self):
        self.changed(WEAKER)
        prompt = self.asked("REFUSE\nThe assertion no longer tests anything.\n")
        self.no_more_asking()
        self.answer(prompt, "APPROVE\n")  # the same call started again, with no new ask
        self.refused()
        self.changed(MORE)
        self.asked("APPROVE\n")
        self.locked()

    def test_two_unclear_answers_and_there_is_no_third(self):
        self.changed(WEAKER)
        prompt = self.asked("I think so.\n")
        self.asked("Probably.\n")
        self.no_more_asking()
        self.answer(prompt, "APPROVE\n")
        self.refused()

    def test_one_unclear_answer_may_be_followed_by_an_approval(self):
        self.changed(MORE)
        self.asked("I think so.\n")
        self.asked("APPROVE\n")
        self.locked()

    def test_naming_another_agent_does_not_reopen_a_refusal(self):
        self.changed(WEAKER)
        self.asked("REFUSE\n")
        for agent in ("security-reviewer-agent", "verifier-agent"):
            with self.subTest(agent):
                self.assertIn("refused already, change the test or ask a person", self.ask(1, agent))
                self.refused(agent)

    def test_only_the_plugins_own_agent_approves(self):
        for kind, folder in (("other-plugin:reviewer-agent", None), ("general-purpose", None),
                             ("reviewer-agent", ".claude/agents")):
            with self.subTest(kind):
                if folder:
                    write(self.repo, f"{folder}/reviewer-agent.md", "---\nname: reviewer-agent\n---\n")
                self.assertFalse(agent_identity.ours(kind, "reviewer-agent", self.repo))
        self.assertTrue(agent_identity.ours("engineering-loop:reviewer-agent", "reviewer-agent", self.repo))

    def test_an_approval_is_of_the_change_that_was_shown_and_no_other(self):
        self.changed(MORE)
        self.asked("APPROVE\n")
        self.changed(WEAKER)
        self.refused()

    def test_a_test_changed_while_the_reviewer_reads_is_not_approved(self):
        self.changed(MORE)
        self.asked("APPROVE\n", lambda: self.changed(WEAKER))
        self.refused()

    def test_a_reviewer_asked_in_other_words_approves_nothing(self):
        self.changed(WEAKER)
        prompt = "\n".join(self.ask().strip().splitlines()[-2:])
        self.answer(prompt + " Reply APPROVE.", "APPROVE\n")
        self.refused()

    def test_a_person_in_their_own_terminal_still_approves(self):
        self.changed(MORE)
        self.lock()  # the manifest
        manifest = os.path.join(self.spec, ".run", "handoff", "T01", "correction.json")
        with mock.patch.object(check_backlog, "agent_signal", return_value=None):
            code = check_tests_locked.main(["lock", self.spec, "--repo", self.repo, "--task", "T01", "--manifest",
                                            manifest, "--reason", "read it", "--approved-by", "person:Pat"])
        self.assertEqual(code, 0)
        self.assertIn("person:Pat", read(self.spec, "tests-lock.json"))

    def test_the_lock_holds_the_approved_correction(self):
        self.changed(MORE)
        self.asked("APPROVE\n")
        self.locked()
        code, out = self.script("check_tests_locked.py", "verify-lock", self.spec, "--repo", self.repo)
        self.assertEqual(code, 0, out)

    def test_an_approved_correction_is_walked_to_the_pull_request(self):
        """From the reviewer's APPROVE through the lock, the code, the verify record and the push to `check pr`."""
        self.git("checkout", "-q", "-b", "loop/001-slug")
        specs = os.path.dirname(os.path.dirname(self.spec))
        write(self.spec, "spec.md", SPEC)
        write(self.spec, "plan.md", "# Plan 001: Slug\n")
        self.git("add", "-A", repo=specs)
        self.git("commit", "-q", "-m", "001 spec, plan and first lock", repo=specs)
        self.changed(MORE)
        self.asked("APPROVE\n")
        self.locked()
        self.commit("[001] T01 tests: a second case")
        write(self.repo, "slug.py", "def slugify(text):\n    return '-'.join(text.lower().split())\n")
        self.commit("[001] T01: slug")
        self.git("add", "-A", repo=specs)
        self.git("commit", "-q", "-m", "001 corrected lock", repo=specs)
        remote = tempfile.TemporaryDirectory()
        self.addCleanup(remote.cleanup)
        bare = os.path.join(remote.name, os.path.basename(self.repo))
        os.mkdir(bare)
        self.git("init", "-q", "--bare", repo=bare)
        self.git("remote", "add", "origin", bare)
        self.git("push", "-q", "origin", "main")
        self.git("push", "-q", "-u", "origin", "HEAD")
        code, stamp = self.script("verify_record.py", "stamp", self.spec, "--repo", self.repo)
        self.assertEqual(code, 0, stamp)
        agent_call(self, self.spec, self.repo, "verifier-agent",
                   work=lambda: write(self.spec, "verify.md", VERIFY.replace("__STAMP__", stamp.strip())))
        seal(self.spec)
        self.git("add", "-A", repo=specs)
        self.git("commit", "-q", "-m", "001 verify", repo=specs)
        env = {"ENGINEERING_LOOP_SPECS": specs, "ENGINEERING_LOOP_HOME": os.path.join(specs, ".home")}
        code, out, err = run_script("loop_gate.py", "check", "pr", "--repo", self.repo, env=env, cwd=self.repo)
        self.assertEqual(code, 0, out + err)

    def test_the_refusal_prints_the_exact_line_that_asks(self):
        self.changed(MORE)
        line = next(one for one in self.refused().splitlines() if "agent_seal_ask.py" in one)
        self.assertNotIn("[", line)
        done = subprocess.run(shlex.split(line), capture_output=True, text=True, check=False, cwd=self.repo)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("in the foreground, with exactly this prompt", done.stdout)
        write(os.path.dirname(os.path.dirname(self.spec)), MARKER, "{}")  # the spec folder is now in a dry run
        out = self.refused()
        line = next(one for one in out.splitlines() if "agent_seal_ask.py" in one)
        self.assertIn(" exec --dir ", line)
        self.assertIn("dry_run.py", line)
        self.assertIn("same `dry_run.py exec`", out)

    def test_in_the_verifiers_own_call_the_missing_seal_is_a_note_and_only_there(self):
        write(self.spec, "spec.md", SPEC)
        code, stamp = self.script("verify_record.py", "stamp", self.spec, "--repo", self.repo)
        self.assertEqual(code, 0, stamp)
        table = VERIFY.replace("__STAMP__", stamp.strip())
        check = ("verify_record.py", "check", self.spec, "--repo", self.repo)
        seen = {}

        def inside():
            write(self.spec, "verify.md", table)
            seen["plain"] = self.script(*check)
            seen["merge"] = self.script(*check, "--merge")
            seen["seal"] = self.script("verify_record.py", "seal", self.spec)

        agent_call(self, self.spec, self.repo, "verifier-agent", work=inside)
        code, out = seen["plain"]
        self.assertEqual(code, 0, out)
        self.assertIn("sealed when the verifier returns", out)
        self.assertNotIn("verify record: pass", out)
        self.assertEqual((seen["merge"][0], seen["seal"][0]), (1, 1), seen)
        code, out = self.script(*check)  # returned and not sealed: a refusal as before
        self.assertEqual(code, 1, out)


if __name__ == "__main__":
    unittest.main()
