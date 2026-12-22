"""L5a: the quick path's approval record and security trigger record, and the gate rules that read them."""
import json
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, person_only, run_script, write
import test_gate_close_review as closing

sys.path.insert(0, SCRIPTS)
import person_step  # noqa: E402
import quick_seal  # noqa: E402
import test_loop_gate as base  # noqa: E402

AGENT = {"CLAUDE" + "CODE": "1"}
PERSON = {"CLAUDE" + "CODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}
AUTH = "src/auth_user.py"
SESSION = "s-1"
BRIEF = """# Plan 001: Export

## Tasks
### T01: export
- Sizing: files [3: src/export.py, tests/test_export.py, src/auth_user.py] · module [src] · public interface [no] \
· data or migration [no] · config or CI [no] → [small]
"""


class QuickCase(closing.CloseReviewGate):
    """A standalone run on the quick path: a critic review sealed to its spec and plan, in a gate-ready repo."""

    for _name in [name for name in dir(closing.CloseReviewGate) if name.startswith("test_")]:  # not this class's tests
        locals()[_name] = None
    del _name

    def spec_and_plan(self):
        """The base spec, and a plan with one task that declares the files these tests change; the red run recorded."""
        write(self.spec, "spec.md", base.SPEC)
        write(self.spec, "plan.md", BRIEF)
        write(self.spec, ".run/progress.md", "progress\n")
        self.record("001 spec and plan")
        code, out, err = run_script("collect_run_summary.py", "record", self.spec, "red", "--task", "T01",
                                    "--test", "tests/test_export.py::test_export", "--output", "FAIL: test_export AssertionError")
        self.assertEqual(code, 0, out + err)

    def seal(self):
        """Write the critic's review the way the agent returns it, and seal it to the current spec and plan."""
        write(self.spec, ".run/critic-review.json",
              json.dumps({"stage": "quick", "tasks": [{"id": "T01"}], "findings": [], "verdict": "ok"}))
        code, out, err = run_script("check_coverage.py", self.spec, "--seal-critic")
        self.assertEqual(code, 0, out + err)

    def quick(self, *args):
        """Run quick_record.py; return (exit code, stdout and stderr)."""
        code, out, err = run_script("quick_record.py", *args, env=self.env)
        return code, out + err

    def approve(self, env=None, by="Pat"):
        """Run `check_backlog.py approve` on the spec folder; return (exit code, output)."""
        code, out, err = run_script("check_backlog.py", "approve", self.spec, "--by", by, cwd=self.spec,
                                    env={**self.env, **(env or {})})
        return code, out + err

    def grant(self, by="Pat"):
        """Give what the app's permission prompt gives for this exact command line, once; return the shell's env."""
        words = ["approve", self.spec, "--by", by]
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home}):
            person_step.write_grant("check_backlog.py", words, self.spec, "x", "toolu_1", SESSION)
        return {**AGENT, person_step.SESSION_ENV: SESSION}

    def pr(self):
        """Return the lines of the gate's pull request check that are the quick path's or the close review's."""
        code, out, err = self.gate("pr")
        return [line for line in (out + err).splitlines() if "quick path" in line or "close review" in line]

    def gate_commit(self):
        """Run the gate's commit check on the working tree; return (exit code, output)."""
        code, out, err = run_script("loop_gate.py", "check", "commit", "--repo", self.repo, env=self.env)
        return code, out + err

    def approved(self):
        """Write and seal the brief, and record a person's approval of it."""
        self.spec_and_plan()
        self.seal()
        code, out = self.approve(env=self.grant())
        self.assertEqual(code, 0, out)

    def verify(self, text=base.VERIFY):
        """Verify as `quick_step.py` does on a run no hook saw: a cycle, a hand seal, a judged checkout."""
        code, stamp, err = run_script("verify_record.py", "stamp", self.spec, "--repo", self.repo)
        self.assertEqual(code, 0, err)
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home}):
            quick_seal.cycle(self.spec, self.git("rev-parse", "HEAD"), "prompt", os.path.join(self.spec, "spec.md"))
            write(self.spec, "verify.md", text.replace("__STAMP__", stamp.strip()))
            self.assertIsNone(quick_seal.hand(self.spec)[1])
            quick_seal.note(self.spec, clean=True)

    def built(self, auth=False):
        """Build the task (with an auth file in the diff when auth) and verify it; the push is a test of its own."""
        self.small_task()
        if auth:
            write(self.repo, AUTH, "password = 'x'\n")
            self.commit("[001] T01: auth")
        self.verify()
        self.head = self.git("rev-parse", "HEAD")
        write(self.home, "engineering-loop.md", "Budget per run: 50 agent runs · none tokens\n")

    def trigger(self, base=None):
        """Record the security trigger for HEAD; return (exit code, output)."""
        return self.quick("trigger", self.spec, "--repo", self.repo, "--base", base or self.git("merge-base", "HEAD", "main"))


