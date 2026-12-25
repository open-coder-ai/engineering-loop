"""A full-path run with made-up agents: every line is one the skills' texts or the programs print, typed past the gate's
hook, and only the agents' own work is made here. The project has one test that was red before and a tests folder that
is no package; the reviewer finds a wrong behaviour, a locked test has to be corrected, and the first verify fails."""
import glob
import json
import os
import re
import shlex

from helpers import SCRIPTS, bashed, run_script, write
from lean_walk import LeanWalk

S = bashed(SCRIPTS)
SKILLS = os.path.join(os.path.dirname(SCRIPTS), "skills")
SUITE = "python3 -m unittest discover -s tests"
SETTINGS = """# engineering-loop.md

- Production repo: {key}
- Default branch: main
- Unit tests: `{suite}`
- Lint / format / type check: `python3 -m compileall -q top.py tests`
- Merge policy: pr-only
- Models: explore [haiku] · write [sonnet] · review [opus] · lead [opus]
- Commit subjects: conventional
- Budget per run: 80 agent runs · none tokens
"""
OLD = '''"""Counting words."""


def ranked(text):
    """Return the words of a text, the most frequent first."""
    words = text.split()
    return sorted(dict.fromkeys(words), key=lambda word: -words.count(word))


def top(text):
    """Return the words of a text, the most frequent first."""
    return ranked(text)
'''
CODE = OLD.replace("def top(text):", "def top(text, most=None):").replace("    return ranked(text)\n", '''    found = ranked(text)
    if most is None:
        return found
    if most < 1:
        raise ValueError("most must be 1 or more")
    return [found[n] for n in range(most)]
''')
FIXED = CODE.replace("[found[n] for n in range(most)]", "found[:most]")
NUMBER = FIXED.replace("    if most < 1:\n", "    if not isinstance(most, int) or most < 1:\n")
TESTS = '''"""{about}"""
import unittest

from top import top


class {name}(unittest.TestCase):
{cases}

if __name__ == "__main__":
    unittest.main()
'''


def case(name, line):
    """Return one test method."""
    return f"    def {name}(self):\n        {line}\n"


def tests(about, name, *cases):
    """Return a test file."""
    return TESTS.format(about=about, name=name, cases="\n".join(cases))


