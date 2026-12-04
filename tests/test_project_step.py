"""Tests for project_step.py: the driver's own steps, one per call, run beside each other against the stand-ins."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from helpers import SCRIPTS, write
from test_project_run import ProjectHarness

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_sync  # noqa: E402

BACKLOG = """# Backlog: demo

## M1: first

### W001: Skeleton
- After: none
- Kind: skeleton

### W002: Needs W001
- After: W001

### W003: Stands alone
- After: none
"""
# The stand-in checks reach a step only through this test wrapper: project_step.py itself offers no override.
WRAPPER = """import json, sys
sys.path.insert(0, {scripts!r})
import project_run, project_step
over = json.load(open({overrides!r}))
real = project_run.context
def context(args):
    for key, value in over.items():
        setattr(args, key, value)
    return real(args)
project_run.context = context
sys.exit(project_step.main())
"""


class StepHarness(ProjectHarness):
    """The driver's sandbox (repos, stand-in checks and agent), with a three-item backlog."""

    def setUp(self):
        """Build the sandbox, give it three items and write the test wrapper."""
        super().setUp()
        write(self.project, "backlog.md", BACKLOG)
        rc = f"{sys.executable} {self.rc_script} "
        overrides = write(self.tmp, "overrides.json", json.dumps({
            "backlog_check": rc + self.rc, "preflight": rc + self.rc, "gate_check": rc + self.gate_rc,
            "agent_command": self.agent_command}))
        self.wrapper = write(self.tmp, "step.py", WRAPPER.format(scripts=SCRIPTS, overrides=overrides))

    def argv(self, name, *extra):
        """Return the command line of one step, run through the test wrapper."""
        return [sys.executable, self.wrapper, name, "--repo", self.prod, *extra]

    def step(self, name, *extra):
        """Run one step and return (exit code, output, error text)."""
        done = subprocess.run(self.argv(name, *extra), capture_output=True, text=True, check=False,
                              env={**os.environ, **self.env}, timeout=300)
        return done.returncode, done.stdout, done.stderr

    def ok(self, name, *extra, code=0):
        """Run a step and require its exit code; return its output."""
        got, out, err = self.step(name, *extra)
        self.assertEqual(got, code, out + err)
        return out + err

    def head(self):
        """Return where the project branch is on the bare origin."""
        return self.run_git(self.origin, "rev-parse", "project/demo")


class SameAsTheDriver(StepHarness):
    """A three-item project run step by step ends where the driver's run of it ends."""

    def summary(self, status):
        """Return what both paths must agree on."""
        items = {name: (one["state"], one["attempts"], one["agent_runs"], bool(one["commit"]), one["reason"])
                 for name, one in status["items"].items()}
        totals = status["totals"]
        return items, totals["sessions"], totals["tokens"], status["incomplete"], status["stopped"]["reason"]

    def test_three_items_end_in_the_driver_states(self):
        self.set_plan({"W002": "fail"})
        self.ok("start")
        self.ok("tip")
        self.ok("run", "--item", "W001")
        self.assertIn("W002: failed (stand-in fail)", self.ok("run", "--item", "W002", code=1))
        self.ok("run", "--item", "W003")
        self.assertIn("W003 cannot run now (merged)", self.ok("run", "--item", "W003", code=2))
        self.ok("finish", code=1)
        steps = self.status()
        driver = type(self)("setUp")
        driver.setUp()
        self.addCleanup(driver.doCleanups)
        driver.set_plan({"W002": "fail"})
        code, out, err = driver.driver("start")
        self.assertEqual(code, 1, out + err)
        self.assertEqual(self.summary(steps), self.summary(driver.status()))
        self.assertEqual(self.states(), {"W001": "merged", "W002": "failed", "W003": "merged"})
        self.assertEqual(steps.get("runs"), {})


