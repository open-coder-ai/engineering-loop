"""Tests for the project dry run led by an agent: start --lead agent, the lead session, and its report.

The stand-in lead plays the project-lead session: it runs project_step.py start, tip, run --item for each item, resume
after a cut-off run, and finish, as the skill says. Only the item sessions and the gate's merge check are stand-ins,
given to the step by a test wrapper (project_step.py takes no override); the preflight is the sandbox's own, which the
step picks itself for a sandbox dry_run.py start recorded."""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

import test_dry_run_project as project
from helpers import PY, SCRIPTS, run_script, script_command, stand_in, write
from test_dry_run import Sandbox

sys.path.insert(0, SCRIPTS)
import dry_run  # noqa: E402
import dry_run_agent  # noqa: E402
import person_step  # noqa: E402
import gate_unread  # noqa: E402
import project_run  # noqa: E402
import project_verify  # noqa: E402

MOVED = dry_run_agent.MOVED
MARKS = dry_run_agent.MARKS
# The stand-in item session sends its hook call with its own session_id, as a real session's hook input has it: the
# id is read from the item's marker file, which the step writes before it starts the session.
HOOK = 'hook = {"hook_event_name": "PreToolUse", '
RESULT = 'print(json.dumps({"usage": {"input_tokens": 10, "output_tokens": 5}}))'  # its result, as a session's has it
WITH_RESULT = 'print(json.dumps({"session_id": hook["session_id"], "usage": {"input_tokens": 10, "output_tokens": 5}}))'
WITH_ID = ('import glob\nhook = {"session_id": json.load(open(glob.glob(os.path.join(os.environ["ENGINEERING_LOOP_HOME"], '
           '"project-run", "*-sessions", item + ".session.json"))[0]))["session_id"], "hook_event_name": "PreToolUse", ')
LEAD = '''import json, os, signal, subprocess, sys, time

world = json.load(open(os.environ["WORLD"]))
how = json.load(open(world["plan"])).get("lead", "")
json.dump({"prompt": sys.argv[1], "mode": sys.argv[2] if len(sys.argv) > 2 else None,
           "usd": sys.argv[3] if len(sys.argv) > 3 else None, "specs_env": os.environ.get("ENGINEERING_LOOP_SPECS"),
           "stdin_is_null": os.path.samestat(os.fstat(0), os.stat(os.devnull)),
           "item_mark": os.environ.get(world["mark"]), "cwd": os.getcwd()}, open(world["seen"], "w"))


def git(repo, *args):
    """Run git in a sandbox repo and return its output."""
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True).stdout.strip()


def step(*words, agent="agent"):
    """Run one project_step.py step in the production repo with the stand-in item sessions; return what it did."""
    return subprocess.run([sys.executable, world["step"], world[agent], *words, "--repo", world["prod"],
                           "--model-agents", "sonnet", "--model-lead", "sonnet"],
                          capture_output=True, text=True, check=False)


def status():
    """Return the project's status.json."""
    return json.load(open(os.path.join(world["folder"], "project", "status.json")))


def must(code, *words, agent="agent"):
    """Run a step and end the lead session when its exit is not the one expected."""
    done = step(*words, agent=agent)
    if done.returncode != code:
        print(" ".join(words), "exit", done.returncode, "not", code, done.stdout + done.stderr)
        sys.exit(1)


must(0, "start")
must(0, "tip")
for item in list(status()["items"]):
    if how == "resume" and item == "W002":  # the run is cut off while its item session runs: 130, nothing delivered
        # Windows: the stand-in's os.kill is TerminateProcess, which no step can handle: it exits with the number
        must(int(signal.SIGTERM) if os.name == "nt" else 130, "run", "--item", item, agent="stopper")
        if [entry["state"] for entry in status()["items"].values()].count("merged") != 1:
            print("the run that should be cut off after one item was not")
            sys.exit(1)
        must(0, "resume")
        must(0, "tip")
    must(0, "run", "--item", item)
    must(0, "tip")
must(0, "finish")
record = os.path.join(world["folder"], "project-verify.md")
text = open(record).read().replace("| cannot tell | " + world["not_yet"] + " |", "| pass | checked |")
open(record, "w").write(text.replace("not yet checked", "none"))
git(world["specs"], "add", "-A")
git(world["specs"], "commit", "-q", "-m", "judge the record")
tip = git(world["origin"], "rev-parse", "refs/heads/project/tally")
if how in ("stray-push", "marker-says-driver"):  # a move no step made, put back: the end state is the same
    tree = git(world["origin"], "rev-parse", tip + "^{tree}")
    stray = git(world["origin"], "-c", "user.name=T", "-c", "user.email=t@example.com", "commit-tree", tree, "-p", tip,
                "-m", "stray")
    git(world["origin"], "update-ref", "refs/heads/project/tally", stray)
    git(world["origin"], "update-ref", "refs/heads/project/tally", tip)
if how == "marker-says-driver":  # the lead rewrites the sandbox's marker file, which it can reach
    marker = os.path.join(os.path.dirname(world["origin"]), ".engineering-loop-dry-run")
    mark = json.load(open(marker))
    json.dump({**mark, "lead": "driver"}, open(marker, "w"))
if how == "origin-recreate":  # a stray commit, the branch deleted in the origin, the tip pushed back
    git(world["prod"], "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty",
        "-m", "stray")
    git(world["prod"], "push", "-q", "origin", "HEAD:refs/heads/project/tally")
    git(world["prod"], "push", "-q", "origin", ":refs/heads/project/tally")
    git(world["prod"], "push", "-q", "origin", tip + ":refs/heads/project/tally")
    git(world["prod"], "reset", "-q", "--hard", tip)
if how == "local-recreate":  # a commit, the local branch deleted, then made again at the tip
    git(world["prod"], "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty",
        "-m", "on the project branch")
    git(world["prod"], "checkout", "-q", "--detach")
    git(world["prod"], "branch", "-q", "-D", "project/tally")
    git(world["prod"], "checkout", "-q", "-b", "project/tally", tip)
if how == "local-commit":
    git(world["prod"], "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty",
        "-m", "on the project branch")
    git(world["prod"], "reset", "-q", "--hard", tip)
print(json.dumps({"type": "result", "total_cost_usd": 0.5, "permission_denials": how == "denied" and [
    {"tool_name": "Bash", "tool_input": {"command": "git push origin HEAD:project/tally"}}] or []}))
'''


