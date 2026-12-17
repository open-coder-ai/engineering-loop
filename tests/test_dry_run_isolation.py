"""Tests for DR-ISO-1: every dry-run sandbox runs with its own loop home (<sandbox>/loop-home), so the item checkouts,
gate records, hook logs and state are per sandbox. The person's own loop home keeps only the record that proves
start made a sandbox, and the pointer to the last one.

Every session here is a stand-in command (a Python script); no test starts claude."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import MODEL_FLAGS, PY, SCRIPTS, mark_reported, run_script, write

sys.path.insert(0, SCRIPTS)
import dry_run  # noqa: E402
import dry_run_repeat  # noqa: E402
import test_dry_run_layout2 as layout2  # noqa: E402  (a module, so discover does not collect its tests here again)

CASE = layout2.TALLY
MOVED = "remote.origin.url changed"  # the gate's refusal of a checkout whose origin is not the one first recorded
LEAD = '''import contextlib, io, json, os, subprocess, sys

sys.path.insert(0, {scripts!r})
import check_backlog
import loop_paths

prod = os.getcwd()
sandbox = os.path.dirname(prod)
specs = os.path.join(sandbox, "specs")
split = os.path.join(specs, {case!r}, "tally")
git = ["git", "-c", "user.name=T", "-c", "user.email=t@example.com"]
with open(os.path.join(split, "preflight.md"), "a", encoding="utf-8", newline="\\n") as handle:
    handle.write("- Session environment: WORLD\\n")
with contextlib.redirect_stdout(io.StringIO()):
    check_backlog.approve_split(split, "test", sorted(loop_paths.child_dirs(split, "feature.md")))
subprocess.run(git + ["-C", specs, "add", "-A"], check=True)
subprocess.run(git + ["-C", specs, "commit", "-q", "-m", "names"], check=True)
plan = os.path.join(sandbox, "plan.json")
open(plan, "w").write("{{}}")
world = os.path.join(sandbox, "world.json")
json.dump({{"prod": prod, "specs": specs, "plan": plan, "splits": {{"count-lines": split}},
           "modules": {{"count-lines": ["lines", "count_lines"]}}, "locker": {locker!r}, "gate": {gate!r}}},
          open(world, "w"))
env = {{**os.environ, "WORLD": world}}


def step(*args):
    """Run one project_step.py command through the test's wrapper, in this sandbox; stop on a refusal."""
    done = subprocess.run([sys.executable, {wrapper!r}, *args, "--repo", prod, "--specs", specs, "--split", "tally",
                           "--model-agents", "sonnet", "--model-lead", "sonnet"],
                          env=env, capture_output=True, text=True, check=False)
    if done.returncode:
        sys.exit("step %s: %s" % (args[0], done.stdout + done.stderr))


step("start")
step("tip")
step("run", "--feature", "count-lines")
result = json.load(open(os.path.join(split, "count-lines", "result.json")))
if result.get("state") != "merged":
    sys.exit("the item was not delivered: %s" % result)
