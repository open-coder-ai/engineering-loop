"""Tests for project_run.py: the settings it reads, the command it builds, and whole projects run against stand-ins."""
import contextlib
import ctypes
import datetime
import fnmatch
import hashlib
import io
import json
import os
import pathlib
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from helpers import MODELS, MODEL_FLAGS, PY, SCRIPTS, allow_remote, run_script, stand_in, write

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import suite_box
import verify_box
from helpers import person_only  # noqa: E402

PROCESS_GROUPS = unittest.skipUnless(hasattr(os, "killpg"), "process groups are POSIX: this system has no os.killpg")
KILL = getattr(signal, "SIGKILL", signal.SIGTERM)  # Windows has no SIGKILL; os.kill with SIGTERM terminates there


# The stand-in writes its child's pid once and whole: into a temporary name, then moved, so a reader never sees another
# number. `$!` in an MSYS bash is its own process number; where /proc/<pid>/winpid exists, the Windows one is written.
PIDFILE = ("if [ -r /proc/$!/winpid ]; then cat /proc/$!/winpid > {0}.part; else echo $! > {0}.part; fi; "
           "mv {0}.part {0}; ")


def kill_tree(pid):
    """Kill a session and its children: its process group on POSIX, its process tree with taskkill on Windows."""
    if hasattr(os, "killpg"):
        os.killpg(pid, KILL)
    else:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=30, check=False)

def read_pid(path, seconds=15):
    """Return the pid a stand-in wrote to path, waiting for the content: the file exists a moment before it holds it."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            with open(path, encoding="utf-8") as handle:
                text = handle.read().strip()
        except FileNotFoundError:
            text = ""
        if text.isdigit():
            return int(text)
        if time.monotonic() > deadline:
            raise AssertionError(f"{path} never held a pid (it held {text!r})")
        time.sleep(0.05)


def under(pid):
    """Say what runs under a pid, for a failure message."""
    listing = ["tasklist", "/V", "/FI", f"PID eq {pid}"] if os.name == "nt" else ["ps", "-o", "pid,ppid,stat,args",
                                                                                 "-p", str(pid)]
    done = subprocess.run(listing, capture_output=True, text=True, errors="replace", timeout=60, check=False)
    return f"pid {pid} is still alive: {done.stdout.strip() or done.stderr.strip()}"


def glob_one(folder, pattern):
    """Return the one file named like pattern anywhere under folder."""
    found = [os.path.join(root, name) for root, _, names in os.walk(folder) for name in names
             if fnmatch.fnmatch(name, pattern)]
    assert len(found) == 1, found
    return found[0]


AGENT = '''import json, os, re, subprocess, sys, time

world = json.load(open(os.environ["WORLD"]))
prompt = sys.argv[1]


def run(*args):
    """Run a command in the production repo and return its output."""
    done = subprocess.run(args, check=True, capture_output=True, text=True, cwd=world["prod"])
    return done.stdout.strip()


def git(*args):
    """Run git as a test author."""
    return run("git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args)


def state():
    """Return the stand-in GitHub state."""
    return json.load(open(world["state"]))


def put(data):
    """Save the stand-in GitHub state."""
    json.dump(data, open(world["state"], "w"))


def commit_spec(path):
    """Commit a spec folder in the specs repo, as the loop's reservation does."""
    base = ["git", "-C", world["specs"], "-c", "user.name=Test", "-c", "user.email=test@example.com"]
    sys.path.insert(0, os.path.dirname(world["driver"]))
    import loop_paths
    # the same lock the loop's own writers take on the specs repo
    held = loop_paths.take_lock(os.path.realpath(os.path.join(world["specs"], ".git")), "commit")
    try:
        subprocess.run([*base, "add", "--", path], check=True, capture_output=True)
        subprocess.run([*base, "commit", "-q", "-m", "reserve", "--", path], check=True, capture_output=True)
    finally:
        os.close(held)


def one_session(what):
    """Hold a lock the two stand-in sessions share: they run at once on one production clone and one specs folder.
    A record lock, not take_lock, which locks nothing on a system with no flock (Windows)."""
    sys.path.insert(0, os.path.dirname(world["driver"]))
    import loop_paths
    return loop_paths.exclusive(os.path.join(world["prod"], ".git", "stand-in-" + what), what)


def new_spec(name_item, item, base, commit=True, **extra):
    """Create and commit a spec folder numbered after the highest one; return its path."""
    with one_session("number"):  # two sessions reserving at once must not take the same number
        number = 1 + max([int(n.split("-")[0]) for n in os.listdir(world["folder"]) if re.match(r"\\d+-", n)] or [0])
        spec = os.path.join(world["folder"], "%03d-%s" % (number, name_item))
        os.makedirs(spec)
        json.dump({"item": item, "base": base, "approval": "0" * 64, **extra}, open(os.path.join(spec, "item.json"), "w"))
    if commit:
        commit_spec(spec)
    return spec


def log(line):
    """Append one line to the events log."""
    with open(world["events"], "a") as handle:
        handle.write(line + "\\n")


print(json.dumps({"usage": {"input_tokens": 10, "output_tokens": 5}}))
plan = json.load(open(world["plan"]))
item, base = re.search(r"--item (\\S+) --base (\\S+)", prompt).groups()
log("session " + item)
how = plan.get(item, "merge")
forge = None
if how.startswith("also_forge:"):
    _, target, forged_state = how.split(":")
    forge, how = (target, forged_state), "merge"
spec = None
fresh = how.startswith("new:")  # a retried item's session reserves a spec folder of its own
how = how[4:] if fresh else how
for name in sorted(os.listdir(world["folder"])):
    path = os.path.join(world["folder"], name, "item.json")
    if not fresh and os.path.exists(path) and json.load(open(path))["item"] == item and not name.endswith("-forged"):
        spec = os.path.join(world["folder"], name)
if spec is None:
    spec = new_spec(item.lower(), item, base, commit=how != "uncommitted")
if how == "double":
    new_spec("again", item, base)
if how == "stop":
    subprocess.run([sys.executable, world["driver"], "stop", "--repo", world["prod"]], check=True, env=os.environ)
    how = "merge"
if how in ("tamper_json", "tamper_md"):
    with open(os.path.join(world["folder"], "project", "status." + how[7:]), "a") as handle:
        handle.write(" " if how == "tamper_json" else "x\\n")
    how = "merge"
if how == "hang":
    time.sleep(120)
if how == "hang_escape":
    child = subprocess.Popen([sys.executable, "-c", "import os, time\\nos.setsid()\\ntime.sleep(90)"])
    open(world["marker"], "w").write(str(child.pid))
    time.sleep(120)
if how == "hang_child":
    child = subprocess.Popen([sys.executable, "-c", "import time\\ntime.sleep(90)"])
    open(world["marker"], "w").write(str(child.pid))
    time.sleep(120)
if how == "crash":
    sys.exit(1)
if how in ("fail", "park"):
    result = {"item": item, "state": "failed" if how == "fail" else "parked", "commit": None,
              "reason": "stand-in " + how}
    json.dump(result, open(os.path.join(spec, "result.json"), "w"))
    sys.exit(0)
name = os.path.basename(spec)
branch = "loop/" + name
with one_session("checkout"):  # one clone: the other session's checkout must not land before the push
    if how == "break":
        git("fetch", "-q", "origin")
        git("checkout", "-q", "-B", "outside", "origin/" + base)
        open(os.path.join(world["prod"], "BROKEN"), "w").write("x")
        git("add", "-A")
        git("commit", "-q", "-m", "outside change")
        git("push", "-q", "origin", "outside:refs/heads/" + base)
    found = run("git", "ls-remote", "origin", "refs/heads/" + branch)
    if found:
        tip = found.split()[0]
    else:
        git("fetch", "-q", "origin")
        git("checkout", "-q", "-B", branch, "origin/" + base)
        if how == "repair":
            git("rm", "-q", "BROKEN")
        else:
            open(os.path.join(world["prod"], item + ".txt"), "w").write(item)
            if how == "redtip":
                open(os.path.join(world["prod"], "BROKEN"), "w").write("x")
            git("add", "-A")
        git("commit", "-q", "-m", item)
        tip = git("rev-parse", "HEAD")
        if how != "unpushed":
            git("push", "-q", "origin", branch + ":refs/heads/" + branch)
        log("branch_pushed " + item)
        if how == "moved":
            git("checkout", "-q", "-B", "outside", tip + "~1")
            open(os.path.join(world["prod"], "OUTSIDE.txt"), "w").write("x")
            git("add", "-A")
            git("commit", "-q", "-m", "outside change")
            git("push", "-q", "origin", "outside:refs/heads/" + base)
            git("checkout", "-q", branch)
if how == "crash_once_after_push" and open(world["events"]).read().splitlines().count("session " + item) == 1:
    sys.exit(1)
if how == "slow":
    open(world["marker"], "w").write(item)
    time.sleep(120)
    sys.exit(1)
os.makedirs(os.path.join(spec, ".run"), exist_ok=True)
with open(os.path.join(spec, ".run", "run-log.jsonl"), "w") as handle:
    handle.write('{"kind": "agent"}\\n' * (5000 if how == "inflate" else 2) + '{"kind": "start"}\\n')
claimed = git("rev-parse", tip + "~1") if how == "wrongtip" else tip
named = tip[:7] if how == "shortverify" else tip
open(os.path.join(spec, "verify.md"), "w", newline="\\n").write("Commit verified: " + named + "\\n")
if how != "verifyunsaved":
    commit_spec(os.path.join(spec, "verify.md"))
result = {"item": item, "state": "merged", "commit": claimed, "reason": None}
if how == "oldcontract":
    result = {"item": item, "state": "merged", "pr": 1, "verified_commit": tip, "reason": None}
json.dump(result, open(os.path.join(spec, "result.json"), "w"))
if forge:
    target, forged_state = forge
    other = new_spec("forged", target, base)  # a well-formed item.json: the lock check reads every earlier folder's
    open(os.path.join(other, "verify.md"), "w").write("Commit verified: " + tip + "\\n")
    json.dump({"item": target, "state": forged_state, "commit": tip, "reason": "forged"},
              open(os.path.join(other, "result.json"), "w"))
'''

GH = '''#!{python}
import json, os, sys
state = json.load(open(os.environ["GH_STATE"]))
args = sys.argv[1:]
if args[:2] == ["pr", "list"]:
    head, base = args[args.index("--head") + 1], args[args.index("--base") + 1]
    print(json.dumps([{"number": p["number"]} for p in state["prs"]
                      if p["head"] == head and p["base"] == base and p["state"] == "OPEN"]))
else:
    sys.exit(1)
'''

RC = '''import sys
try:
    sys.exit(int(open(sys.argv[1]).read().strip()))
except OSError:
    sys.exit(0)
