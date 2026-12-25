"""Steps an honest full-path run takes, each typed as the texts print it, beside what the same command still refuses."""
import json
import os
import re
import tempfile
import unittest

from helpers import SCRIPTS, RepoCase, review_plan, run_script, write
from test_el_size import plan, spec

SETTINGS = "- Budget per run: [none] agent runs · [none] tokens\n- Unit tests: `{tests}`\n"
EVIDENCE = ".run/handoff/branch/findings-evidence.md"  # as verify's step 5a writes it on the RUN-LOG line
KEEP = "non-blocking: top.py:4 evidence 1: keep: R1 asks for this option\nfindings: 0 blocking, 1 non-blocking\n"


class Step(RepoCase):
    """A production repo and a spec folder of its specs repo; every command runs from the production repo."""

    def setUp(self):
        super().setUp()
        _, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-top")
        write(self.spec, "spec.md", "# Spec\n")
        write(self.project, "engineering-loop.md", SETTINGS.format(tests="python3 -m unittest discover -s tests"))

    def script(self, name, *words, code=0, env=None):
        """Run a plugin script in the production repo; return what it said."""
        found, out, err = run_script(name, *words, cwd=self.repo, env=env)
        self.assertEqual(found, code, out + err)
        return out + err

    def agent(self, name, stage, reply, findings=None, task=None, prompt="", work=None):
        """Stand in for one Agent call: the hook before it, its work and reply, the hook after it; return what the hooks
        said."""
        words = [f"spec={self.spec}", f"stage={stage}", f"agent={name}"] + [
            f"{key}={value}" for key, value in (("task", task), ("findings", findings)) if value]
        call = {"tool_name": "Agent", "cwd": self.repo, "tool_input": {
            "prompt": prompt or "RUN-LOG: " + " ".join(words), "model": "opus",
            "subagent_type": f"engineering-loop:{name}"}}
        said = []
        for when, extra in (("pre", {}), ("post", {"tool_response": {"content": [{"type": "text", "text": reply}]}})):
            if when == "post" and work:
                work()
            code, out, err = run_script("run_log_hook.py", when, cwd=self.repo, stdin=json.dumps({**call, **extra}))
            self.assertEqual(code, 0, out + err)
            said.append(out)
        return said


class EvidenceAnswers(Step):
    """The evidence reviewer's answers are saved under the name the verify stage prints."""

    def save(self, rows, name=EVIDENCE, code=0):
        """Save a reply as the texts say: the Write tool's file in .run, then the findings file's own path."""
        reply = write(self.spec, ".run/reply-findings-evidence.md", rows)
        return self.script("collect_run_summary.py", "save-findings", self.spec, name, "--file", reply, code=code)

    def test_the_printed_name_is_recorded_from_the_production_repo_and_the_answers_are_saved(self):
        self.assertIn("reviewer started", self.agent("reviewer-agent", "verify", KEEP, EVIDENCE)[0])
        out = self.save(KEEP)
        self.assertIn("saved", out)
        self.assertIn("closed by the save", out)
        self.assertTrue(os.path.isfile(os.path.join(self.spec, EVIDENCE)))
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".run")))

    def test_the_whole_path_saves_the_same_file(self):
        self.agent("reviewer-agent", "verify", KEEP, EVIDENCE)
        self.save(KEEP, os.path.join(self.spec, EVIDENCE))

    def test_a_file_saved_by_hand_is_ended_by_the_printed_name(self):
        self.agent("reviewer-agent", "verify", KEEP, EVIDENCE)
        write(self.spec, EVIDENCE, KEEP)
        self.script("collect_run_summary.py", "end", self.spec, "--stage", "verify", "--agent", "reviewer-agent",
                    "--findings-file", EVIDENCE)

    def test_answers_with_no_row_label_and_no_count_line_are_read_as_rows(self):
        self.agent("reviewer-agent", "verify", "", EVIDENCE)
        out = self.save("1. evidence 1: keep: R1 asks for this option\nevidence 2: fix: delete the wrapper\n")
        self.assertIn("1 blocking, 1 non-blocking", out)
        with open(os.path.join(self.spec, EVIDENCE), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "non-blocking: evidence 1: keep: R1 asks for this option\n"
                             "blocking: [other] evidence 2: fix: delete the wrapper\nfindings: 1 blocking, 1 non-blocking\n")

    def test_an_answer_with_no_reason_or_with_a_count_that_hides_the_fix_is_refused(self):
        self.agent("reviewer-agent", "verify", "", EVIDENCE)
        self.save("evidence 1: keep:\n", code=1)
        self.save("evidence 1: maybe later\n", code=1)
        self.save("evidence 1: fix: delete it\nfindings: 0 blocking, 0 non-blocking\n", code=1)

    def test_no_other_place_is_reached_by_a_name_from_the_spec_folder(self):
        for name in (".run/handoff/../../findings-evidence.md", ".run/handoff/branch/../../../../../findings-x.md",
                     ".run/findings-evidence.md", ".run/handoff/branch/plan.md"):
            said = self.agent("reviewer-agent", "verify", KEEP, name)[0]
            self.assertIn("not recorded", said, name)
            self.save(KEEP, name, code=2)

    def test_a_link_in_the_working_folder_is_not_followed(self):
        outside = self.enterContext(tempfile.TemporaryDirectory())
        os.makedirs(os.path.join(self.spec, ".run", "handoff"))
        try:
            os.symlink(outside, os.path.join(self.spec, ".run", "handoff", "branch"))
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not allowed here")
        self.assertIn("not recorded", self.agent("reviewer-agent", "verify", KEEP, EVIDENCE)[0])
        self.save(KEEP, code=2)
        self.assertEqual(os.listdir(outside), [])

    def test_a_name_begin_never_gave_is_still_refused(self):
        self.agent("reviewer-agent", "verify", KEEP, EVIDENCE)
        self.save(KEEP, EVIDENCE.replace(".md", "-round2.md"), code=1)


