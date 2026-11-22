"""Drive a project: one fresh agent session per backlog item, each judged from the facts, with a status file."""
import argparse
import contextlib
import datetime
import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile

import loop_paths

HERE = os.path.dirname(os.path.abspath(__file__))
HEADLESS = os.path.join(HERE, "headless.json")
FINAL = ("merged", "failed", "parked")
ENDED = ("failed", "parked", "blocked")
ITEM = re.compile(r"^###\s+(W\d+):\s*(.*?)\s*$")
AFTER = re.compile(r"\bAfter:\s*([^·\n]*)")
COMMIT = re.compile(r"Commit verified:\s*\[?([0-9a-fA-F]{7,40})")
SETTING = r"^\s*-\s*{}:\s*(.*)$"
SUITE = ("Install", "Unit tests", "Integration tests", "End-to-end tests", "Lint / format / type check", "Rule tests")
TOOL_RULE = re.compile(r"^[A-Z][A-Za-z]*(\(.*\))?$")
BACKLOG_CHECK = [sys.executable, os.path.join(HERE, "check_backlog.py"), "verify-approval", "__FOLDER__"]
PREFLIGHT = [sys.executable, os.path.join(HERE, "preflight.py"), "__FOLDER__"]


class Refused(Exception):
    """The driver could not run or could not tell: exit 2."""


class Stopped(Exception):
    """A stop condition holds: exit 1, with what is needed."""

    def __init__(self, reason, needs):
        """Keep the reason and what the person must do."""
        super().__init__(reason)
        self.reason, self.needs = reason, needs


