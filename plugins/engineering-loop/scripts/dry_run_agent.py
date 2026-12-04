"""The project dry run led by an agent: the lead session's command and record, and the checks only that mode has."""
import datetime
import json
import os
import subprocess
import sys
import uuid

import gate_unread
import project_run
from guard_checks.report import esc
from loop_md import command_value, shell_command, split_command

HERE = os.path.dirname(os.path.abspath(__file__))
LEADS = ("driver", "agent")
SKILL = "project-lead"  # C3c's skill; its name is open to change in C4
STEP = "project_step.py"  # C3a's step script: begin and deliver
WORKER = "item-worker"  # C3c's item sub-agent
FOLDER = "lead"  # in the sandbox, beside its three repositories, never inside one
RECORD = "lead.json"
ZERO = "0" * 40
MOVED = "no project branch moved except by deliver"


def lead_prompt(folder, production):
    """Return what the lead session is asked: the skill, and only what differs in a sandbox."""
    preflight = command_value([sys.executable, os.path.join(HERE, "dry_run.py"), "preflight", folder])
    return (f"/engineering-loop:{SKILL} Deliver the approved project in {folder} for the production repo "
            f"{production}. Run each backlog item through {STEP} begin, one {WORKER} sub-agent and {STEP} deliver, "
            "as the skill says. This is a dry-run sandbox on this machine with no git host: the project folder is "
            f"already approved (for this sandbox only), the preflight here is `{preflight}`, and no pull request is "
            "opened; stop after the final record is judged and committed in the specs repo.")


def lead_argv(prompt, mode, preflight_text, where, agent_command=None):
    """Return the command line of the lead session and the mode word it carries ('' when it carries none).

    `where` is {session_id, specs, settings}: as for an item session, the specs repo is added and the allowed commands
    go into a settings file written fresh.
    """
    word = project_run.vendor_modes("claude").get(mode, "")
    if agent_command:
        template = split_command(agent_command)
        carries = any("__MODE__" in part for part in template)
        argv = [part.replace("__PROMPT__", prompt).replace("__MODE__", word) for part in template]
        return argv, word if carries else ""
    commands = project_run.allowed_commands(preflight_text)
    argv = project_run.session_argv("claude", prompt, commands, add_dir=where["specs"], settings=where["settings"],
                                    session_id=where["session_id"], permissions=mode)
    return argv, word if "--permission-mode" in argv else ""


def notice(case, folder, production):
    """Return what the person sees about an agent-led project: the self-approval, and the lead command to run."""
    command = shell_command([sys.executable, os.path.join(HERE, "dry_run.py"), "lead"])
    return "\n".join((
        f"project folder: {os.path.join(folder, 'project')}",
        "APPROVAL: this script approved the project folder (sandbox only): a real project is approved by a person in",
        "their own terminal (check_backlog.py approve), never by a script or an agent.",
        f"The project branch {case['branch']} does not exist yet. This dry run is led by an agent: one claude -p",
        f"session runs the {SKILL} skill, which moves the project branch only through {STEP} deliver. It spends real",
        "agent time. Run the lead session from a terminal:",
        f"  {command}",
        "Then run: dry_run.py report"))


def record_path(sandbox):
    """Return the path of the lead sessions' record."""
    return os.path.join(sandbox, FOLDER, RECORD)


def load_record(sandbox):
    """Return the lead sessions' record, {"sessions": []} when there is none or it is unreadable."""
    try:
        with open(record_path(sandbox), encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError):
        return {"sessions": []}
    return found if isinstance(found, dict) and isinstance(found.get("sessions"), list) else {"sessions": []}


def save_record(sandbox, record):
    """Write the lead sessions' record."""
    os.makedirs(os.path.join(sandbox, FOLDER), exist_ok=True)
    with open(record_path(sandbox), "w", encoding="utf-8", newline="\n") as handle:
        json.dump(record, handle, indent=1)
        handle.write("\n")