class Refusals(StepHarness):
    """Each step refuses what the driver would not do, and the project branch does not move for it."""

    def setUp(self):
        """Start the project."""
        super().setUp()
        self.ok("start")
        self.start = self.head()

    def refused(self, words, *argv):
        """Require the step to exit 2 with the words and leave the project branch where it was."""
        self.assertIn(words, self.ok(*argv, code=2))
        self.assertEqual(self.head(), self.start)

    def test_an_item_whose_dependency_has_not_merged_is_refused(self):
        self.ok("tip")
        self.refused("W002 cannot run now (waiting); items that can: W001, W003", "run", "--item", "W002")

    def test_an_item_before_the_tip_is_checked_is_refused(self):
        self.refused("has not been checked green", "run", "--item", "W001")
        self.assertNotIn("session W001", self.events_seen())

    def test_no_check_can_be_replaced_from_the_step_command_line(self):
        for step in (["run", "--item", "W001"], ["finish"], ["tip"], ["start"], ["resume"]):
            for flag in ("--gate-check", "--preflight", "--backlog-check", "--agent-command"):
                done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "project_step.py"), *step, flag, "true"],
                                      capture_output=True, text=True, check=False, timeout=60)
                self.assertEqual(done.returncode, 2, (step, flag))
                self.assertIn("unrecognized arguments", done.stderr)

    def test_a_step_pointed_at_another_home_is_refused(self):
        self.ok("tip")
        env = {**os.environ, **self.env, "ENGINEERING_LOOP_HOME": os.path.join(self.tmp, "elsewhere")}
        done = subprocess.run(self.argv("run", "--item", "W001"), capture_output=True, text=True, check=False,
                              env=env, timeout=300)
        self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("missing or was changed outside the driver", done.stdout + done.stderr)
        self.assertNotIn("session W001", self.events_seen())

    def test_a_changed_approval_stops_the_project_and_later_runs_are_refused(self):
        self.ok("tip")
        with open(os.path.join(self.project, "approval.json"), encoding="utf-8") as handle:
            approval = json.load(handle)
        write(self.project, "approval.json", json.dumps({**approval, "note": "changed"}))
        self.assertIn("approval.json changed after the run began", self.ok("run", "--item", "W001", code=1))
        self.refused("the project is stopped (approval.json changed", "run", "--item", "W003")
        write(self.project, "approval.json", json.dumps(approval))  # a person puts the approved file back
        self.assertIn("resumed:", self.ok("resume"))
        self.ok("run", "--item", "W003")
        self.assertEqual(self.states()["W003"], "merged")

    def test_a_status_edited_between_steps_stops_the_next_step(self):
        self.ok("tip")
        with open(os.path.join(self.project, "status.json"), "a", encoding="utf-8") as handle:
            handle.write(" ")
        self.assertIn("status.json changed outside the driver", self.ok("run", "--item", "W001", code=1))
        self.assertNotIn("session W001", self.events_seen())

    @unittest.skipUnless(hasattr(signal, "SIGINT") and os.name != "nt", "sends SIGINT to a step")
    def test_a_second_run_of_a_running_item_is_refused(self):
        self.ok("tip")
        self.set_plan({"W001": "slow"})
        first = subprocess.Popen(self.argv("run", "--item", "W001"), env={**os.environ, **self.env},
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: first.poll() is None and first.kill())
        for _ in range(600):
            if os.path.exists(self.marker):
                break
            time.sleep(0.1)
        self.refused("W001 is already running in another project_step.py run", "run", "--item", "W001")
        self.assertIn("stop requested: the runs of W001", self.driver("stop")[1])
        first.send_signal(signal.SIGINT)
        first.communicate(timeout=120)
        self.assertEqual(self.status().get("runs"), {})


class TipAndRepair(StepHarness):
    """A red tip registers one repair item, which runs as an item; resume clears a stop and checks again."""

    def test_a_red_tip_is_repaired_by_its_repair_item(self):
        self.set_plan({"W001": "break", "R001": "repair"})
        self.ok("start")
        self.ok("tip")
        self.assertIn("W001: failed", self.ok("run", "--item", "W001", code=1))
        self.assertIn("repair item R001 registered", self.ok("tip", code=1))
        self.assertIn("has not run yet", self.ok("tip", code=2))
        self.assertIn("W003 cannot run now", self.ok("run", "--item", "W003", code=2))
        self.ok("run", "--item", "R001")
        self.assertIn("tip: green", self.ok("tip"))
        self.assertEqual(self.states()["R001"], "merged")


