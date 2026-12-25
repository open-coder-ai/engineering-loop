"""The full path names a file where it would have typed a project's words into an agent's prompt or a shell line.

A workplace's strict hook is stood in for by one that refuses any agent prompt or shell line holding one of ten
everyday words of a bank or a hospital. The steps of one made-up run are composed twice: as the stages asked before
(the words quoted) and as they ask now (the files the programs write, named). The files still hold every word.
"""
import hashlib
import json
import os
import re
import shlex
import sys
import tempfile
import unittest

from helpers import SCRIPTS, RepoCase, run_script, write

sys.path.insert(0, SCRIPTS)
import gate_gitrepo_attacks  # noqa: E402
import gate_gitrepo_commits  # noqa: E402
import gate_rules_locks  # noqa: E402

SKILLS = os.path.join(os.path.dirname(SCRIPTS), "skills")
WORDS = ("account", "balance", "transfer", "payment", "loan", "patient", "diagnosis", "prescription", "insurance",
         "ward")
TASKS = (("T01", "feat", "Show the account balance on the ward screen"),
         ("T02", "fix", "Refuse a loan payment made twice"),
         ("T03", "feat", "Add the patient insurance transfer"))
SECTIONS = ("Plan", "Tests", "Code", "Review", "Verify")
PACK = ('<!-- area: {"paths": ["billing/*"]} -->\n# bank pack\n'
        + "".join(f"\n## {name}\n- Never write an account number or a patient diagnosis to a log.\n"
                  for name in SECTIONS))
SPEC = "# spec\n\n## Requirements\n- R1: the balance of an account is shown.\n- R2: a payment is taken once.\n"
OUTPUT = "FAIL test_balance: expected the account balance 10, got 0\n"


def refused(step):
    """The stand-in hook: say whether an agent prompt or a shell line holds one of the ten words."""
    return bool(re.search(rf"(?i)(?<![a-z])({'|'.join(WORDS)})(?![a-z])", step))


def plan_text():
    """Return a plan of the three tasks."""
    entries = "".join(f"### {task}: {title}\n- Requirements: R1 · Approach sections: [1.1]\n- Type: {kind}\n\n"
                      for task, kind, title in TASKS)
    return f"# plan\n\n## Tasks\n{entries}"


class Run(RepoCase):
    """A made-up production repo, spec folder and project check pack; the folder names hold none of the words."""

    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.spec = os.path.join(os.path.realpath(folder.name), "007-export").replace(os.sep, "/")
        write(self.spec, "spec.md", SPEC)
        write(self.spec, "plan.md", plan_text())
        seal = hashlib.sha256(plan_text().encode()).hexdigest()
        write(self.spec, ".run/plan-review.json", json.dumps({"plan_sha256": seal}))
        write(self.spec, ".run/handoff/output.log", OUTPUT)
        self.checks = os.path.join(os.path.realpath(folder.name), "checks")
        write(self.checks, "bank.md", PACK)

    def script(self, name, *args):
        code, out, err = run_script(name, *args, cwd=self.repo)
        self.assertEqual(code, 0, out + err)
        return out

    def packs(self, *extra):
        return self.script("select_checks.py", "packs", "--section", "Plan", "--project-checks", self.checks, *extra)

    def commit_line(self, task, *extra):
        out = self.script("render_task_extract.py", self.spec, "--task", task, "--message", "007", *extra)
        return out.splitlines()[-1]

    def before(self):
        """Return the steps of one run as the stages asked for them before: the words quoted."""
        pack = self.packs()
        shell = [f'git commit -s -m "test: 007 {task} tests: {title}"' for task, _, title in TASKS]
        shell += [f'git commit -s -m "{kind}: 007 {task} {title}"' for task, kind, title in TASKS]
        shell.append(f'gh pr create --title "feat: 007 {TASKS[0][2]}" --body "{SPEC}"')
        prompts = [f"Plan the spec.\n{pack}", f"Challenge the plan.\n{pack}"]
        for task, _, title in TASKS:
            prompts += [f"Build {task}.\n{pack}", f"Review {task}: {title}\n{pack}\n{OUTPUT}",
                        f"Security review of {task}.\n{SPEC}\n{pack}", f"Fix {task}. It failed:\n{OUTPUT}"]
        prompts += [f"Verify.\n{SPEC}\n{pack}", f"Close review.\n{SPEC}\n{pack}"]
        return shell + prompts

    def after(self):
        """Return the same steps as the stages ask for them now: the lines the programs print, and files named."""
        shell = [self.commit_line(task, "--tests") for task, _, _ in TASKS]
        shell += [self.commit_line(task) for task, _, _ in TASKS]
        body = f"{self.spec}/.run/handoff/pr-body.md"
        shell.append(f'gh pr create --title "feat: 007 export" --body-file "{body}"')

        def prompt(agent, *files):
            return f"RUN-LOG: spec={self.spec} stage=build agent={agent}\n" + "\n".join(f"Read {f}" for f in files)

        def handed(name, section):
            path = f"{self.spec}/.run/handoff/handed-{name}.md"
            self.script("select_checks.py", "packs", "--section", section, "--project-checks", self.checks,
                        "--out", path)
            return path

        output, spec = f"{self.spec}/.run/handoff/output.log", f"{self.spec}/spec.md"
        prompts = [prompt("planner-agent", spec, handed("plan", "Plan")),
                   prompt("plan-challenger-agent", f"{self.spec}/plan.md", handed("challenge", "Plan"))]
        for task, _, _ in TASKS:
            entry = f"{self.spec}/.run/task-{task}.md"  # render_task_extract.py writes it
            prompts += [prompt("builder-agent", entry, handed("code", "Code")),
                        prompt("reviewer-agent", entry, handed("review", "Review"), output),
                        prompt("security-reviewer-agent", spec, handed("security", "Review")),
                        prompt("builder-agent", output)]
        prompts += [prompt("verifier-agent", spec, handed("verify", "Verify")),
                    prompt("close-security-reviewer-agent", spec, handed("close", "Review"))]
        return shell + prompts