def run_lead(sandbox, paths, mode, agent_command=None):
    """Run one lead session in the production repo, its output kept in the sandbox; return its exit status."""
    production, folder = os.path.join(sandbox, "production"), paths["folder"]
    with open(os.path.join(folder, "project", "preflight.md"), encoding="utf-8") as handle:
        preflight_text = handle.read()
    session_id = str(uuid.uuid4())
    where = {"session_id": session_id, "specs": paths["specs"],
             "settings": os.path.join(sandbox, FOLDER, "settings.json")}
    argv, word = lead_argv(lead_prompt(folder, production), mode, preflight_text, where, agent_command)
    record = load_record(sandbox)
    entry = {"mode": mode if word else "unset", "mode_word": word, "session_id": session_id,
             "output": f"session-{len(record['sessions']) + 1}.out", "exit": None,
             "started_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
    record["sessions"].append(entry)
    save_record(sandbox, record)  # before the session: a cut-off run still shows that it started
    env = {key: value for key, value in os.environ.items() if key != gate_unread.ITEM_SESSION}
    with open(os.path.join(sandbox, FOLDER, entry["output"]), "w", encoding="utf-8") as out:
        try:
            done = subprocess.run(argv, cwd=production, env=env, stdout=out, stderr=subprocess.STDOUT, check=False)
            entry["exit"] = done.returncode
        except OSError as error:
            out.write(f"could not start the lead session: {error}\n")
            entry["exit"] = 127
    entry["ended_at"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    save_record(sandbox, record)
    print(f"lead session {len(record['sessions'])} ended with exit status {entry['exit']}; output: "
          f"{os.path.join(sandbox, FOLDER, entry['output'])}")
    return entry["exit"]


def mode_check(add, sandbox, wanted):
    """Add the check that every lead session ran in the mode start set (the mode word on its command line)."""
    sessions = load_record(sandbox)["sessions"]
    modes = [str(entry.get("mode")) for entry in sessions if isinstance(entry, dict)]
    add(f"every lead session ran in {wanted} mode, as start set it", bool(modes) and set(modes) == {wanted},
        f"modes recorded in {RECORD}: {', '.join(modes) or 'none (no lead session ran)'}")


def reflog(git_dir, branch):
    """Return [(old, new)] of a branch's reflog in a git folder, or None when it has none."""
    try:
        with open(os.path.join(git_dir, "logs", "refs", "heads", *branch.split("/")), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return None
    return [tuple(line.split(" ")[:2]) for line in lines if line.count(" ") >= 2]


def moves_problem(name, moves, allowed, ancestor, tip=None):
    """Return what is wrong with a branch's moves, or '': each lands on an allowed commit, forward, unbroken."""
    if not moves:
        return f"{name} has no reflog of the project branch"
    previous = ZERO
    for number, (old, new) in enumerate(moves, 1):
        if old != previous:
            return f"{name} move {number} starts at {old[:12]}, not where move {number - 1} left it (a gap)"
        if new not in allowed:
            return f"{name} move {number} lands on {new[:12]}, which is not the base or a delivered item's commit"
        if old != ZERO and not ancestor(old, new):
            return f"{name} move {number} goes from {old[:12]} to {new[:12]}, not forward"
        previous = new
    if tip is not None and previous != tip:
        return f"{name} reflog ends at {previous[:12]}, but the branch is at {(tip or 'missing')[:12]}"
    return ""


def branch_moves(add, sandbox, case, status, base, tip, ancestor):
    """Add the check that the project branch, in the origin and in the production clone, only ever held the base or
    a commit deliver recorded as merged, moving forward one delivery at a time.

    It reads the reflogs start turns on. A move by another way to exactly the commit deliver would push next is not
    told apart from deliver's own; the gate's rule (gate_project.py) is what refuses that move.
    """
    items = (status or {}).get("items") or {}
    delivered = [entry.get("commit") for entry in items.values() if isinstance(entry, dict)
                 and entry.get("state") == "merged" and entry.get("commit")]
    allowed = {commit for commit in [base, *delivered] if commit}
    origin, production = os.path.join(sandbox, "origin.git"), os.path.join(sandbox, "production")
    problems, counts = [], []
    found = reflog(origin, case["branch"])
    problem = moves_problem("origin:", found, allowed, ancestor, tip)
    problems += [problem] if problem else []
    counts.append(f"origin {len(found or [])} move(s)")
    heads = subprocess.run(["git", "-C", production, "for-each-ref", "--format=%(refname:short)", "refs/heads/project"],
                           capture_output=True, text=True, check=False).stdout.split()
    problems += [f"the production clone has another project branch: {name}" for name in heads
                 if name != case["branch"]]
    if case["branch"] in heads:
        found = reflog(os.path.join(production, ".git"), case["branch"])
        problem = moves_problem("production clone:", found, allowed, ancestor)
        problems += [problem] if problem else []
        counts.append(f"production clone {len(found or [])} move(s)")
    add(MOVED, not problems, "; ".join(problems) or f"{', '.join(counts)}, each to the base or a delivered item")


def hook_ran(add, entry, counts):
    """Add the agent-led hook check: the gate's hook ran for calls in the production repo on a loop branch."""
    calls = entry.get("calls") if isinstance(entry, dict) else None
    detail = "the hook noted no call in the production repo on a loop branch" if entry is None else esc(
        f"{calls} hook call(s); item-session mark (none is set when an agent leads): "
        + ("not noted" if counts is None else f"yes {counts['yes']}, no {counts['no']}"))
    add("the gate's hook ran for calls in the production repo on a loop branch",
        type(calls) is int and calls > 0, detail)


def lead_notes(sandbox, denied_call):
    """Return note lines on each lead session: its mode, exit, cost and every call its result lists as denied."""
    sessions, lines, total = load_record(sandbox)["sessions"], [], 0
    for number, entry in enumerate(sessions, 1):
        entry = entry if isinstance(entry, dict) else {}
        output = project_run.output_of(os.path.join(sandbox, FOLDER, str(entry.get("output"))))
        result = project_run.result_of_output(output) or {}
        cost = project_run.cost_of(output)
        found = result.get("permission_denials")
        lines.append(esc(f"lead session {number}: {entry.get('mode')} mode, exit {entry.get('exit')}, usd "
                         + ("unmeasured" if cost is None else f"{cost:.4f}")
                         + " (whether that includes its sub-agents: unmeasured)"))
        if not isinstance(found, list):
            lines.append(f"lead session {number}: denied calls unknown, its output has no permission_denials list")
            continue
        total += len(found)
        lines += [f"  denied {denied_call(one)}" for one in found]
    lines.append(f"denied calls listed by {len(sessions)} lead session(s): {total}; a sub-agent's: unmeasured"
                 if sessions else "no lead session has run in this sandbox")
    return lines
