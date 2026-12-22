"""A small task by an honest agent and an honest person is not refused between open and the code commit; what the
quick path must refuse, it still refuses."""
import json
import os
import shlex
import unittest
from unittest import mock

import quick_walk as walk
import test_quick_path as pieces
from helpers import run_script, write

import check_size_quick  # noqa: E402
import person_step  # noqa: E402

NIT = "the Smallest line could be shorter"
WORSE = "R1 does not say what happens to a tab"
# joined here so that this file holds no secret-shaped line
ENV_LINE = "API_" + "KEY=" + "AKIA" + "Q3EGR7TWXZ5LMN2P" + "\n"


class Steps(walk.Walk):
    def step(self, *words):
        """Run one stage command; return (exit code, output)."""
        return self.shell(shlex.join([*self.python, os.path.join(self.scripts, "quick_step.py"), *words]))

    def gate(self):
        """Run the commit check the lead is told to run; return (exit code, output)."""
        return self.shell(self.gate_script() + " check commit")

    def built(self):
        """Take a run to code that passes its tests; return the spec folder."""
        spec = self.approved()
        self.build(spec)
        return spec

    def check_task(self):
        return self.step("check-task", "--tests", "Ran 1 test in 0.001s OK")


class Untracked(Steps):
    """A person's own untracked file is neither refused, read, named nor added."""

    def test_a_persons_note_and_env_file_stop_nothing_and_reach_no_text(self):
        spec = self.built()
        write(self.repo, "todo-notes.txt", "my own notes about a password\n")
        write(self.repo, ".env", ENV_LINE)
        code, out = self.check_task()
        self.assertEqual(code, 0, out)
        self.agent(out, "reviewer-agent", walk.CLEAN)
        code, more = self.step("review")
        self.assertEqual(code, 0, more)
        code, gate = self.gate()
        self.assertEqual(code, 0, gate)
        texts = [out, more, gate]
        for folder, _, names in os.walk(os.path.join(spec, ".run")):
            texts += [walk.read(folder, name) for name in names]
        for name in ("todo-notes", ".env", ENV_LINE.strip()):
            self.assertNotIn(name, "\n".join(texts), name)
        self.run_printed(more, "git add")
        self.run_printed(more, "git commit")
        self.assertEqual(self.git("status", "--porcelain").split(), ["??", ".env", "??", "todo-notes.txt"])

    def test_the_tests_commit_names_declared_files_only(self):
        spec = self.approved()
        self.q("build")
        write(spec, ".run/handoff/baseline.md", "none\n")
        self.q("build")
        write(self.repo, "tests/test_slug.py", walk.TEST_FILE)
        write(self.repo, "todo-notes.txt", "mine\n")
        self.q("red", "--test", "tests/test_slug.py::test_words", "--output", "FAIL: test_words AssertionError")
        out = self.q("lock")
        self.assertEqual(self.printed(out, "git add"), ["git add -- tests/test_slug.py"])

    def test_a_secret_in_a_staged_file_is_still_refused(self):
        self.built()
        write(self.repo, ".env", ENV_LINE)
        self.git("add", "-f", ".env")
        code, out = self.gate()
        self.assertEqual(code, 1, out)
        self.assertIn(".env", out)

    def test_a_secret_in_an_untracked_file_the_same_command_adds_is_still_refused(self):
        self.built()
        write(self.repo, "notes.py", ENV_LINE)
        write(self.home, "list.txt", "notes.py\n")
        named = "git add --pathspec-from-file=" + shlex.quote(os.path.join(self.home, "list.txt"))
        for add in ("git add notes.py", "git add -A", "git add .", named):
            line = f"{add} && git commit -s -m 'feat: slug T01 Slug'"
            payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": line},
                       "cwd": self.repo, "session_id": walk.SESSION}
            _, out, _ = run_script("loop_gate.py", "hook", env={**self.env, **walk.AGENT}, cwd=self.repo,
                                   stdin=json.dumps(payload))
            self.assertIn('"deny"', out, add)
            self.assertIn("a secret-shaped value is added", out, add)

    def test_an_untracked_tool_config_is_still_refused(self):
        self.built()
        write(self.repo, "pytest.ini", "[pytest]\n")
        code, out = self.check_task()
        self.assertEqual(code, 1, out)
        self.assertIn("pytest.ini", out)

    def test_a_secret_in_a_declared_untracked_file_is_still_refused(self):
        self.built()
        os.remove(os.path.join(self.repo, "slug.py"))
        self.git("rm", "-q", "--cached", "slug.py")
        write(self.repo, "slug.py", walk.CODE + ENV_LINE)
        code, out = self.check_task()
        self.assertEqual(code, 1, out)
        self.assertIn("a secret-shaped value is added", out)