# The stand-in that cuts its run step off, as a closed terminal does, while its session runs: once the step has the
# session on record (its id among the item's session_ids in status.json) and has let go of the project lock it wrote
# that record under. A signal sent at once lands in the launch, before the record, and the run holds one session
# fewer; one sent while the step releases the lock skips the step's end of the session, which then outlives the step.
STOPPER = '''import glob, json, os, re, signal, sys, time

world = json.load(open(os.environ["WORLD"]))
item = re.search(r"--item (\\S+)", sys.argv[1]).group(1)
mark = glob.glob(os.path.join(os.environ["ENGINEERING_LOOP_HOME"], "project-run", "*-sessions", item + ".session.json"))
session_id = json.load(open(mark[0]))["session_id"]
lock = os.path.dirname(mark[0])[:-len("-sessions")] + ".lock"


def recorded():
    """Say whether this session is on the item's record and the step that wrote it no longer holds the lock."""
    try:
        held = json.load(open(os.path.join(world["folder"], "project", "status.json")))["items"][item]
    except (OSError, ValueError, KeyError):
        return False
    if session_id not in held.get("session_ids", []):
        return False
    try:
        return json.load(open(lock)).get("pid") != os.getppid()
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return False


deadline = time.monotonic() + 600  # never recorded: the cut-off comes anyway, and the test names what it found
while time.monotonic() < deadline and not recorded():
    time.sleep(0.05)
os.kill(os.getppid(), signal.SIGTERM)  # the run step is cut off; it ends this session
if os.name != "nt":  # Windows: the step is gone at once and ends nothing, so this session ends itself
    time.sleep(600)  # the step ends this session long before; ending by itself would read as a finished session
'''
# The stand-in item sessions and merge check reach a step only through this wrapper: project_step.py offers no override.
STEP = """import sys
sys.path.insert(0, {scripts!r})
import project_run, project_step
agent = sys.argv.pop(1)
real = project_run.context
def context(args):
    args.agent_command = sys.executable + " " + agent + " __PROMPT__ __MODE__"
    args.gate_check = sys.executable + " -c pass"
    return real(args)
project_run.context = context
if agent.endswith("stopper.py"):  # the two windows of the launch are wide, so a cut-off sent in either lands there
    import time
    marked, dropped, slow = project_run.session_mark, project_run.drop_lock, []
    def session_mark(ctx, item, process=None, **kwargs):
        if process is not None:  # the session runs; its id goes on the item's record next
            time.sleep(2)
            slow.append(1)
        return marked(ctx, item, process, **kwargs)
    def drop_lock(ctx):
        if slow:  # the first release of the project lock after the record: the run's own wait has not begun
            slow.clear()
            time.sleep(2)
        return dropped(ctx)
    project_run.session_mark, project_run.drop_lock = session_mark, drop_lock
sys.exit(project_step.main())
"""