def now():
    """Return the time with its offset, to the second."""
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def read(path):
    """Return a file's text, or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return None


def read_json(path):
    """Return the JSON object in a file, or None when it is missing or is not an object."""
    try:
        data = json.loads(read(path) or "")
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def write_atomic(path, text):
    """Write a file through a temporary file in its own folder, so no reader sees half of it."""
    handle, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
    with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
        out.write(text)
    os.replace(temporary, path)


def sha256(path):
    """Return the SHA-256 of a file, or None when it cannot be read."""
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def alive(pid):
    """Say whether a process with this id exists."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
        return bool(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def setting(text, name):
    """Return a settings line's value without its comment, brackets and quotes, or None when the line is missing."""
    found = re.search(SETTING.format(re.escape(name)), text, re.MULTILINE)
    return found.group(1).split("<!--")[0].strip() if found else None


def count(value, unit):
    """Return the number written before a unit in a budget line: an int, None for 'none', 'missing' when absent."""
    found = re.search(rf"\[?\s*(\d+(?:\.\d+)?|none)\s*\]?\s*{unit}", value or "", re.IGNORECASE)
    if not found:
        return "missing"
    return None if found.group(1).lower() == "none" else float(found.group(1))


def read_settings(text):
    """Return the settings the driver acts on, or raise Refused naming the line that is missing or unreadable."""
    branch = (setting(text, "Project branch") or "").strip("[]` ")
    if not branch or branch.lower() == "none" or "|" in branch:
        raise Refused("the settings file has no 'Project branch:' line naming a branch such as project/[slug]")
    hours = re.search(r"\[?\s*(\d+(?:\.\d+)?)\s*\]?\s*hours?", setting(text, "Time limit per item") or "")
    if not hours or float(hours.group(1)) <= 0:
        raise Refused("the settings file has no 'Time limit per item: [n] hours' line")
    budget = setting(text, "Project budget")
    limits = {unit: count(budget, unit) for unit in ("agent runs", "tokens", "hours")}
    if budget is None or "missing" in limits.values():
        raise Refused("the settings file has no 'Project budget: [n] agent runs · [n or none] tokens · [n or none] "
                      "hours' line")
    after = re.search(r"\d+", setting(text, "Stop after") or "")
    default = (setting(text, "Default branch") or "main").strip("[]` ")
    suite = []
    for name in SUITE:
        suite += [] if (setting(text, name) or "").strip("[]` .").lower() in ("", "none") else [
            command.strip() for command in re.findall(r"`([^`]+)`", setting(text, name))]
    return {"branch": branch, "default": default, "hours": float(hours.group(1)), "limits": limits,
            "stop_after": int(after.group()) if after else 3, "suite": suite}


def allowed_commands(preflight):
    """Return the commands preflight.md allows without a prompt, or raise Refused when it names none."""
    found = re.search(r"Commands allowed without a prompt:\s*(.*)$", preflight or "", re.MULTILINE)
    text = found.group(1).split("<!--")[0] if found else ""
    names = re.findall(r"`([^`]+)`", text) or [part.strip(" []") for part in text.split(",")]
    names = [name for name in names if name and name.lower() not in ("none", "list")]
    if not names:
        raise Refused("preflight.md lists no 'Commands allowed without a prompt'; a session with nobody to answer "
                      "needs an explicit list")
    return names


def tool_rules(commands):
    """Return the entries as permission rules: a ready rule stays, a command becomes Bash(command *)."""
    return [name if TOOL_RULE.match(name) else f"Bash({name} *)" for name in commands]


def parse_backlog(text):
    """Return the backlog's items in order as {id, title, after}."""
    items = []
    for line in text.splitlines():
        found = ITEM.match(line)
        if found:
            items.append({"id": found.group(1), "title": found.group(2), "after": []})
        elif items and AFTER.search(line):
            items[-1]["after"] = re.findall(r"W\d+", AFTER.search(line).group(1))
    return items


def headless_entry(agent):
    """Return the headless entry for an agent from headless.json, or raise Refused when it has none."""
    entry = (read_json(HEADLESS) or {}).get(agent)
    if not isinstance(entry, dict):
        raise Refused(f"no headless command is known for the agent {agent!r}; set one with --agent-command")
    return entry


def session_argv(agent, prompt, commands, override=None):
    """Return the command line that starts one non-interactive session with this prompt."""
    entry = headless_entry(agent) if not override else {"join": ","}
    template = shlex.split(override) if override else entry["command"]
    allowed = entry["join"].join(list(entry.get("tools", [])) + tool_rules(commands))
    return [word.replace("__PROMPT__", prompt).replace("__ALLOWED__", allowed) for word in template]


def tokens_of(output):
    """Return the tokens a session's JSON output reports (input plus output), or None when it reports none."""
    try:
        data = json.loads(output)
    except ValueError:
        return None
    for item in reversed(data if isinstance(data, list) else [data]):
        usage = item.get("usage") if isinstance(item, dict) else None
        counts = [usage.get(key) for key in ("input_tokens", "output_tokens")] if isinstance(usage, dict) else [None]
        if all(isinstance(number, int) for number in counts):
            return sum(counts)
    return None


def kill(process):
    """End a session and everything it started."""
    with contextlib.suppress(OSError):
        if os.name == "nt":
            process.kill()
        else:
            os.killpg(process.pid, signal.SIGKILL)


def run_command(argv, folder):
    """Run an external check with __FOLDER__ filled in; return its exit code, 2 when it is not found or cannot run."""
    argv = [word.replace("__FOLDER__", folder) for word in argv]
    try:
        return subprocess.run(argv, capture_output=True, text=True, check=False, timeout=600).returncode
    except (OSError, subprocess.TimeoutExpired):
        return 2


def run_git(repo, *args):
    """Run a git command and return (exit code, output)."""
    result = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=False, timeout=300)
    return result.returncode, result.stdout.strip()


def ask_gh(ctx, *args):
    """Return the parsed JSON of a gh command, or raise Refused when GitHub could not be asked."""
    try:
        result = subprocess.run([*ctx["gh"], *args], capture_output=True, text=True, check=False, timeout=120,
                                cwd=ctx["production"])
        return json.loads(result.stdout) if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def context(args):
    """Return everything a command needs: paths, settings, the commands for the checks and sessions."""
    try:
        paths = loop_paths.resolve(args.repo, args.specs)
    except loop_paths.NotSet as error:
        raise Refused(str(error))
    text = read(paths["settings"])
    if text is None:
        raise Refused(f"cannot read the settings file {paths['settings']}")
    folder = os.path.join(paths["folder"], "project")
    run_dir = os.path.join(loop_paths.home(), "project-run")
    tag = hashlib.sha256(paths["folder"].encode("utf-8")).hexdigest()[:10]
    return {
        **paths, "settings_text": text, "cfg": read_settings(text), "project_dir": folder, "agent": args.agent,
        "agent_command": args.agent_command, "gh": shlex.split(args.gh),
        "backlog_check": shlex.split(args.backlog_check) if args.backlog_check else BACKLOG_CHECK,
        "preflight": shlex.split(args.preflight) if args.preflight else PREFLIGHT,
        "lock": os.path.join(run_dir, f"{paths['project']}-{tag}.lock"),
        "stop_file": os.path.join(run_dir, f"{paths['project']}-{tag}.stop"),
        "status": os.path.join(folder, "status.json"), "status_md": os.path.join(folder, "status.md"),
    }