class StrictHook(Run):
    """The count of refused steps before and after."""

    def test_the_stand_in_refuses_a_quoted_word_and_nothing_else(self):
        self.assertTrue(refused('git commit -m "show the Balance"'))
        self.assertFalse(refused('git commit -s -F "/r/.git/loop-message.txt"'))
        self.assertFalse(refused("move it forward, accounting aside"))

    def test_no_step_of_the_run_is_refused_once_files_are_named(self):
        before, after = self.before(), self.after()
        self.assertEqual(len(before), len(after))
        self.assertEqual((len(before), sum(map(refused, before))), (23, 23))
        self.assertEqual([step for step in after if refused(step)], [])

    def test_the_files_named_hold_the_words_and_every_section(self):
        path = f"{self.spec}/.run/handoff/handed-plan.md"
        shown = self.packs("--out", path)
        with open(path, encoding="utf-8") as handle:
            held = handle.read()
        self.assertIn("patient diagnosis", held)
        self.assertIn(self.packs().strip(), held)  # nothing is left out of the file that was printed before
        self.assertNotIn("patient", shown)
        self.assertIn(path, shown)

    def test_out_writes_over_no_other_file(self):
        code, out, err = run_script("select_checks.py", "packs", "--section", "Plan", "--out", f"{self.spec}/plan.md",
                                    cwd=self.repo)
        self.assertEqual(code, 2, out + err)
        with open(f"{self.spec}/plan.md", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), plan_text())


class CommitMessage(Run):
    """The printed line commits under the subject the stages typed before."""

    def test_the_printed_line_commits_the_subject_of_the_plan(self):
        for extra, wanted in (((), "fix: 007 T02 Refuse a loan payment made twice"),
                              (("--tests",), "test: 007 T02 tests: Refuse a loan payment made twice")):
            with self.subTest(extra=extra):
                line = self.commit_line("T02", *extra)
                write(self.repo, "billing/pay.py", f"x = {len(extra)}\n")
                self.git("add", "billing/pay.py")
                self.git(*shlex.split(line)[1:])
                self.assertEqual(self.git("log", "-1", "--format=%s"), wanted)
                self.assertEqual(self.git("status", "--porcelain"), "")  # the message file is in no commit's way

    def test_the_guard_reads_the_subject_from_the_named_file_and_takes_the_file_as_the_repos_own(self):
        for extra, marked in (((), False), (("--tests",), True)):
            with self.subTest(extra=extra):
                line = self.commit_line("T02", *extra)
                args = shlex.split(line)[2:]
                subject = gate_gitrepo_commits.commit_subject(args, line, self.repo)
                self.assertIn("Refuse a loan payment made twice", subject)
                self.assertEqual(bool(gate_rules_locks.TESTS_COMMIT.match(subject)), marked)
                self.assertEqual(gate_gitrepo_attacks.outside_repo(gate_gitrepo_attacks.file_options(args), self.repo),
                                 [])

    def test_a_feature_named_in_words_stands_in_brackets(self):
        line = self.script("render_task_extract.py", self.spec, "--task", "T01", "--message", "export-rows", "--tests")
        with open(shlex.split(line.splitlines()[-1])[-1], encoding="utf-8") as handle:
            self.assertEqual(handle.read(), f"test: [export-rows] T01 tests: {TASKS[0][2]}\n")

    def test_a_task_the_plan_lacks_and_a_plan_changed_since_its_review_write_nothing(self):
        for task, change in (("T09", ""), ("T01", "\nmore\n")):
            with self.subTest(task=task):
                write(self.spec, "plan.md", plan_text() + change)
                code, out, err = run_script("render_task_extract.py", self.spec, "--task", task, "--message", "007",
                                            cwd=self.repo)
                self.assertEqual(code, 1, out + err)
                self.assertFalse(os.path.exists(os.path.join(self.repo, ".git", "loop-message.txt")))


class StageTexts(unittest.TestCase):
    """The stages ask for names, not text."""

    def test_no_stage_asks_for_a_tasks_words_in_a_command_or_for_a_packs_text_in_a_prompt(self):
        for name, gone in (("build/SKILL.md", '**Commit** "[type]'), ("plan/SKILL.md", "its output handed over"),
                           ("rules/check-packs.md", "hand over the text it prints"),
                           ("ship/references/pull-request.md", 'title "[type]: [nnn] [title]"; body: goal')):
            with self.subTest(name=name), open(os.path.join(SKILLS, name), encoding="utf-8") as handle:
                self.assertNotIn(gone, handle.read())


if __name__ == "__main__":
    unittest.main()