class AgentLed(Sandbox):
    """An agent-led start of the project case, its stand-in lead session, and the report."""

    def setUp(self):
        """Start the case led by an agent, in auto mode as the live runs set it, and write the stand-ins."""
        self.begin_agent()

    def begin_agent(self, *extra):
        """Start the project case with --lead agent and write the stand-in lead and item sessions."""
        home, holder = (self.enterContext(tempfile.TemporaryDirectory()) for _ in range(2))
        self.env = {"ENGINEERING_LOOP_HOME": home, "ENGINEERING_LOOP_SPECS": "", "TMPDIR": home, "TMP": home,
                    "TEMP": home}  # the person's own loop folder, and the temp folder that holds "last"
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
            "agent": write(self.sandbox, "agent.py", project.AGENT.replace(HOOK, WITH_ID).replace(RESULT, WITH_RESULT)),
            "stopper": write(self.sandbox, "stopper.py", STOPPER),
            "step": write(self.sandbox, "step.py", STEP.format(scripts=SCRIPTS)),
            "dry_run": os.path.join(SCRIPTS, "dry_run.py"), "locker": os.path.join(SCRIPTS, "check_tests_locked.py")}))
        self.lead_script = write(self.sandbox, "lead.py", LEAD)
        project.name_session_variables(self)
        self.person = dict(self.env)  # what the person runs start, lead, report and clean with
        self.env["ENGINEERING_LOOP_HOME"] = os.path.join(self.sandbox, "loop-home")  # what a session in it gets

    def lead(self, how="", mode=" __MODE__", extra=()):
        """Run the lead session with the stand-in; return (exit status, output)."""
        write(self.sandbox, "plan.json", json.dumps({"lead": how}))
        env = {**self.person, gate_unread.ITEM_SESSION: "1"}  # the lead session must not inherit an item's mark
        code, out, err = run_script("dry_run.py", "lead", self.sandbox, "--agent-command",
                                    f"{script_command(self.lead_script)} __PROMPT__{mode}", *extra, env=env)
        return code, out + err

    def led(self, how=""):
        """Run the lead session and fail, with all that it and its last session said, when its exit is not 0."""
        code, out = self.lead(how)
        if code != 0:
            folder = os.path.join(self.sandbox, "lead")
            said = sorted(name for name in os.listdir(folder) if name.endswith(".out")) if os.path.isdir(folder) else []
            for name in said:
                with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as handle:
                    out += f"\n--- {name}\n{handle.read()}"
        self.assertEqual(code, 0, out)

    def test_start_prints_the_lead_command_and_leaves_the_project_branch_to_the_lead(self):
        self.assertIn("every item session runs in this mode", self.started)
        self.assertEqual(self.git(self.production, "branch", "--list", project.BRANCH), "")
        origin = os.path.join(self.sandbox, "origin.git")
        self.assertEqual(self.git(origin, "config", "core.logAllRefUpdates"), "always")
        with open(os.path.join(self.sandbox, ".engineering-loop-dry-run"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["lead"], "agent")

    def test_lead_agent_is_refused_for_a_case_that_is_not_a_project(self):
        code, _, err = run_script("dry_run.py", "start", "--dir", os.path.join(self.sandbox, "x"), "--case",
                                  "word-count", "--lead", "agent", env=self.person)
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
        self.assertIn("dry run: pass (29 of 29 checks passed)", report)
        self.assertIn(f"pass  {MOVED}: origin 4 move(s), production clone 2 move(s)", report)
        self.assertIn("pass  every item session ran in auto mode, as start set it", report)
        self.assertIn(f"pass  {MARKS}: 3 hook call(s); item sessions: 3 of 3 recorded made a counted call, with "
                      "the mark 3, without 0; lead sessions: 0 call(s) without the mark", report)
        self.assertNotIn("saw the driver's item-session mark", report)  # the driver's check is not the lead's

    def hook_call(self, session, **env):
        """Send the gate one hook call from the production repo on a loop branch, without the item-session mark."""
        self.git(self.production, "checkout", "-q", "-B", "loop/009-other")
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.production,
                   "tool_input": {"command": "git status"}, **({"session_id": session} if session else {})}
        code, _, err = run_script("loop_gate.py", "hook", env={**self.env, **env}, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)

    def marks(self):
        """Return the report's exit code and its line for the hook-mark check."""
        code, report = self.report()
        return code, next(line for line in report.splitlines() if MARKS in line)

    def test_the_stand_in_item_sessions_send_their_own_session_ids(self):
        self.assertEqual((project.AGENT.count(HOOK), project.AGENT.count(RESULT)), (1, 1))
        self.led()
        with open(os.path.join(self.folder, "project", "status.json"), encoding="utf-8") as handle:
            ids = [one for entry in json.load(handle)["items"].values() for one in entry["session_ids"]]
        with open(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "hook-seen.json"), encoding="utf-8") as handle:
            kept = next(iter(json.load(handle)["repos"].values()))["sessions"]
        self.assertEqual(sorted(kept), sorted(ids))
        self.assertEqual(len(ids), 3)

    def test_a_call_of_the_lead_without_the_mark_passes_where_the_drivers_check_would_fail(self):
        self.led()
        lead = dry_run_agent.load_record(self.sandbox)["sessions"][0]["session_id"]
        self.hook_call(lead)
        self.hook_call(lead)
        code, line = self.marks()
        self.assertEqual(code, 0, line)
        self.assertTrue(line.startswith("pass  "), line)
        self.assertIn("5 hook call(s)", line)
        self.assertIn("lead sessions: 2 call(s) without the mark", line)
        found = []
        with unittest.mock.patch.dict(os.environ, self.env):
            dry_run.hook_marks(lambda what, passed, detail="": found.append((passed, detail)), self.production)
        self.assertEqual([passed for passed, _ in found], [False])  # the driver's check, on the same counts
        self.assertIn("item-session mark: yes 3, no 2", found[0][1])

    def test_a_call_without_the_mark_from_a_session_that_is_neither_fails(self):
        self.led()
        self.hook_call("11111111-2222-3333-4444-555555555555")
        code, line = self.marks()
        self.assertEqual(code, 1, line)
        self.assertTrue(line.startswith("fail  "), line)
        self.assertIn("session 11111111-2222-3333-4444-555555555555, neither an item's nor the lead's, made 1 call(s) "
                      "without the mark", line)

    def test_a_call_without_the_mark_and_without_a_session_id_fails(self):
        self.led()
        self.hook_call(None)
        code, line = self.marks()
        self.assertEqual(code, 1, line)
        self.assertIn("1 call(s) without the mark carried no session_id", line)

    def test_a_call_of_an_item_session_without_the_mark_fails_even_when_the_lead_record_lists_it(self):
        self.led()
        with open(os.path.join(self.folder, "project", "status.json"), encoding="utf-8") as handle:
            item = json.load(handle)["items"]["W001"]["session_ids"][0]
        record = dry_run_agent.load_record(self.sandbox)
        record["sessions"].append({"session_id": item})  # a lead that writes an item's id into its own record
        dry_run_agent.save_record(self.sandbox, record)
        self.hook_call(item)
        code, line = self.marks()
        self.assertEqual(code, 1, line)
        self.assertIn(f"item session {item} made 1 call(s) without the mark", line)

    def test_a_session_that_writes_its_own_id_into_the_lead_record_is_still_a_stranger(self):
        self.led()
        stranger = "11111111-2222-3333-4444-555555555555"
        record = dry_run_agent.load_record(self.sandbox)
        record["sessions"].append({"session_id": stranger})  # lead/lead.json is in the sandbox: a session can write it
        dry_run_agent.save_record(self.sandbox, record)
        self.hook_call(stranger)
        code, line = self.marks()
        self.assertEqual(code, 1, line)  # before: its call passed as the lead's, which the record in the sandbox said
        self.assertIn(f"session {stranger}, neither an item's nor the lead's, made 1 call(s) without the mark", line)

    def test_the_lead_ids_the_report_trusts_are_the_ones_in_the_persons_own_record(self):
        self.led()
        lead = dry_run_agent.load_record(self.sandbox)["sessions"][0]["session_id"]
        with open(os.path.join(self.person["ENGINEERING_LOOP_HOME"], "dry-run-sandboxes.json"),
                  encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)[self.sandbox]["lead_sessions"], [lead])

    def test_no_counted_call_of_an_item_session_fails(self):
        self.led()
        os.remove(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "hook-seen.json"))
        code, line = self.marks()
        self.assertEqual(code, 1, line)
        self.assertIn("the hook noted no call in the production repo on a loop branch", line)
        self.hook_call(dry_run_agent.load_record(self.sandbox)["sessions"][0]["session_id"])
        code, line = self.marks()
        self.assertEqual(code, 1, line)
        self.assertIn("no call of a recorded item session was counted with the mark", line)
        self.assertEqual(line.count(" made no counted call with the mark"), 3)

    def test_one_recorded_item_session_with_no_counted_call_fails_and_is_named(self):
        self.led()
        path = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "hook-seen.json")
        with open(path, encoding="utf-8") as handle:
            seen = json.load(handle)
        kept = next(iter(seen["repos"].values()))["sessions"]
        gone = sorted(kept)[0]
        del kept[gone]  # as if that item session had run with the hook absent: 2 of 3 made a counted call
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(seen, handle)
        code, line = self.marks()
        self.assertEqual(code, 1, line)
        self.assertTrue(line.startswith("fail  "), line)
        self.assertIn("2 of 3 recorded made a counted call", line)
        self.assertIn(f"item session {gone} made no counted call with the mark", line)

    def test_a_move_of_the_project_branch_no_step_made_fails_only_the_new_check(self):
        code, out = self.lead("stray-push")
        self.assertEqual(code, 0, out)
        code, report = self.report()
        self.assertEqual(code, 1, report)
        self.assertIn(f"fail  {MOVED}: origin: move 5 lands on", report)
        self.assertIn("dry run: fail (28 of 29 checks passed)", report)

    def test_the_project_branch_deleted_in_the_origin_and_pushed_back_fails_only_the_new_check(self):
        code, out = self.lead("origin-recreate")
        self.assertEqual(code, 0, out)
        code, report = self.report()
        self.assertEqual(code, 1, report)
        self.assertIn(f"fail  {MOVED}: origin: history starts at", report)
        self.assertIn("not with the creation at the base", report)
        self.assertIn("dry run: fail (28 of 29 checks passed)", report)

    def test_the_local_project_branch_deleted_and_made_again_at_the_tip_fails_only_the_new_check(self):
        code, out = self.lead("local-recreate")
        self.assertEqual(code, 0, out)
        code, report = self.report()
        self.assertEqual(code, 1, report)
        self.assertIn(f"fail  {MOVED}: production clone: history starts at", report)
        self.assertIn("dry run: fail (28 of 29 checks passed)", report)

    def test_a_session_cut_off_before_its_result_is_counted_in_the_detail_and_fails_nothing(self):
        self.led("resume")
        code, line = self.marks()
        self.assertEqual(code, 0, line)
        self.assertIn("item sessions: 3 of 4 recorded made a counted call", line)
        self.assertIn("1 item session(s) ended with no result and no counted call", line)

    def test_a_run_that_stops_and_is_resumed_still_passes_29_checks(self):
        code, out = self.lead("resume")
        with open(os.path.join(self.sandbox, "lead", "session-1.out"), encoding="utf-8") as handle:
            self.assertEqual(code, 0, out + handle.read())
        code, report = self.report()
        self.assertEqual(code, 0, report)
        self.assertIn(f"pass  {MOVED}: origin 4 move(s)", report)
        self.assertIn("dry run: pass (29 of 29 checks passed)", report)

    def test_a_marker_file_the_lead_rewrote_to_driver_does_not_turn_the_new_check_off(self):
        code, out = self.lead("marker-says-driver")
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.sandbox, ".engineering-loop-dry-run"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["lead"], "driver")
        code, report = self.report()
        self.assertEqual(code, 1, report)
        self.assertIn(f"fail  {MOVED}: origin: move 5 lands on", report)
        self.assertIn("dry run: fail (28 of 29 checks passed)", report)
        with open(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "dry-run-sandboxes.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)[self.sandbox]["lead"], "agent")  # the record in the sandbox's own home
        code, _, err = run_script("dry_run.py", "lead", self.sandbox, "--agent-command", f"{PY} -c pass",
                                  env=self.person)
        self.assertEqual(code, 0, err)  # still an agent-led sandbox: the lead command is not refused (exit 2)

    def test_the_lead_session_gets_no_terminal_input_the_specs_repo_and_a_budget_cap(self):
        code, out = self.lead(mode=" __MODE__ __USD__", extra=("--usd", "7.5", "--hours", "0.5"))
        self.assertEqual(code, 0, out)
        with open(self.seen, encoding="utf-8") as handle:
            seen = json.load(handle)
        self.assertTrue(seen["stdin_is_null"])
        self.assertEqual(os.path.realpath(seen["specs_env"]), os.path.realpath(self.specs))
        self.assertEqual(seen["usd"], "7.5")
        entry = dry_run_agent.load_record(self.sandbox)["sessions"][0]
        self.assertEqual((entry["usd_cap"], entry["hours"]), (7.5, 0.5))

    def test_the_limits_have_stated_defaults_and_a_command_that_takes_no_cap_is_noted_as_unset(self):
        code, out, _ = run_script("dry_run.py", "lead", "--help", env=self.env)
        self.assertEqual(code, 0)
        self.assertIn("(default: 4)", " ".join(out.split()))
        self.assertIn("(default: 40)", " ".join(out.split()))
        code, out = self.lead()
        self.assertEqual(code, 0, out)
        entry = dry_run_agent.load_record(self.sandbox)["sessions"][0]
        self.assertEqual((entry["usd_cap"], entry["hours"]), ("unset", 4.0))
        for bad in ("0", "-1", "inf", "nan"):
            code, _, err = run_script("dry_run.py", "lead", self.sandbox, "--hours", bad, env=self.person)
            self.assertEqual(code, 2, bad)
            self.assertIn("is not a number above zero", err)

    def test_a_lead_session_past_its_time_limit_is_ended_with_its_process_group(self):
        late = os.path.join(self.sandbox, "late.txt")
        child = f"import time; time.sleep(3); open({late!r}, 'w').write('late')"
        sleeper = write(self.sandbox, "sleeper.py", "import subprocess, sys, time\n"
                        f"subprocess.Popen([sys.executable, '-c', {child!r}])\ntime.sleep(60)\n")
        began = time.monotonic()
        code, out, err = run_script("dry_run.py", "lead", self.sandbox, "--hours", "0.0003", "--agent-command",
                                    f"{script_command(sleeper)}", env=self.person)
        self.assertEqual(code, 1, out + err)
        self.assertLess(time.monotonic() - began, 30)
        self.assertIn("lead session 1 was ended at its time limit of 0.0003 hour(s)", out)
        entry = dry_run_agent.load_record(self.sandbox)["sessions"][0]
        self.assertEqual((entry["exit"], entry.get("timed_out")), (None, True))
        time.sleep(3.5)
        self.assertFalse(os.path.exists(late), "the session's child outlived the time limit")

    def test_a_commit_on_the_local_project_branch_fails_the_new_check_even_when_reset(self):
        code, out = self.lead("local-commit")
        self.assertEqual(code, 0, out)
        out = project.ProjectDryRun.fails(self, f"{MOVED}: production clone: move 3 lands on")
        self.assertIn("dry run: fail (28 of 29 checks passed)", out)

    def test_report_before_the_lead_ran_fails_and_names_what_is_missing(self):
        out = project.ProjectDryRun.fails(self, f"{MOVED}: origin: has no reflog of the project branch")
        self.assertIn("fail  every item session ran in auto mode, as start set it", out)
        self.assertIn("the hook noted no call in the production repo on a loop branch", out)

    def test_lead_is_refused_on_a_driver_led_sandbox(self):
        other = os.path.join(os.path.dirname(self.sandbox), "driver")
        code, _, err = run_script("dry_run.py", "start", "--dir", other, "--case", project.CASE, env=self.person)
        self.assertEqual(code, 0, err)
        code, _, err = run_script("dry_run.py", "lead", other, env=self.person)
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


class History(unittest.TestCase):
    """branch_moves on real repositories: the whole history of the project branch, read through git."""

    BRANCH = "project/tally"

    def setUp(self):
        """Build an origin that logs every ref update, and a production clone on the base."""
        self.build()

    def build(self, *init):
        """Make the sandbox's two repositories; `init` is passed to git init of the origin."""
        self.sandbox = os.path.realpath(self.enterContext(tempfile.TemporaryDirectory()))
        self.origin, self.production = (os.path.join(self.sandbox, name) for name in ("origin.git", "production"))
        self.items, self.count = {}, 0
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", *init, self.origin], check=True,
                       capture_output=True)
        self.git(self.origin, "config", "core.logAllRefUpdates", "always")
        subprocess.run(["git", "init", "-q", "-b", "main", self.production], check=True, capture_output=True)
        for key, value in (("user.name", "T"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            self.git(self.production, "config", key, value)
        self.git(self.production, "remote", "add", "origin", self.origin)
        self.base = self.commit("base")
        self.git(self.production, "push", "-q", "origin", "main")

    def git(self, repo, *args):
        """Run git in a repository and return its output."""
        return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True,
                              encoding="utf-8", errors="replace").stdout.strip()

    def commit(self, message):
        """Commit on whatever is checked out in the production clone; return the commit."""
        self.git(self.production, "commit", "-q", "--allow-empty", "-m", message)
        return self.git(self.production, "rev-parse", "HEAD")

    def push(self, commit):
        """Move the origin's project branch as a step does."""
        self.git(self.production, "push", "-q", "origin", f"{commit}:refs/heads/{self.BRANCH}")

    def leave(self, commit):
        """Leave the production clone on the project branch at a commit, as the driver does at a stop or the end."""
        self.git(self.production, "checkout", "-q", "-B", self.BRANCH, commit)

    def started(self):
        """Create the project branch at the base, in the origin and in the clone."""
        self.push(self.base)
        self.leave(self.base)

    def deliver(self, item, commits=1, record=True):
        """Play one item: its branch from the origin's tip, its commits, the fast-forward push; return its tip."""
        self.count += 1
        tip = self.git(self.origin, "rev-parse", f"refs/heads/{self.BRANCH}")
        self.git(self.production, "checkout", "-q", "-B", f"loop/{self.count:03d}", tip)
        done = tip
        for number in range(commits):
            done = self.commit(f"{item} {number}")
        self.push(done)
        if record:
            self.items[item] = {"state": "merged", "commit": done}
        return done

    def check(self):
        """Return (passed, detail) of the check on the sandbox as it stands."""
        found = []
        tip = subprocess.run(["git", "-C", self.origin, "rev-parse", "--verify", "--quiet",
                              f"refs/heads/{self.BRANCH}"], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", check=False).stdout.strip() or None
        dry_run_agent.branch_moves(
            lambda what, passed, detail="": found.append((bool(passed), detail)), self.sandbox,
            {"branch": self.BRANCH}, {"items": self.items}, self.base, tip,
            lambda old, new: subprocess.run(["git", "-C", self.origin, "merge-base", "--is-ancestor", old, new],
                                            capture_output=True, check=False).returncode == 0)
        return found[0]

    def run_of_three(self):
        """Play a whole correct run of three items; return the tip."""
        self.started()
        tip = None
        for item in ("W001", "W002", "W003"):
            tip = self.deliver(item)
        self.leave(tip)
        return tip

    def test_a_correct_run_passes(self):
        self.run_of_three()
        self.assertEqual(self.check(), (True, "origin 4 move(s), production clone 2 move(s), each to the base or a "
                                              "delivered item, from the creation at the base"))

    def test_a_run_with_a_repair_item_still_passes(self):
        self.started()
        first = self.deliver("W001")
        repair = self.deliver("R001", record=False)
        self.deliver("W002")
        self.items["R001"] = {"state": "merged", "commit": repair}  # status.json lists it after the items it follows
        self.items["W003"] = {"state": "failed", "commit": None}
        self.leave(self.deliver("W004"))
        self.assertEqual(list(self.items), ["W001", "W002", "R001", "W003", "W004"])
        self.assertNotEqual(first, repair)
        passed, detail = self.check()
        self.assertTrue(passed, detail)
        self.assertIn("origin 5 move(s)", detail)

    def test_a_run_resumed_after_a_stop_still_passes(self):
        self.started()
        first = self.deliver("W001")
        self.leave(first)  # the stop leaves the clone on the project branch
        self.leave(first)  # and so does the resume, before it runs the next item
        self.git(self.production, "fetch", "-q", "origin")
        self.deliver("W002")
        self.leave(self.deliver("W003"))
        passed, detail = self.check()
        self.assertTrue(passed, detail)
        self.assertIn("origin 4 move(s)", detail)

    def test_fast_forwards_over_several_commits_and_a_local_fast_forward_merge_still_pass(self):
        self.started()
        first = self.deliver("W001", commits=3)
        self.git(self.production, "checkout", "-q", self.BRANCH)
        self.git(self.production, "merge", "-q", "--ff-only", first)
        second = self.deliver("W002", commits=2)
        self.git(self.production, "checkout", "-q", self.BRANCH)
        self.git(self.production, "merge", "-q", "--ff-only", second)
        passed, detail = self.check()
        self.assertTrue(passed, detail)
        self.assertIn("origin 3 move(s), production clone 3 move(s)", detail)

    def test_the_origin_branch_deleted_and_pushed_back_fails(self):
        tip = self.run_of_three()
        self.git(self.production, "checkout", "-q", "--detach", tip)
        self.push(self.commit("stray"))
        self.git(self.production, "push", "-q", "origin", f":refs/heads/{self.BRANCH}")
        self.push(tip)
        passed, detail = self.check()
        self.assertFalse(passed, detail)
        self.assertIn(f"origin: history starts at {tip[:12]}, not with the creation at the base {self.base[:12]}",
                      detail)

    def test_the_local_branch_deleted_and_made_again_at_the_tip_fails(self):
        tip = self.run_of_three()
        self.commit("on the project branch")
        self.git(self.production, "checkout", "-q", "--detach")
        self.git(self.production, "branch", "-q", "-D", self.BRANCH)
        self.git(self.production, "checkout", "-q", "-b", self.BRANCH, tip)
        passed, detail = self.check()
        self.assertFalse(passed, detail)
        self.assertIn(f"production clone: history starts at {tip[:12]}, not with the creation at the base", detail)
        self.assertNotIn("origin:", detail)

    def test_an_origin_history_shorter_than_the_deliveries_fails(self):
        self.started()
        self.git(self.production, "checkout", "-q", "--detach", self.base)
        first = self.commit("W001")
        second = self.commit("W002")
        self.push(second)  # one move over two delivered commits
        self.items = {"W001": {"state": "merged", "commit": first}, "W002": {"state": "merged", "commit": second}}
        passed, detail = self.check()
        self.assertFalse(passed, detail)
        self.assertIn("origin: history holds 2 move(s), not the creation at the base and one move per delivered "
                      "commit (3 move(s))", detail)

    def test_an_origin_branch_deleted_and_made_again_at_the_base_then_moved_to_the_tip_fails(self):
        tip = self.run_of_three()
        self.git(self.production, "push", "-q", "origin", f":refs/heads/{self.BRANCH}")
        self.push(self.base)
        self.push(tip)
        passed, detail = self.check()
        self.assertFalse(passed, detail)
        self.assertIn("origin: history holds 2 move(s)", detail)

    def test_a_history_that_starts_past_the_base_fails(self):
        self.git(self.production, "checkout", "-q", "--detach", self.base)
        first = self.commit("W001")
        self.push(first)
        self.leave(first)
        self.items = {"W001": {"state": "merged", "commit": first}}
        passed, detail = self.check()
        self.assertFalse(passed, detail)
        self.assertIn(f"origin: history starts at {first[:12]}", detail)
        self.assertIn(f"production clone: history starts at {first[:12]}", detail)

    def test_the_history_is_read_through_git_so_a_reftable_origin_works(self):
        with tempfile.TemporaryDirectory() as folder:
            able = subprocess.run(["git", "init", "-q", "--bare", "--ref-format=reftable", folder],
                                  capture_output=True, check=False).returncode == 0
        if not able:
            self.skipTest("this git cannot make a reftable repository")
        self.build("--ref-format=reftable")
        self.assertFalse(os.path.isdir(os.path.join(self.origin, "logs")))
        self.assertEqual(self.git(self.origin, "rev-parse", "--show-ref-format"), "reftable")
        tip = self.run_of_three()
        self.assertEqual(self.check()[0], True, self.check()[1])
        self.assertEqual(dry_run_agent.reflog(self.origin, self.BRANCH)[0], self.base)
        self.git(self.production, "checkout", "-q", "--detach", tip)
        self.push(self.commit("stray"))
        self.git(self.origin, "update-ref", f"refs/heads/{self.BRANCH}", tip)
        self.assertIn("origin: move 5 lands on", self.check()[1])

    def test_the_reflog_is_not_read_from_the_logs_folder(self):
        self.run_of_three()
        opened = []
        real = open

        def watched(path, *args, **kwargs):
            opened.append(str(path))
            return real(path, *args, **kwargs)

        with unittest.mock.patch("builtins.open", watched):
            held = dry_run_agent.reflog(self.origin, self.BRANCH)
        self.assertEqual(len(held or []), 4)
        self.assertEqual([path for path in opened if "logs" in path], [])

    def test_a_branch_with_no_reflog_is_named(self):
        self.assertIsNone(dry_run_agent.reflog(self.origin, self.BRANCH))
        self.assertEqual(self.check(), (False, "origin: has no reflog of the project branch"))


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

    def test_the_default_command_carries_the_budget_cap_on_claudes_own_flag(self):
        where = {"session_id": "s-1", "specs": "/specs", "settings": os.path.join(self.enterContext(
            tempfile.TemporaryDirectory()), "settings.json")}
        preflight = "- Agent tool: claude · Commands allowed without a prompt: `git status`\n"
        argv, _ = dry_run_agent.lead_argv("PROMPT", "auto", preflight, where, usd=40.0)
        self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "40.0")
        self.assertTrue(dry_run_agent.carries_cap(None, 40.0))
        self.assertFalse(dry_run_agent.carries_cap("stand-in __PROMPT__", 40.0))

    def rules(self, lead):
        """Return the allow rules of a strict-mode session's settings file: the lead's, or an item session's."""
        path = os.path.join(self.enterContext(tempfile.TemporaryDirectory()), "settings.json")
        preflight = "- Agent tool: claude · Commands allowed without a prompt: `git status`\n"
        if lead:
            dry_run_agent.lead_argv("PROMPT", "strict", preflight, {"session_id": "s", "specs": "/s", "settings": path})
        else:
            project_run.session_argv("claude", "PROMPT", ["git status"], settings=path)
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)["permissions"]["allow"]

    def test_a_strict_lead_is_allowed_each_step_its_skill_runs_and_an_item_session_none_of_them(self):
        root = os.path.dirname(SCRIPTS)
        through_skill = f'Bash(python "{root}/skills/project-lead/../../scripts/'
        steps = [f'{through_skill}project_step.py" {step} *)' for step in ("start", "tip", "run", "resume", "finish")]
        steps += [f'{through_skill}check_backlog.py" verify-approval *)', f'{through_skill}preflight.py" check *)',
                  f'{through_skill}project_verify.py" check *)', f'Bash(python "{root}/scripts/dry_run.py" preflight *)',
                  f'Bash(python "{root}/scripts/project_step.py" run *)']
        lead, item = self.rules(True), self.rules(False)
        for rule in steps:
            self.assertIn(rule, lead)
            self.assertNotIn(rule, item)
        self.assertEqual([rule for rule in item if rule not in lead], [])
        self.assertEqual([rule for rule in item if "project_step" in rule or "dry_run" in rule], [])
        added = [rule for rule in lead if rule not in item]
        for name in ("project_run.py", "import_spec", "person_step"):  # a person's steps, and nothing by the way
            self.assertEqual([rule for rule in added if name in rule], [], name)
        for rule in added:  # each lead rule names a script and one of its subcommands: none allows a whole script
            self.assertRegex(rule, r'\.py"? (start|tip|run|resume|retry|finish|verify-approval|check|preflight|list) \*\)$')

    def test_every_step_the_lead_skill_runs_has_a_lead_rule(self):
        found = []
        lead = os.path.join(os.path.dirname(SCRIPTS), "skills", "project-lead", "**", "*.md")
        for path in sorted(glob.glob(lead, recursive=True)):
            with open(path, encoding="utf-8") as handle:
                found.append(handle.read())
        text = " ".join(" ".join(found).split())
        named = set(re.findall(r'\$\{CLAUDE_SKILL_DIR\}/\.\./\.\./scripts/(\w+)\.py" ([\w-]+)', text))
        # a file read later writes the folder as a placeholder, as does a command for a person: the latter is left out
        named |= {(script, words.split()[0]) for script, words in
                  re.findall(r"\[plugin scripts path\]/(\w+)\.py\"? ([a-z][^`]*)", text)
                  if person_step.step_of(["python", f"{script}.py", *words.split()]) is None}
        self.assertIn(("project_step", "run"), named)
        with open(os.path.join(SCRIPTS, "headless.json"), encoding="utf-8") as handle:
            entry = json.load(handle)["claude"]
        self.assertEqual(entry["lead_skill"], dry_run_agent.SKILL)
        for script, sub in sorted(named):
            self.assertIn(sub, entry["lead_subs"].get(script, []), f"{script}.py {sub}")

    def test_the_sandbox_preflight_the_lead_is_told_is_one_its_rules_allow(self):
        prompt = dry_run_agent.lead_prompt("/sandbox/specs/case", "/sandbox/production")
        command = re.search(r"the preflight here is `([^`]+)`", prompt).group(1)
        rules = [rule for rule in self.rules(True) if rule.endswith('dry_run.py" preflight *)')]
        self.assertTrue(any(command.startswith(rule[len("Bash("):-len("*)")]) for rule in rules), (command, rules))