VERIFY = """# Verify 001: Export

- Commit verified: {commit} · Spec: sha256 {zeros} · Tests lock: sha256 none · Hashed: text, LF line endings

## Every requirement
| ID | Spec wording: write - | Tests that prove it (file, name) | Ran and passed | Code (file, lines) | Result | Reason |
| --- | --- | --- | --- | --- | --- | --- |
| R1 | - | tests/test_1.py | 1 passed | src/a1.py | pass | |
| R2 | - | tests/test_1.py | 1 passed | src/a1.py | {second} |

## Scope
- Built but not in the plan: {built} · In "Not doing" but built: none · Constraints broken: none
"""
FAILS = "fail | no test gives the failure case"


class FixTask(Step):
    """After a failed verify the planner adds one fix task per failed requirement; the Size line stays."""

    def setUp(self):
        super().setUp()
        write(self.spec, "spec.md", spec(2, "small · 1 task · one filter"))
        self.planned(1)

    def planned(self, tasks, fixes=()):
        """Write a plan with this many tasks, those after the first naming `fixes`, reviewed and sealed."""
        text = plan(tasks)
        for number, named in enumerate(fixes, 2):
            text = text.replace(f"### T{number:02d}: part {number}\n- Requirements: R1-R2",
                                f"### T{number:02d}: part {number}\n- Requirements: {named}")
        write(self.spec, "plan.md", text)
        self.agent("plan-reviewer-agent", "plan", "ok, 0 findings", work=lambda: review_plan(self.spec))

    def verified(self, second=FAILS, built="none", commit="a" * 40, ran=True):
        """Have a verifier write a table whose R2 says `second`, and seal it as the lead does; else a table nobody
        verified, sealed as far as that is possible."""
        text = VERIFY.format(commit=commit, zeros="0" * 64, second=second, built=built)
        if ran:
            self.agent("verifier-agent", "verify", "verify.md written", work=lambda: write(self.spec, "verify.md", text))
            self.script("verify_record.py", "seal", self.spec)
        else:
            write(self.spec, "verify.md", text)
            run_script("verify_record.py", "seal", self.spec, cwd=self.repo)

    def check(self, code=0):
        """Run the plan stage's check."""
        return self.script("check_coverage.py", self.spec, "--stage", "plan", code=code)

    def refused(self, tasks, *fixes):
        """Assert the plan's own size check refuses this many tasks."""
        self.planned(tasks, fixes)
        self.assertIn(f"plan.md has {tasks} task(s) but the spec's Size line says 1", self.check(code=1))

    def test_the_fix_task_of_a_failed_requirement_passes_and_the_class_stays(self):
        self.verified()
        self.planned(2, ["R2"])
        out = self.check()
        self.assertIn("fix task T02: verify failed R2; not counted in the Size line", out)
        self.assertIn("size: pass (small)", out)
        self.assertIn("plan challenger: up to 1 fix round(s)", out)  # the new task is challenged

    def test_it_stays_counted_once_the_next_verify_passes(self):
        self.verified()
        self.planned(2, ["R2"])
        self.check()
        self.verified("pass | ", commit="b" * 40)
        self.assertIn("fix task T02: verify failed R2", self.check())

    def test_a_scope_finding_orders_one_too(self):
        self.verified("pass | ", built="a --json flag")
        self.planned(2, ["R1"])
        self.assertIn("fix task T02: a scope finding of verify", self.check())

    def test_an_evidence_answer_that_says_fix_orders_one_too(self):
        self.verified("pass | ")
        rows = "blocking: [other] src/a1.py:4 evidence 1: fix: delete it\nfindings: 1 blocking, 0 non-blocking\n"
        self.agent("reviewer-agent", "verify", rows, EVIDENCE)
        reply = write(self.spec, ".run/reply-findings-evidence.md", rows)
        self.script("collect_run_summary.py", "save-findings", self.spec, EVIDENCE, "--file", reply)
        self.planned(2, ["R1"])
        self.assertIn("fix task T02: a scope finding of verify", self.check())
        self.verified("pass | ", commit="b" * 40)  # the next verify has nothing to list
        self.planned(3, ["R1", "R1"])
        self.assertIn("plan.md has 2 task(s) beside 1 fix task(s)", self.check(code=1))

    def test_a_scope_line_that_finds_nothing_orders_nothing(self):
        self.verified("pass | ", built="none found")
        self.refused(2, "R1")

    def test_a_plan_that_grew_with_no_verify_is_refused(self):
        self.refused(2, "R2")

    def test_a_plan_that_grew_after_a_verify_that_passed_is_refused(self):
        self.verified("pass | ")
        self.refused(2, "R2")

    def test_a_task_for_a_requirement_that_did_not_fail_is_refused(self):
        self.verified()
        self.refused(2, "R1")
        self.refused(2, "R1, R2")

    def test_a_second_task_for_the_same_failure_is_refused_before_and_after_the_first_passed(self):
        self.verified()
        for _ in range(2):
            self.planned(3, ["R2", "R2"])
            self.assertIn("plan.md has 2 task(s) beside 1 fix task(s) but the spec's Size line says 1",
                          self.check(code=1))
            self.planned(2, ["R2"])
            self.check()

    def test_a_fail_typed_into_the_table_after_its_seal_or_with_no_verifier_is_refused(self):
        self.verified(ran=False)
        self.refused(2, "R2")
        self.verified("pass | ")
        held = os.path.join(self.spec, "verify.md")
        with open(held, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("| pass |  |\n", text)
        write(self.spec, "verify.md", text.replace("| pass |  |\n", f"| {FAILS} |\n"))
        self.refused(2, "R2")


def flat(*parts):
    """Return a skill's file with its white space folded."""
    with open(os.path.join(os.path.dirname(SCRIPTS), "skills", *parts), encoding="utf-8") as handle:
        return re.sub(r"\s+", " ", handle.read())


class OneEnd(Step):
    """A critic's reply is saved once, and the save records its return: no text asks for `end` after it."""

    CRITIC = "none: every requirement can be tested\nplanner: yes\nfindings: 0 blocking, 0 non-blocking\n"

    def test_the_save_closes_the_critics_run_and_the_stages_ask_for_nothing_more(self):
        findings = ".run/handoff/findings-spec.md"
        self.agent("spec-critic-agent", "spec", self.CRITIC, findings)
        reply = write(self.spec, ".run/reply-findings-spec.md", self.CRITIC)
        self.assertIn("closed by the save", self.script("collect_run_summary.py", "save-findings", self.spec, findings,
                                                        "--file", reply))
        self.script("collect_run_summary.py", "end", self.spec, "--stage", "spec", "--agent", "spec-critic-agent",
                    "--findings-file", findings, code=2)  # a second return is no return
        for stage in ("spec", "plan"):
            text = flat(stage, "SKILL.md")
            self.assertIn("(Saving a reply, `run-log.md`); the save records its `end`", text, stage)
            self.assertNotIn("then `end`", text, stage)


class RedBefore(unittest.TestCase):
    """Build and verify say one thing of a test that was red before the build: it may stay, with the same line."""

    def test_no_text_asks_for_a_green_suite_where_another_lets_the_old_test_stay(self):
        build = flat("build", "references", "before-first-task.md")
        self.assertIn("write the runner's failing line of each red test to `[spec-folder]/.run/handoff/baseline.md`", build)
        self.assertNotIn("needs the suite green", build)
        self.assertIn("only on green (the lines of `baseline.md` aside)", flat("build", "references", "fix-round.md"))
        self.assertIn("a test step 5 calls pre-existing aside", flat("verify", "SKILL.md"))
        self.assertIn("equals its failing line in `baseline.md`; any other red test is a regression",
                      flat("verify", "SKILL.md"))


if __name__ == "__main__":
    unittest.main()