OLD_TEST = tests("An old wish.", "Old", case("test_a_dot_is_no_part_of_a_word", 'self.assertEqual(top("a. a"), ["a"])'))
R1 = case("test_r1_only_the_most_frequent", 'self.assertEqual(top("b a b", 1), ["b"])')
R2 = case("test_r2_below_one", 'self.assertRaisesRegex(ValueError, "1 or more", top, "a", 0)')
MORE = case("test_r1_more_than_there_are", 'self.assertEqual(top("b a", 9), ["b", "a"])')
PIN = tests("Without a number.", "Pin", case("test_r3_every_word", 'self.assertEqual(top("b a b"), ["b", "a"])'))
WORD = 'self.assertRaisesRegex(ValueError, "{words}", top, "a", "x")'
SPEC = """# Spec top: only the most frequent words

Read: top.py, tests/test_old.py

- Source: the user's request · Date: 2026-01-01
- Production repo: tool · Branch: loop/top

## Goal
`top` returns every word of a text. On a long text a caller wants just the first few.

## Requirements
| ID | Requirement | How it is tested (unit / integration / end-to-end) |
| --- | --- | --- |
| R1 | When `most` is given, top returns at most that many words, in today's order | unit |
| R2 | When `most` is below 1 or not a whole number, top raises a ValueError that says 1 or more | unit |
| R3 | Unchanged: without `most` every word is returned | unit |

## Not doing
- Other orders

## Constraints
- Python standard library only

## Size
small · 1 task · one argument of one function
"""
PLAN = """# Plan top: only the most frequent words
<!-- template: rollback-line -->

## How it works today
`top.py` returns what `ranked` gives.

## Approach
1. A second argument `most` of `top`, checked first, then a cut of the list.

## Decisions
| # | Decision | Options rejected | Why | Confidence | Architectural impact |
| --- | --- | --- | --- | --- | --- |
| D1 | ValueError | return nothing | the caller sees the mistake | high | no |

## Requirement coverage
| ID | Where (files / modules) | Tests to write (kind: case) |
| --- | --- | --- |
| R1 | top.py | unit: one of two words |
| R2 | top.py | unit: zero |
| R3 | top.py | pin: no number |

## Risks and failure cases
- none

## Guardrail forecast
| Task | What it will meet (policy) | Cleared by | Asked at plan stage |
| --- | --- | --- | --- |

## Tasks
### T01: a number of words
- Requirements: R1, R2, R3 · Approach sections: 1 · After: none
- Do: add `most` to `top` in `top.py`
- Reuse: `grep -n "def " top.py` found ranked, which gives the order
- Smallest: one argument, one check, one cut
- Done when: python3 -m unittest discover -s tests
- Test files: tests/test_top.py, tests/test_top_pin.py · Interfaces: none
- Sizing: files [3: top.py, tests/test_top.py, tests/test_top_pin.py] · module [top] · public interface [no] · data or migration [no] · config or CI [no] → [small]
- Risk: normal · Checks: none
- Type: feat
"""
FIX_TASK = """
### T02: a word is no number
- Requirements: R2 · Approach sections: 1 · After: T01
- Do: refuse a `most` that is no whole number in `top.py`
- Reuse: `grep -n "raise" top.py` found the check of T01
- Smallest: one more condition
- Done when: python3 -m unittest discover -s tests
- Test files: tests/test_top_number.py · Interfaces: none
- Sizing: files [2: top.py, tests/test_top_number.py] · module [top] · public interface [no] · data or migration [no] · config or CI [no] → [small]
- Risk: normal · Checks: none
- Type: fix
"""
CLEAN = "none: {what}\nfindings: 0 blocking, 0 non-blocking\n"
FINDING = ("blocking: [behaviour] top.py:19 a number above the count of words raises IndexError; input: top(\"b a\", 9); "
           "breaks R1\nnon-blocking: top.py:15 the docstring does not name the new argument\n"
           "findings: 1 blocking, 1 non-blocking\n")
VERIFY = """# Verify top: only the most frequent words

{stamp}
- Requirements: 3 · Pass: {passed} · Fail: {failed} · Cannot tell: 0

## Commands run (real output)
| Command | Result | Notes |
| --- | --- | --- |
| {suite} | {count} passed, 1 failed | pre-existing: {old} |
| python3 -m compileall -q top.py tests | exit 0 | |

## Every requirement
| ID | Spec wording: write - | Tests that prove it (file, name) | Ran and passed | Code (file, lines) | Result | Reason |
| --- | --- | --- | --- | --- | --- | --- |
| R1 | - | tests/test_top.py: test_r1_only_the_most_frequent | {top} | top.py 13-19 | pass | |
| R2 | - | {number} |
| R3 | - | tests/test_top_pin.py: test_r3_every_word | {pin} | top.py 15 | pass | |

## Scope
- Built but not in the plan: none · In "Not doing" but built: none · Constraints broken: none
"""