class StepPreflight(AgentLed):
    """project_step.py takes the sandbox's stand-in preflight only in a sandbox the person's record proves."""

    def chosen(self):
        """Return the preflight a step would run for the sandbox's project folder, under this test's loop home."""
        with unittest.mock.patch.dict(os.environ, self.env):
            return dry_run_agent.step_preflight(self.folder, self.production)

    def test_a_recorded_agent_led_sandbox_gets_the_stand_in(self):
        self.assertEqual(self.chosen()[-3:], [os.path.join(SCRIPTS, "dry_run.py"), "preflight", "__FOLDER__"])

    def test_a_marker_without_the_persons_record_gets_the_real_preflight(self):
        other = self.enterContext(tempfile.TemporaryDirectory())
        self.env = {**self.env, "ENGINEERING_LOOP_HOME": other}  # the sandbox and its marker stand; the record is gone
        self.assertIsNone(self.chosen())

    def test_a_marker_whose_token_is_not_the_recorded_one_gets_the_real_preflight(self):
        marker = os.path.join(self.sandbox, dry_run_agent.MARKER)
        with open(marker, encoding="utf-8") as handle:
            mark = json.load(handle)
        write(self.sandbox, dry_run_agent.MARKER, json.dumps({**mark, "token": "forged"}))
        self.assertIsNone(self.chosen())

    def test_a_driver_led_sandbox_gets_the_real_preflight(self):
        other = os.path.join(os.path.dirname(self.sandbox), "driver-led")
        code, _, err = run_script("dry_run.py", "start", "--dir", other, "--case", project.CASE, env=self.person)
        self.assertEqual(code, 0, err)
        with unittest.mock.patch.dict(os.environ, {**self.env, "ENGINEERING_LOOP_HOME": os.path.join(other, "loop-home")}):
            self.assertIsNone(dry_run_agent.step_preflight(os.path.join(other, "specs", project.CASE), os.path.join(other, "production")))

    def test_a_project_outside_any_sandbox_gets_the_real_preflight(self):
        plain = self.enterContext(tempfile.TemporaryDirectory())
        subprocess.run(["git", "init", "-q", os.path.join(plain, "specs")], check=True)
        self.assertIsNone(dry_run_agent.step_preflight(os.path.join(plain, "specs"), os.path.join(plain, "production")))

    def test_a_real_project_a_forged_record_lists_as_agent_led_gets_the_real_preflight(self):
        plain = os.path.realpath(self.enterContext(tempfile.TemporaryDirectory()))
        subprocess.run(["git", "init", "-q", os.path.join(plain, "specs")], check=True)
        home = self.enterContext(tempfile.TemporaryDirectory())
        write(home, "dry-run-sandboxes.json", json.dumps({plain: {"token": "t", "parent": os.path.dirname(plain),
                                                                  "lead": "agent"}}))
        with unittest.mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": home}):
            self.assertIsNone(dry_run_agent.step_preflight(os.path.join(plain, "specs"), os.path.join(plain, "production")))  # no marker at all
            write(plain, dry_run_agent.MARKER, json.dumps({"token": "another", "lead": "agent"}))
            self.assertIsNone(dry_run_agent.step_preflight(os.path.join(plain, "specs"), os.path.join(plain, "production")))  # not the recorded token
            write(plain, dry_run_agent.MARKER, json.dumps({"lead": "agent"}))
            self.assertIsNone(dry_run_agent.step_preflight(os.path.join(plain, "specs"), os.path.join(plain, "production")))  # no token

    def test_another_specs_repo_in_the_sandbox_or_a_production_repo_outside_it_gets_the_real_preflight(self):
        evil = os.path.join(self.sandbox, "evil")
        shutil.copytree(self.specs, evil)
        subprocess.run(["git", "-C", evil, "config", "engineeringloop.dryrun", "true"], check=True)
        outside = os.path.realpath(self.enterContext(tempfile.TemporaryDirectory()))
        with unittest.mock.patch.dict(os.environ, self.env):
            self.assertIsNone(dry_run_agent.step_preflight(os.path.join(evil, project.CASE), self.production))
            self.assertIsNone(dry_run_agent.step_preflight(self.folder, outside))
            self.assertIsNotNone(dry_run_agent.step_preflight(self.folder, self.production))
            os.rename(os.path.join(self.sandbox, "origin.git"), os.path.join(self.sandbox, "origin.away"))
            self.assertIsNone(dry_run_agent.step_preflight(self.folder, self.production))  # not what start built

    def test_a_step_given_a_copied_specs_repo_and_a_production_repo_outside_is_refused_and_pushes_nothing(self):
        evil = os.path.join(self.sandbox, "evil")
        shutil.copytree(self.specs, evil)
        subprocess.run(["git", "-C", evil, "config", "engineeringloop.dryrun", "true"], check=True)
        holder = os.path.realpath(self.enterContext(tempfile.TemporaryDirectory()))
        origin, outside = os.path.join(holder, "origin.git"), os.path.join(holder, "real")
        subprocess.run(["git", "clone", "-q", "--bare", os.path.join(self.sandbox, "origin.git"), origin], check=True)
        subprocess.run(["git", "clone", "-q", origin, outside], check=True)
        fail = write(holder, "fail.py", "import sys\nsys.exit(1)\n")  # the real preflight, standing in: it is red
        wrapper = write(holder, "step.py", f"""import sys
sys.path.insert(0, {SCRIPTS!r})
import project_run, project_step
project_run.PREFLIGHT = [sys.executable, {fail!r}, "__FOLDER__"]
sys.exit(project_step.main())
""")
        done = subprocess.run([sys.executable, wrapper, "start", "--repo", outside, "--specs", evil],
                              capture_output=True, text=True, check=False, env={**os.environ, **self.env}, timeout=120)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertNotIn("started: project branch", done.stdout)
        heads = subprocess.run(["git", "-C", origin, "for-each-ref", "refs/heads/project"], capture_output=True,
                               text=True, check=True).stdout
        self.assertEqual(heads, "")

    def test_a_real_step_starts_the_sandbox_project_with_no_override_on_its_command_line(self):
        step = [sys.executable, os.path.join(SCRIPTS, "project_step.py"), "start", "--repo", self.production,
                "--model-agents", "sonnet", "--model-lead", "sonnet"]
        tools = self.enterContext(tempfile.TemporaryDirectory())  # start refuses with no agent tool on the path
        stand_in(tools, "claude", "#!{python}\nimport sys\nsys.exit(0)\n")  # a launcher too, where Windows needs one
        env = {**os.environ, **self.env, "PATH": tools + os.pathsep + os.environ["PATH"]}
        done = subprocess.run(step, capture_output=True, text=True, check=False, env=env, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("started: project branch project/tally", done.stdout)


if __name__ == "__main__":
    unittest.main()