print(json.dumps({{"session_id": "stand-in"}}))
'''


class Isolation(unittest.TestCase):
    """A repeat of two stand-in runs, started by a person whose own loop home must stay untouched."""

    def setUp(self):
        """Make the person's HOME (empty), a temp folder and the stand-ins; none is under the other."""
        self.fake = os.path.realpath(self.enterContext(tempfile.TemporaryDirectory()))
        self.holder = os.path.realpath(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = os.path.join(self.holder, "runs")
        scripts = os.path.join(SCRIPTS, "dry_run.py")
        overrides = write(self.holder, "overrides.json", json.dumps({
            "agent_command": f"{PY} {write(self.holder, 'agent.py', self.agent())} __PROMPT__ __MODE__",
            "preflight": f"{PY} {scripts} preflight __FOLDER__",
            "gate_check": f"{PY} -c pass"}))
        wrapper = write(self.holder, "step.py", layout2.WRAPPER.format(scripts=SCRIPTS, overrides=overrides))
        lead = write(self.holder, "lead.py", LEAD.format(
            scripts=SCRIPTS, case=CASE, wrapper=wrapper, gate=os.path.join(SCRIPTS, "loop_gate.py"),
            locker=os.path.join(SCRIPTS, "check_tests_locked.py")))
        self.command = f"{PY} {lead} __PROMPT__ __USD__"
        # the person: HOME and the default loop home are the folder that must stay empty; no ENGINEERING_LOOP_HOME
        self.person = {"HOME": self.fake, "USERPROFILE": self.fake, "ENGINEERING_LOOP_SPECS": "",
                       "TMPDIR": self.holder, "TMP": self.holder, "TEMP": self.holder, **layout2.PERSON}

    def agent(self):
        """Return the item session's stand-in, ended with an error when the gate refuses its first command for a
        changed remote (what ended every later run of R5)."""
        call = "subprocess.run([sys.executable, world[\"gate\"], \"hook\"]"
        end = "check=True, cwd=cwd)  # as a real session's hook would, in the session's environment"
        self.assertIn(call, layout2.AGENT)
        self.assertIn(end, layout2.AGENT)
        stop = f"\nif {MOVED!r} in said.stdout:\n    sys.exit('the first command was refused: ' + said.stdout)"
        return layout2.AGENT.replace(call, "said = " + call, 1).replace(end, end + stop, 1)

    def main(self, *argv):
        """Run dry_run.main in this process as the person would (no ENGINEERING_LOOP_HOME); return (code, out, err)."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, self.person):
            os.environ.pop("ENGINEERING_LOOP_HOME", None)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = dry_run.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def repeat(self):
        """Run two stand-in runs (one per variant); return the sandbox folders in order."""
        code, out, err = self.main("repeat", "--dir", self.folder, "--variants", "as-written,short", "--runs", "1",
                                   "--usd", "5", "--total-usd", "60", "--agent-command", self.command,
                                   *MODEL_FLAGS)
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(self.folder, dry_run_repeat.REPORT), encoding="utf-8") as handle:
            runs = json.load(handle)["runs"]
        self.assertEqual([one.get("error") for one in runs], [None, None])
        self.assertEqual([one["lead_exit"] for one in runs], [0, 0], "a lead session ended with a refused step")
        return [one["sandbox"] for one in runs]

    def only_the_record_in_the_persons_home(self):
        """Require that the person's loop home (the default one, under the test's HOME) holds only what start keeps
        there: the record that proves it made the sandboxes and the pointer to the last one."""
        self.assertEqual(os.listdir(self.fake), [".engineering-loop"])
        home = os.path.join(self.fake, ".engineering-loop")
        self.assertLessEqual(set(os.listdir(home)), {"dry-run-sandboxes.json", "dry-run.json"})

    def seen(self, sandbox):
        """Return the real paths of the repos the sandbox's own hook log names (its hook-seen.json)."""
        with open(os.path.join(sandbox, "loop-home", "hook-seen.json"), encoding="utf-8") as handle:
            return sorted(os.path.realpath(root) for root in json.load(handle)["repos"])

    def work(self, sandbox):
        """Return the item checkout the sandbox's run made (the step removes it once the item is merged)."""
        return os.path.realpath(os.path.join(sandbox, "loop-home", "work", CASE, "count-lines"))

    def hook(self, sandbox, command, cwd):
        """Send the gate a pre-tool hook event as a session of the sandbox; return its refusal text, or None."""
        env = {**self.person, "ENGINEERING_LOOP_HOME": os.path.join(sandbox, "loop-home"), "ENGINEERING_LOOP_SPECS": ""}
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": cwd, "session_id": "check",
                   "tool_input": {"command": command}}
        code, out, err = run_script("loop_gate.py", "hook", env=env, stdin=json.dumps(payload), cwd=cwd)
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else None

    def test_two_runs_have_separate_work_folders_and_hook_logs_and_the_second_is_not_refused(self):
        first, second = self.repeat()  # each lead exited 0: its item session was not refused for a changed remote
        for sandbox in (first, second):
            self.assertIn(self.work(sandbox), self.seen(sandbox))  # the item session's own checkout, in its own home
            self.assertTrue(all(root.startswith(os.path.realpath(sandbox) + os.sep) for root in self.seen(sandbox)))
        self.assertFalse(set(self.seen(first)) & set(self.seen(second)))
        self.assertNotEqual(os.path.join(first, "loop-home", "hook-seen.json"),
                            os.path.join(second, "loop-home", "hook-seen.json"))
        self.only_the_record_in_the_persons_home()
        for name in ("work", "hook-seen.json", "repos.json", "project-run"):  # nor in the temp folder
            self.assertFalse(os.path.exists(os.path.join(self.holder, name)))

    def test_a_second_sandbox_does_not_reuse_the_first_sandboxs_item_checkout(self):
        first, second = self.repeat()
        self.assertNotEqual(self.work(first), self.work(second))
        self.assertNotIn(self.work(first), self.seen(second))
        self.assertNotIn(self.work(second), self.seen(first))
        with open(os.path.join(first, "loop-home", "repos.json"), encoding="utf-8") as handle:
            roots = [os.path.normcase(entry["root"]) for entry in json.load(handle)["projects"].values()]  # not the raw text: JSON escapes a backslash
        self.assertIn(os.path.normcase(os.path.join(first, "production")), roots)
        self.assertNotIn(os.path.normcase(os.path.join(second, "production")), roots)

    def test_the_changed_remote_refusal_still_holds_for_a_repo_whose_origin_is_changed(self):
        first, second = self.repeat()
        repo = os.path.join(first, "production")
        self.assertIsNone(self.hook(first, "git status", repo))
        other = os.path.join(second, "origin.git")  # the other sandbox's origin: what a shared checkout saw in R5
        subprocess.run(["git", "-C", repo, "remote", "set-url", "origin", other], check=True)
        self.assertIn(MOVED, self.hook(first, "git status", repo) or "")

    def test_a_command_in_a_session_that_sets_the_loop_home_to_another_folder_is_refused(self):
        first, _ = self.repeat()
        elsewhere = os.path.join(self.holder, "elsewhere")
        step = os.path.join(SCRIPTS, "project_step.py")
        for command in (f"ENGINEERING_LOOP_HOME={elsewhere} python {step} run --feature count-lines",
                        f"export ENGINEERING_LOOP_HOME={elsewhere}; python {step} tip",
                        f"env ENGINEERING_LOOP_HOME={elsewhere} python {step} finish"):
            refusal = self.hook(first, command, os.path.join(first, "production"))
            self.assertIn("ENGINEERING_LOOP_HOME", refusal or "", command)

    def test_start_lead_report_and_clean_never_touch_the_persons_loop_home(self):
        sandbox = os.path.join(self.holder, "sb")
        code, out, err = self.main("start", "--dir", sandbox, "--case", CASE, "--layout", "2", "--lead", "agent")
        self.assertEqual(code, 0, out + err)
        self.assertTrue(os.path.isdir(os.path.join(sandbox, "loop-home")))
        code, out, err = self.main("lead", sandbox, "--agent-command", f"{PY} -c pass")
        self.assertEqual(code, 0, out + err)
        code, out, err = self.main("report", sandbox, "--lead", "agent")
        self.assertIn(code, (0, 1), out + err)  # the stand-in lead did nothing: the report may fail, it must not stop
        self.only_the_record_in_the_persons_home()
        code, out, err = self.main("clean", sandbox, "--failed-too")  # its report failed: a person step
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(sandbox))
        self.only_the_record_in_the_persons_home()
        with open(os.path.join(self.fake, ".engineering-loop", "dry-run-sandboxes.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {})

    def test_a_record_made_only_in_the_sandboxs_own_loop_home_proves_nothing(self):
        sandbox = os.path.join(self.holder, "sb")
        code, out, err = self.main("start", "--dir", sandbox, "--case", CASE, "--layout", "2", "--lead", "agent")
        self.assertEqual(code, 0, out + err)
        os.remove(os.path.join(self.fake, ".engineering-loop", "dry-run-sandboxes.json"))  # the person's record is gone
        code, _, err = self.main("clean", sandbox)  # the sandbox's own copy in loop-home is still there
        self.assertEqual(code, 2, err)
        self.assertTrue(os.path.isdir(sandbox), "clean removed a sandbox the person's own record did not vouch for")

    def test_the_last_started_pointer_is_never_written_through_a_link(self):
        victim = write(self.holder, "victim.txt", "keep\n")
        home = os.path.join(self.fake, ".engineering-loop")
        os.makedirs(home)
        os.symlink(victim, os.path.join(home, "dry-run.json"))
        sandbox = os.path.join(self.holder, "sb")
        code, out, err = self.main("start", "--dir", sandbox, "--case", CASE, "--layout", "2", "--lead", "agent")
        self.assertEqual(code, 0, out + err)
        with open(victim, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "keep\n")
        self.assertFalse(os.path.islink(os.path.join(home, "dry-run.json")))  # replaced, not followed

    def test_a_pointer_that_is_a_link_or_corrupt_is_refused_and_never_stops_clean(self):
        sandbox = os.path.join(self.holder, "sb")
        code, out, err = self.main("start", "--dir", sandbox, "--case", CASE, "--layout", "2", "--lead", "agent")
        self.assertEqual(code, 0, out + err)
        pointer = os.path.join(self.fake, ".engineering-loop", "dry-run.json")
        victim = write(self.holder, "other.json", json.dumps({"last": sandbox}))
        os.remove(pointer)
        os.symlink(victim, pointer)
        code, _, err = self.main("report")  # no folder given: it would read the pointer
        self.assertEqual(code, 2, err)
        os.remove(pointer)
        write(os.path.dirname(pointer), "dry-run.json", "{")
        code, _, err = self.main("report")
        self.assertEqual(code, 2, err)
        mark_reported(os.path.join(self.fake, ".engineering-loop"), sandbox)  # a run that never reported is kept
        code, out, err = self.main("clean", sandbox)  # a corrupt pointer must not stop the clean that is named
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(sandbox))


if __name__ == "__main__":
    unittest.main()