class Approval(QuickCase):
    """The person's approval of the brief, bound to the spec and plan hashes."""

    def test_an_agent_cannot_grant_it(self):
        self.spec_and_plan()
        self.seal()
        code, out = self.approve(env=AGENT)
        self.assertEqual(code, 1, out)
        self.assertIn("permission prompt", out)
        self.assertEqual(self.quick("check", self.spec)[0], 1)
        self.assertFalse(os.path.exists(os.path.join(self.home, "close-review-accepted.json")))

    def test_a_grant_for_another_command_line_does_not_serve(self):
        self.spec_and_plan()
        self.seal()
        self.assertEqual(self.approve(env=self.grant(by="Someone"), by="Pat")[0], 1)
        self.assertEqual(self.quick("check", self.spec)[0], 1)

    def test_the_prompts_grant_records_it_once_for_the_right_hashes(self):
        self.approved()
        code, out = self.quick("check", self.spec)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.approve(env={**AGENT, person_step.SESSION_ENV: SESSION})[0], 1)  # the grant served once

    @person_only
    def test_a_person_in_their_own_terminal_approves(self):
        self.spec_and_plan()
        self.seal()
        code, out = self.approve(env=PERSON)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.quick("check", self.spec)[0], 0)

    def test_it_is_refused_while_the_critic_review_is_not_sealed_to_this_text(self):
        self.spec_and_plan()
        self.seal()
        write(self.spec, "plan.md", "# Plan 001: Export, changed\n")
        code, out = self.approve(env=self.grant())
        self.assertEqual(code, 1, out)
        self.assertIn("critic", out)

    def test_an_edit_of_the_plan_or_the_spec_after_approval_is_refused(self):
        self.approved()
        for name in ("plan.md", "spec.md"):
            with self.subTest(name=name):
                with open(os.path.join(self.spec, name), encoding="utf-8") as handle:
                    before = handle.read()
                write(self.spec, name, before + "\nan edit after approval\n")
                code, out = self.quick("check", self.spec)
                self.assertEqual(code, 1, out)
                self.assertIn(f"{name} changed after the person approved", out)
                write(self.spec, name, before)
                self.assertEqual(self.quick("check", self.spec)[0], 0)

    def test_a_build_commit_is_refused_without_approval_and_after_an_edit(self):
        self.spec_and_plan()
        self.seal()
        write(self.repo, "src/export.py", "def export(): return 1\n")
        code, out = self.gate_commit()
        self.assertEqual(code, 1, out)
        self.assertIn("has not approved this brief", out)
        self.assertEqual(self.approve(env=self.grant())[0], 0)
        self.assertNotIn("quick path", self.gate_commit()[1])
        write(self.spec, "plan.md", "# Plan 001: Export, edited\n")
        code, out = self.gate_commit()
        self.assertEqual(code, 1, out)
        self.assertIn("changed after the person approved", out)

    def test_a_run_with_no_critic_review_and_no_record_is_not_on_the_quick_path(self):
        self.built()
        self.assertEqual(self.pr(), [])


class Trigger(QuickCase):
    """The security trigger record of the final commit, and the pull request check that reads it."""

    def test_no_record_is_refused(self):
        self.approved()
        self.built()
        self.assertIn("no security trigger record", " ".join(self.pr()))

    def test_a_record_older_than_the_head_is_refused(self):
        self.approved()
        self.built()
        self.assertEqual(self.trigger()[0], 0)
        self.assertEqual(self.pr(), [])
        write(self.repo, "src/more.py", "x = 1\n")
        self.commit("[001] T01: more")
        self.assertIn("security trigger record is for", " ".join(self.pr()))

    def test_a_record_made_against_another_base_is_refused(self):
        self.approved()
        self.built(auth=True)
        code, out = self.trigger(base=self.git("rev-parse", "HEAD"))  # an empty diff: it says not triggered
        self.assertIn("not triggered", out)
        self.assertIn("not the run's base", " ".join(self.pr()))

    def test_not_triggered_is_accepted(self):
        self.approved()
        self.built()
        self.assertIn("not triggered", self.trigger()[1])
        self.assertEqual(self.pr(), [])

    def test_triggered_without_a_review_is_refused(self):
        self.approved()
        self.built(auth=True)
        self.assertIn("TRIGGERED (security)", self.trigger()[1])
        self.assertIn("no close security review is recorded", " ".join(self.pr()))

    def test_triggered_with_a_clean_finished_review_is_accepted(self):
        self.approved()
        self.built(auth=True)
        self.trigger()
        self.review(closing.findings(closing.NON_BLOCKING))
        self.assertEqual(self.pr(), [])

    def test_triggered_with_an_open_blocking_row_is_refused(self):
        self.approved()
        self.built(auth=True)
        self.trigger()
        self.review(closing.findings(closing.BLOCKING))
        self.assertIn("open blocking close finding", " ".join(self.pr()))

    def test_triggered_with_a_review_begun_and_never_returned_is_refused(self):
        self.approved()
        self.built(auth=True)
        self.trigger()
        self.review(closing.findings(closing.BLOCKING), end=False)
        self.assertNotEqual(self.pr(), [])

    def test_check_pr_says_the_same_as_the_gate(self):
        self.approved()
        self.built()
        self.assertEqual(self.quick("check-pr", self.spec, "--head", "HEAD", "--repo", self.repo)[0], 1)
        self.trigger()
        self.assertEqual(self.quick("check-pr", self.spec, "--head", "HEAD", "--repo", self.repo)[0], 0)

    @person_only
    def test_a_pushed_run_with_a_not_triggered_record_passes_the_whole_pull_request_check(self):
        self.approved()
        self.built()
        self.push()
        self.trigger()
        code, out, err = self.gate("pr")
        self.assertEqual(code, 0, out + err)

    @person_only
    def test_a_pushed_triggered_run_needs_its_review(self):
        self.approved()
        self.built(auth=True)
        self.push()
        self.trigger()
        self.assertEqual(self.gate("pr")[0], 1)
        self.review(closing.findings(closing.NON_BLOCKING))
        code, out, err = self.gate("pr")
        self.assertEqual(code, 0, out + err)


if __name__ == "__main__":
    unittest.main()