class BesideEachOther(StepHarness):
    """Two items run at once: one lock around each write, so neither run's record is lost."""

    def test_two_runs_at_once_keep_both_records(self):
        self.ok("start")
        self.ok("tip")
        runs = [subprocess.Popen(self.argv("run", "--item", item), env={**os.environ, **self.env},
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                for item in ("W001", "W003")]
        for one in runs:
            one.communicate(timeout=300)  # reads both pipes, so neither run blocks on a full one
        codes = sorted(one.returncode for one in runs)
        status = self.status()
        self.assertEqual(codes, [0, 1])  # deliveries are serial: the second finds the project branch moved
        self.assertEqual(sorted(status["items"][name]["state"] for name in ("W001", "W003")), ["merged", "parked"])
        self.assertEqual(status["totals"]["sessions"], 2)
        self.assertEqual(status["totals"]["tokens"], 30)
        self.assertTrue(all(len(status["items"][name]["session_ids"]) == 1 for name in ("W001", "W003")))
        self.assertEqual(status.get("runs"), {})


class Review(StepHarness):
    """The orchestrator's review of 61424aa: each blocking finding as it was reproduced."""

    def setUp(self):
        """Start the project and check its tip."""
        super().setUp()
        self.ok("start")
        self.ok("tip")

    def background(self, item):
        """Start a run of the item in the background; return the process once its session has started."""
        process = subprocess.Popen(self.argv("run", "--item", item), env={**os.environ, **self.env},
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: process.poll() is None and process.kill())
        for _ in range(600):
            if os.path.exists(self.marker) and self.session_of(item):
                return process
            time.sleep(0.1)
        self.fail("the session never started")

    def session_of(self, item):
        """Return the pid of the item's live session as its run recorded it, or None."""
        with open(os.path.join(self.project, "status.json"), encoding="utf-8") as handle:
            return ((json.load(handle).get("runs") or {}).get(item, {}).get("session") or {}).get("pid")

    def gone(self, pid):
        """Say whether the process has ended within a few seconds."""
        for _ in range(100):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            time.sleep(0.05)
        return False

    @unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
    def test_a_status_edited_during_a_run_is_never_adopted(self):
        self.set_plan({"W003": "slow"})
        first = self.background("W003")
        path = os.path.join(self.project, "status.json")
        with open(path, encoding="utf-8") as handle:
            status = json.load(handle)
        status["items"]["W001"]["state"] = "merged"
        status["totals"]["sessions"] = -50
        write(self.project, "status.json", json.dumps(status, indent=2) + "\n")
        out, err = first.communicate(timeout=120)  # the next heartbeat save finds the edit
        self.assertEqual(first.returncode, 1, out + err)
        self.assertIn("status.json changed outside the driver", out)
        status = self.status()
        self.assertEqual(status["items"]["W001"]["state"], "ready")
        self.assertEqual(status["totals"]["sessions"], 1)
        self.ok("resume")
        self.ok("tip")
        self.assertIn("W002 cannot run now (waiting)", self.ok("run", "--item", "W002", code=2))
        self.assertNotIn("session W002", self.events_seen())

    @unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
    def test_sigterm_to_a_run_ends_its_session(self):
        self.set_plan({"W001": "slow"})
        first = self.background("W001")
        session = self.session_of("W001")
        first.send_signal(signal.SIGTERM)
        first.communicate(timeout=120)
        self.assertEqual(first.returncode, 130)
        self.assertTrue(self.gone(session), "the item session outlived its run")
        self.assertEqual(self.status().get("runs"), {})

    @unittest.skipIf(os.name == "nt", "POSIX signals and process groups")
    def test_a_session_left_alive_blocks_resume_and_a_second_run(self):
        self.set_plan({"W001": "slow"})
        first = self.background("W001")
        session = self.session_of("W001")
        self.addCleanup(lambda: self.gone(session) or os.killpg(session, signal.SIGKILL))
        first.kill()  # SIGKILL: no handler runs, the session lives on
        first.communicate(timeout=60)
        self.assertIn("still running", self.ok("resume", code=2))  # the driver's one-session check refuses
        self.assertIn("W001 is already running", self.ok("run", "--item", "W001", code=2))
        self.assertIn("items are still running (W001)", self.ok("finish", code=2))
        self.assertEqual(self.events_seen().count("session W001"), 1)

    def test_two_runs_at_the_last_session_of_the_budget_start_only_one(self):
        write(self.project, "status.json", "")  # a fresh start with a budget of one session
        os.remove(os.path.join(self.project, "status.json"))
        self.run_git(self.prod, "push", "-q", "origin", ":project/demo")
        self.run_git(self.prod, "branch", "-q", "-D", "project/demo")
        self.write_project(Budget="per item [80] agent runs · project [1] sessions · [none] tokens · [none] hours")
        self.ok("start")
        self.ok("tip")
        runs = [subprocess.Popen(self.argv("run", "--item", item), env={**os.environ, **self.env},
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                for item in ("W001", "W004")]  # write_project restored the five-item backlog
        outs = [one.communicate(timeout=300) for one in runs]
        self.assertEqual(self.status()["totals"]["sessions"], 1, outs)
        self.assertEqual(sum(line.startswith("session ") for line in self.events_seen()), 1)
        self.assertTrue(any("the project budget of 1 sessions is reached" in out for out, _ in outs), outs)


class Locks(unittest.TestCase):
    """The project lock: never two holders, even when a stale lock is broken under contention."""

    def test_three_processes_never_hold_the_lock_at_once(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        lock, inside = os.path.join(folder, "p.lock"), os.path.join(folder, "inside")
        write(folder, "p.lock", json.dumps({"pid": 999999999, "start": "gone", "at": "x"}))  # left by a dead driver
        script = write(folder, "contend.py", f"""import os, sys, time
sys.path.insert(0, {SCRIPTS!r})
import project_sync
ctx = {{"lock": {lock!r}}}
for _ in range(25):
    project_sync.hold(ctx)
    try:
        os.close(os.open({inside!r}, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        sys.exit("two holders")
    time.sleep(0.002)
    os.remove({inside!r})
    project_sync.run.drop_lock(ctx)
""")
        procs = [subprocess.Popen([sys.executable, script], stderr=subprocess.PIPE, text=True) for _ in range(3)]
        errors = [proc.communicate(timeout=120)[1] for proc in procs]
        self.assertEqual([proc.returncode for proc in procs], [0, 0, 0], errors)


class Refresh(unittest.TestCase):
    """project_sync.refresh, unit by unit: the record check and the merge base."""

    def setUp(self):
        """A status and its record on disk, as a step left them."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        self.ctx = {"status": os.path.join(folder, "status.json"), "state": os.path.join(folder, "state.json"),
                    "status_md": os.path.join(folder, "status.md")}
        project_sync.install(self.ctx, own=["W001"])
        self.disk = {"items": {"W001": {"state": "running"}}, "totals": {"sessions": 3}}
        write(folder, "status.json", json.dumps(self.disk))
        files = {"status.json": [project_run.sha256(self.ctx["status"])]}
        write(folder, "state.json", json.dumps({"files": files, "by": self.ctx["writer"]}))
        self.ctx["written"] = files

    def test_a_failed_write_never_adds_a_counter_twice(self):
        self.ctx["sync_base"] = {"items": {"W001": {"state": "running"}}, "totals": {"sessions": 1}}
        status = {"items": {"W001": {"state": "running"}}, "totals": {"sessions": 2}}  # this step added one
        project_sync.refresh(self.ctx, status)
        self.assertEqual(status["totals"]["sessions"], 4)
        project_sync.refresh(self.ctx, status)  # the write after the first refresh failed; the step writes again
        self.assertEqual(status["totals"]["sessions"], 4)

    def test_a_record_rewritten_since_this_step_wrote_it_stops(self):
        write(os.path.dirname(self.ctx["state"]), "state.json",
              json.dumps({"files": {"status.json": ["0" * 64]}, "by": self.ctx["writer"]}))
        with self.assertRaises(project_run.StateChanged):
            project_sync.refresh(self.ctx, None)


LOCKING = """import hashlib, json, os, re, subprocess, sys
world = json.load(open(os.environ["WORLD"]))
item, base = re.search(r"--item (\\S+) --base (\\S+)", sys.argv[1]).groups()
open(world["events"], "a").write("session " + item + "\\n")
print(json.dumps({"usage": {"input_tokens": 10, "output_tokens": 5}}))
ID = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]
git = lambda *a: subprocess.run(["git", *ID, *a], cwd=world["prod"], check=True, capture_output=True,
                                text=True).stdout.strip()
specs = lambda *a: subprocess.run(["git", "-C", world["specs"], *ID, *a], check=True, capture_output=True)
spec = next((os.path.join(world["folder"], n) for n in sorted(os.listdir(world["folder"]))
             if os.path.exists(os.path.join(world["folder"], n, "item.json"))
             and json.load(open(os.path.join(world["folder"], n, "item.json")))["item"] == item), None)
if spec is None:
    number = 1 + max([int(n.split("-")[0]) for n in os.listdir(world["folder"]) if re.match(r"\\d+-", n)] or [0])
    spec = os.path.join(world["folder"], "%03d-%s" % (number, item.lower()))
    os.makedirs(spec)
    approval = hashlib.sha256(open(os.path.join(world["folder"], "project", "approval.json"), "rb").read())
    json.dump({"item": item, "base": base, "approval": approval.hexdigest()}, open(os.path.join(spec, "item.json"), "w"))
    specs("add", "--", spec)
    specs("commit", "-q", "-m", "reserve", "--", spec)
branch = "loop/" + os.path.basename(spec)
git("fetch", "-q", "origin")
git("checkout", "-q", "-B", branch, "origin/" + base)
os.makedirs(os.path.join(world["prod"], "tests"), exist_ok=True)
lock = [sys.executable, os.path.join(world["scripts"], "check_tests_locked.py"), "lock", spec, "--task", "T01",
        "--also", "tests/test_w1.py", "--repo", world["prod"]]
env = dict(os.environ)
if item == "W001":
    open(os.path.join(world["prod"], "tests", "test_w1.py"), "w").write("assert True\\n")
elif item == "W002":  # adds a case to W001's locked test, the change approved by a person
    open(os.path.join(world["prod"], "tests", "test_w1.py"), "a").write("assert 2 == 2  # W002's case\\n")
    lock += ["--reason", "W002 adds a case", "--approved-by", "person:alice"]
    env.update(CLAUDECODE="", AI_AGENT="", CHOCK_AGENT_COMMIT="", ENGINEERING_LOOP_ITEM_SESSION="")
else:
    open(os.path.join(world["prod"], item + ".txt"), "w").write(item)
git("add", "-A")
git("commit", "-q", "-m", item)
if item in ("W001", "W002"):
    done = subprocess.run(lock, capture_output=True, text=True, env=env)
    if done.returncode:
        sys.exit("lock: " + done.stdout + done.stderr)
tip = git("rev-parse", "HEAD")
git("push", "-q", "origin", branch + ":refs/heads/" + branch)
open(os.path.join(spec, "verify.md"), "w").write("Commit verified: " + tip + "\\n")
specs("add", "-A", "--", spec)
specs("commit", "-q", "-m", "record " + item)
json.dump({"item": item, "state": "merged", "commit": tip, "reason": None}, open(os.path.join(spec, "result.json"), "w"))
"""


class ParkAndUnpark(StepHarness):
    """The lead's sequence after a park: the person unparks, the lead resumes and runs the item again."""

    def setUp(self):
        """Use a stand-in agent whose W002 changes W001's locked test with a person's approval."""
        super().setUp()
        with open(os.path.join(self.tmp, "world.json"), encoding="utf-8") as handle:
            world = json.load(handle)
        write(self.tmp, "world.json", json.dumps({**world, "scripts": SCRIPTS}))
        agent = write(self.tmp, "locking.py", LOCKING)
        with open(os.path.join(self.tmp, "overrides.json"), encoding="utf-8") as handle:
            over = json.load(handle)
        write(self.tmp, "overrides.json", json.dumps({**over, "agent_command": f"{sys.executable} {agent} __PROMPT__"
                                                                             " __MODE__"}))
        self.ok("start")
        self.ok("tip")

    def person(self, *argv):
        """Run a project_run.py person's step in a person's own terminal; return (exit code, output)."""
        person = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}
        done = subprocess.run(self.command(*argv), capture_output=True, text=True, check=False,
                              env={**os.environ, **self.env, **person}, timeout=300)
        return done.returncode, done.stdout + done.stderr

    def test_unpark_resume_and_run_deliver_the_parked_item_and_without_unpark_run_is_refused(self):
        self.ok("run", "--item", "W001")
        out = self.ok("run", "--item", "W002", code=1)
        self.assertIn("W002 is parked: changes an earlier item's locked test tests/test_w1.py", out)
        self.assertIn("project_run.py unpark --item W002", out)
        self.assertIn("the project is stopped", self.ok("run", "--item", "W002", code=2))
        self.ok("resume")
        self.assertIn("W002 cannot run now (parked)", self.ok("run", "--item", "W002", code=2))
        code, out = self.person("unpark", "--item", "W002")
        self.assertEqual(code, 0, out)
        self.ok("resume")
        self.ok("run", "--item", "W002")
        self.assertEqual(self.states()["W002"], "merged")
        self.assertEqual(self.head(), self.status()["items"]["W002"]["commit"])


if __name__ == "__main__":
    unittest.main()