class FullWalk(LeanWalk):
    """The lead of a full run, and the made-up agents it starts."""

    def setUp(self):
        super().setUp()
        for name, text in (("top.py", OLD), ("tests/test_old.py", OLD_TEST)):
            write(self.repo, name, text)
        os.remove(os.path.join(self.repo, "tests", "__init__.py"))
        self.commit("top as it is")
        self.git("push", "-q", "origin", "main")
        settings = os.path.join(self.project, "engineering-loop.md")
        with open(settings, encoding="utf-8") as handle:
            key = re.search(r"Production repo: (.+)", handle.read()).group(1)
        write(self.project, "engineering-loop.md", SETTINGS.format(key=key, suite=SUITE))
        self.top = os.path.join(self.project, "single", "top")
        self.names = {"SPECS": self.specs, "SPEC": self.top, "REPO": self.repo, "SCRIPTS": S}
        self.calls = 0

    # the ways a step reaches the loop

    def fill(self, text):
        """Return a line with the folders filled in, as the lead fills the printed [spec-folder]."""
        return re.sub(r"\b(SPECS|SPEC|REPO|SCRIPTS|CHECKOUT|HEAD_ID|BASE)\b", lambda name: bashed(self.names[name[0]]),
                      text)

    def sh(self, line, code=0):
        """Type a line; return what it printed."""
        return self.shell(self.fill(line), code)

    def py(self, script, words, code=0):
        """Type a plugin script's printed line."""
        return self.sh(f'python3 "SCRIPTS/{script}" {words}', code)

    def record(self, words):
        return self.py("collect_run_summary.py", f"record SPEC {words}")

    def file(self, path, text):
        """The Write tool: the hook, then the file."""
        path = os.path.join(self.repo, self.fill(path))
        given = {"hook_event_name": "PreToolUse", "tool_name": "Write",
                 "tool_input": {"file_path": path, "content": text}}
        self.assertNotIn('"deny"', self.hook("loop_gate.py", given, "hook"), path)
        write(os.path.dirname(path), os.path.basename(path), text)

    def agent(self, name, stage, work=lambda: "done", task=None, findings=None, head=None, prompt=None, model="opus"):
        """An Agent call: the run-log hook before it, the made-up agent's work, the hook after it; its reply."""
        self.calls += 1
        words = " ".join(["RUN-LOG: spec=SPEC", f"stage={stage}", f"agent={name}"] + [
            f"{key}={value}" for key, value in (("task", task), ("findings", findings), ("head", head)) if value])
        call = {"tool_name": "Agent", "tool_use_id": f"toolu_{self.calls}", "tool_input": {
            "subagent_type": f"engineering-loop:{name}", "description": name, "model": model,
            "prompt": prompt or self.fill(f"Do your job.\n{words}")}}
        self.assertIn("started", self.hook("run_log_hook.py", call, "pre"), name)
        reply = work()
        answer = {"status": "completed", "content": [{"type": "text", "text": reply}], "totalTokens": 9000,
                  "totalDurationMs": 60000}
        said = self.hook("run_log_hook.py", {**call, "tool_response": answer}, "post")
        self.assertNotIn("not recorded", said, name)
        return reply

    def reviewed(self, name, stage, findings, reply, task=None, head=None, work=lambda: None):
        """An agent that returns findings, and its reply saved as `run-log.md` says; the save records its end."""
        self.agent(name, stage, lambda: (work(), reply)[1], task, findings, head)
        kept = "SPEC/.run/reply-" + (f"{task}-" if task else "") + os.path.basename(findings)
        self.file(kept, reply)
        self.assertIn("closed by the save", self.py("collect_run_summary.py", f"save-findings SPEC {findings} --file {kept}"))

    def notes(self, word, *names):
        """Commit files of the specs repo, as `specs-repo.md` prints it."""
        files = " ".join(f"SPEC/{name}" for name in names)
        self.sh(f"git -C SPECS add -- {files}")
        self.sh(f'git -C SPECS commit -q -m "chore: notes tool top {word}" -- {files}')

    def listed_records(self):
        """Return the spec folder's files that `specs-repo.md` names in its commit line and that exist."""
        with open(os.path.join(SCRIPTS, "..", "skills", "rules", "references", "specs-repo.md"), encoding="utf-8") as handle:
            line = re.search(r"add -- (\[spec-folder\][^`]*)`", handle.read()).group(1)
        names = re.findall(r"\[spec-folder\]/(\S+)", line)
        return [name for name in names if os.path.exists(os.path.join(self.top, name))]

    def progress(self, stage, more=""):
        self.py("collect_run_summary.py", f"progress SPEC --render --stage {stage} --set-state running {more}".rstrip())

    def committed(self, task, *files, tests=False):
        """Check, add and commit a task's files with the subject the program writes; return the commit."""
        self.py("loop_gate.py", "check commit")
        self.sh("git add " + " ".join(files))
        out = self.py("render_task_extract.py", f"SPEC --task {task} --message top{' --tests' if tests else ''}")
        self.sh(re.search(r"^git commit .*$", out, re.M).group(0))
        return self.git("rev-parse", "HEAD")

    def red(self, task, path, name, out):
        """Record a new test's red run with the runner's own line."""
        line = re.search(rf"^(?:FAIL|ERROR): {name} .*$", out, re.M).group(0)
        self.record(f'red --task {task} --test {path}::{name} --output "{line}"')

    def unprinted(self):
        """Return what the lead typed of the plugin's scripts that neither a skill's text nor the script's own --help
        prints: a command word or an option."""
        texts, found, said = [], set(), {}
        for path in glob.glob(os.path.join(SKILLS, "**", "*.md"), recursive=True):
            with open(path, encoding="utf-8") as handle:
                texts.append(handle.read())
        for line in self.typed:
            for script, rest in re.findall(r"(?:/scripts|\$S)/(\w+\.py)[\"']? (.*)", line):
                words = shlex.split(rest)
                asked = [word for word in words if word.startswith("--")] + [
                    word for word in words[:1] if re.fullmatch(r"[a-z-]+", word)]
                known = "\n".join(text for text in texts if script in text)
                if not known:
                    found.add(script)
                for word in asked:
                    if word not in known and script not in said:
                        said[script] = "".join(run_script(script, *words[:1], "--help")[1:])
                    if word not in known + said.get(script, ""):
                        found.add(f"{script} {word}")
        return sorted(found)

    # the stages

    def start(self):
        """`run/references/full.md`, steps 0 and 1."""
        self.py("loop_paths.py", "show")
        self.py("check_settings.py", "check")
        self.py("loop_features.py", "list --open")
        self.py("loop_features.py", "split add --single")
        self.py("loop_features.py", "add --name top --split single")
        self.py("run_models.py", "record SPEC --model-explore haiku --model-write sonnet --model-review opus "
                                 "--model-lead opus")
        self.sh("git checkout -b loop/top")
        self.names["BASE"] = self.git("rev-parse", "HEAD")
        self.record('guardrails --policies "none (instructions only)"')
        self.record("lead --model opus")

    def spec(self):
        self.progress("spec")
        self.file("SPEC/spec.md", SPEC)
        self.py("check_coverage.py", "SPEC --stage spec")
        self.reviewed("spec-critic-agent", "spec", "SPEC/.run/handoff/findings-spec.md",
                      "none: every requirement can be tested\nplanner: yes\nfindings: 0 blocking, 0 non-blocking\n")
        self.notes("spec", "spec.md")

    def plan(self, text=PLAN, tasks=("T01",)):
        """The plan stage; a second time for the fix task, which the challenger reads."""
        self.agent("planner-agent", "plan", lambda: self.file("SPEC/plan.md", text) or "plan.md written", model="sonnet")
        if len(tasks) > 1:
            self.sh("mv SPEC/.run/plan-review.json SPEC/.run/plan-review.prev.json")
        review = {"stage": "plan", "tasks": [{"id": task} for task in tasks], "findings": [], "verdict": "ok"}
        self.agent("plan-reviewer-agent", "plan",
                   lambda: self.file("SPEC/.run/plan-review.json", json.dumps(review)) or "ok, 0 findings")
        self.py("check_coverage.py", "SPEC --seal")
        out = self.py("check_coverage.py", "SPEC --stage plan")
        if "plan challenger: skipped" in out:
            self.record('skip --stage plan --agent plan-challenger-agent --why "small class"')
        else:
            self.reviewed("plan-challenger-agent", "plan", "SPEC/.run/handoff/findings-plan.md",
                          CLEAN.format(what="read the new task against the plan"))
        self.notes("plan", "plan.md")
        self.progress("plan")
        return out

    def baseline(self):
        """`before-first-task.md`: the suite before any task, its red test named with its failing line."""
        out = self.sh(SUITE, 1)
        self.old = re.search(r"^FAIL: .*$", out, re.M).group(0)
        self.file("SPEC/.run/handoff/baseline.log", out)
        self.file("SPEC/.run/handoff/baseline.md", self.old + "\n")

    def suite(self):
        """The whole suite once more: only the old test is red, with its old line."""
        out = self.sh(SUITE, 1)
        self.assertEqual(re.findall(r"^(?:FAIL|ERROR): .*$", out, re.M), [self.old])
        return out

    def with_tests(self, task, files, new, pins=()):
        """Build step 3 of a small task: tests written, run red, recorded, committed and locked."""
        self.names["TASK_BASE"] = self.git("rev-parse", "HEAD")
        self.py("render_task_extract.py", f"SPEC --task {task}")
        self.py("select_checks.py", f"plan SPEC/plan.md --task {task} --section Tests "
                                    f"--out SPEC/.run/handoff/{task}/handed-Tests.md")
        self.agent("builder-agent", "build", lambda: [self.file(*item) for item in files.items()] and "tests written",
                   task, model="sonnet")
        out = self.sh("python3 -m unittest " + " ".join(files), 1)
        for path, name in new:
            self.red(task, path, name, out)
        commit = self.committed(task, *files, tests=True)
        self.py("check_tests_locked.py", " ".join([f"lock SPEC --task {task} --commit {commit}",
                                                   *(f"--pin {name}" for name in pins)]))
        self.notes(f"{task} tests locked", "tests-lock.json")
        return commit

    def corrected(self, task, path, why):
        """`tests-first.md`, a test that must be corrected later: recorded, approved, locked, then committed."""
        manifest = f"SPEC/.run/handoff/{task}/correction.json"
        self.py("check_tests_locked.py", f"record --manifest {manifest}")
        out = self.sh(f'S="SCRIPTS"; python3 "$S/agent_seal_ask.py" ask SPEC --task {task} --repo REPO {path}')
        self.agent("reviewer-agent", "build", lambda: "APPROVE\nThe change is right and weakens nothing.\n",
                   prompt=out[out.index("RUN-LOG: "):])
        self.py("check_tests_locked.py", f'lock SPEC --task {task} --manifest {manifest} --reason "{why}" '
                                         "--approved-by reviewer-agent")
        self.notes(f"{task} tests locked", "tests-lock.json")
        return self.committed(task, path, tests=True)

    def coded(self, task, code):
        """Build steps 4 and 5: the code, then the lead's own checks."""
        self.agent("builder-agent", "build", lambda: self.file("top.py", code) or "code written", task, model="sonnet")
        self.file(f"SPEC/.run/handoff/{task}/suite.log", self.suite())
        self.sh("python3 -m compileall -q top.py tests")
        self.py("check_task.py", f"SPEC --task {task} --base {self.names['TASK_BASE']} --tail 40")

    def finished(self, task, commits, files):
        """Build step 8: the task's commit and its record."""
        self.sh("git status")
        commits = [*commits, self.committed(task, "top.py")]
        self.record(f"task --task {task} --path small --declared {files} --actual {files} "
                    + " ".join(f"--commit {commit[:7]}" for commit in commits))
        self.progress("build")

    def first_task(self):
        """T01: the reviewer finds a wrong behaviour, and its test goes into the locked file."""
        path, name = "tests/test_top.py", "Top"
        locked = self.with_tests("T01", {path: tests("A number of words.", name, R1, R2), "tests/test_top_pin.py": PIN},
                             [(path, "test_r1_only_the_most_frequent"), (path, "test_r2_below_one")],
                             pins=["tests/test_top_pin.py"])
        self.coded("T01", CODE)
        review = "SPEC/.run/handoff/T01/findings-review.md"
        self.reviewed("reviewer-agent", "build", review, FINDING, "T01",
                      work=lambda: self.py("loop_git.py", f"diff REPO {self.names['TASK_BASE']}"))
        self.record("finding-check --task T01 --reproduced 1 --security-routed 0 --sent-back 0")
        self.record("fix-round --stage build --task T01")
        self.agent("builder-agent", "build", lambda: self.file(path, tests("A number of words.", name, R1, R2, MORE))
                   or "one new test", "T01", model="sonnet")
        self.red("T01", path, "test_r1_more_than_there_are", self.sh(f"python3 -m unittest {path}", 1))
        more = self.corrected("T01", path, "the finding of the task review")
        self.coded("T01", FIXED)
        self.reviewed("reviewer-agent", "build", review.replace(".md", "-round2.md"), CLEAN.format(
            what="the finding is fixed, the new test shows it"), "T01")
        self.finished("T01", [locked, more], 3)

    def fix_task(self):
        """T02, ordered by the failed verify: its first test expects words the spec does not have, and is corrected."""
        path, name = "tests/test_top_number.py", "test_r2_a_word"
        locked = self.with_tests("T02", {path: tests("No number.", "Number", case(name, WORD.format(words="a number")))},
                             [(path, name)])
        self.agent("builder-agent", "build", lambda: self.file("top.py", NUMBER) or "TEST DISPUTE: R2 says 1 or more",
                   "T02", model="sonnet")
        self.agent("builder-agent", "build", lambda: self.file(path, tests("No number.", "Number", case(
            name, WORD.format(words="1 or more")))) or "test corrected", "T02", model="sonnet")
        right = self.corrected("T02", path, "R2 says 1 or more")
        self.coded("T02", NUMBER)
        self.reviewed("reviewer-agent", "build", "SPEC/.run/handoff/T02/findings-review.md",
                      CLEAN.format(what="one condition, as the task says"), "T02")
        self.finished("T02", [locked, right], 2)

    def branch_review(self):
        """`branch-review.md`: two tasks, so the whole diff is read once, with a verdict on the non-blocking line."""
        line = FINDING.splitlines()[1]
        self.file("SPEC/.run/handoff/branch/non-blocking.md", line + "\n")
        self.py("select_checks.py", "diff --base BASE --section Review --out SPEC/.run/handoff/branch/handed-review.md")
        found = CLEAN.format(what="the two tasks fit together")
        self.agent("reviewer-agent", "build", lambda: f"{found}\n## Verdicts\nleave: {line}\n",
                   findings="SPEC/.run/handoff/branch/findings-review.md")
        self.file("SPEC/.run/reply-whole-findings-review.md", f"{found}\n## Verdicts\nleave: {line}\n")
        self.file("SPEC/.run/reply-findings-review.md", found)
        self.py("collect_run_summary.py", "save-findings SPEC SPEC/.run/handoff/branch/findings-review.md "
                                          "--file SPEC/.run/reply-findings-review.md")
        self.file("SPEC/.run/handoff/branch/triage.md", f"leave: {line}\n")
        self.py("collect_run_summary.py", "triage SPEC")

    def verified(self, cycle, number, passed):
        """The verify stage: a fresh checkout, the verifier and its broken copy for the pin test, the evidence."""
        self.sh("git fetch")
        self.sh("git merge --no-edit origin/main")
        out = self.py("verify_checkout.py", "prepare")
        self.names["CHECKOUT"], self.names["HEAD_ID"] = (
            re.search(rf"^{word}: (.*)$", out, re.M).group(1) for word in ("checkout", "commit"))
        stamp = self.py("verify_record.py", "stamp SPEC").strip()
        self.py("select_checks.py", "diff --base BASE --section Verify --out SPEC/.run/handoff/verify/handed-packs.md")
        self.py("collect_run_summary.py", "red-runs SPEC")
        self.agent("verifier-agent", "verify", lambda: self.verifier(stamp, number, passed))
        self.py("verify_checkout.py", "status CHECKOUT")
        self.py("verify_record.py", "seal SPEC")
        self.py("verify_record.py", "check SPEC")
        self.assertIn(self.old, self.sh(f"cd CHECKOUT && {SUITE}", 1))
        self.evidence(cycle)
        self.progress("verify", f'--set-cycle "{cycle} of 2" --set-verification "current for commit HEAD_ID"')
        self.notes("verify", *self.listed_records())

    def verifier(self, stamp, number, passed):
        """The verifier's work, with the commands of its own file."""
        self.sh("cd CHECKOUT && git rev-parse HEAD")
        log = "SPEC/.run/handoff/verify/suite.log"
        out = self.py("run_in_checkout.py", f"--log {log} CHECKOUT {SUITE}", 1)
        self.py("loop_git.py", "diff CHECKOUT BASE HEAD_ID")
        self.py("check_tests_locked.py", "verify-lock SPEC")
        ran = {name: " ".join(re.search(r"Ran \d+ tests? in \S+s\s+OK", self.sh(
            f"cd CHECKOUT && python3 -m unittest tests/{name}.py")).group(0).split())
            for name in ("test_top", "test_top_pin", *(["test_top_number"] if passed == 3 else []))}
        self.file("CHECKOUT/build/scratch/top.py", NUMBER.replace("return found\n", "return found[:1]\n"))
        broken = self.py("run_in_checkout.py", "CHECKOUT python3 -m unittest discover -s build/scratch/tests "
                                               "-t build/scratch", 1)
        self.assertIn("FAIL: test_r3_every_word", broken)
        self.assertNotIn("ImportError", broken)
        count = int(re.search(r"Ran (\d+) tests", out).group(1)) - 1
        self.file("SPEC/verify.md", VERIFY.format(
            stamp=stamp, suite=SUITE, count=count, old=self.old, passed=passed, failed=3 - passed, top=ran["test_top"],
            pin=ran["test_top_pin"], number=number.format(ran=ran.get("test_top_number"))))
        return "verify.md written"

    def evidence(self, cycle):
        """Step 5a: the listing, then its answers under the name the step prints."""
        listing = self.agent("reviewer-agent", "verify", lambda: "1 items listed\n1. top.py:11 [new-knob, tier B] the "
                             "diff adds the parameter most\n\n## Not checked\n- none\n")
        self.file("SPEC/.run/reply-evidence.md", listing)
        self.py("collect_run_summary.py", "save-evidence SPEC --file SPEC/.run/reply-evidence.md")
        self.reviewed("reviewer-agent", "verify", ".run/handoff/branch/findings-evidence"
                      + ("" if cycle == 1 else f"-round{cycle}") + ".md",
                      "non-blocking: top.py:11 evidence 1: keep: R1 asks for this argument\n"
                      "findings: 0 blocking, 1 non-blocking\n")

    def ship(self):
        """The ship stage, to a pull request that is handed over open."""
        self.record("stage --stage ship")
        self.py("collect_run_summary.py", 'write SPEC --ci-state unknown --ci-detail "CI not started"')
        self.notes("run summary", "run-summary.md")
        self.sh("git push -u origin loop/top")
        self.py("loop_gate.py", "check pr")
        self.sh("gh pr list --head loop/top --state all --json number,state,isCrossRepository,headRepositoryOwner,"
                "headRepository")
        self.file("SPEC/.run/handoff/pr-body.md", f"Goal: only the most frequent words\n\n- R1, R2, R3: pass\n\nRed before "
                  f"this work: {self.old}\nVerified commit {self.names['HEAD_ID']}\n")
        self.sh('gh pr create --title "feat: [top] top" --body-file SPEC/.run/handoff/pr-body.md')
        self.py("select_checks.py", "diff --base BASE --section Code --section Review --only security,dependencies "
                                    "--out SPEC/.run/handed-close.md")
        close = "SPEC/.run/handoff/close/findings-close-security.md"
        self.reviewed("close-security-reviewer-agent", "ship", close, CLEAN.format(what="the whole change, one check"),
                      head=self.names["HEAD_ID"], work=lambda: self.py("loop_git.py", "diff REPO BASE HEAD"))
        self.py("collect_run_summary.py", "progress SPEC --render --stage ship "
                                          '--set-merge-policy "pr-only (only a person merges into the default branch)"')
        self.py("loop_gate.py", "check pr")
        self.py("collect_run_summary.py", f'write SPEC --result "PR open #7; verified {self.names["HEAD_ID"]}" '
                                          f'--ci-state not-run --ci-detail "no workflow" --left-open "{self.old}"')
        self.py("keep_run_log.py", "SPEC")
        self.notes("run summary", "run-summary.md", "run-log.jsonl")
        self.py("keep_run_log.py", "SPEC --remove-run")
