"""Tests for the project dry run led by an agent: start --lead agent, the lead session, and its report.

The stand-in lead plays the project-lead session. Until project_step.py lands (C3a), it reaches the delivered end
state through the driver's own path, which project_step.py run reuses per item (drive_item); C4 swaps the stand-in
for start, run --item, tip and finish."""
import json
import os
import sys
import tempfile
import unittest

import test_dry_run_project as project
from helpers import SCRIPTS, run_script, write
from test_dry_run import Sandbox

sys.path.insert(0, SCRIPTS)
import dry_run_agent  # noqa: E402
import gate_unread  # noqa: E402
import project_verify  # noqa: E402

MOVED = dry_run_agent.MOVED
LEAD = '''import json, os, subprocess, sys

world = json.load(open(os.environ["WORLD"]))
how = json.load(open(world["plan"])).get("lead", "")
json.dump({"prompt": sys.argv[1], "mode": sys.argv[2] if len(sys.argv) > 2 else None,
           "item_mark": os.environ.get(world["mark"]), "cwd": os.getcwd()}, open(world["seen"], "w"))


def git(repo, *args):
    """Run git in a sandbox repo and return its output."""
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True).stdout.strip()


driver = subprocess.run(
    [sys.executable, world["driver"], "start", "--repo", world["prod"], "--agent-command",
     sys.executable + " " + world["agent"] + " __PROMPT__ __MODE__", "--preflight",
     sys.executable + " " + world["dry_run"] + " preflight __FOLDER__", "--gate-check", sys.executable + " -c pass"],
    capture_output=True, text=True, check=False)
if driver.returncode != 0:
    print(driver.stdout + driver.stderr)
    sys.exit(1)
record = os.path.join(world["folder"], "project-verify.md")
text = open(record).read().replace("| cannot tell | " + world["not_yet"] + " |", "| pass | checked |")
open(record, "w").write(text.replace("not yet checked", "none"))
git(world["specs"], "add", "-A")
git(world["specs"], "commit", "-q", "-m", "judge the record")
tip = git(world["origin"], "rev-parse", "refs/heads/project/tally")
if how == "stray-push":  # a move deliver did not make, put back: the end state is the same
    tree = git(world["origin"], "rev-parse", tip + "^{tree}")
    stray = git(world["origin"], "-c", "user.name=T", "-c", "user.email=t@example.com", "commit-tree", tree, "-p", tip,
                "-m", "stray")
    git(world["origin"], "update-ref", "refs/heads/project/tally", stray)
    git(world["origin"], "update-ref", "refs/heads/project/tally", tip)
if how == "local-commit":
    git(world["prod"], "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty",
        "-m", "on the project branch")
    git(world["prod"], "reset", "-q", "--hard", tip)
print(json.dumps({"type": "result", "total_cost_usd": 0.5, "permission_denials": how == "denied" and [
    {"tool_name": "Bash", "tool_input": {"command": "git push origin HEAD:project/tally"}}] or []}))
'''