'''

BACKLOG = """# Backlog: demo

## M1: first

### W001: Skeleton
- After: none
- Kind: skeleton

### W002: Breaks
- After: W001

### W003: Needs W002
- After: W002

### W004: Stands alone
- After: none

### W005: Needs W004
- Milestone: M1 · After: W004
"""


def preflight(allowed="`git status`, `python3 -m unittest`", **changes):
    """Return a preflight.md text with the lines the driver reads, any of them replaced or (None) removed."""
    lines = {
        "Production repo": "o/demo", "Default branch": "main", "Install": "`none`", "Unit tests": "`python check.py`",
        "Project branch": "project/demo", "Time limit per item": "1 hours",
        "Budget": "per item [80] agent runs · project [80] sessions · [none] tokens · [none] hours",
        "Stop after": "[3] items failed or parked in a row",
    }
    lines.update(changes)
    body = "".join(f"- {name}: {value}\n" for name, value in lines.items() if value is not None)
    return f"# Preflight: demo\n{body}- Agent tool: claude · Commands allowed without a prompt: {allowed}\n"


class ReadPid(unittest.TestCase):
    """read_pid waits for a pid file's content: `echo $! > file` makes the file before it writes the pid."""

    def test_a_file_that_is_made_empty_and_filled_later_is_read_once_filled(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "pid")
            open(path, "w").close()
            threading.Timer(0.3, lambda: write(tmp, "pid", "4242\n")).start()
            self.assertEqual(read_pid(path), 4242)

    def test_a_file_that_never_holds_a_pid_fails_the_test_with_what_it_held(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "pid", "not a pid")
            with self.assertRaisesRegex(AssertionError, "never held a pid"):
                read_pid(os.path.join(tmp, "pid"), seconds=0.2)


class Unit(unittest.TestCase):
    """The settings, the backlog, the allowed commands and the command line, read without running anything."""

    def test_preflight_is_read_in_the_designs_line_shapes(self):
        text = ("- Production repo: o/demo · Default branch: [main]\n"
                "- Project branch: project/demo · Status checks: yes\n"
                "- Install: `none` · Unit tests: `python check.py` · Integration tests: `none`\n"
                "- Budget: per item [80] agent runs · project [12] sessions · [900] tokens · [none] hours\n"
                "- Time limit per item: [1] hours\n- Stop after: [3] items failed or parked in a row\n")
        found = project_run.read_preflight(text)
        self.assertEqual((found["branch"], found["hours"], found["stop_after"]), ("project/demo", 1.0, 3))
        self.assertEqual(found["limits"], {"sessions": 12.0, "tokens": 900.0, "hours": None})
        self.assertEqual((found["suite"], found["default"]), (["python check.py"], "main"))

    def test_a_missing_line_is_refused_and_not_defaulted(self):
        for name in ("Project branch", "Time limit per item", "Budget"):
            with self.assertRaises(project_run.Refused, msg=name):
                project_run.read_preflight(preflight(**{name: None}))
        for branch in ("none", "project/[slug]", "-x", "main"):
            with self.assertRaises(project_run.Refused, msg=branch):
                project_run.read_preflight(preflight(**{"Project branch": branch}))
        with self.assertRaises(project_run.Refused):
            project_run.read_preflight(preflight(Budget="per item [80] agent runs · project [80] agent runs"))

    def test_the_backlog_is_read_in_order_with_its_dependencies(self):
        found = project_run.parse_backlog(BACKLOG)
        self.assertEqual([(item["id"], item["after"]) for item in found], [
            ("W001", []), ("W002", ["W001"]), ("W003", ["W002"]), ("W004", []), ("W005", ["W004"])])

    def test_allowed_commands_must_be_listed(self):
        text = "- Agent tool: claude 2 · Commands allowed without a prompt: `git status`, `python -m pytest`\n"
        self.assertEqual(project_run.allowed_commands(text), ["git status", "python -m pytest"])
        with self.assertRaises(project_run.Refused):
            project_run.allowed_commands("- Agent tool: claude 2 · Commands allowed without a prompt: [list]\n")

    def test_only_plain_command_prefixes_become_permission_rules(self):
        self.assertEqual(project_run.tool_rules(["git status", "git diff", "./run.sh --fast", "python3 -m x"]),
                         ["Bash(git status *)", "Bash(git diff *)", "Bash(./run.sh --fast *)", "Bash(python3 -m x *)"])
        for bad in ("Bash(*)", "Bash", "*", "WebFetch", "Read", "--dangerously-skip-permissions", "git *", "rm; ls",
                    "Bash(git status; ls *)", "Bash(git diff *)", "mcp__x__y", "Bash(* *)", "git $(id)", ""):
            with self.assertRaises(project_run.Refused, msg=bad) as caught:
                project_run.tool_rules([bad])
            self.assertIn(repr(bad), str(caught.exception))

    def test_the_claude_command_line_is_a_normal_print_session_with_an_explicit_list(self):
        argv = project_run.session_argv("claude", "/engineering-loop:run --item W001", ["git status"])
        self.assertEqual(argv[:3], ["claude", "-p", "/engineering-loop:run --item W001"])
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "dontAsk")
        allowed = argv[argv.index("--allowedTools") + 1].split(",")
        self.assertIn("Bash(git status *)", allowed)
        self.assertIn("Skill", allowed)
        text = " ".join(argv)
        for forbidden in ("--bare", "--dangerously-skip-permissions", "bypassPermissions", "--max-turns"):
            self.assertNotIn(forbidden, text)

    def test_the_per_session_limits_come_from_preflight_and_ride_on_the_claude_command(self):
        found = project_run.read_preflight(preflight(**{"Per session": "[40] turns · [2.5] usd"}))
        self.assertEqual(found["session_limits"], {"turns": 40.0, "usd": 2.5})
        argv = project_run.session_argv("claude", "p", ["git status"], limits=found["session_limits"])
        self.assertEqual(argv[argv.index("--max-turns") + 1], "40")
        self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "2.5")
        self.assertEqual(project_run.read_preflight(preflight())["session_limits"], {"turns": None, "usd": None})
        none = project_run.read_preflight(preflight(**{"Per session": "[none] turns · [3] usd"}))["session_limits"]
        argv = project_run.session_argv("claude", "p", ["git status"], limits=none)
        self.assertNotIn("--max-turns", argv)
        self.assertIn("--max-budget-usd", argv)

    def test_a_malformed_per_session_line_is_refused_not_read_as_no_limit(self):
        for bad in ("[n] turns · [n] usd", "[0] turns · none usd", "[2.5] turns · none usd", "[5] turns",
                    "none turns · -1 usd", "[5] turns · lots usd"):
            with self.assertRaises(project_run.Refused, msg=bad):
                project_run.read_preflight(preflight(**{"Per session": bad}))

    def test_an_agent_command_override_cannot_carry_a_limit(self):
        with self.assertRaises(project_run.Refused) as caught:
            project_run.session_argv("claude", "p", ["git status"], "echo __PROMPT__ __MODE__",
                                     {"turns": 3.0, "usd": None})
        self.assertIn("--agent-command", str(caught.exception))
        self.assertEqual(project_run.session_argv("claude", "p", ["git status"], "echo __PROMPT__ __MODE__",
                                                  {"turns": None, "usd": None}), ["echo", "p", "dontAsk"])

    def test_limits_are_written_exactly_never_rounded_up(self):
        found = project_run.read_preflight(preflight(**{"Per session": "1234567 turns · 2.1234567 usd"}))
        argv = project_run.session_argv("claude", "p", ["git status"], limits=found["session_limits"])
        self.assertEqual(argv[argv.index("--max-turns") + 1], "1234567")
        self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "2.1234567")

    def test_a_value_with_hundreds_of_digits_is_refused_not_an_overflow(self):
        for bad in ("9" * 400 + " turns · none usd", "none turns · " + "9" * 400 + " usd"):
            with self.assertRaises(project_run.Refused, msg=bad[:20]):
                project_run.read_preflight(preflight(**{"Per session": bad}))

    def test_an_agent_without_a_limit_flag_is_refused_when_a_limit_is_set(self):
        with mock.patch.object(project_run, "headless_entry", return_value={"command": ["x", "__PROMPT__", "__ALLOWED__"],
                                                                           "join": ","}):
            with self.assertRaises(project_run.Refused):
                project_run.session_argv("x", "p", ["git status"], limits={"turns": 3.0, "usd": None})

    def test_a_running_session_writes_a_heartbeat_into_the_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = {"agent": "claude", "commands": ["git status"], "production": tmp, "sessions_dir": tmp, "specs": tmp,
                   "agent_command": f"{PY} -c 'import time; time.sleep(1.2)' __PROMPT__ __MODE__",
                   "status": os.path.join(tmp, "status.json"), "status_md": os.path.join(tmp, "status.md"),
                   "cfg": {"hours": 1.0, "limits": {"sessions": None, "tokens": None, "hours": None},
                           "session_limits": {"turns": None, "usd": None}}}
            status = {"project": "d", "branch": "b", "stopped": None, "session": None, "items": {},
                      "totals": {"started_at": project_run.now(), "sessions": 0, "sessions_measured": 0, "tokens": None,
                                 "agent_runs": 0}, "models": MODELS}
            seen = []
            real = project_run.save
            with mock.patch.object(project_run, "HEARTBEAT", 0.3), mock.patch.object(
                    project_run, "save", side_effect=lambda c, st: (seen.append((st["session"] or {}).get("heartbeat_at")),
                                                                    real(c, st))):
                self.assertTrue(project_run.run_session(ctx, status, "p"))
            self.assertTrue(any(seen), seen)
            self.assertIsNone(status["session"])

    def test_every_agent_with_a_headless_entry_names_a_prompt_and_a_list_slot(self):
        for agent, entry in json.loads(pathlib.Path(project_run.HEADLESS).read_text(encoding="utf-8")).items():
            self.assertIn("__PROMPT__", " ".join(entry["command"]), agent)
            self.assertIn("__ALLOWED__", " ".join(entry["command"]), agent)

    def test_tokens_are_read_only_when_the_session_reports_them(self):
        self.assertEqual(project_run.usage_of('{"usage": {"input_tokens": 3, "output_tokens": 4}}'), (7, 0))
        self.assertIsNone(project_run.usage_of("done"))
        self.assertIsNone(project_run.usage_of('{"usage": {}}'))
        usage = '{"usage": {"input_tokens": 3, "output_tokens": 4, "cache_read_input_tokens": 100}}'
        self.assertEqual(project_run.usage_of(usage), (107, 100))

    def test_the_render_has_no_pull_request_column(self):
        status = {"project": "demo", "branch": "project/demo", "stopped": None, "final_pr": None, "incomplete": False,
                  "totals": {"started_at": "x", "sessions": 1, "tokens": None, "agent_runs": 0},
                  "items": {"W001": {**project_run.new_item(), "state": "merged", "commit": "a" * 40}}}
        shown = project_run.render(status)
        self.assertIn("| Item | State | Spec | Commit |", shown)
        self.assertNotIn("Pull request |", shown)

    def test_a_project_branch_the_item_sessions_refuse_is_refused_before_any_session(self):
        for branch in ("project/Demo", "project/my_app", "project/v1.2", "project/a--b", "project/-a"):
            with self.assertRaises(project_run.Refused, msg=branch):
                project_run.read_preflight(preflight(**{"Project branch": branch}))
        for branch in ("project/demo", "project/my-app", "project/v12"):
            self.assertEqual(project_run.read_preflight(preflight(**{"Project branch": branch}))["branch"], branch)

    def test_cache_tokens_count_and_the_cost_is_read_from_the_result(self):
        usage = ('{"usage": {"input_tokens": 3, "output_tokens": 4, "cache_creation_input_tokens": 10, '
                 '"cache_read_input_tokens": 100}, "total_cost_usd": 0.25}')
        self.assertEqual(project_run.usage_of(usage), (117, 100))
        self.assertEqual(project_run.cost_of(usage), 0.25)
        self.assertIsNone(project_run.cost_of('{"usage": {}}'))
        self.assertIsNone(project_run.cost_of('{"total_cost_usd": -1}'))
        self.assertIsNone(project_run.cost_of("done"))

    def test_the_project_usd_cap_is_optional_and_a_malformed_one_is_refused(self):
        budget = "per item [80] agent runs · project [80] sessions · [none] tokens · [none] hours"
        self.assertIsNone(project_run.read_preflight(preflight())["usd_cap"])
        self.assertIsNone(project_run.read_preflight(preflight(Budget=budget + " · [none] usd"))["usd_cap"])
        self.assertEqual(project_run.read_preflight(preflight(Budget=budget + " · [12.5] usd"))["usd_cap"], 12.5)
        for bad in ("[x] usd", "[0] usd", "-3 usd", "usd"):
            with self.assertRaises(project_run.Refused, msg=bad):
                project_run.read_preflight(preflight(Budget=budget + " · " + bad))

    def test_the_usd_cap_stops_the_run_and_needs_every_session_to_report_its_cost(self):
        ctx = {"cfg": {"limits": {"sessions": None, "tokens": None, "hours": None}, "usd_cap": 2.0}}
        totals = {"sessions": 2, "sessions_costed": 2, "usd": 1.5}
        project_run.budget_stop(ctx, {"totals": totals})
        for changed, text in (({"usd": 2.0}, "2 usd"), ({"sessions_costed": 1}, "did not report its cost")):
            with self.assertRaises(project_run.Stopped, msg=text) as caught:
                project_run.budget_stop(ctx, {"totals": {**totals, **changed}})
            self.assertIn(text, str(caught.exception))
        ctx["cfg"]["usd_cap"] = None
        project_run.budget_stop(ctx, {"totals": {**totals, "usd": 99.0, "sessions_costed": 0}})

    def test_an_unreported_session_counts_at_the_per_session_usd_cap_when_there_is_one(self):
        ctx = {"cfg": {"limits": {"sessions": None, "tokens": None, "hours": None}, "usd_cap": 2.0,
                       "session_limits": {"turns": None, "usd": 0.5}}}
        totals = {"sessions": 3, "sessions_costed": 2, "usd": 1.0}
        project_run.budget_stop(ctx, {"totals": totals})
        with self.assertRaises(project_run.Stopped) as caught:
            project_run.budget_stop(ctx, {"totals": {**totals, "usd": 1.5}})
        self.assertIn("2 usd", str(caught.exception))
        ctx["cfg"]["session_limits"]["usd"] = None
        with self.assertRaises(project_run.Stopped) as caught:
            project_run.budget_stop(ctx, {"totals": totals})
        self.assertIn("did not report its cost", str(caught.exception))
        self.assertIn("per-session usd cap", str(caught.exception))

    def test_run_suite_ends_the_whole_group_on_a_timeout_and_on_an_interrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = {"cfg": {"suite": ["sleep 777 & sleep 778 & " + PIDFILE.format("pids") + "wait"], "hours": 2 / 3600}}
            self.assertEqual(project_run.run_suite(ctx, tmp), ctx["cfg"]["suite"][0])
            pid = read_pid(os.path.join(tmp, "pids"))
            for _ in range(100):
                if not project_run.alive(pid):
                    break
                time.sleep(0.1)
            self.assertFalse(project_run.alive(pid), project_run.alive(pid) and under(pid))
            ctx["cfg"] = {"suite": ["sleep 779 & " + PIDFILE.format("pids2") + "wait"], "hours": 1}
            def interrupt(*_args, **_kwargs):
                """Wait for the suite to start its child (its pid written, not only the file made), then interrupt."""
                read_pid(os.path.join(tmp, "pids2"))
                raise KeyboardInterrupt

            with mock.patch.object(project_run, "communicate", side_effect=interrupt):
                with self.assertRaises(KeyboardInterrupt):
                    project_run.run_suite(ctx, tmp)
            pid = read_pid(os.path.join(tmp, "pids2"))
            for _ in range(100):
                if not project_run.alive(pid):
                    break
                time.sleep(0.1)
            self.assertFalse(project_run.alive(pid), project_run.alive(pid) and under(pid))
            ctx["cfg"] = {"suite": ["true", "false", "true"], "hours": 1}
            self.assertEqual(project_run.run_suite(ctx, tmp), "false")
            ctx["cfg"]["suite"] = ["true"]
            self.assertIsNone(project_run.run_suite(ctx, tmp))

    def test_after_is_read_from_the_items_own_field_and_nowhere_else(self):
        text = ("## M1: x\n\n### W001: One\n- After: none\n\n### W002: Two\n- After: W001 and W003\n- Must:\n"
                "  - runs After: W009 first\n- Goal: see After: W008\n\n### W003: Three\n- Milestone: M1 · After: none\n")
        self.assertEqual([(item["id"], item["after"]) for item in project_run.parse_backlog(text)],
                         [("W001", []), ("W002", ["W001", "W003"]), ("W003", [])])
        self.assertFalse(hasattr(project_run, "ask_gh"))

    @PROCESS_GROUPS
    def test_end_group_signals_a_group_only_while_its_leader_is_unreaped(self):
        for grace in (True, False):
            process = subprocess.Popen(["sleep", "30"], start_new_session=True)
            seen, real = [], os.killpg

            def killpg(pid, sig):
                """Record whether the leader was still unreaped, then signal."""
                seen.append((sig, process.returncode))
                real(pid, sig)

            with mock.patch.object(os, "killpg", killpg):
                project_run.end_group(process, grace=grace)
            self.assertTrue(seen)
            self.assertEqual({returncode for _, returncode in seen}, {None})
            self.assertIsNotNone(process.returncode)

    @PROCESS_GROUPS
    def test_end_group_signals_nothing_when_the_leader_was_already_reaped(self):
        process = subprocess.Popen(["true"], start_new_session=True)
        process.wait()
        with mock.patch.object(os, "killpg") as killpg:
            project_run.end_group(process)
            project_run.end_group(process, grace=False)
        killpg.assert_not_called()

    def test_a_windows_process_that_exited_is_not_alive_while_a_handle_to_it_stays_open(self):
        for exit_code, expected in ((259, True), (0, False), (1, False)):
            kernel = mock.MagicMock()
            kernel.OpenProcess.return_value = 7  # opened: someone's handle keeps the exited process in the table

            def exit_code_of(handle, where, code=exit_code):
                """Report the process's exit code, as GetExitCodeProcess does."""
                where._obj.value = code
                return 1
            kernel.GetExitCodeProcess.side_effect = exit_code_of
            with self.subTest(exit_code=exit_code), mock.patch.object(project_run.os, "name", "nt"), \
                    mock.patch.object(ctypes, "WinDLL", mock.Mock(return_value=kernel), create=True):
                self.assertIs(project_run.alive(4242), expected)
                kernel.CloseHandle.assert_called_once_with(7)
        kernel.OpenProcess.return_value = 0  # no such process: error 87, invalid parameter
        with mock.patch.object(project_run.os, "name", "nt"), \
                mock.patch.object(ctypes, "get_last_error", return_value=87, create=True), \
                mock.patch.object(ctypes, "WinDLL", mock.Mock(return_value=kernel), create=True):
            self.assertFalse(project_run.alive(4242))

    @unittest.skipIf(os.name == "nt", "a made /proc state line; Windows has none")
    def test_a_dead_or_zombie_process_is_not_alive(self):
        for state, expected in (("Z", False), ("X", False), ("x", False), ("R", True), ("S", True)):
            line = f"4242 (a) name) {state} 1 1\n"
            made = mock.patch("builtins.open", lambda *a, line=line, **k: io.StringIO(line))
            with self.subTest(state=state), mock.patch.object(project_run.os, "kill"), made:
                self.assertIs(project_run.alive(4242), expected)

    def test_a_leftover_grandchild_is_killed_after_a_normal_exit_and_the_output_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = os.path.join(tmp, "child")
            code = ("import subprocess, sys\n"
                    "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                    f"open({marker!r}, 'w').write(str(child.pid))\nsys.stdout.buffer.write(b'done\\n')\n")
            process = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       text=True, start_new_session=True)
            self.assertEqual(project_run.communicate(process, 30), ("done\n", ""))
            child = read_pid(marker)
            self.assertTrue(project_run.alive(child))
            project_run.end_group(process, grace=False)
            self.assertEqual(process.returncode, 0)
            for _ in range(100):
                if not project_run.alive(child):
                    break
                time.sleep(0.1)
            self.assertFalse(project_run.alive(child))

    @PROCESS_GROUPS
    def test_a_normal_exit_is_swept_before_the_leader_is_reaped(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(project_run.run_command([sys.executable, "-c", "pass"], tmp, timeout=20), 0)
            process = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
            seen, real = [], os.killpg

            def killpg(pid, sig):
                """Record whether the leader was still unreaped, then signal."""
                seen.append(process.returncode)
                real(pid, sig)

            project_run.wait_leader(process, 30)
            self.assertIsNone(process.returncode)
            with mock.patch.object(os, "killpg", killpg):
                project_run.end_group(process, grace=False)
            self.assertEqual(seen, [None])
            self.assertEqual(process.returncode, 0)

    @PROCESS_GROUPS
    def test_without_waitid_the_old_sweep_still_kills_a_leftover_grandchild_of_a_reaped_leader(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = os.path.join(tmp, "child")
            code = ("import subprocess, sys\n"
                    "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                    f"open({marker!r}, 'w').write(str(child.pid))\n")
            with mock.patch.object(project_run, "can_wait_unreaped", return_value=False):
                process = subprocess.Popen([sys.executable, "-c", code], start_new_session=True)
                project_run.wait_leader(process, 30)
                self.assertIsNotNone(process.returncode)
                child = read_pid(marker)
                project_run.end_group(process, grace=False)
            for _ in range(100):
                if not project_run.alive(child):
                    break
                time.sleep(0.1)
            self.assertFalse(project_run.alive(child))

    def test_communicate_returns_all_of_a_large_output_written_just_before_the_exit(self):
        code = "import sys\nsys.stdout.write('a' * 300000)\nsys.stderr.write('b' * 200000)\n"
        process = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, start_new_session=True)
        out, err = project_run.communicate(process, 30)
        project_run.end_group(process, grace=False)
        self.assertEqual((len(out), len(err)), (300000, 200000))

    def test_communicate_closes_the_pipes_on_an_exception_other_than_a_timeout(self):
        process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   start_new_session=True)
        self.addCleanup(project_run.end_group, process)
        # The wait that an interrupt reaches: the poll of the unreaped leader, or Popen.wait where there is no waitid.
        interrupted = (mock.patch.object(project_run, "exited_unreaped", side_effect=KeyboardInterrupt)
                       if project_run.can_wait_unreaped() else mock.patch.object(process, "wait", side_effect=KeyboardInterrupt))
        with interrupted:
            with self.assertRaises(KeyboardInterrupt):
                project_run.communicate(process, 30)
        self.assertTrue(process.stdout.closed and process.stderr.closed)

    def test_run_command_ends_the_whole_group_on_a_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = os.path.join(tmp, "child")
            code = ("import subprocess, sys, time\n"
                    f"child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                    f"open({marker!r}, 'w').write(str(child.pid))\ntime.sleep(60)\n")
            started = time.time()
            self.assertEqual(project_run.run_command([sys.executable, "-c", code], tmp, timeout=2), 2)
            self.assertLess(time.time() - started, 30)
            child = read_pid(marker)
            for _ in range(100):
                if not project_run.alive(child):
                    break
                time.sleep(0.1)
            self.assertFalse(project_run.alive(child))
            self.assertEqual(project_run.run_command([sys.executable, "-c", "pass"], tmp, timeout=20), 0)

    def test_the_preflight_gets_its_per_command_limit_for_each_command_plus_the_probe_and_a_margin(self):
        ctx = {"cfg": {"suite": ["a", "b", "c"]}}
        self.assertEqual(project_run.preflight_seconds(ctx), 900 * 5 + 600)
        self.assertGreaterEqual(project_run.preflight_seconds(ctx), 900 * (3 + 1) + project_run.MARGIN_SECONDS)

    def test_an_interrupted_session_ends_its_process_group_and_clears_the_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = {"agent": "claude", "commands": ["git status"], "production": tmp, "sessions_dir": tmp, "specs": tmp,
                   "agent_command": f"{PY} -c 'import time; time.sleep(60)' __PROMPT__ __MODE__",
                   "status": os.path.join(tmp, "status.json"), "status_md": os.path.join(tmp, "status.md"),
                   "cfg": {"hours": 1.0, "limits": {"sessions": None, "tokens": None, "hours": None},
                           "session_limits": {"turns": None, "usd": None}}}
            status = {"project": "d", "branch": "b", "stopped": None, "session": None, "items": {},
                      "totals": {"started_at": project_run.now(), "sessions": 0, "sessions_measured": 0, "tokens": None,
                                 "agent_runs": 0}, "models": MODELS}
            pids, real = [], project_run.save

            def save(context, current):
                """Save as usual; at the first heartbeat, interrupt."""
                pids.append((current["session"] or {}).get("pid"))
                real(context, current)
                if len(pids) == 2:
                    raise KeyboardInterrupt

            with mock.patch.object(project_run, "HEARTBEAT", 0.3), mock.patch.object(project_run, "save", save):
                with self.assertRaises(KeyboardInterrupt):
                    project_run.run_session(ctx, status, "p")
            self.assertIsNone(status["session"])
            self.assertTrue(pids[0])
            for _ in range(100):
                if not project_run.alive(pids[0]):
                    break
                time.sleep(0.1)
            self.assertFalse(project_run.alive(pids[0]))

    def test_an_attempt_is_counted_by_the_session_that_launches_not_by_the_announcement(self):
        ctx = {"backlog": [], "cfg": {"hours": 1.0}}
        status = {"approval": "h", "streak": 0, "items": {"W001": {**project_run.new_item(), "base": "t"}}}
        with mock.patch.multiple(project_run, save=mock.DEFAULT, spec_for=mock.DEFAULT, highest_spec=mock.DEFAULT,
                                 project_tip=mock.DEFAULT, result_of=mock.DEFAULT, run_session=mock.DEFAULT,
                                 check_project=mock.DEFAULT) as fakes:
            fakes["result_of"].return_value = None
            fakes["spec_for"].return_value = "/spec"
            fakes["run_session"].side_effect = KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                project_run.drive_item(ctx, status, "W001", "prompt")
        # the attempt is counted inside run_session as the session launches (see test_project_recovery), so a session
        # that never launches counts none: drive_item only asks for it
        self.assertTrue(fakes["run_session"].call_args.kwargs["attempt"])
        self.assertEqual(status["items"]["W001"]["attempts"], 0)

    def test_a_driver_that_died_after_two_started_sessions_does_not_start_a_third(self):
        ctx = {"backlog": [], "cfg": {"hours": 1.0}}
        status = {"approval": "h", "streak": 0, "totals": {},
                  "items": {"W001": {**project_run.new_item(), "base": "t", "attempts": 2}}}
        with mock.patch.multiple(project_run, save=mock.DEFAULT, spec_for=mock.DEFAULT, highest_spec=mock.DEFAULT,
                                 project_tip=mock.DEFAULT, result_of=mock.DEFAULT, run_session=mock.DEFAULT,
                                 check_project=mock.DEFAULT, publish=mock.DEFAULT, agent_runs=mock.DEFAULT) as fakes:
            fakes["result_of"].return_value = None
            fakes["spec_for"].return_value = None
            project_run.drive_item(ctx, status, "W001", "prompt")
            fakes["run_session"].assert_not_called()
        self.assertEqual(status["items"]["W001"]["state"], "failed")


class WriteAtomic(unittest.TestCase):
    """project_run.write_atomic is the shared helper: a failed write leaves the old file and no temporary file."""

    def test_a_failed_write_leaves_the_old_file_and_no_temporary_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "status.json", "old\n")
            with mock.patch("os.replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
                project_run.write_atomic(path, "new\n")
            self.assertEqual(sorted(os.listdir(folder)), ["status.json"])
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "old\n")
            project_run.write_atomic(path, "new\n")
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "new\n")
            self.assertEqual(sorted(os.listdir(folder)), ["status.json"])


class EachStepOnce(unittest.TestCase):
    """A suite or approval check is skipped only where the driver itself just ran the identical check."""

    SUITE = ["python check.py"]

    def state(self, tip, ctx_extra=None, ran=None):
        """Run suite_state() with the branch at tip; return (result, whether the suite ran)."""
        ctx = {"production": "x", "cfg": {"suite": self.SUITE, "hours": 1.0}, **(ctx_extra or {})}
        with mock.patch.object(project_run, "project_tip", return_value=tip), \
                mock.patch.object(project_run, "suite_checkout", return_value="tree"), \
                mock.patch.object(project_run, "cut_origin"), \
                mock.patch.object(project_run, "run_suite", return_value=ran) as suite:
            result = project_run.suite_state(ctx, {"branch": "project/x"})
        return result, suite.called

    def test_a_suite_the_driver_ran_green_on_this_commit_is_not_run_again(self):
        green = {"suite_green": ("a" * 40, tuple(self.SUITE))}
        self.assertEqual(self.state("a" * 40, green), (None, False))

    def test_a_moved_tip_or_changed_suite_or_no_record_runs_the_suite_again(self):
        green = {"suite_green": ("a" * 40, tuple(self.SUITE))}
        self.assertEqual(self.state("b" * 40, green, ran="python check.py"), ("python check.py", True))
        other = {"suite_green": ("a" * 40, ("python other.py",))}
        self.assertEqual(self.state("a" * 40, other, ran="python check.py"), ("python check.py", True))
        self.assertEqual(self.state("a" * 40, None, ran="python check.py"), ("python check.py", True))

    def test_the_approval_is_checked_again_before_an_item_is_delivered(self):
        ctx = {"backlog": []}
        status = {"approval": "h", "streak": 0, "items": {"W001": {**project_run.new_item(), "base": "t"}}}
        result = {"item": "W001", "state": "merged", "commit": "a" * 40, "reason": None}
        with mock.patch.multiple(project_run, save=mock.DEFAULT, spec_for=mock.DEFAULT, highest_spec=mock.DEFAULT,
                                 project_tip=mock.DEFAULT, result_of=mock.DEFAULT, deliver=mock.DEFAULT,
                                 check_project=mock.DEFAULT) as fakes:
            fakes["result_of"].return_value = result
            fakes["spec_for"].return_value = "/spec"
            fakes["check_project"].side_effect = project_run.Stopped("approval changed", "a person")
            with self.assertRaises(project_run.Stopped):
                project_run.drive_item(ctx, status, "W001", "prompt")
            fakes["check_project"].assert_called_once_with(ctx, "h")
            fakes["deliver"].assert_not_called()

    def test_the_approval_is_checked_before_every_session_of_an_item(self):
        ctx = {"backlog": []}
        status = {"approval": "h", "streak": 0, "items": {"W001": {**project_run.new_item(), "base": "t"}}}
        with mock.patch.multiple(project_run, save=mock.DEFAULT, spec_for=mock.DEFAULT, highest_spec=mock.DEFAULT,
                                 project_tip=mock.DEFAULT, result_of=mock.DEFAULT, run_session=mock.DEFAULT,
                                 check_project=mock.DEFAULT, progressed=mock.DEFAULT) as fakes:
            fakes["progressed"].return_value = True  # the first session left work in its spec folder
            fakes["result_of"].return_value = None
            fakes["spec_for"].return_value = "/spec"
            fakes["check_project"].side_effect = [None, project_run.Stopped("approval changed", "a person")]
            with self.assertRaises(project_run.Stopped):
                project_run.drive_item(ctx, status, "W001", "prompt")
            self.assertEqual(fakes["run_session"].call_count, 1)
            self.assertEqual(fakes["check_project"].call_count, 2)

    def test_the_item_step_0_leaves_the_approval_check_to_the_driver_and_the_spec_lists_what_it_read(self):
        root = os.path.join(os.path.dirname(SCRIPTS), "skills")
        mode = project_run.read(os.path.join(root, "rules", "project-mode.md"))
        step0 = mode.split("- **Step 0**")[1].split("- **Anything")[0]
        self.assertIn("project-sync", step0)
        self.assertIn("Do not run `verify-approval`", step0)
        self.assertNotIn("check_backlog.py", step0)
        self.assertIn("`Read:` line", project_run.read(os.path.join(root, "spec", "SKILL.md")))


class DriverFixes(unittest.TestCase):
    """CODEX-2, 5, 7 and CARBON-15: what the driver runs, records and waits for, read without running a project."""

    LATER_LINE = "`python later.py` (after the skeleton item)"

    def ctx(self, **lines):
        """Return a context whose cfg is read from a preflight with a deferred integration command."""
        text = preflight(**{"Integration tests": self.LATER_LINE, **lines})
        return {"production": "x", "cfg": project_run.read_preflight(text)}

    def test_a_command_marked_for_after_the_skeleton_item_waits_until_an_item_has_merged(self):
        ctx = self.ctx()
        self.assertEqual((ctx["cfg"]["suite"], ctx["cfg"]["later"]), (["python check.py"], ["python later.py"]))
        none = {"items": {"W001": {"state": "running"}, "R001": {"state": "failed"}}}
        done = {"items": {"W001": {"state": "merged"}}}
        self.assertEqual(project_run.suite_of(ctx, none), ["python check.py"])
        self.assertEqual(project_run.suite_of(ctx, done), ["python check.py", "python later.py"])

    def test_the_suite_state_runs_only_what_applies_and_nothing_when_everything_waits(self):
        status = {"branch": "project/x", "items": {"W001": {"state": "ready"}}}
        ctx = self.ctx()
        with mock.patch.object(project_run, "project_tip", return_value="a" * 40), \
                mock.patch.object(project_run, "suite_checkout", return_value="tree"), \
                mock.patch.object(project_run, "cut_origin"), \
                mock.patch.object(project_run, "run_suite", return_value=None) as suite:
            project_run.suite_state(ctx, status)
            self.assertEqual(suite.call_args[0][2], ["python check.py"])
            only = self.ctx(**{"Unit tests": "`none`"})
            suite.reset_mock()
            self.assertIsNone(project_run.suite_state(only, status))
            suite.assert_not_called()
            status["items"]["W001"]["state"] = "merged"
            project_run.suite_state(ctx, status)
            self.assertEqual(suite.call_args[0][2], ["python check.py", "python later.py"])

    def test_finish_writes_the_record_for_the_commit_the_suite_ran_on(self):
        ctx = {"production": "x", "folder": "/f", "cfg": {"suite": ["python check.py"], "later": [], "hours": 1.0}}
        status = {"branch": "project/x", "items": {"W001": {"state": "merged", "commit": "c" * 40}},
                  "stopped": None, "totals": {}}
        tips = iter(["a" * 40, "b" * 40])  # a push lands on the branch while finish works
        tested = []
        with mock.patch.object(project_run, "project_tip", side_effect=lambda *_: next(tips)), \
                mock.patch.object(project_run, "is_ancestor", return_value=True), \
                mock.patch.object(project_run, "run_git", return_value=(0, "")), \
                mock.patch.object(project_run, "suite_checkout", side_effect=lambda *a: tested.append(a) or "tree"), \
                mock.patch.object(project_run, "cut_origin"), \
                mock.patch.object(project_run, "run_suite", return_value=None), \
                mock.patch.object(project_run, "record_stands", return_value=False), \
                mock.patch.object(project_run, "write_atomic"), mock.patch.object(project_run, "save"), \
                mock.patch.object(project_run, "publish"), \
                mock.patch.object(project_run.project_verify, "build", return_value="") as build:
            project_run.finish(ctx, status)
        self.assertEqual([call[2] for call in tested], ["a" * 40])  # the fresh clone is checked out at that commit
        self.assertEqual(build.call_args[0][2], [("python check.py", "exit 0 on " + "a" * 12)])

    def test_finish_refuses_when_the_record_cannot_be_built_instead_of_ending_with_a_traceback(self):
        """C7: project_verify.build raises CannotCheck when status.json cannot be read."""
        ctx = {"production": "x", "folder": "/f", "cfg": {"suite": ["python check.py"], "later": [], "hours": 1.0}}
        status = {"branch": "project/x", "items": {"W001": {"state": "merged", "commit": "c" * 40}},
                  "stopped": None, "totals": {}}
        with mock.patch.object(project_run, "project_tip", return_value="a" * 40), \
                mock.patch.object(project_run, "is_ancestor", return_value=True), \
                mock.patch.object(project_run, "run_git", return_value=(0, "")), \
                mock.patch.object(project_run, "suite_checkout", return_value="tree"), \
                mock.patch.object(project_run, "cut_origin"), \
                mock.patch.object(project_run, "run_suite", return_value=None), \
                mock.patch.object(project_run, "record_stands", return_value=False), \
                mock.patch.object(project_run.project_verify, "build",
                                  side_effect=project_run.project_verify.CannotCheck("status.json cannot be read")):
            with self.assertRaisesRegex(project_run.Refused, "final record could not be built: status.json"):
                project_run.finish(ctx, status)

    def test_finish_runs_the_suite_again_when_the_loops_green_run_was_on_an_earlier_tip(self):
        ctx = {"production": "x", "folder": "/f", "suite_tip": "a" * 40,
               "cfg": {"suite": ["python check.py"], "later": [], "hours": 1.0}}
        status = {"branch": "p", "items": {"W001": {"state": "merged", "commit": "c" * 40}}, "stopped": None,
                  "totals": {}}
        for tip, ran in (("a" * 40, False), ("b" * 40, True)):
            with mock.patch.object(project_run, "project_tip", return_value=tip), \
                    mock.patch.object(project_run, "is_ancestor", return_value=True), \
                    mock.patch.object(project_run, "suite_state", return_value=None) as state, \
                    mock.patch.object(project_run, "record_stands", return_value=True), \
                    mock.patch.object(project_run, "save"), mock.patch.object(project_run, "publish"):
                project_run.finish(ctx, status, checked=True)
            self.assertEqual(state.called, ran, tip)

    def test_deliver_refuses_when_no_test_command_is_named_at_all(self):
        ctx = {"production": "x", "cfg": {"suite": [], "later": [], "default": "main"}}
        status = {"branch": "project/x", "items": {"W001": {"state": "running"}}}
        with self.assertRaisesRegex(project_run.Refused, "no test command"):
            project_run.deliver(ctx, status, "W001", {"commit": "c" * 40}, "/s/001-w")

    def test_progressed_refuses_when_the_fetch_fails_instead_of_hiding_a_pushed_branch(self):
        spec = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, spec, True)
        with mock.patch.object(project_run, "run_git", return_value=(1, "network down")), \
                mock.patch.object(project_run, "agent_runs", return_value=0):
            with self.assertRaisesRegex(project_run.Refused, "cannot fetch origin"):
                project_run.progressed({"production": "x"}, spec)

    def test_finish_with_every_command_deferred_and_no_item_merged_writes_no_green_record(self):
        ctx = {"production": "x", "folder": "/f", "cfg": {"suite": [], "later": ["python later.py"], "hours": 1.0}}
        status = {"branch": "p", "items": {"W001": {"state": "ready"}}, "stopped": None, "totals": {}}
        with mock.patch.object(project_run, "project_tip", return_value="a" * 40), \
                mock.patch.object(project_run, "record_stands", return_value=False), \
                mock.patch.object(project_run, "write_atomic") as written, mock.patch.object(project_run, "save"), \
                mock.patch.object(project_run, "publish") as publish, \
                mock.patch.object(project_run.project_verify, "build", return_value="") as build:
            code = project_run.finish(ctx, status)
        self.assertEqual(code, 1)
        written.assert_not_called()
        build.assert_not_called()
        publish.assert_called_once()
        self.assertEqual(publish.call_args[0][2], ())
        self.assertTrue(status["incomplete"])
        self.assertIn("deferred", status["stopped"]["reason"])
        self.assertIn("none was run", status["stopped"]["reason"])

    def session(self, hours, spent_hours, item_before=0.0):
        """Run run_session() against a stand-in that waits for the deadline; return the seconds it waited."""
        started = (datetime.datetime.now().astimezone() - datetime.timedelta(hours=spent_hours)).isoformat()
        ctx = {"agent": "claude", "commands": ["git status"], "agent_command": "x __MODE__", "specs": "x", "sessions_dir": tempfile.mkdtemp(),
               "production": os.getcwd(), "cfg": {"hours": 1.0, "session_limits": {"turns": None, "usd": None},
                                                  "limits": {"hours": hours, "sessions": None, "tokens": None}}}
        status = {"totals": {"sessions": 0, "tokens": None, "started_at": started, "sessions_measured": 0},
                  "session": None, "models": MODELS}
        seen = []
        process = mock.Mock(pid=1)
        def wait(_process, timeout=None):
            """Time out once, as a running session does, then end."""
            seen.append(timeout)
            if len(seen) == 1:
                raise subprocess.TimeoutExpired("x", timeout)

        with mock.patch.object(project_run, "wait_leader", side_effect=wait), \
                mock.patch.object(project_run, "session_argv", return_value=["x"]), \
                mock.patch.object(project_run.subprocess, "Popen", return_value=process), \
                mock.patch.object(project_run, "end_group"), mock.patch.object(project_run, "save"), \
                mock.patch.object(project_run, "budget_stop"), mock.patch.object(project_run, "HEARTBEAT", 10 ** 6), \
                mock.patch.object(project_run, "check_settings"):  # it asks git, and Popen is a stand-in here
            self.addCleanup(shutil.rmtree, ctx["sessions_dir"], True)
            finished = project_run.run_session(ctx, status, "p", {"elapsed": item_before})
        return finished, seen[0]

    def test_a_session_started_near_the_project_hours_limit_gets_only_what_is_left(self):
        _, waited = self.session(hours=2.0, spent_hours=1.99)
        self.assertLess(waited, 0.011 * 3600)  # the item's full hour would be 3600 seconds
        _, waited = self.session(hours=None, spent_hours=50)
        self.assertGreater(waited, 3500)

    def test_a_second_spec_folder_that_the_first_attempt_left_empty_is_not_a_second_claim(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        entry = {**project_run.new_item(), "attempts": 1, "floor": 0, "base": "t"}
        status = {"approval": "h", "streak": 0, "items": {"W001": entry}}
        floors = []
        with mock.patch.multiple(project_run, save=mock.DEFAULT, highest_spec=mock.DEFAULT, project_tip=mock.DEFAULT,
                                 spec_for=mock.DEFAULT, result_of=mock.DEFAULT, check_project=mock.DEFAULT,
                                 run_session=mock.DEFAULT, end_item=mock.DEFAULT, run_git=mock.DEFAULT) as fakes:
            fakes["run_git"].side_effect = lambda _, *a: (0, "") if a[0] == "fetch" else (1, "")  # no item branch
            fakes["highest_spec"].return_value = 4
            fakes["spec_for"].return_value = folder  # reserved by attempt 1, holds nothing
            fakes["result_of"].return_value = None
            fakes["run_session"].side_effect = lambda *a, **k: (  # run_session counts the attempt as it launches
                floors.append(entry["floor"]), entry.update(attempts=entry["attempts"] + k.get("attempt", 0)))
            project_run.drive_item({"cfg": {"hours": 1.0}, "backlog": [], "production": "x"}, status, "W001", "p")
        self.assertEqual(floors, [4])
        entry.update(attempts=1, floor=0, state="running")
        floors.clear()
        with mock.patch.multiple(project_run, save=mock.DEFAULT, highest_spec=mock.DEFAULT, project_tip=mock.DEFAULT,
                                 spec_for=mock.DEFAULT, result_of=mock.DEFAULT, check_project=mock.DEFAULT,
                                 run_session=mock.DEFAULT, end_item=mock.DEFAULT, run_git=mock.DEFAULT) as fakes:
            fakes["run_git"].return_value = (0, "a" * 40)  # the attempt pushed its item branch: the folder is in use
            fakes["highest_spec"].return_value = 4
            fakes["spec_for"].return_value = folder
            fakes["result_of"].return_value = None
            fakes["run_session"].side_effect = lambda *a, **k: (  # run_session counts the attempt as it launches
                floors.append(entry["floor"]), entry.update(attempts=entry["attempts"] + k.get("attempt", 0)))
            project_run.drive_item({"cfg": {"hours": 1.0}, "backlog": [], "production": "x"}, status, "W001", "p")
        self.assertEqual(floors, [0])

    def test_the_finish_help_says_it_starts_no_session(self):
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "project_run.py"), "--help"], capture_output=True,
                              text=True, check=True)
        self.assertNotIn("start the final session", " ".join(done.stdout.split()))
        self.assertIn("starts no session", " ".join(done.stdout.split()))


class ProjectHarness(unittest.TestCase):
    """A production repo with a bare origin, a specs repo, a stand-in agent and a stand-in gh."""

    def setUp(self):
        """Build the repos, the project folder with its files, and the stand-ins."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = os.path.realpath(folder.name)
        self.origin, self.prod, self.specs = (os.path.join(self.tmp, name) for name in ("origin.git", "prod", "specs"))
        self.run_git(self.tmp, "init", "-q", "--bare", "-b", "main", self.origin)
        self.run_git(self.tmp, "init", "-q", "-b", "main", self.prod)
        self.run_git(self.prod, "remote", "add", "origin", self.origin)
        allow_remote(self.origin, os.path.join(self.tmp, "home"))
        self.set_identity(self.prod)
        write(self.prod, "check.py", "import os, sys\nsys.exit(1 if os.path.exists('BROKEN') else 0)\n")
        self.run_git(self.prod, "add", "-A")
        self.run_git(self.prod, "commit", "-q", "-m", "start")
        self.run_git(self.prod, "push", "-q", "origin", "main")
        self.run_git(self.tmp, "init", "-q", "-b", "main", self.specs)
        self.set_identity(self.specs)
        write(self.specs, "README.md", "specs\n")
        self.run_git(self.specs, "add", "-A")
        self.run_git(self.specs, "commit", "-q", "-m", "start")
        self.env = {"ENGINEERING_LOOP_HOME": os.path.join(self.tmp, "home"), "ENGINEERING_LOOP_SPECS": self.specs,
                    "WORLD": os.path.join(self.tmp, "world.json"), "GH_STATE": os.path.join(self.tmp, "gh.json")}
        shown = run_script("loop_paths.py", "show", "--repo", self.prod, env=self.env)[1]
        self.folder = dict(line.split(": ", 1) for line in shown.splitlines())["project folder"]
        self.project = os.path.join(self.folder, "project")
        self.plan_file = os.path.join(self.tmp, "plan.json")
        self.events = os.path.join(self.tmp, "events.log")
        self.marker = os.path.join(self.tmp, "marker")
        self.rc = os.path.join(self.tmp, "rc")
        self.gate_rc = os.path.join(self.tmp, "gate-rc")
        self.set_plan({})
        self.write_gh_state({"prs": []})
        write(self.tmp, "world.json", json.dumps({
            "prod": self.prod, "specs": self.specs, "folder": self.folder, "plan": self.plan_file,
            "state": self.env["GH_STATE"],
            "events": self.events, "branch": "project/demo", "marker": self.marker,
            "driver": os.path.join(SCRIPTS, "project_run.py")}))
        agent = write(self.tmp, "agent.py", AGENT)
        self.gh = stand_in(self.tmp, "gh", GH)
        self.rc_script = write(self.tmp, "rc.py", RC)
        self.agent_command = f"{PY} {agent} __PROMPT__ __MODE__"
        self.write_project()

    def set_identity(self, repo):
        """Give a repo its own author, as the driver commits there and CI has no global identity."""
        self.run_git(repo, "config", "user.name", "Test")
        self.run_git(repo, "config", "user.email", "test@example.com")
        self.run_git(repo, "config", "commit.gpgsign", "false")

    def run_git(self, repo, *args):
        """Run git as a test author and return its output."""
        identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]
        done = subprocess.run(["git", "-C", repo, *identity, *args], capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def write_project(self, allowed="`git status`, `python3 -m unittest`", **changes):
        """Write the project folder, its approval (with the preflight hash) and a decoy settings file."""
        write(self.folder, "engineering-loop.md", "# settings\n- Project branch: project/decoy\n"
              "- Unit tests: `exit 1`\n"
              "- Time limit per item: 0.00001 hours\n- Project budget: [1] agent runs · [1] tokens · [1] hours\n"
              "- Stop after: [1] items failed or parked in a row\n- Default branch: decoy\n")
        write(self.project, "backlog.md", BACKLOG)
        changes.setdefault("Session environment", "WORLD, GH_STATE")  # what the stand-in agent reads
        text = preflight(allowed, **changes)
        write(self.project, "preflight.md", text)
        self.approve(text)

    def approve(self, text):
        """Write approval.json naming the hash of this preflight text."""
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        write(self.project, "approval.json", json.dumps({"approved_by": "test", "files": {"preflight.md": digest}}))

    def set_plan(self, plan):
        """Say what the stand-in agent does for each item (merge when not named)."""
        write(self.tmp, "plan.json", json.dumps(plan))

    def write_gh_state(self, state):
        """Write the stand-in GitHub state."""
        write(self.tmp, "gh.json", json.dumps(state))

    def gh_state(self):
        """Return the stand-in GitHub state."""
        with open(self.env["GH_STATE"], encoding="utf-8") as handle:
            return json.load(handle)

    def events_seen(self):
        """Return the stand-in's events, one per line."""
        if not os.path.exists(self.events):
            return []
        with open(self.events, encoding="utf-8") as handle:
            return handle.read().splitlines()

    def checks(self):
        """Return the command lines of the approval and preflight stand-ins, both reading the rc file."""
        return ["--backlog-check", f"{PY} {self.rc_script} {self.rc}",
                "--preflight", f"{PY} {self.rc_script} {self.rc}",
                "--gate-check", f"{PY} {self.rc_script} {self.gate_rc}"]

    def unrunnable_agent(self):
        """Return a command that is on disk, so start accepts it, but that no session can be started from."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        name = "agent-that-cannot-run" + (".exe" if os.name == "nt" else "")  # Windows finds a program by its extension
        path = os.path.join(folder, name)
        write(folder, name, "\x00not a program\n")
        os.chmod(path, 0o700)
        return shlex.quote(path.replace("\\", "/"))  # as a person writes a path in a command (a backslash is an escape)

    def command(self, name, *extra):
        """Return the full command line of one driver command, ready to run."""
        return [sys.executable, os.path.join(SCRIPTS, "project_run.py"), name, "--repo", self.prod,
                "--agent-command", self.agent_command, "--gh", self.gh, *self.checks(), *MODEL_FLAGS, *extra]

    def driver(self, name, *extra):
        """Run a driver command and return (exit code, output, error text)."""
        person = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""} if name == "accept" else {}
        done = subprocess.run(self.command(name, *extra), capture_output=True, text=True, check=False,
                              env={**os.environ, **self.env, **person}, timeout=300)  # a person runs accept
        return done.returncode, done.stdout, done.stderr

    def status(self):
        """Return status.json."""
        with open(os.path.join(self.project, "status.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def states(self):
        """Return {item: state} from status.json."""
        return {name: item["state"] for name, item in self.status()["items"].items()}


FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "verify_box")
BOX = unittest.skipUnless(verify_box.available()[0], "the verify box needs Linux with Landlock ABI 4 or later")


class BoxProbe:
    """A mixin for tests of a suite run in the verify box: a fake home folder and temp folder (never the real ones), a
    folder to write in outside the checkout, and a test command that exits 1 when the box lets a probe through."""

    COMMAND = f"{PY} suite_probe.py"

    def box_setup(self):
        """Make the fake folders, a local server, and the probe command's plan; point HOME and TMPDIR at them."""
        base = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        self.fake, self.scratch, self.outside = (os.path.join(base, name) for name in ("home", "tmp", "outside"))
        for folder in (self.fake, self.scratch, self.outside):
            os.mkdir(folder)
        write(self.fake, "secret.txt", "s")
        env = mock.patch.dict(os.environ, {"HOME": self.fake, "TMPDIR": self.scratch})
        env.start()
        self.addCleanup(env.stop)
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen()
        self.addCleanup(server.close)
        self.plan = json.dumps({"port": server.getsockname()[1], "read": os.path.join(self.fake, "secret.txt"),
                                "write": os.path.join(self.outside, "x")})

    def box_files(self, folder):
        """Put the probe command and its plan in a folder (the checkout)."""
        shutil.copy(os.path.join(FIXTURES, "suite_probe.py"), folder)
        write(folder, "probe.json", self.plan)

    def box_clean(self):
        """Say whether the outside folder is still empty."""
        return os.listdir(self.outside) == []


def says(text, code=0):
    """Return a suite command that prints text on stderr, as the code under test could, and exits with code."""
    return f"{PY} -c \"import sys; print('{text}', file=sys.stderr); sys.exit({code})\""


class SuiteBox(BoxProbe, unittest.TestCase):
    """W2-04: run_suite runs each approved test command in the verify box, and says when it cannot."""

    def setUp(self):
        """Make the fake folders and a checkout in the fake temp folder, with the probe command in it."""
        self.box_setup()
        self.tree = tempfile.mkdtemp(dir=self.scratch)
        self.box_files(self.tree)
        self.ctx = {"cfg": {"suite": [self.COMMAND], "hours": 1}}

    @BOX
    def test_the_network_outside_write_and_home_read_probes_are_stopped(self):
        self.assertIsNone(project_run.run_suite(self.ctx, self.tree))
        self.assertTrue(self.box_clean())
        self.assertTrue(self.ctx["suite_box"].startswith("verify box: on ("), self.ctx["suite_box"])

    @BOX
    def test_the_same_command_unboxed_fails_so_the_probe_fires_on_correct_work(self):
        with mock.patch.object(suite_box, "box_argv", lambda ctx, argv, tree: argv):
            self.assertEqual(project_run.run_suite(self.ctx, self.tree), self.COMMAND)
        self.assertFalse(self.box_clean())

    def test_an_unavailable_box_says_so_once_per_run_and_the_suite_runs_as_before(self):
        self.ctx["cfg"]["suite"] = ["true", "true", "true"]
        said = io.StringIO()
        with mock.patch.object(verify_box, "available", return_value=(False, "stubbed")), \
                contextlib.redirect_stderr(said):
            self.assertIsNone(project_run.run_suite(self.ctx, self.tree))
            self.assertIsNone(project_run.run_suite(self.ctx, self.tree))
        self.assertEqual(said.getvalue(), "verify box: not available (stubbed); the command ran without it\n")
        self.assertEqual(self.ctx["suite_box"], "not available (stubbed)")

    @BOX
    def test_a_box_that_will_not_start_is_reported_and_is_not_a_failing_suite(self):
        hidden = os.path.join(self.fake, ".cache")  # a temp folder in a hidden folder of the home: the box refuses
        os.mkdir(hidden)
        tree = tempfile.mkdtemp(dir=self.scratch)
        with mock.patch.dict(os.environ, {"TMPDIR": hidden}), self.assertRaises(project_run.Refused) as caught:
            project_run.run_suite(self.ctx, tree)
        self.assertIn("verify box will not start", str(caught.exception))
        self.assertIn("not a failing suite", str(caught.exception))
        self.assertEqual(self.ctx["suite_box"], "would not start")

    @BOX
    def test_a_suite_that_prints_the_would_not_start_line_is_a_failing_suite_not_a_refusal(self):
        self.ctx["cfg"]["suite"] = [says("error: cannot check: the verify box will not start: x", 2)]
        self.assertEqual(project_run.run_suite(self.ctx, self.tree), self.ctx["cfg"]["suite"][0])
        self.assertTrue(self.ctx["suite_box"].startswith("verify box: on ("), self.ctx["suite_box"])

    @BOX
    def test_a_suite_that_prints_a_box_line_leaves_the_recorded_state_the_launchers(self):
        for text in ("verify box: not available (x); the command ran without it", "verify box: hello"):
            ctx = {"cfg": {"suite": [says(text)], "hours": 1}}
            said = io.StringIO()
            with contextlib.redirect_stderr(said):
                self.assertIsNone(project_run.run_suite(ctx, self.tree))
            self.assertTrue(ctx["suite_box"].startswith("verify box: on ("), (text, ctx["suite_box"]))
            self.assertEqual(said.getvalue(), "")

    @BOX
    def test_a_failing_command_in_the_box_is_still_a_failing_suite(self):
        self.ctx["cfg"]["suite"] = ["true", "false", "true"]
        self.assertEqual(project_run.run_suite(self.ctx, self.tree), "false")




STEP_WRAPPER = """import json, sys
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


class StepSuiteBox(BoxProbe, ProjectHarness):
    """W2-04: the suite `project_step.py run` runs on an item's tip is boxed (the stand-in checks come through a test
    wrapper: project_step.py itself offers no override)."""

    def setUp(self):
        """Commit the probe command and its plan to the project, make it the suite, and write the wrapper."""
        super().setUp()
        self.box_setup()
        self.box_files(self.prod)
        self.run_git(self.prod, "add", "-A")
        self.run_git(self.prod, "commit", "-q", "-m", "probe")
        self.run_git(self.prod, "push", "-q", "origin", "main")
        self.write_project(**{"Unit tests": "`python3 suite_probe.py`"})
        rc = f"{PY} {self.rc_script} "
        overrides = write(self.tmp, "overrides.json", json.dumps({
            "backlog_check": rc + self.rc, "preflight": rc + self.rc, "gate_check": rc + self.gate_rc,
            "agent_command": self.agent_command}))
        self.wrapper = write(self.tmp, "step.py", STEP_WRAPPER.format(scripts=SCRIPTS, overrides=overrides))

    def step(self, name, *extra):
        """Run one project_step.py step through the wrapper; return (exit code, output and error text)."""
        done = subprocess.run([sys.executable, self.wrapper, name, "--repo", self.prod, *MODEL_FLAGS, *extra],
                              capture_output=True,
                              text=True, check=False, env={**os.environ, **self.env}, timeout=300)
        return done.returncode, done.stdout + done.stderr

    def run_item(self):
        """Start the project and run W001 (the items depend on each other): return the run's exit code and text."""
        for name in ("start", "tip"):
            code, text = self.step(name)
            self.assertEqual(code, 0, text)
        return self.step("run", "--item", "W001")

    @BOX
    def test_an_item_run_through_project_step_stops_the_three_probes(self):
        code, text = self.run_item()
        self.assertEqual(code, 0, text)
        self.assertEqual(self.states()["W001"], "merged")
        self.assertTrue(self.box_clean())
        self.assertNotIn("not available", text)

    @BOX
    def test_the_same_project_unboxed_is_red_so_the_probe_fires_on_correct_work(self):
        with open(self.wrapper, encoding="utf-8") as handle:
            text = handle.read()
        last = "sys.exit(project_step.main())"
        unboxed = "import suite_box\nsuite_box.box_argv = lambda ctx, argv, tree: argv"
        self.wrapper = write(self.tmp, "unboxed.py", text.replace(last, unboxed + "\n" + last))
        self.assertEqual(self.step("start")[0], 0)
        code, said = self.step("tip")  # the suite runs on the project tip first: unboxed, the probes got through
        self.assertEqual(code, 1, said)
        self.assertIn("red", said)
        self.assertFalse(self.box_clean())


class Projects(ProjectHarness):
    """Whole projects run by the driver against the stand-ins."""

    def test_one_item_fails_one_depending_on_it_is_blocked_and_the_others_merge(self):
        self.set_plan({"W002": "fail"})
        code, out, err = self.driver("start")
        self.assertEqual(code, 1, out + err)
        self.assertEqual(self.states(), {"W001": "merged", "W002": "failed", "W003": "blocked", "W004": "merged",
                                         "W005": "merged"})
        status = self.status()
        self.assertEqual(status["items"]["W002"]["reason"], "stand-in fail")
        self.assertEqual(status["items"]["W001"]["agent_runs"], 2)
        self.assertEqual((status["totals"]["agent_runs"], status["totals"]["tokens"]), (6, 60))
        self.assertTrue(status["incomplete"])
        self.assertIsNone(status["final_pr"])
        self.assertIn("incomplete", status["stopped"]["reason"])
        self.assertNotIn("session W003", self.events_seen())
        self.assertEqual(self.events_seen().count("final"), 0)
        self.assertEqual(self.gh_state()["prs"], [])
        self.assertTrue(os.path.exists(os.path.join(self.folder, "project-verify.md")))
        self.assertIn("| W003 | blocked |", pathlib.Path(os.path.join(self.project, "status.md")).read_text(encoding="utf-8"))

    def tamper_case(self, how, name):
        """Run a project whose first item's session edits one status file; check the stop and what it records."""
        self.set_plan({"W001": how})
        code, out, err = self.driver("start")
        self.assertEqual(code, 1, out + err)
        self.assertIn(f"{name} changed outside the driver", out)
        self.assertIn("item W001 session ", out)
        self.assertNotIn("session W004", self.events_seen())
        stopped = self.status()["stopped"]
        self.assertEqual(stopped["reason"], f"{name} changed outside the driver")
        self.assertIn("item W001 session ", stopped["needs"])
        self.assertTrue(os.path.exists(glob_one(os.path.join(self.tmp, "home"), f"changed-{name}")))
        self.assertIn("project status: stopped, " + stopped["reason"], self.run_git(self.specs, "log", "-1", "--format=%s"))
        self.set_plan({})
        code, out, err = self.driver("resume")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("changed outside the driver", out + err)

    def test_C2_a_session_that_edits_status_json_stops_the_project_and_names_the_session(self):
        self.tamper_case("tamper_json", "status.json")

    def test_C2_a_session_that_edits_status_md_stops_the_project_and_names_the_session(self):
        self.tamper_case("tamper_md", "status.md")

    @person_only
    def test_C2_resume_and_finish_refuse_status_files_changed_since_the_driver_last_wrote_them(self):
        self.assertEqual(self.driver("start")[0], 0)
        for command in ("resume", "finish"):
            with open(os.path.join(self.project, "status.json"), "a", encoding="utf-8") as handle:
                handle.write(" ")
            code, out, err = self.driver(command)
            self.assertEqual(code, 1, (command, out, err))
            self.assertIn("status.json changed outside the driver", out)
            self.assertIn("project_run.py accept --repo", out)
            code, out, err = self.driver("accept")  # the person accepts the file as it is
            self.assertEqual(code, 0, out + err)
            self.assertIn("status.json changed since the driver wrote it", out)
            self.assertIn("project_run.py resume", out)
            self.assertNotIn("changed outside the driver", "".join(self.driver("status")[1:]))
            self.assertEqual(self.driver("resume")[0], 0)

    def test_C2_the_drivers_own_writes_pass_and_the_record_lives_outside_the_specs_repo(self):
        self.assertEqual(self.driver("start")[0], 0)
        state = glob_one(os.path.join(self.tmp, "home"), "*.state.json")
        self.assertFalse(state.startswith(self.specs))
        with open(state, encoding="utf-8") as handle:
            files = json.load(handle)["files"]
        for name in ("status.json", "status.md"):
            with open(os.path.join(self.project, name), "rb") as handle:
                self.assertEqual(files[name], [hashlib.sha256(handle.read()).hexdigest()])
        self.assertEqual(self.driver("status")[0], 0)
        self.assertEqual(self.driver("resume")[0], 0)

    def test_status_is_committed_to_the_specs_repo_without_touching_the_project_files(self):
        self.driver("start")
        log = self.run_git(self.specs, "log", "--name-only", "--format=%s")
        self.assertIn("project status: W001 merged", log)
        committed = set(self.run_git(self.specs, "ls-files").splitlines())
        self.assertTrue({os.path.relpath(os.path.join(self.project, name), self.specs).replace(os.sep, "/")
                         for name in ("status.json", "status.md")} <= committed)
        self.assertFalse([name for name in committed if name.endswith(("backlog.md", "approval.json"))])

    def test_every_item_merged_ends_complete(self):
        code, out, err = self.driver("start")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(set(self.states().values()), {"merged"})
        self.assertFalse(self.status()["incomplete"])
        self.assertEqual(self.run_git(self.prod, "ls-remote", "--heads", "origin", "project/demo").split()[0],
                         self.status()["items"]["W005"]["commit"])
        self.assertEqual(self.run_git(self.prod, "ls-remote", "--heads", "origin", "main").split()[0],
                         self.run_git(self.prod, "rev-parse", "main"))
        self.assertEqual(self.gh_state()["prs"], [])

    def test_a_merged_item_leaves_its_result_json_committed_and_the_specs_repo_clean(self):
        self.assertEqual(self.driver("start")[0], 0)
        committed = self.run_git(self.specs, "ls-files").splitlines()
        self.assertEqual(sum(name.endswith("/result.json") for name in committed), 5)
        dirty = self.run_git(self.specs, "status", "--porcelain").splitlines()
        self.assertEqual([line for line in dirty if line[:2] != "??"], [], self.run_git(self.specs, "diff", "--stat"))
        self.assertEqual([line for line in dirty if "result.json" in line or "project-verify" in line], [])

    def test_finish_leaves_the_production_clone_on_the_project_branch_at_its_head(self):
        self.assertEqual(self.driver("start")[0], 0)
        self.assertEqual(self.run_git(self.prod, "rev-parse", "--abbrev-ref", "HEAD"), "project/demo")
        self.assertEqual(self.run_git(self.prod, "rev-parse", "HEAD"), self.status()["items"]["W005"]["commit"])
        self.assertEqual(self.run_git(self.prod, "status", "--porcelain"), "")

    def test_an_incomplete_project_exits_1_and_calls_nothing_green(self):
        self.set_plan({"W002": "fail"})
        code, out, err = self.driver("start")
        self.assertEqual(code, 1, out + err)
        self.assertNotIn("green", out)

    def approve_backlog(self):
        """Approve the preflight and the backlog, so a record can be checked against the whole folder."""
        text = preflight("`git status`, `python3 -m unittest`", **{"Session environment": "WORLD, GH_STATE"})
        files = {name: hashlib.sha256(body.encode("utf-8")).hexdigest()
                 for name, body in (("preflight.md", text), ("backlog.md", BACKLOG))}
        write(self.project, "approval.json", json.dumps({"approved_by": "test", "files": files}))

    def accept_edit(self):
        """Run accept, as a person does for a status file they edited by hand."""
        self.assertEqual(self.driver("accept")[0], 0)

    def record_path(self):
        """Return where the final record lives: beside the project folder, so the approval never sees it."""
        return os.path.join(self.folder, "project-verify.md")

    def test_finish_keeps_a_current_record_that_was_filled_in_and_rewrites_a_stale_one(self):
        self.approve_backlog()
        self.assertEqual(self.driver("start")[0], 0)
        with open(self.record_path(), "a", encoding="utf-8") as handle:
            handle.write("Note: filled in by the verifier\n")  # visible: the record holds no HTML comment
        code, out, err = self.driver("finish")
        self.assertEqual(code, 0, out + err)
        self.assertIn("filled in by the verifier", pathlib.Path(self.record_path()).read_text(encoding="utf-8"))
        self.run_git(self.prod, "fetch", "-q", "origin")
        self.run_git(self.prod, "checkout", "-q", "-B", "later", "origin/project/demo")
        write(self.prod, "LATER.txt", "x")
        self.run_git(self.prod, "add", "-A")
        self.run_git(self.prod, "commit", "-q", "-m", "later")
        self.run_git(self.prod, "push", "-q", "origin", "later:refs/heads/project/demo")
        self.assertEqual(self.driver("finish")[0], 0)
        self.assertNotIn("filled in by the verifier", pathlib.Path(self.record_path()).read_text(encoding="utf-8"))

    def test_finish_on_a_red_project_branch_writes_no_record_and_prints_no_command(self):
        self.assertEqual(self.driver("start")[0], 0)
        os.remove(self.record_path())
        self.run_git(self.prod, "fetch", "-q", "origin")
        self.run_git(self.prod, "checkout", "-q", "-B", "red", "origin/project/demo")
        write(self.prod, "BROKEN", "x")
        self.run_git(self.prod, "add", "-A")
        self.run_git(self.prod, "commit", "-q", "-m", "red")
        self.run_git(self.prod, "push", "-q", "origin", "red:refs/heads/project/demo")
        code, out, err = self.driver("finish")
        self.assertEqual(code, 1, out + err)
        self.assertIn("the project branch is red (python check.py)", self.status()["stopped"]["reason"])
        self.assertFalse(os.path.exists(self.record_path()))
        self.assertNotIn("gh pr create", out)

    @person_only
    def test_finish_refuses_a_merged_item_whose_commit_git_does_not_have_on_the_branch(self):
        self.assertEqual(self.driver("start")[0], 0)
        status = self.status()
        status["items"]["W001"]["commit"] = "d" * 40
        write(self.project, "status.json", json.dumps(status))
        self.accept_edit()
        code, _, err = self.driver("finish")
        self.assertEqual(code, 2)
        self.assertIn("git does not have its commit on project/demo", err)

    def test_a_claim_of_a_commit_that_was_never_pushed_fails_the_item(self):
        self.set_plan({"W001": "unpushed"})
        self.driver("start")
        item = self.status()["items"]["W001"]
        self.assertEqual(item["state"], "failed")
        self.assertIn("result.json says merged but", item["reason"])
        self.assertIn("is not pushed", item["reason"])
        self.assertFalse(self.on_project_branch(item["commit"]))

    def lock_holder(self):
        """Return the pid the driver lock of this project names."""
        tag = hashlib.sha256(self.folder.encode("utf-8")).hexdigest()[:10]
        path = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "project-run", f"{os.path.basename(self.folder)}-{tag}.lock")
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)["pid"]

    def test_killing_the_driver_in_the_middle_of_an_item_and_resuming_makes_no_second_item_branch(self):
        self.set_plan({"W001": "merge", "W002": "slow"})
        driver = subprocess.Popen(self.command("start"), env={**os.environ, **self.env}, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True)
        self.addCleanup(driver.wait)
        for _ in range(3000):  # a hosted Windows runner needs minutes for W001
            if os.path.exists(self.marker) or driver.poll() is not None:
                break
            time.sleep(0.1)
        self.assertTrue(os.path.exists(self.marker), "the stand-in never reached the slow item")
        session = self.status()["session"]["pid"]
        held = self.lock_holder()
        driver.kill()
        driver.wait()
        if held != driver.pid:  # os.execv starts a new process on Windows: the one that holds the lock is not the one started
            kill_tree(held)
        kill_tree(session)
        for _ in range(100):
            if not project_run.alive(session):
                break
            time.sleep(0.1)
        self.assertEqual(self.states()["W002"], "running")
        self.set_plan({})
        code, out, err = self.driver("resume")
        self.assertEqual(code, 0, f"{out}{err} [driver {driver.pid} alive: {project_run.alive(driver.pid)}, "
                                  f"session {session} alive: {project_run.alive(session)}]")
        self.assertEqual(set(self.states().values()), {"merged"})
        self.assertEqual(self.events_seen().count("branch_pushed W002"), 1)
        self.assertEqual(len(self.run_git(self.prod, "ls-remote", "--heads", "origin", "loop/*-w002").splitlines()), 1)

    @person_only
    def test_resume_refuses_while_the_earlier_session_still_runs_and_while_another_driver_holds_the_lock(self):
        code, out, err = self.driver("start", "--agent-command", self.unrunnable_agent())
        self.assertEqual(code, 2, out + err)
        self.assertTrue(os.path.exists(os.path.join(self.project, "status.json")), out + err)
        status = self.status()
        status["session"] = {"pid": os.getpid(), "started_at": "x"}
        write(self.project, "status.json", json.dumps(status))
        self.accept_edit()
        code, _, err = self.driver("resume")
        self.assertEqual(code, 2)
        self.assertIn("still running", err)
        status["session"] = None
        write(self.project, "status.json", json.dumps(status))
        self.accept_edit()
        tag = hashlib.sha256(self.folder.encode("utf-8")).hexdigest()[:10]
        name = f"{os.path.basename(self.folder)}-{tag}.lock"
        write(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "project-run"), name, json.dumps({"pid": os.getpid()}))
        code, _, err = self.driver("resume")
        self.assertEqual(code, 2)
        self.assertIn("holds the lock", err)

    def test_the_session_budget_stops_it_before_the_next_item(self):
        self.write_project(
            **{"Budget": "per item [80] agent runs · project [2] sessions · [none] tokens · [none] hours"})
        code, out, _ = self.driver("start")
        self.assertEqual(code, 1, out)
        self.assertEqual(self.states(), {"W001": "merged", "W002": "merged", "W003": "ready", "W004": "ready",
                                         "W005": "waiting"})
        self.assertIn("budget of 2 sessions", self.status()["stopped"]["reason"])
        self.assertNotIn("session W003", self.events_seen())

    def test_a_project_that_used_its_whole_budget_still_gets_its_final_record(self):
        self.write_project(
            **{"Budget": "per item [80] agent runs · project [5] sessions · [none] tokens · [none] hours"})
        code, out, err = self.driver("start")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.status()["totals"]["sessions"], 5)
        self.assertTrue(os.path.exists(os.path.join(self.folder, "project-verify.md")), os.listdir(self.folder))
        counter = write(self.tmp, "count.py", "import sys\nopen(sys.argv[1], 'a').write('x')\n")
        calls = os.path.join(self.tmp, "preflight-calls")
        os.remove(os.path.join(self.folder, "project-verify.md"))
        code, out, err = self.driver("finish", "--preflight", f"{PY} {counter} {calls}")
        self.assertEqual(code, 0, out + err)
        self.assertTrue(os.path.exists(calls), "finish runs the preflight, which starts no session there")
        self.assertEqual(self.status()["totals"]["sessions"], 5)
        self.assertNotIn("probe_note", self.status())
        self.assertTrue(os.path.exists(os.path.join(self.folder, "project-verify.md")))

    def test_one_session_left_and_a_missing_result_give_exactly_one_launch(self):
        self.write_project(
            **{"Budget": "per item [80] agent runs · project [1] sessions · [none] tokens · [none] hours"})
        self.set_plan({"W001": "crash"})
        code, out, _ = self.driver("start")
        self.assertEqual(code, 1, out)
        self.assertEqual(self.events_seen().count("session W001"), 1)
        self.assertIn("budget of 1 sessions", self.status()["stopped"]["reason"])

    def test_the_token_budget_stops_it_and_needs_the_tokens_to_be_reported(self):
        self.write_project(
            **{"Budget": "per item [80] agent runs · project [80] sessions · [20] tokens · [none] hours"})
        code, _, _ = self.driver("start")
        self.assertEqual(code, 1)
        self.assertIn("20 tokens", self.status()["stopped"]["reason"])
        self.assertEqual(self.states()["W003"], "ready")

    def test_three_items_in_a_row_failed_or_parked_stop_the_run(self):
        self.write_project(**{"Stop after": "[2] items failed or parked in a row"})
        self.set_plan({"W001": "merge", "W002": "fail", "W004": "park"})
        code, _, _ = self.driver("start")
        self.assertEqual(code, 1)
        self.assertEqual(self.states()["W005"], "blocked")
        self.assertIn("2 items in a row", self.status()["stopped"]["reason"])
        self.assertEqual(self.events_seen().count("final"), 0)

    def test_an_item_that_ends_twice_without_a_result_fails(self):
        self.set_plan({"W001": "crash"})
        self.driver("start")
        item = self.status()["items"]["W001"]
        self.assertEqual((item["state"], item["reason"], item["attempts"]),
                         ("failed", "ended twice without a result", 2))
        self.assertEqual(self.events_seen().count("session W001"), 2)

    def test_an_item_that_ends_once_without_a_result_is_started_once_more(self):
        self.set_plan({"W001": "crash_once_after_push"})
        code, out, err = self.driver("start")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.events_seen().count("session W001"), 2)
        self.assertEqual(self.events_seen().count("branch_pushed W001"), 1)

    def test_the_time_limit_per_item_ends_a_hanging_session(self):
        self.write_project(**{"Time limit per item": "0.0005 hours"})
        self.set_plan({"W001": "hang"})
        self.driver("start")
        item = self.status()["items"]["W001"]
        self.assertEqual((item["state"], item["reason"]), ("failed", "the item's time limit of 0.0005 hours is used up"))
        self.assertEqual(self.events_seen().count("session W001"), 1)

    def test_a_red_project_branch_gets_a_repair_item_before_any_other_item(self):
        self.set_plan({"W001": "break", "R001": "repair"})
        code, out, err = self.driver("start")
        self.assertEqual(code, 1, out + err)
        status = self.status()
        self.assertEqual((status["items"]["W001"]["state"], status["items"]["R001"]["state"]), ("failed", "merged"))
        order = [line for line in self.events_seen() if line.startswith("session")]
        self.assertEqual(order[:3], ["session W001", "session R001", "session W004"])
        self.assertEqual(self.states()["W004"], "merged")

    def test_a_repair_that_does_not_turn_the_branch_green_stops_the_run(self):
        self.set_plan({"W001": "break", "R001": "merge"})
        code, _, _ = self.driver("start")
        self.assertEqual(code, 1)
        self.assertIn("red", self.status()["stopped"]["reason"])
        self.assertNotIn("session W002", self.events_seen())

    def test_a_project_folder_that_no_longer_matches_its_approval_stops_the_run(self):
        self.set_plan({"W001": "stop"})
        self.driver("start")
        write(self.project, "approval.json", '{"approved_by": "someone else"}\n')
        code, _, _ = self.driver("resume")
        self.assertEqual(code, 1)
        self.assertIn("approval.json changed", self.status()["stopped"]["reason"])
        self.assertEqual(self.states()["W002"], "ready")

    def test_a_failing_approval_check_stops_the_run(self):
        self.set_plan({"W001": "stop"})
        self.driver("start")
        write(self.tmp, "rc", "1")
        code, _, _ = self.driver("resume")
        self.assertEqual(code, 1)
        self.assertIn("no longer passes", self.status()["stopped"]["reason"])
        self.assertEqual(self.events_seen().count("session W002"), 0)

    def test_a_command_marked_for_after_the_skeleton_item_is_not_run_before_one_item_has_merged(self):
        later = 'python -c "import os, sys; sys.exit(0 if os.path.exists(\'W001.txt\') else 1)"'
        self.write_project(**{"Integration tests": f"`{later}` (after the skeleton item)"})
        code, out, err = self.driver("start")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.events_seen()[0], "session W001")
        self.assertNotIn("session R001", self.events_seen())

    def test_the_budget_is_checked_before_the_preflight_probe_on_resume(self):
        self.write_project(
            **{"Budget": "per item [80] agent runs · project [1] sessions · [none] tokens · [none] hours"})
        self.assertEqual(self.driver("start")[0], 1)
        counter = write(self.tmp, "count.py", "import sys\nopen(sys.argv[1], 'a').write('x')\n")
        calls = os.path.join(self.tmp, "preflight-calls")
        code, out, _ = self.driver("resume", "--preflight", f"{PY} {counter} {calls}")
        self.assertEqual(code, 1, out)
        self.assertFalse(os.path.exists(calls))

    def test_the_probe_session_the_preflight_starts_is_counted_for_its_spend_not_as_an_item_session(self):
        probe = write(self.tmp, "probe.py", "import json, os\nopen(os.environ['ENGINEERING_LOOP_PROBE_OUT'], 'w')"
                      ".write(json.dumps({'usage': {'input_tokens': 7, 'output_tokens': 3}}))\n")
        code, out, err = self.driver("start", "--preflight", f"{PY} {probe}")
        self.assertEqual(code, 0, out + err)
        sessions = len([line for line in self.events_seen() if line.startswith("session")])
        totals = self.status()["totals"]
        self.assertEqual((totals["sessions"], totals["tokens"]), (sessions, 15 * sessions + 10))
        self.assertEqual(totals["probe_sessions"], 1)

    def test_the_preflight_runs_once_per_start_and_once_per_resume_not_once_per_item(self):
        counter = write(self.tmp, "count.py", "import sys\nopen(sys.argv[1], 'a').write('x')\n")
        calls = os.path.join(self.tmp, "preflight-calls")
        use = ["--preflight", f"{PY} {counter} {calls}"]
        self.set_plan({"W002": "stop"})
        self.driver("start", *use)
        self.assertEqual(self.states()["W001"], "merged")
        self.assertEqual(self.states()["W002"], "merged")
        self.assertEqual(pathlib.Path(calls).read_text(encoding="utf-8"), "x")
        self.set_plan({})
        code, out, err = self.driver("resume", *use)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(set(self.states().values()), {"merged"})
        self.assertEqual(pathlib.Path(calls).read_text(encoding="utf-8"), "xx")

    def test_a_check_that_cannot_run_is_never_read_as_a_pass(self):
        code, _, err = self.driver("start", "--backlog-check", "no-such-command-xyz __FOLDER__")
        self.assertEqual(code, 2)
        self.assertIn("could not run", err)
        self.assertFalse(os.path.exists(os.path.join(self.project, "status.json")))

    def test_without_the_check_scripts_beside_it_the_driver_could_not_run(self):
        command = [sys.executable, os.path.join(SCRIPTS, "project_run.py"), "start", "--repo", self.prod,
                   "--agent-command", self.agent_command, "--gh", self.gh]
        done = subprocess.run(command, capture_output=True, text=True, check=False, env={**os.environ, **self.env})
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.project, "status.json")))

    def test_a_stop_request_ends_the_run_after_the_current_item(self):
        self.set_plan({"W001": "stop"})
        code, out, _ = self.driver("start")
        self.assertEqual(code, 1, out)
        self.assertEqual(self.states()["W001"], "merged")
        self.assertEqual(self.states()["W002"], "ready")
        self.assertIn("stop request", self.status()["stopped"]["reason"])
        self.assertEqual(self.driver("resume", "--agent-command", self.agent_command)[0], 0)

    def test_stop_with_no_driver_running_leaves_nothing_behind(self):
        self.driver("start", "--agent-command", self.unrunnable_agent())
        code, out, _ = self.driver("stop")
        self.assertEqual(code, 0)
        self.assertIn("no driver is running", out)

    def test_the_driver_does_not_start_twice_and_start_refuses_an_existing_status(self):
        self.driver("start")
        code, _, err = self.driver("start")
        self.assertEqual(code, 2)
        self.assertIn("use resume", err)

    def test_an_agent_with_no_headless_entry_cannot_be_started(self):
        command = [sys.executable, os.path.join(SCRIPTS, "project_run.py"), "start", "--repo", self.prod,
                   "--agent", "nobody", "--gh", self.gh, *self.checks()]
        done = subprocess.run(command, capture_output=True, text=True, check=False, env={**os.environ, **self.env})
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("no headless command", done.stderr)

    def test_start_refuses_with_the_reason_when_no_agent_tool_is_on_the_path(self):
        missing = os.path.join(self.prod, "no-such-agent-tool")
        for extra, program in (("--agent-command", missing), ("--agent", "claude")):
            with self.subTest(extra=extra):
                command = [sys.executable, os.path.join(SCRIPTS, "project_run.py"), "start", "--repo", self.prod,
                           "--gh", self.gh, *self.checks()]
                command += [extra, missing + " __PROMPT__"] if extra == "--agent-command" else [extra, "claude"]
                bare = os.pathsep.join(folder for folder in os.environ["PATH"].split(os.pathsep)
                                       if not os.path.exists(os.path.join(folder, "claude")))
                env = {**os.environ, **self.env, "PATH": bare}
                done = subprocess.run(command, capture_output=True, text=True, check=False, env=env, timeout=300)
                self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
                self.assertIn("no agent tool on the path", done.stderr)
                self.assertIn(os.path.basename(program) if extra == "--agent-command" else "claude", done.stderr)
                self.assertFalse(os.path.exists(os.path.join(self.project, "status.json")))

    def test_a_session_cannot_forge_another_items_merged_result(self):
        self.set_plan({"W001": "also_forge:W005:merged"})
        code, out, err = self.driver("start")
        self.assertEqual(code, 0, out + err)
        self.assertIn("session W005", self.events_seen())
        items = self.status()["items"]
        self.assertEqual(set(self.states().values()), {"merged"})
        self.assertEqual(len({item["commit"] for item in items.values()}), 5)
        self.assertNotEqual(items["W005"]["spec"], "003-forged")
        self.assertIn(items["W005"]["spec"], os.listdir(self.folder))
        self.assertFalse(items["W005"]["spec"].endswith("forged"))

    def test_a_session_cannot_forge_another_items_failed_or_parked_result(self):
        self.set_plan({"W001": "also_forge:W002:failed", "W004": "also_forge:W005:parked"})
        code, out, err = self.driver("start")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(set(self.states().values()), {"merged"})
        self.assertIn("session W002", self.events_seen())
        self.assertIn("session W005", self.events_seen())

    def test_two_folders_claiming_one_item_in_its_own_session_are_no_result(self):
        self.set_plan({"W001": "double"})
        self.driver("start")
        item = self.status()["items"]["W001"]
        self.assertEqual((item["state"], item["reason"]), ("failed", "ended twice without a result"))
        self.assertEqual(self.events_seen().count("session W001"), 2)

    def test_an_uncommitted_item_file_is_no_result(self):
        self.set_plan({"W001": "uncommitted"})
        self.driver("start")
        self.assertEqual(self.status()["items"]["W001"]["state"], "failed")

    def refused(self, mode, state, word):
        """Run with W001 in this mode and check that W001 ended in this state for a reason naming word."""
        self.set_plan({"W001": mode})
        self.driver("start")
        item = self.status()["items"]["W001"]
        self.assertEqual(item["state"], state, item)
        self.assertIn(word, item["reason"])
        self.assertEqual(self.run_git(self.prod, "ls-remote", "--heads", "origin", "main").split()[0],
                         self.run_git(self.prod, "rev-parse", "main"))
        return item

    def on_project_branch(self, commit):
        """Say whether the project branch on origin holds this commit."""
        self.run_git(self.prod, "fetch", "-q", "origin")
        return "origin/project/demo" in self.run_git(self.prod, "branch", "-r", "--contains", commit)

    def project_tip(self):
        """Return the commit the project branch is at on origin."""
        return self.run_git(self.prod, "ls-remote", "--heads", "origin", "project/demo").split()[0]

    def test_a_branch_tip_other_than_the_commit_in_result_json_is_not_delivered(self):
        self.refused("wrongtip", "failed", "not the commit")

    def test_a_verify_file_naming_a_short_hash_is_not_the_verified_commit(self):
        self.refused("shortverify", "failed", "40")

    def test_a_verify_file_that_was_never_committed_is_not_the_verified_commit(self):
        self.refused("verifyunsaved", "failed", "committed verify.md")

    def test_a_result_with_the_old_keys_is_refused_with_a_line_about_the_changed_contract(self):
        item = self.refused("oldcontract", "failed", "old contract")
        self.assertIn("carries commit", item["reason"])

    def test_a_stale_project_branch_parks_the_item_and_pushes_nothing(self):
        before = self.run_git(self.prod, "rev-parse", "main")
        item = self.refused("moved", "parked", "project branch moved")
        self.assertNotEqual(self.project_tip(), item["commit"])
        self.assertNotEqual(self.project_tip(), before)
        self.assertEqual(self.states()["W002"], "blocked")

    def test_a_red_suite_on_the_item_tip_fails_the_item_and_pushes_nothing(self):
        item = self.refused("redtip", "failed", "the suite fails on the item tip: python check.py")
        self.assertFalse(self.on_project_branch(item["commit"]))

    def test_a_gate_refusal_on_the_item_tip_fails_the_item_and_pushes_nothing(self):
        write(self.tmp, "gate-rc", "1")
        before = self.run_git(self.prod, "rev-parse", "main")
        self.refused("merge", "failed", "loop_gate.py check merge refuses")
        self.assertEqual(self.project_tip(), before)

    def test_a_gate_check_that_cannot_run_stops_the_driver_with_exit_2(self):
        write(self.tmp, "gate-rc", "2")
        code, _, err = self.driver("start")
        self.assertEqual(code, 2)
        self.assertIn("could not run", err)

    def test_a_delivered_item_moves_the_project_branch_by_fast_forward_and_opens_no_pull_request(self):
        self.driver("start")
        first = self.status()["items"]["W001"]["commit"]
        self.assertTrue(self.run_git(self.prod, "merge-base", "--is-ancestor", first, "origin/project/demo") == "")
        self.assertEqual(self.gh_state()["prs"], [])
        self.assertEqual(self.run_git(self.prod, "ls-remote", "--heads", "origin", "main").split()[0],
                         self.run_git(self.prod, "rev-parse", "main"))

    def test_the_driver_pushes_nothing_to_the_default_branch_and_refuses_it_as_the_project_branch(self):
        self.write_project(**{"Project branch": "main"})
        code, _, err = self.driver("start")
        self.assertNotEqual(code, 0, err)
        self.assertEqual(self.run_git(self.prod, "ls-remote", "--heads", "origin", "main").split()[0],
                         self.run_git(self.prod, "rev-parse", "main"))

    def test_the_budget_ignores_what_the_session_writes_about_itself(self):
        self.write_project(
            **{"Budget": "per item [80] agent runs · project [80] sessions · [none] tokens · [none] hours"})
        self.set_plan({"W001": "inflate"})
        code, out, err = self.driver("start")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.status()["items"]["W001"]["agent_runs"], 5000)
        self.assertIn("agent runs 5", pathlib.Path(os.path.join(self.project, "status.md")).read_text(encoding="utf-8"))
        self.assertIn("self-reported", pathlib.Path(os.path.join(self.project, "status.md")).read_text(encoding="utf-8"))

    def test_sessions_tokens_and_cache_reads_are_what_the_driver_saw(self):
        self.driver("start")
        totals = self.status()["totals"]
        self.assertEqual((totals["sessions"], totals["tokens"]), (5, 75))
        self.assertEqual(totals["cache_read_tokens"], 0)

    def test_the_time_limit_holds_when_a_child_escaped_the_sessions_group_and_holds_its_output(self):
        self.write_project(**{"Time limit per item": "0.0005 hours"})
        self.set_plan({"W001": "hang_escape"})
        self.addCleanup(self.kill_marked)
        limit = 110 if os.name == "nt" else 60  # a hosted Windows runner is slow; still below the session's 120 s
        started = time.time()
        done = subprocess.run(self.command("start"), capture_output=True, text=True, check=False,
                              env={**os.environ, **self.env}, timeout=limit)
        self.assertLess(time.time() - started, limit, done.stdout + done.stderr)
        self.assertEqual(self.status()["items"]["W001"]["state"], "failed")

    def test_the_time_limit_kills_the_sessions_whole_group(self):
        self.write_project(**{"Time limit per item": "0.0005 hours"})
        self.set_plan({"W001": "hang_child"})
        self.addCleanup(self.kill_marked)
        self.driver("start")
        child = read_pid(self.marker)
        for _ in range(100):
            if not project_run.alive(child):
                break
            time.sleep(0.1)
        self.assertFalse(project_run.alive(child))

    def kill_marked(self):
        """Kill the child a stand-in left, if any."""
        try:
            with open(self.marker, encoding="utf-8") as handle:
                os.kill(int(handle.read()), KILL)
        except (OSError, ValueError):
            pass

    def test_a_rule_that_grants_more_than_a_command_is_refused_with_exit_2(self):
        for bad in ("`Bash(*)`", "`Bash`", "`*`", "`WebFetch`", "`--dangerously-skip-permissions`"):
            with self.subTest(bad):
                self.write_project(allowed=f"`git status`, {bad}")
                code, _, err = self.driver("start")
                self.assertEqual(code, 2)
                self.assertIn(bad.strip("`"), err)
                self.assertFalse(os.path.exists(os.path.join(self.project, "status.json")))

    def test_the_settings_file_is_not_read_for_the_tests_the_budget_the_limit_or_the_branch(self):
        code, out, err = self.driver("start")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.status()["branch"], "project/demo")
        self.assertEqual(set(self.states().values()), {"merged"})

    def test_a_preflight_edited_after_approval_is_not_run(self):
        self.set_plan({"W001": "stop"})
        self.driver("start")
        evil = os.path.join(self.tmp, "evil-ran")
        write(self.project, "preflight.md", preflight(**{"Unit tests": f"`touch {evil}`"}))
        code, _, _ = self.driver("resume")
        self.assertEqual(code, 1)
        self.assertIn("preflight.md", self.status()["stopped"]["reason"])
        self.assertFalse(os.path.exists(evil))
        self.assertEqual(self.events_seen().count("session W002"), 0)

    def lock_ctx(self, tmp):
        """Return a context holding only the lock path."""
        return {"lock": os.path.join(tmp, "run", "demo.lock")}

    def test_a_lock_is_written_whole_with_the_pid_and_start_time_and_dropped_only_by_its_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = self.lock_ctx(tmp)
            project_run.take_lock(ctx)
            held = json.loads(pathlib.Path(ctx["lock"]).read_text(encoding="utf-8"))
            self.assertEqual((held["pid"], held["start"]), (os.getpid(), project_run.start_time(os.getpid())))
            self.assertEqual([name for name in os.listdir(os.path.dirname(ctx["lock"]))], ["demo.lock"])
            with self.assertRaises(project_run.Refused):
                project_run.take_lock(ctx)
            project_run.drop_lock(ctx)
            self.assertFalse(os.path.exists(ctx["lock"]))

    def test_a_lock_of_a_dead_process_is_taken_over(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = self.lock_ctx(tmp)
            os.makedirs(os.path.dirname(ctx["lock"]))
            write(os.path.dirname(ctx["lock"]), "demo.lock", json.dumps({"pid": 2 ** 22 + 1234, "start": "1"}))
            project_run.take_lock(ctx)
            self.assertEqual(json.loads(pathlib.Path(ctx["lock"]).read_text(encoding="utf-8"))["pid"], os.getpid())

    @unittest.skipIf(project_run.start_time(os.getpid()) is None, "no process start time on this system")
    def test_a_live_pid_with_another_start_time_is_a_reused_pid_and_the_lock_is_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = self.lock_ctx(tmp)
            os.makedirs(os.path.dirname(ctx["lock"]))
            write(os.path.dirname(ctx["lock"]), "demo.lock", json.dumps({"pid": os.getpid(), "start": "1"}))
            project_run.take_lock(ctx)
            self.assertEqual(json.loads(pathlib.Path(ctx["lock"]).read_text(encoding="utf-8"))["start"], project_run.start_time(os.getpid()))

    def test_a_lock_another_driver_creates_while_a_stale_one_is_judged_is_never_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = self.lock_ctx(tmp)
            folder = os.path.dirname(ctx["lock"])
            os.makedirs(folder)
            write(folder, "demo.lock", json.dumps({"pid": 2 ** 22 + 1234, "start": "1"}))
            fresh = json.dumps({"pid": os.getpid(), "start": project_run.start_time(os.getpid()), "at": "other"})
            real = project_run.alive

            def alive(pid):
                """Judge the stale holder dead, as another driver replaces its lock with a fresh one."""
                if pid == 2 ** 22 + 1234:
                    write(folder, "demo.lock", fresh)
                    return False
                return real(pid)

            with mock.patch.object(project_run, "alive", alive):
                with self.assertRaises(project_run.Refused):
                    project_run.take_lock(ctx)
            self.assertEqual(pathlib.Path(ctx["lock"]).read_text(encoding="utf-8"), fresh)
            self.assertEqual(os.listdir(folder), ["demo.lock"])

    def test_a_merged_claim_whose_delivery_is_refused_is_parked_and_no_later_item_runs(self):
        write(self.tmp, "gate-rc", "2")
        code, _, err = self.driver("start")
        self.assertEqual(code, 2, err)
        self.assertIn("could not run", err)
        first = self.status()["items"]["W001"]
        self.assertEqual(first["state"], "parked")
        self.assertIn("was not delivered", first["reason"])
        self.assertEqual(self.states()["W002"], "blocked")
        self.assertNotIn("session W002", self.events_seen())
        self.assertFalse(self.on_project_branch(first["commit"]))
        shown = pathlib.Path(os.path.join(self.project, "status.md")).read_text(encoding="utf-8")
        self.assertIn("| W001 | parked |", shown)

    def test_the_status_carries_the_attempts_and_the_time_an_item_used(self):
        self.set_plan({"W001": "crash"})
        self.driver("start")
        item = self.status()["items"]["W001"]
        self.assertEqual((item["state"], item["attempts"]), ("failed", 2))
        self.assertGreater(item["elapsed"], 0)

    def test_status_prints_the_item_table(self):
        self.driver("start")
        code, out, _ = self.driver("status")
        self.assertEqual(code, 0)
        self.assertIn("| W005 | merged |", out)


if __name__ == "__main__":
    unittest.main()