class TestFilesLine(Steps):
    """A test file the plan lists only under `Test files:` is declared."""

    def brief_files(self, spec):
        pieces.folder_with(spec, sizing=pieces.SIZING.replace("2: slug.py, tests/test_slug.py", "1: slug.py"))

    def test_it_passes_check_task(self):
        self.built()
        code, out = self.check_task()
        self.assertEqual(code, 0, out)


class Critic(Steps):
    """The critic's findings go to the person with the brief; a missing or stale review does not."""

    def review(self, *findings):
        out = self.q("open", walk.FEATURE, "--model-explore", "sonnet", "--model-write", "sonnet", "--model-review",
                     "sonnet", "--model-lead", "sonnet")
        spec = self.spec_folder()
        write(spec, ".run/request.md", "x\n")
        pieces.folder_with(spec)
        out = self.q("brief")
        self.agent(out, "critic-agent", json.dumps({
            "stage": "quick", "tasks": [{"id": "T01"}], "verdict": "gaps", "findings": list(findings)}))
        return spec

    def approve(self, spec):
        words = ["approve", spec, "--by", "Pat"]
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home}):
            person_step.write_grant("check_backlog.py", words, self.repo, "x", "toolu_2", walk.SESSION)
        return self.shell(shlex.join([*self.python, os.path.join(self.scripts, "check_backlog.py"), *words]))

    def test_the_person_sees_every_finding_blocking_first_and_may_approve(self):
        spec = self.review({"where": "T01", "text": NIT}, {"where": "R1", "text": WORSE, "blocking": True})
        code, out = self.step("brief")
        self.assertEqual(code, 1, out)  # the one fix round
        code, out = self.step("brief")
        self.assertEqual(code, 0, out)
        brief = out[out.index("THE BRIEF"):]
        self.assertLess(brief.index(f"blocking: R1: {WORSE}"), brief.index(f"T01: {NIT}"))
        code, out = self.approve(spec)
        self.assertEqual(code, 0, out)

    def test_no_review_and_a_stale_review_are_still_refused(self):
        spec = self.review({"where": "T01", "text": NIT})
        self.step("brief")
        with open(os.path.join(spec, "spec.md"), "a", encoding="utf-8") as handle:
            handle.write("\n")
        code, out = self.approve(spec)
        self.assertEqual(code, 1, out)
        self.assertIn("has not reviewed", out)
        os.remove(os.path.join(spec, ".run", "critic-review.json"))
        code, out = self.approve(spec)
        self.assertEqual(code, 1, out)

    def test_an_edit_after_the_approval_is_still_refused(self):
        spec = self.approved()
        with open(os.path.join(spec, "plan.md"), "a", encoding="utf-8") as handle:
            handle.write("\n")
        code, out = self.step("build")
        self.assertNotEqual(code, 0, out)
        self.assertIn("changed after the person approved", out)


class Words(unittest.TestCase):
    """The size rule reads facts, not words."""

    def size(self, sizing=pieces.SIZING, risk="Risk: normal · Checks: none"):
        plan = pieces.PLAN.replace("{sizing}", sizing).replace("Risk: normal · Checks: none", risk)
        return check_size_quick.findings(pieces.SPEC, plan)

    def test_one_module_whose_name_holds_a_separator_is_small(self):
        for name in ("lib/c++", "terms-and-conditions", "src/search-and-replace", "brand"):
            self.assertEqual(self.size(pieces.SIZING.replace("module [.]", f"module [{name}]")), [], name)

    def test_two_modules_are_still_refused(self):
        for name in ("core, api", "core and api", "core & api", "core + api", "core,api"):
            self.assertTrue(self.size(pieces.SIZING.replace("module [.]", f"module [{name}]")), name)

    def test_low_risk_and_a_remark_on_none_are_small(self):
        for risk in ("Risk: low · Checks: none", "Risk: normal · Checks: none (no security surface)"):
            self.assertEqual(self.size(risk=risk), [], risk)

    def test_high_risk_and_a_named_area_are_still_refused(self):
        for risk in ("Risk: high · Checks: none", "Risk: medium · Checks: none", "Risk: normal · Checks: security",
                     "Risk: normal · Checks: none, security", "Risk: normal · Checks: perf (security)"):
            self.assertTrue(self.size(risk=risk), risk)


if __name__ == "__main__":
    unittest.main()