def take_lock(ctx):
    """Take the driver lock for this project, or raise Refused when a live driver holds it."""
    os.makedirs(os.path.dirname(ctx["lock"]), exist_ok=True)
    for _ in range(2):
        try:
            handle = os.open(ctx["lock"], os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            held = read_json(ctx["lock"]) or {}
            if alive(held.get("pid")):
                raise Refused(f"another driver (process {held['pid']}) holds the lock for this project")
            with contextlib.suppress(OSError):
                os.remove(ctx["lock"])
            continue
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(json.dumps({"pid": os.getpid(), "at": now()}))
        return
    raise Refused(f"could not take the driver lock {ctx['lock']}")


def drop_lock(ctx):
    """Release the driver lock if this process holds it."""
    if (read_json(ctx["lock"]) or {}).get("pid") == os.getpid():
        with contextlib.suppress(OSError):
            os.remove(ctx["lock"])


def render(status):
    """Return status.md: one line of totals and a table of the items."""
    totals = status["totals"]
    lines = [f"# Project status: {status['project']}", "",
             f"Branch: {status['branch']} · started {totals['started_at']} · agent runs {totals['agent_runs']} · "
             f"tokens {totals['tokens'] if totals['tokens'] is not None else 'unmeasured'}"]
    if status["stopped"]:
        lines += ["", f"Stopped: {status['stopped']['reason']}. Needed: {status['stopped']['needs']}"]
    if status.get("final_pr"):
        lines += ["", f"Final pull request: #{status['final_pr']}" + (" (incomplete)" if status["incomplete"] else "")]
    lines += ["", "| Item | State | Spec | Pull request | Commit | Agent runs | Reason |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    for name, item in status["items"].items():
        cells = [name, item["state"], item["spec"], item["pr"], item["commit"], item["agent_runs"], item["reason"]]
        lines.append("| " + " | ".join("" if cell is None else str(cell).replace("|", "/") for cell in cells) + " |")
    return "\n".join(lines) + "\n"


def save(ctx, status):
    """Write status.json and status.md in the project folder."""
    status["totals"]["agent_runs"] = sum(item["agent_runs"] for item in status["items"].values())
    write_atomic(ctx["status"], json.dumps(status, indent=2) + "\n")
    write_atomic(ctx["status_md"], render(status))


def publish(ctx, message):
    """Commit and push only the two status files to the specs repo; a failed push is a warning, not a stop."""
    names = [os.path.relpath(ctx["status"], ctx["specs"]), os.path.relpath(ctx["status_md"], ctx["specs"])]
    run_git(ctx["specs"], "add", "--", *names)
    code, _ = run_git(ctx["specs"], "diff", "--cached", "--quiet", "--", *names)
    if code == 0:
        return
    code, output = run_git(ctx["specs"], "commit", "-m", message, "--", *names)
    if code != 0:
        raise Refused(f"cannot commit the status files to the specs repo: {output}")
    if run_git(ctx["specs"], "rev-parse", "--abbrev-ref", "@{u}")[0] == 0 and run_git(ctx["specs"], "push")[0] != 0:
        print("warning: the status commit was not pushed", file=sys.stderr)


def load_status(ctx):
    """Return the saved status, or raise Refused when there is none or it is unreadable."""
    status = read_json(ctx["status"])
    if status is None:
        raise Refused(f"no status file at {ctx['status']}; use start")
    return status


def spec_for(ctx, item):
    """Return the spec folder whose item.json names this item, or None."""
    for _, name in loop_paths.numbered(ctx["folder"]):
        data = read_json(os.path.join(ctx["folder"], name, "item.json"))
        if data and data.get("item") == item:
            return os.path.join(ctx["folder"], name)
    return None


def result_of(spec, item):
    """Return the valid result.json of a spec folder for this item, or None."""
    data = read_json(os.path.join(spec, "result.json")) if spec else None
    if not data or data.get("item") != item or data.get("state") not in FINAL:
        return None
    return data


def agent_runs(spec):
    """Return how many agent runs the spec folder's run log records."""
    total = 0
    for line in ((read(os.path.join(spec, ".run", "run-log.jsonl")) if spec else "") or "").splitlines():
        with contextlib.suppress(ValueError, AttributeError):
            total += json.loads(line).get("kind") == "agent"
    return total


def check_project(ctx, expected):
    """Check the approval and preflight; raise Stopped when one fails and Refused when one could not run."""
    approval = os.path.join(ctx["project_dir"], "approval.json")
    seen = sha256(approval)
    if seen is None:
        raise Refused(f"{approval} is missing: the project is not approved")
    if expected and seen != expected:
        raise Stopped("approval.json changed after the run began", "a person to check the project folder")
    for argv, label in ((ctx["backlog_check"], "check_backlog.py verify-approval"), (ctx["preflight"], "preflight")):
        code = run_command(argv, ctx["folder"])
        if code == 2:
            raise Refused(f"{label} could not run")
        if code != 0:
            raise Stopped(f"{label} no longer passes", "a person to fix what it reports, then resume")
    return seen


def budget_stop(ctx, status):
    """Raise Stopped when the project budget is reached."""
    limits, totals = ctx["cfg"]["limits"], status["totals"]
    if limits["agent runs"] is not None and totals["agent_runs"] >= limits["agent runs"]:
        raise Stopped(f"the project budget of {int(limits['agent runs'])} agent runs is reached",
                      "a person to raise it")
    if limits["tokens"] is not None:
        if totals["sessions_measured"] < totals["sessions"]:
            raise Stopped("a session did not report its tokens, so the token budget cannot be checked",
                          "a person to remove the token limit or fix the report")
        if (totals["tokens"] or 0) >= limits["tokens"]:
            raise Stopped(f"the project budget of {int(limits['tokens'])} tokens is reached", "a person to raise it")
    if limits["hours"] is not None:
        spent = datetime.datetime.now().astimezone() - datetime.datetime.fromisoformat(totals["started_at"])
        if spent.total_seconds() / 3600 >= limits["hours"]:
            raise Stopped(f"the project budget of {limits['hours']:g} hours is reached", "a person to raise it")


def suite_state(ctx, status):
    """Fetch, run the settings' commands on the project branch in a temporary worktree; return the failing command."""
    repo, branch = ctx["production"], status["branch"]
    run_git(repo, "fetch", "--quiet", "origin")
    remote = run_git(repo, "rev-parse", "--verify", "--quiet", f"origin/{branch}")[0] == 0
    ref = f"origin/{branch}" if remote else branch
    if not ctx["cfg"]["suite"]:
        raise Refused("the settings file names no test command to run on the project branch")
    with tempfile.TemporaryDirectory() as folder:
        tree = os.path.join(folder, "tree")
        code, output = run_git(repo, "worktree", "add", "--detach", tree, ref)
        if code != 0:
            raise Refused(f"cannot check out {ref}: {output}")
        try:
            for command in ctx["cfg"]["suite"]:
                try:
                    done = subprocess.run(command, shell=True, cwd=tree, capture_output=True, text=True, check=False,
                                          timeout=ctx["cfg"]["hours"] * 3600)
                except subprocess.TimeoutExpired:
                    return command
                if done.returncode != 0:
                    return command
        finally:
            run_git(repo, "worktree", "remove", "--force", tree)
    return None


def settle(status, backlog):
    """Set waiting, ready and blocked for every item that has not run; running and final items stay."""
    changed = True
    while changed:
        changed = False
        for item in backlog:
            entry = status["items"][item["id"]]
            if entry["state"] in FINAL or entry["state"] == "running":
                continue
            states = [status["items"].get(name, {"state": "waiting"})["state"] for name in item["after"]]
            state = "blocked" if any(s in ENDED for s in states) else "ready" if all(s == "merged" for s in states) \
                else "waiting"
            if state != entry["state"]:
                entry["state"], changed = state, True


def new_item():
    """Return the status entry of an item that has not run."""
    return {"state": "waiting", "spec": None, "pr": None, "commit": None, "agent_runs": 0, "reason": None,
            "attempts": 0}


def run_session(ctx, status, prompt):
    """Start one session, wait up to the item time limit, and return whether it ended by itself (not timed out)."""
    argv = session_argv(ctx["agent"], prompt, ctx["commands"], ctx["agent_command"])
    try:
        process = subprocess.Popen(argv, cwd=ctx["production"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, start_new_session=os.name != "nt")
    except OSError as error:
        raise Refused(f"cannot start the agent command {argv[0]}: {error.strerror}")
    status["session"] = {"pid": process.pid, "started_at": now()}
    save(ctx, status)
    finished = True
    try:
        output, _ = process.communicate(timeout=ctx["cfg"]["hours"] * 3600)
    except subprocess.TimeoutExpired:
        kill(process)
        output, _ = process.communicate()
        finished = False
    status["session"] = None
    totals = status["totals"]
    totals["sessions"] += 1
    measured = tokens_of(output or "")
    if measured is not None:
        totals["sessions_measured"] += 1
        totals["tokens"] = (totals["tokens"] or 0) + measured
    return finished


def confirm_merged(ctx, status, result, spec):
    """Return None when the pull request is merged into the project branch at the verified commit, else why not."""
    number = result.get("pr")
    if not isinstance(number, int):
        return "result.json names no pull request"
    found = ask_gh(ctx, "pr", "view", str(number), "--json", "state,baseRefName,headRefOid")
    if found is None:
        raise Refused(f"GitHub could not be asked about pull request {number}")
    named = COMMIT.search(read(os.path.join(spec, "verify.md")) or "")
    claimed = str(result.get("verified_commit") or "")
    head = str(found.get("headRefOid") or "")
    if found.get("state") != "MERGED":
        return f"pull request {number} is {found.get('state')}, not merged"
    if found.get("baseRefName") != status["branch"]:
        return f"pull request {number} merged into {found.get('baseRefName')}, not {status['branch']}"
    if not claimed or not head.startswith(claimed[:7]) or not named or not head.startswith(named.group(1)[:7]):
        return f"the head of pull request {number} is not the commit that result.json and verify.md name"
    return None


def drive_item(ctx, status, item, prompt):
    """Run sessions for one item until it has a result or has ended twice without one; set its state."""
    entry = status["items"][item]
    entry["state"] = "running"
    save(ctx, status)
    spec = spec_for(ctx, item)
    while not result_of(spec, item):
        if entry["attempts"] >= 2:
            entry.update(state="failed", reason="ended twice without a result")
            break
        print(f"{item}: starting a session (attempt {entry['attempts'] + 1})")
        run_session(ctx, status, prompt)
        spec = spec_for(ctx, item)
        if not result_of(spec, item):
            entry["attempts"] += 1
        save(ctx, status)
    else:
        result = result_of(spec, item)
        problem = confirm_merged(ctx, status, result, spec) if result["state"] == "merged" else None
        entry.update(pr=result.get("pr"), commit=result.get("verified_commit"), reason=result.get("reason"))
        entry["state"] = "failed" if problem else result["state"]
        entry["reason"] = f"result.json says merged but {problem}" if problem else entry["reason"]
    entry["spec"] = os.path.basename(spec) if spec else None
    entry["agent_runs"] = agent_runs(spec)
    status["streak"] = 0 if entry["state"] == "merged" else status["streak"] + 1
    settle(status, ctx["backlog"])
    save(ctx, status)
    publish(ctx, f"project status: {item} {entry['state']}")
    print(f"{item}: {entry['state']}" + (f" ({entry['reason']})" if entry["reason"] else ""))


def next_repair(status):
    """Return the next repair item's id."""
    return f"R{sum(1 for name in status['items'] if name.startswith('R')) + 1:03d}"


def finish(ctx, status):
    """Start the final session and return the exit code: 0 when the final pull request is open and complete."""
    items = status["items"]
    status["incomplete"] = any(item["state"] != "merged" for item in items.values())
    print("finish: starting the final session")
    run_session(ctx, status, "/engineering-loop:project finish")
    opened = ask_gh(ctx, "pr", "list", "--head", status["branch"], "--base", ctx["cfg"]["default"], "--state", "open",
                    "--json", "number")
    if opened is None:
        raise Refused("GitHub could not be asked for the final pull request")
    if opened:
        status["final_pr"] = opened[0]["number"]
    if not opened:
        status["stopped"] = {"reason": "the final session ended without opening the final pull request",
                             "needs": "a person to run finish again or open it"}
    elif status["incomplete"]:
        status["stopped"] = {"reason": "the project is incomplete: items are failed, parked or blocked",
                             "needs": "a person to read the final pull request and the status"}
    save(ctx, status)
    publish(ctx, "project status: final session")
    return 1 if status["stopped"] else 0


def loop(ctx, status, backlog):
    """Run the loop once per item until the project is done or a stop condition holds; return the exit code."""
    while True:
        status["stopped"] = None
        try:
            if os.path.exists(ctx["stop_file"]):
                with contextlib.suppress(OSError):
                    os.remove(ctx["stop_file"])
                raise Stopped("a stop request was left", "a person to resume")
            check_project(ctx, status["approval"])
            budget_stop(ctx, status)
            if status["streak"] >= ctx["cfg"]["stop_after"]:
                raise Stopped(f"{status['streak']} items in a row are failed or parked", "a person to read the reasons")
            repair = status.get("repair")
            if repair and status["items"][repair["item"]]["state"] == "running":
                drive_item(ctx, status, repair["item"], repair["prompt"])
                continue
            failing = suite_state(ctx, status)
            if failing is None:
                status["repair"] = None
            elif repair:
                raise Stopped(f"the project branch is red ({failing}) after a repair run",
                              "a person to fix the project branch")
            else:
                name = next_repair(status)
                status["items"][name] = new_item()
                status["repair"] = {"item": name, "prompt": (
                    f'/engineering-loop:run "Repair the red project branch: `{failing}` fails" --item {name} '
                    f"--base {status['branch']} --no-questions")}
                drive_item(ctx, status, name, status["repair"]["prompt"])
                continue
            settle(status, backlog)
            ready = next((item for item in backlog if status["items"][item["id"]]["state"] in ("running", "ready")),
                         None)
            if ready is None:
                save(ctx, status)
                return finish(ctx, status)
            prompt = f"/engineering-loop:run --item {ready['id']} --base {status['branch']} --no-questions"
            drive_item(ctx, status, ready["id"], prompt)
        except Stopped as stop:
            status["stopped"] = {"reason": stop.reason, "needs": stop.needs}
            save(ctx, status)
            publish(ctx, f"project status: stopped, {stop.reason}")
            print(f"stopped: {stop.reason}; needed: {stop.needs}")
            return 1
        except Refused as error:
            status["stopped"] = {"reason": str(error), "needs": "a person to fix what stopped the driver"}
            save(ctx, status)
            raise


def prepare(args):
    """Return the context, with the allowed commands and the backlog read, for start and resume."""
    ctx = context(args)
    ctx["commands"] = allowed_commands(read(os.path.join(ctx["project_dir"], "preflight.md")))
    backlog = parse_backlog(read(os.path.join(ctx["project_dir"], "backlog.md")) or "")
    if not backlog:
        raise Refused("backlog.md has no items")
    ctx["backlog"] = backlog
    return ctx, backlog


def start(args):
    """Create the project branch and a first status, then run the loop."""
    ctx, backlog = prepare(args)
    take_lock(ctx)
    try:
        if os.path.exists(ctx["status"]):
            raise Refused("a status file exists: use resume, not start")
        try:
            approval = check_project(ctx, None)
        except Stopped as stop:
            raise Refused(f"{stop.reason}; {stop.needs}")
        branch, repo, default = ctx["cfg"]["branch"], ctx["production"], ctx["cfg"]["default"]
        run_git(repo, "fetch", "--quiet", "origin")
        if run_git(repo, "rev-parse", "--verify", "--quiet", branch)[0] == 0 or run_git(
                repo, "rev-parse", "--verify", "--quiet", f"origin/{branch}")[0] == 0:
            raise Refused(f"the branch {branch} already exists")
        base = f"origin/{default}" if run_git(repo, "rev-parse", "--verify", "--quiet", f"origin/{default}")[0] == 0 \
            else default
        for command in (("branch", branch, base), ("push", "origin", f"{branch}:refs/heads/{branch}")):
            if command[0] == "push" and run_git(repo, "remote", "get-url", "origin")[0] != 0:
                continue
            code, output = run_git(repo, *command)
            if code != 0:
                raise Refused(f"git {command[0]} failed: {output}")
        status = {"project": ctx["project"], "branch": branch, "approval": approval,
                  "items": {item["id"]: new_item() for item in backlog},
                  "totals": {"agent_runs": 0, "tokens": None, "sessions": 0, "sessions_measured": 0,
                             "started_at": now()}, "stopped": None, "streak": 0, "repair": None, "session": None,
                  "incomplete": False, "final_pr": None}
        save(ctx, status)
        publish(ctx, "project status: started")
        return loop(ctx, status, backlog)
    finally:
        drop_lock(ctx)


def resume(args):
    """Run the loop from the saved status."""
    ctx, backlog = prepare(args)
    take_lock(ctx)
    try:
        status = load_status(ctx)
        session = status.get("session") or {}
        if alive(session.get("pid")):
            raise Refused(f"a session (process {session['pid']}) from the earlier driver is still running")
        status["session"] = None
        unknown = [item["id"] for item in backlog if item["id"] not in status["items"]]
        if unknown:
            raise Refused(f"the backlog has items the status does not know: {', '.join(unknown)}")
        for entry in status["items"].values():
            entry.setdefault("attempts", 0)
        return loop(ctx, status, backlog)
    finally:
        drop_lock(ctx)


def show(args):
    """Print the status as status.md would show it."""
    ctx = context(args)
    print(render(load_status(ctx)), end="")
    return 0


def stop(args):
    """Leave a stop request for a running driver."""
    ctx = context(args)
    held = read_json(ctx["lock"]) or {}
    if not alive(held.get("pid")):
        print("no driver is running for this project; nothing to stop")
        return 0
    write_atomic(ctx["stop_file"], now() + "\n")
    print(f"stop requested: the driver (process {held['pid']}) stops after the current item")
    return 0


def final(args):
    """Start the final session for a project whose items have run."""
    ctx, _ = prepare(args)
    take_lock(ctx)
    try:
        status = load_status(ctx)
        status["stopped"] = None
        try:
            check_project(ctx, status["approval"])
        except Stopped as halt:
            raise Refused(f"{halt.reason}; {halt.needs}")
        return finish(ctx, status)
    finally:
        drop_lock(ctx)


def main(argv=None):
    """Run a command; exit 0 when the project is complete, 1 when a stop condition stopped it, 2 when it cannot run."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, function, text in (
        ("start", start, "create the project branch and run every item"),
        ("resume", resume, "carry on from status.json"),
        ("status", show, "print the status"),
        ("stop", stop, "ask the running driver to stop after the current item"),
        ("finish", final, "start the final session: project verify and the final pull request"),
    ):
        sub = commands.add_parser(name, help=text)
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
        sub.add_argument("--specs", help="use this specs repo instead of the saved one")
        sub.add_argument("--agent", default="claude", help="the agent tool whose headless command starts sessions")
        sub.add_argument("--agent-command", help="start sessions with this command line; __PROMPT__ and __ALLOWED__ "
                                                 "stand for the prompt and the allowed tools")
        sub.add_argument("--gh", default="gh", help="the gh command line")
        sub.add_argument("--backlog-check", help="command line of the approval check; __FOLDER__ is the project folder")
        sub.add_argument("--preflight", help="command line of the preflight check; __FOLDER__ is the project folder")
        sub.set_defaults(run=function)
    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except Refused as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