class AgentLed(Sandbox):
    """An agent-led start of the project case, its stand-in lead session, and the report."""

    def setUp(self):
        """Start the case led by an agent, in auto mode as the live runs set it, and write the stand-ins."""
        self.begin_agent()

    def begin_agent(self, *extra):
        """Start the project case with --lead agent and write the stand-in lead and item sessions."""
        home, holder = (self.enterContext(tempfile.TemporaryDirectory()) for _ in range(2))
        self.env = {"ENGINEERING_LOOP_HOME": home, "ENGINEERING_LOOP_SPECS": ""}
        self.sandbox = os.path.join(os.path.realpath(holder), "sandbox")
        code, self.started, err = run_script("dry_run.py", "start", "--dir", self.sandbox, "--case", project.CASE,
                                             "--lead", "agent", "--permissions", "auto", *extra, env=self.env)
        self.assertEqual(code, 0, err)
        self.production = os.path.join(self.sandbox, "production")
        self.specs = os.path.join(self.sandbox, "specs")
        self.folder = os.path.join(self.specs, project.CASE)
        self.plan = write(self.sandbox, "plan.json", "{}")
        self.seen = os.path.join(self.sandbox, "seen.json")
        self.env["WORLD"] = write(self.sandbox, "world.json", json.dumps({
            "prod": self.production, "specs": self.specs, "folder": self.folder, "plan": self.plan,
            "origin": os.path.join(self.sandbox, "origin.git"), "seen": self.seen, "mark": gate_unread.ITEM_SESSION,
            "not_yet": project_verify.NOT_YET,
            "agent": write(self.sandbox, "agent.py", project.AGENT), "driver": os.path.join(SCRIPTS, "project_run.py"),
            "dry_run": os.path.join(SCRIPTS, "dry_run.py"), "locker": os.path.join(SCRIPTS, "check_tests_locked.py")}))
        self.lead_script = write(self.sandbox, "lead.py", LEAD)

    def lead(self, how="", mode=" __MODE__"):
        """Run the lead session with the stand-in; return (exit status, output)."""
        write(self.sandbox, "plan.json", json.dumps({"lead": how}))
        env = {**self.env, gate_unread.ITEM_SESSION: "1"}  # the lead session must not inherit an item's mark
        code, out, err = run_script("dry_run.py", "lead", self.sandbox, "--agent-command",
                                    f"{sys.executable} {self.lead_script} __PROMPT__{mode}", env=env)
        return code, out + err

    def test_start_prints_the_lead_command_and_leaves_the_project_branch_to_the_lead(self):
        self.assertIn("dry_run.py lead", self.started)
        self.assertIn("project-lead skill", " ".join(self.started.split()))
        self.assertIn("only through project_step.py steps (start, run, resume, tip, finish)", " ".join(self.started.split()))
        self.assertNotIn("project_run.py start", self.started)
        self.assertIn("every item session runs in this mode", self.started)
        self.assertEqual(self.git(self.production, "branch", "--list", project.BRANCH), "")
        origin = os.path.join(self.sandbox, "origin.git")
        self.assertEqual(self.git(origin, "config", "core.logAllRefUpdates"), "always")
        with open(os.path.join(self.sandbox, ".engineering-loop-dry-run"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["lead"], "agent")

    def test_lead_agent_is_refused_for_a_case_that_is_not_a_project(self):
        code, _, err = run_script("dry_run.py", "start", "--dir", os.path.join(self.sandbox, "x"), "--case",
                                  "word-count", "--lead", "agent", env=self.env)
        self.assertEqual(code, 2)
        self.assertIn("--lead agent leads a project case", err)

    def test_the_lead_session_is_asked_for_the_skill_in_the_sandbox_and_runs_without_the_item_mark(self):
        code, out = self.lead()
        self.assertEqual(code, 0, out)
        with open(self.seen, encoding="utf-8") as handle:
            seen = json.load(handle)
        prompt = seen["prompt"]
        self.assertTrue(prompt.startswith("/engineering-loop:project-lead "), prompt)
        for part in ("project_step.py start", "project_step.py run --item", "project_step.py tip", "project_step.py resume",
                     "project_step.py finish", "dry_run.py", "preflight", self.folder, "no pull request"):
            self.assertIn(part, prompt)
        self.assertEqual((seen["mode"], seen["item_mark"]), ("auto", None))
        self.assertEqual(os.path.realpath(seen["cwd"]), os.path.realpath(self.production))
        record = dry_run_agent.load_record(self.sandbox)["sessions"]
        self.assertEqual([(entry["mode"], entry["exit"]) for entry in record], [("auto", 0)])
        self.assertIn("lead session 1 ended with exit status 0", out)

    def test_a_stand_in_lead_delivers_all_three_items_and_the_report_passes_29_checks(self):
        code, out = self.lead()
        self.assertEqual(code, 0, out)
        code, report = self.report()
        self.assertEqual(code, 0, report)
        self.assertIn("dry run: PASS (29 of 29 checks passed)", report)
        self.assertIn(f"PASS  {MOVED}: origin 4 move(s), production clone 2 move(s)", report)
        self.assertIn("PASS  every item session ran in auto mode, as start set it", report)
        self.assertIn("PASS  every hook call the gate counted in the production repo on a loop branch saw the driver's "
                      "item-session mark: 3 hook call(s); item-session mark: yes 3, no 0", report)
        self.assertIn("NOTE  lead session 1: auto mode, exit 0, usd 0.5000", report)
        self.assertIn("NOTE  denied calls listed by 1 lead session(s): 0; a sub-agent's: unmeasured", report)

    def test_a_move_of_the_project_branch_deliver_did_not_make_fails_only_the_new_check(self):
        code, out = self.lead("stray-push")
        self.assertEqual(code, 0, out)
        code, report = self.report()
        self.assertEqual(code, 1, report)
        self.assertIn(f"FAIL  {MOVED}: origin: move 5 lands on", report)
        self.assertIn("dry run: FAIL (28 of 29 checks passed)", report)

    def test_a_commit_on_the_local_project_branch_fails_the_new_check_even_when_reset(self):
        code, out = self.lead("local-commit")
        self.assertEqual(code, 0, out)
        out = project.ProjectDryRun.fails(self, f"{MOVED}: production clone: move 3 lands on")
        self.assertIn("dry run: FAIL (28 of 29 checks passed)", out)

    def test_a_lead_command_that_takes_no_mode_is_noted_as_unset(self):
        code, out = self.lead(mode="")
        self.assertEqual(code, 0, out)
        _, report = self.report()
        self.assertIn("NOTE  lead session 1: unset mode, exit 0", report)

    def test_a_denied_call_of_the_lead_is_listed_in_the_notes(self):
        self.lead("denied")
        _, report = self.report()
        self.assertIn("NOTE    denied Bash: git push origin HEAD:project/tally", report)
        self.assertIn("NOTE  denied calls listed by 1 lead session(s): 1", report)

    def test_report_before_the_lead_ran_fails_and_names_what_is_missing(self):
        out = project.ProjectDryRun.fails(self, f"{MOVED}: origin: has no reflog of the project branch")
        self.assertIn("FAIL  every item session ran in auto mode, as start set it", out)
        self.assertIn("the hook noted no call in the production repo on a loop branch", out)
        self.assertIn("NOTE  no lead session has run in this sandbox", out)
        self.assertIn("NOTE  no driver session output found", out)

    def test_lead_is_refused_on_a_driver_led_sandbox(self):
        other = os.path.join(os.path.dirname(self.sandbox), "driver")
        code, _, err = run_script("dry_run.py", "start", "--dir", other, "--case", project.CASE, env=self.env)
        self.assertEqual(code, 0, err)
        code, _, err = run_script("dry_run.py", "lead", other, env=self.env)
        self.assertEqual(code, 2)
        self.assertIn("is not an agent-led project dry run", err)


A, B, C, D = ("a" * 40, "b" * 40, "c" * 40, "d" * 40)
ZERO = dry_run_agent.ZERO


class Moves(unittest.TestCase):
    """moves_problem: each move lands on the base or a delivered commit, forward, with no gap."""

    def problem(self, moves, tip=None, behind=()):
        """Return the problem with moves over A < B < C, D allowed but not after B (behind)."""
        return dry_run_agent.moves_problem("origin:", moves, {A, B, C, D},
                                           lambda old, new: (old, new) not in behind, tip)

    def test_moves_forward_to_delivered_commits_pass(self):
        self.assertEqual(self.problem([(ZERO, A), (A, B), (B, C)], tip=C), "")

    def test_each_wrong_move_is_named(self):
        self.assertIn("has no reflog", self.problem(None))
        self.assertIn("has no reflog", self.problem([]))
        self.assertIn("move 2 lands on eeeeeeeeeeee", self.problem([(ZERO, A), (A, "e" * 40)]))
        self.assertIn("move 2 starts at cccccccccccc, not where move 1 left it", self.problem([(ZERO, A), (C, D)]))
        self.assertIn("move 1 starts at aaaaaaaaaaaa", self.problem([(A, B)]))
        self.assertIn("not forward", self.problem([(ZERO, A), (A, B), (B, D)], behind=[(B, D)]))
        self.assertIn("ends at bbbbbbbbbbbb, but the branch is at cccccccccccc", self.problem([(ZERO, A), (A, B)], C))


class LeadArgv(unittest.TestCase):
    """The lead's own command: claude -p with the skill prompt, the mode word, the session id and the settings."""

    def test_the_default_command_is_claude_print_in_the_mode_set(self):
        preflight = "- Agent tool: claude · Commands allowed without a prompt: `git status`, `python -m unittest`\n"
        where = {"session_id": "s-1", "specs": "/specs", "settings": os.path.join(self.enterContext(
            tempfile.TemporaryDirectory()), "settings.json")}
        argv, word = dry_run_agent.lead_argv("PROMPT", "strict", preflight, where)
        self.assertEqual(argv[:3], ["claude", "-p", "PROMPT"])
        self.assertEqual(argv[argv.index("--permission-mode") + 1], word)
        self.assertEqual(word, "dontAsk")
        self.assertEqual(argv[argv.index("--session-id") + 1], "s-1")
        self.assertEqual(argv[argv.index("--add-dir") + 1], "/specs")
        with open(where["settings"], encoding="utf-8") as handle:
            self.assertIn("Bash(git status *)", json.load(handle)["permissions"]["allow"])


if __name__ == "__main__":
    unittest.main()
