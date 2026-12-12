"""Drive a project: one fresh agent session per backlog item, each judged from the facts, with a status file."""
import os
import sys

if __name__ == "__main__":  # run only the plugin's source: no site, user site, bytecode cache or PYTHON* variables
    _NOWHERE = os.path.join(os.path.abspath(__file__), "no-bytecode")  # a folder under a file: it cannot exist
    os.environ.update(PYTHONPYCACHEPREFIX=_NOWHERE, PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")  # children
    if not (sys.flags.no_site and sys.flags.no_user_site and sys.flags.ignore_environment
            and sys.pycache_prefix == _NOWHERE):
        _ARGV = [sys.executable, "-S", "-B", "-X", f"pycache_prefix={_NOWHERE}", "-E", "-s", os.path.abspath(__file__),
                 *sys.argv[1:]]
        if os.name == "nt":  # no exec there: run the flagged driver and pass on its exit code
            import subprocess as _subprocess
            sys.exit(_subprocess.call(_ARGV))
        os.execv(sys.executable, _ARGV)
    sys.dont_write_bytecode = True

import argparse
import contextlib
import ctypes
import datetime
import decimal
import glob
import hashlib
import json
import math
import re
import selectors
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import uuid

import approval_chain
import check_backlog
import check_sizing
import check_tests_locked
import gate_unread
import loop_features
import loop_paths
import person_step
import project_guard
import project_trust
import project_unpark
import project_verify
import run_in_checkout
import suite_clone
import verify_box
import verify_sweep
from loop_md import console_replace, shell_command, split_command, write_atomic

HERE = os.path.dirname(os.path.abspath(__file__))
HEADLESS = os.path.join(HERE, "headless.json")
SESSION_ENV = os.path.join(HERE, "session_env.json")  # the names an item session is launched with
NOTED = []  # the agents the session environment has already noted no login names for
ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
FINAL = ("merged", "failed", "parked")
ENDED = ("failed", "parked", "blocked")
WORK_ID = re.compile(r"^W\d+$")
COMMIT = re.compile(r"Commit verified:\s*\[?([0-9a-fA-F]{40})(?![0-9a-fA-F])")
FULL = re.compile(r"^[0-9a-f]{40}$")
SETTING = r"^\s*-\s*{}:\s*(.*)$"
GRACE = 5
DRAIN = 1.0  # seconds the pipe readers get after the leader exits, without os.waitid
COMMAND_SECONDS = 900  # one preflight command or probe session; preflight.py takes it as its --timeout default
MARGIN_SECONDS = 600
HEARTBEAT = 30
# Longer than the 13 minutes of silence between two requests that run 2 measured, and than COMMAND_SECONDS (900 s):
# a silent command or a sub-agent waiting on the model writes no rows, so a shorter default would stop working sessions.
STALL_MINUTES = 20
MAX_COST = 10 ** 6
MAX_TOKENS = 10 ** 9  # a row claiming more than this in one count is not believed
MINUTE = 60
PERMISSIONS = ("strict", "auto")
STALL = re.compile(r"^\[?\s*(\d+|none)\s*\]?\s*(?:minutes?)?$", re.IGNORECASE)
MAX_OUTPUT = 16 * 1024 * 1024
SUITE = ("Install", "Unit tests", "Integration tests", "End-to-end tests", "Lint / format / type check", "Rule tests")
PREFIX = re.compile(r"^[A-Za-z0-9_./][A-Za-z0-9_./-]*( [A-Za-z0-9_./-]+)*$")
TOOLS = ("bash", "read", "edit", "write", "glob", "grep", "webfetch", "websearch", "skill", "agent", "task",
         "notebookedit", "todowrite")
BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
PYTHON = [sys.executable, *project_trust.PYTHON_FLAGS]  # every Python child runs only the plugin's own source
BACKLOG_CHECK = [*PYTHON, os.path.join(HERE, "check_backlog.py"), "verify-approval", "__FOLDER__"]
PREFLIGHT = [*PYTHON, os.path.join(HERE, "preflight.py"), "__FOLDER__"]
GATE_CHECK = [*PYTHON, os.path.join(HERE, "loop_gate.py"), "check", "merge", "--base", "__BASE__", "--repo",
              "__FOLDER__"]
OLD_KEYS = ("pr", "verified_commit")
PROGRESS = ("spec.md", "plan.md", "verify.md", "tests-lock.json")
LATER = "after the skeleton item"
PROBE_OUT = "ENGINEERING_LOOP_PROBE_OUT"
PROBE_USD = "ENGINEERING_LOOP_PROBE_USD"  # what is left of the project's dollars, for the preflight's probe session
PROBE_GLOB = "preflight-probe-*.out"  # a probe's record, written before it runs; counted once, then renamed
MIN_USD = 0.01  # a session is never started with less than this left of the project dollars
NO_PROBE = "ENGINEERING_LOOP_NO_PROBE"  # set to the reason when the preflight must start no session


MOVED = "project branch moved"  # the park reason deliver gives; the driver's own field `moved` marks it, never the text
FEATURE_ENV = "ENGINEERING_LOOP_FEATURE"  # layout 2: the feature a session is run for (best-effort for the gate)


class Refused(Exception):
    """The driver could not run or could not tell: exit 2."""


class Stopped(Exception):
    """A stop condition holds: exit 1, with what is needed."""

    def __init__(self, reason, needs):
        """Keep the reason and what the person must do."""
        super().__init__(reason)
        self.reason, self.needs = reason, needs


class NotNow(Refused):
    """A step the project is not ready for: refused, and the project is not marked stopped."""


class StateChanged(Stopped):
    """status.json, status.md or the project tests lock differs from what the driver last wrote."""


def now():
    """Return the time as RFC 3339 UTC, to the second."""
    return loop_paths.utc_now()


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
    """Return a line's value (the rest of the line) without its comment, or None when the line is missing."""
    found = re.search(SETTING.format(re.escape(name)), text, re.MULTILINE)
    return found.group(1).split("<!--")[0].strip() if found else None


def field(text, name):
    """Return the value of a preflight segment (a line, or a part of one between dots) without brackets."""
    found = re.search(rf"(?:^\s*-\s*|\u00b7\s*){re.escape(name)}:\s*([^\u00b7\n]*)", text, re.MULTILINE)
    return found.group(1).split("<!--")[0].strip() if found else None


def count(value, unit):
    """Return the number written before a unit in a budget line: an int, None for 'none', 'missing' when absent."""
    found = re.search(rf"\[?\s*(\d+(?:\.\d+)?|none)\s*\]?\s*{unit}", value or "", re.IGNORECASE)
    if not found:
        return "missing"
    return None if found.group(1).lower() == "none" else float(found.group(1))


def read_preflight(text):
    """Return what the driver acts on from the approved preflight.md, or raise Refused naming what is wrong."""
    branch = (field(text, "Project branch") or "").strip("[]` ")
    if not loop_paths.PROJECT_BRANCH.match(branch):
        raise Refused("preflight.md has no 'Project branch:' naming a branch such as project/demo (project/ then "
                      f"lowercase letters, digits, single hyphens: what item sessions accept); got {branch!r}")
    default = (field(text, "Default branch") or "main").strip("[]` ")
    if not BRANCH.match(default):
        raise Refused(f"preflight.md names the default branch {default!r}, which is not a plain branch name")
    hours = check_backlog.item_hours(field(text, "Time limit per item"))
    if hours is None:
        raise Refused("preflight.md has no 'Time limit per item: [n] hours' line with a positive number of hours")
    budget = setting(text, "Budget")
    if budget is None:
        raise Refused("preflight.md has no 'Budget: per item [n] agent runs \u00b7 project [n] sessions \u00b7 "
                      "[n or none] tokens \u00b7 [n or none] hours' line")
    problems = check_backlog.budget_problems(budget)  # the approval's own parse: one verdict for both
    if problems:
        raise Refused("; ".join(problems))
    limits = {unit: check_backlog.budget_count(budget, unit) for unit in ("sessions", "tokens", "hours")}
    usd_cap = check_backlog.budget_count(budget, "usd") if re.search(r"usd", budget, re.IGNORECASE) else None
    per_session = setting(text, "Per session")
    session_limits = {"turns": None, "usd": None} if per_session is None else {
        unit: count(per_session, unit) for unit in ("turns", "usd")}
    if re.search(r"-\s*\d", per_session or "") or "missing" in session_limits.values() or any(
            value is not None and (not math.isfinite(value) or value <= 0 or (unit == "turns" and value != int(value)))
            for unit, value in session_limits.items()):
        raise Refused("preflight.md has no 'Per session: [n or none] turns \u00b7 [n or none] usd' line, a "
                      "positive whole number of turns and a positive amount, or none")
    named = setting(text, "Session environment")
    session_env = [] if named is None else [name for name in re.split(r"[\s,`\[\]]+", named) if name]
    session_env = [] if [name.lower() for name in session_env] == ["none"] else session_env
    bad = [name for name in session_env if not ENV_NAME.match(name)]
    if bad:
        raise Refused(f"preflight.md has 'Session environment:' naming {bad[0]!r}, which is not a variable name "
                      "(list names only, separated by commas, or none)")
    after = re.search(r"\d+", field(text, "Stop after") or "")
    stall = stall_minutes(field(text, "Stall after"))
    permissions = permission_mode(field(text, "Permissions"))
    try:
        guard_scan, guard_scan_required = project_guard.read_settings(text)
        guard_packs = project_guard.read_packs(text)
    except ValueError as error:
        raise Refused(str(error))
    suite, later = [], []
    for name in SUITE:
        value = field(text, name) or ""
        (later if LATER in value.lower() else suite).extend(
            [] if value.strip("[]` .").lower() in ("", "none") else [
                command.strip() for command in re.findall(r"`([^`]+)`", value)])
    return {"branch": branch, "default": default, "hours": hours, "limits": limits,
            "session_limits": session_limits, "usd_cap": usd_cap,
            "session_env": session_env,
            "stop_after": int(after.group()) if after else 3, "stall_minutes": stall, "permissions": permissions,
            "guard_scan": guard_scan, "guard_scan_required": guard_scan_required, "guard_packs": guard_packs,
            "suite": suite, "later": later}


def stall_minutes(value):
    """Return the minutes of silence that stop a session: the default when the line is absent, None for none.

    Raise Refused when the line is there but is not a positive whole number of minutes, or none.
    """
    if value is None:
        return STALL_MINUTES
    found = STALL.match(value)
    if not found or (found.group(1).lower() != "none" and int(found.group(1)) <= 0):
        raise Refused("preflight.md has no 'Stall after: [n] minutes' line with a positive whole number of minutes, "
                      "or none (leave the line out for 20)")
    return None if found.group(1).lower() == "none" else int(found.group(1))


def permission_mode(value):
    """Return the permission mode a session runs in: auto when the line is absent (strict is experimental).

    Raise Refused for any value but strict or auto.
    """
    if value is None:
        return "auto"
    word = value.strip("[]` ").lower()
    if word not in PERMISSIONS:
        raise Refused(f"preflight.md has 'Permissions: {value}', which is not one of: {', '.join(PERMISSIONS)} "
                      "(leave the line out for auto)")
    return word


def allowed_commands(preflight):
    """Return the commands preflight.md allows without a prompt; raise Refused when none is named or one is unsafe."""
    found = re.search(r"Commands allowed without a prompt:\s*(.*)$", preflight or "", re.MULTILINE)
    text = found.group(1).split("<!--")[0] if found else ""
    names = re.findall(r"`([^`]+)`", text) or [part.strip(" []") for part in text.split(",")]
    names = [name for name in names if name and name.lower() not in ("none", "list")]
    if not names:
        raise Refused("preflight.md lists no 'Commands allowed without a prompt'; a session with nobody to answer "
                      "needs an explicit list")
    tool_rules(names)
    return names


def tool_rules(commands):
    """Return each command as a Bash(prefix *) rule; raise Refused naming anything that is more than a plain prefix."""
    rules = []
    for name in commands:
        prefix = name
        word = prefix.split(" ")[0]
        if not PREFIX.match(prefix) or word.startswith("-") or word.lower() in TOOLS or word.startswith("mcp__"):
            raise Refused(f"preflight.md allows {name!r} without a prompt: only a plain command such as `git status` "
                          "(a program name and plain words, no wildcard, no flag first) is accepted")
        broad = check_backlog.prefix_problem(prefix)  # the approval's lint, again: an edited preflight is read here
        if broad:
            raise Refused(f"preflight.md allows {name!r} without a prompt, which is too broad: {broad}")
        rules.append(f"Bash({prefix} *)")
    return rules


def parse_backlog(text):
    """Return the backlog's items in order as {id, title, after}, read as check_backlog.py reads them."""
    return [{"id": token, "title": title, "after": check_backlog.after_of(fields)}
            for token, title, fields, _ in check_backlog.parse_items(text) if WORK_ID.match(token)]


def parse_features(split):
    """Return a layout-2 split's features in name order as {id, title, after}: those approved and not dropped.

    A feature with no approval.json is written but not approved to run, and one marked dropped never runs; both are
    left out. One that has an approval.json is listed whether or not it still passes: check_feature judges it when it
    is started, so an edited approved feature stops the driver there and is never skipped here.
    """
    found = []
    for name, folder, text in check_backlog.read_features(split):
        if name.startswith("repair-"):
            raise Refused(f"the feature folder {folder} is named like a repair item: the driver names its own repair "
                          "items repair-N, so no feature may take that prefix; rename or remove the folder")
        if loop_features.is_dropped(folder) or not os.path.isfile(os.path.join(folder, loop_paths.APPROVAL_FILE)):
            continue
        _, title, fields, _ = check_backlog.parse_feature(name, text or "")
        found.append({"id": name, "title": title, "after": check_backlog.after_of(fields)})
    return found


def headless_entry(agent):
    """Return the headless entry for an agent from headless.json, or raise Refused when it has none."""
    entry = (read_json(HEADLESS) or {}).get(agent)
    if not isinstance(entry, dict):
        raise Refused(f"no headless command is known for the agent {agent!r}; set one with --agent-command")
    return entry


def exact(unit, value):
    """Return a limit as written, never rounded: a whole number of turns, a plain decimal amount."""
    return str(int(value)) if unit == "turns" else format(decimal.Decimal(repr(value)), "f")


def driver_rules(agent, lead=False):
    """Return the Bash rules the driver adds: the plugin scripts by real folder, and the git forms the skills use.

    For the lead session of an agent-led project (lead) the rules of the steps its skill runs are added: the entry's
    lead_skill, lead_scripts and lead_subs. An item session never gets those.
    """
    entry = (read_json(HEADLESS) or {}).get(agent) or {}
    root = os.path.dirname(HERE)
    if any(char in root for char in "*)"):
        raise Refused(f"the plugin folder {root!r} holds a character a permission rule cannot carry")
    roots = list(dict.fromkeys([root, os.path.realpath(root), root.replace("\\", "/")]))
    skills = [name for name in entry.get("item_skills", []) if os.path.isdir(os.path.join(root, "skills", name))]
    rules = script_rules(entry, roots, skills, entry.get("scripts", []), entry.get("script_subs", {}))
    if lead:
        rules += script_rules(entry, roots, [entry["lead_skill"]], entry["lead_scripts"], entry["lead_subs"])
    return list(dict.fromkeys(rules + list(entry.get("git_rules", [])) + list(entry.get("chock_rules", []))))


def script_rules(entry, roots, skills, scripts, subs):
    """Return the rules of the named scripts: through each skill's folder, then by the plain path of each."""
    rules = []
    for where in roots:
        for skill in skills:
            for name in scripts:
                if skill not in entry.get("script_skills", {}).get(name, [skill]):
                    continue  # a script only one skill runs gets that skill's folder rule only
                for sub in subs.get(name) or [None]:
                    rule = entry["sub_rule" if sub else "script_rule"]
                    values = (("__ROOT__", where), ("__SKILL__", skill), ("__NAME__", name), ("__SUB__", sub))
                    for token, value in values:
                        rule = rule.replace(token, value or "")
                    rules.append(rule)
    for where in roots:
        for name in scripts:  # every script, a one-skill script too: an agent may write either path
            for sub in subs.get(name) or [None]:
                for rule in entry["plain_sub_rule" if sub else "plain_rule"]:
                    for sep in ["/", "\\"] if "\\" in where else ["/"]:  # and as Windows gives it (dry run 12)
                        made = rule.replace("__ROOT__/scripts/__NAME__", f"__ROOT__{sep}scripts{sep}__NAME__")
                        for token, value in (("__ROOT__", where), ("__NAME__", name), ("__SUB__", sub or "")):
                            made = made.replace(token, value)
                        rules.append(made)
    return rules


def twinned(rules, entry):
    """Return the project's command rules with each python one also written with its flag (python -B, python3 -B)."""
    extra = []
    for before, after in entry.get("twin") or []:
        head, flagged = f"Bash({before}", f"Bash({after}"
        extra += [flagged + rule[len(head):] for rule in rules
                  if rule.startswith(head) and not rule.startswith(flagged)]
    return list(dict.fromkeys(rules + extra))


def session_argv(agent, prompt, commands, override=None, limits=None, add_dir=None, settings=None, session_id=None,
                 permissions="strict", lead=False):
    """Return the command line that starts one session; the per-session limits ride only on a vendor entry's flags.

    With a settings path the Bash rules go into that file, written fresh, and the command line stays short. A lead
    session (lead) is also allowed the steps its skill runs.
    """
    entry = headless_entry(agent) if not override else {"join": ","}
    template = split_command(override) if override else entry["command"]
    if override:
        launch_mode(agent, override, permissions)  # refused: a strict claim the command cannot carry
        entry["permission_modes"] = vendor_modes(agent)  # __MODE__ in a custom command gets the agent's word
    rules = twinned(tool_rules(commands), entry) + driver_rules(agent, lead)
    if settings and not override and entry.get("settings"):
        os.makedirs(os.path.dirname(os.path.abspath(settings)), exist_ok=True)
        with open(settings, "w", encoding="utf-8") as handle:
            json.dump({"permissions": {"allow": rules}}, handle, indent=2)
        template, rules = template + [word.replace("__SETTINGS__", settings) for word in entry["settings"]], []
    allowed = entry["join"].join(list(entry.get("tools", [])) + rules)
    modes = entry.get("permission_modes") or {}
    if permissions not in modes and not override and any("__MODE__" in word for word in template):
        raise Refused(f"the agent {agent!r} has no permission mode {permissions!r}")
    argv = [word.replace("__PROMPT__", prompt).replace("__ALLOWED__", allowed)
            .replace("__MODE__", modes.get(permissions, "")) for word in template]
    if add_dir and not override:
        argv += [word.replace("__DIR__", add_dir) for word in entry.get("add_dir", [])]
    if session_id and not override:
        argv += [word.replace("__SESSION__", session_id) for word in entry.get("session_id", [])]
    for unit, value in (limits or {}).items():
        flag = entry.get("limits", {}).get(unit)
        if value is not None and override:
            raise Refused("--agent-command cannot carry the preflight's per-session limits or what is left of the "
                          "project's usd cap; set 'Per session: none turns \u00b7 none usd', leave the usd cap off "
                          "the Budget line, or drop the override")
        if value is not None:
            if not flag:
                raise Refused(f"the agent {agent!r} has no known flag for a per-session {unit} limit; "
                              "set 'Per session' to none")
            argv += [word.replace("__LIMIT__", exact(unit, value)) for word in flag]
    return argv


UNSET = "unset"  # recorded for a session whose custom command takes no mode word: the driver did not set its mode


def vendor_modes(agent):
    """Return the agent's permission mode words from headless.json, {} when it has none."""
    entry = (read_json(HEADLESS) or {}).get(agent)
    modes = entry.get("permission_modes") if isinstance(entry, dict) else None
    return modes if isinstance(modes, dict) else {}


def launch_mode(agent, override, permissions):
    """Return the mode a session is recorded in: the one asked for, or UNSET for a custom command with no __MODE__.

    Raise Refused when strict is asked of a custom command that takes no mode word, or of an agent with no word for
    it: the driver could not set the mode, so the record would claim what it never set.
    """
    if not override:
        return permissions
    carries = any("__MODE__" in word for word in split_command(override))
    if carries and permissions in vendor_modes(agent):
        return permissions
    if permissions == "strict":
        raise Refused(f"--agent-command cannot run 'Permissions: strict' unless it takes __MODE__, and the agent "
                      f"{agent!r} has a word for strict: the driver could not set the mode it would record; add "
                      "__MODE__ to the command, or drop the override")
    return UNSET


def result_of_output(output):
    """Return the last JSON object of a session's output (the CLI's result), or None."""
    try:
        data = json.loads(output)
    except ValueError:
        return None
    return next((item for item in reversed(data if isinstance(data, list) else [data]) if isinstance(item, dict)), None)


def usage_of(output):
    """Return (all tokens, cache-read tokens) a session's JSON output reports, or None when it reports none.

    All tokens are input, output, cache-creation and cache-read: every one of them counts against the budget.
    """
    try:
        data = json.loads(output)
    except ValueError:
        return None
    for item in reversed(data if isinstance(data, list) else [data]):
        usage = item.get("usage") if isinstance(item, dict) else None
        counts = [usage.get(key) for key in ("input_tokens", "output_tokens")] if isinstance(usage, dict) else [None]
        if all(type(number) is int and number >= 0 for number in counts):
            extra = [usage.get(key) for key in ("cache_creation_input_tokens", "cache_read_input_tokens")]
            extra = [number if type(number) is int and number >= 0 else 0 for number in extra]
            return sum(counts) + sum(extra), extra[1]
    return None


def cost_of(output):
    """Return the USD a session's JSON output reports as total_cost_usd, or None when it reports none."""
    item = result_of_output(output)
    cost = item.get("total_cost_usd") if item else None
    return float(cost) if type(cost) in (int, float) and math.isfinite(cost) and cost >= 0 else None


def projects_root():
    """Return the folder Claude Code keeps its transcripts in (its config folder's projects)."""
    return os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude"),
                        "projects")


def first_session(path):
    """Return the sessionId of the first row of a transcript that has one, or None."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for _, line in zip(range(20), handle):
                with contextlib.suppress(ValueError):
                    row = json.loads(line)
                    if isinstance(row, dict) and isinstance(row.get("sessionId"), str):
                        return row["sessionId"]
    except OSError:
        pass
    return None


def transcripts_of(session_id, since=None):
    """Return the transcript files of a session: by its id in the path, then any other by the sessionId in its rows.

    Claude Code keeps <projects>/<cwd with separators as '-'>/<sessionId>.jsonl and, for each sub-agent,
    <projects>/<same>/<sessionId>/subagents/agent-<id>.jsonl. The cwd encoding differs between systems, so a
    file whose path does not name the session is still taken when its rows do; `since` (a time) skips older ones.
    """
    root = glob.escape(projects_root())
    found = set(glob.glob(os.path.join(root, "*", glob.escape(session_id) + ".jsonl")))
    found.update(glob.glob(os.path.join(root, "*", glob.escape(session_id), "**", "*.jsonl"), recursive=True))
    if since is not None:
        for pattern in (("*", "*.jsonl"), ("*", "*", "subagents", "*.jsonl")):
            for path in glob.glob(os.path.join(root, *pattern)):
                with contextlib.suppress(OSError):
                    if path not in found and os.path.getmtime(path) >= since and first_session(path) == session_id:
                        found.add(path)
    return sorted(found)


def transcript_usage(paths, session_id):
    """Return what the transcripts record for a session, or None when they hold no assistant message.

    One API message appears in several rows (one per content block) with the same id and usage, so it is counted
    once. {"tokens": input + output + cache creation + cache read, "cache_read", "cost": the last cost-state
    totalCostUSD, which covers the sub-agents, or None when no transcript records one, "messages"}.
    """
    messages, cost = {}, None
    for path in paths:
        try:
            handle = open(path, encoding="utf-8", errors="replace")
        except OSError:
            continue
        with handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict) or row.get("sessionId", session_id) != session_id:
                    continue
                message = row.get("message")
                if row.get("type") == "assistant" and isinstance(message, dict) and isinstance(
                        message.get("usage"), dict):
                    key = str(message.get("id") or row.get("requestId") or row.get("uuid") or len(messages))
                    messages[key] = message["usage"]
                elif row.get("type") == "cost-state":
                    value = row.get("totalCostUSD")
                    if type(value) in (int, float) and math.isfinite(value) and 0 <= value <= MAX_COST:
                        cost = value
    if not messages:
        return None
    keys = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    counted = [[usage[key] if type(usage.get(key)) is int and 0 <= usage[key] <= MAX_TOKENS else 0 for key in keys]
               for usage in messages.values()]
    return {"tokens": sum(sum(row) for row in counted), "cache_read": sum(row[3] for row in counted), "cost": cost,
            "messages": len(messages)}


def recover_usage(session_id, since=None):
    """Return the usage a session's transcripts record (see transcript_usage), or None when none can be read."""
    return transcript_usage(transcripts_of(session_id, since), session_id) if session_id else None


def watched_files(ctx, entry, session_id):
    """Return the files whose growth shows a session is working: its transcripts and the item's run logs."""
    found = set(transcripts_of(session_id))
    if entry is not None and layout2(ctx):
        if entry.get("spec"):
            found.add(os.path.join(spec_dir(ctx, entry["spec"]), ".run", "run-log.jsonl"))
    elif entry is not None and ctx.get("folder") and entry.get("floor") is not None:
        for number, name in loop_paths.numbered(ctx["folder"]):
            if number > entry["floor"]:
                found.add(os.path.join(ctx["folder"], name, ".run", "run-log.jsonl"))
    return found


def growth_mark(paths):
    """Return a value that changes whenever one of the files appears, grows or is written."""
    mark = []
    for path in sorted(paths):
        with contextlib.suppress(OSError):
            info = os.stat(path)
            mark.append((path, info.st_size, info.st_mtime_ns))
    return tuple(mark)


def exited_unreaped(process, timeout):
    """Wait up to timeout for the leader to exit, unreaped: True if it has, False if running, None if reaped."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            if os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None:
                return True
        except ChildProcessError:
            return None
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.02)


def can_wait_unreaped():
    """Say whether this platform can wait for a child without reaping it (os.waitid; not on macOS)."""
    return hasattr(os, "waitid")


def wait_leader(process, timeout):
    """Wait for the leader to exit without reaping it, so its zombie keeps the pgid for the sweep; raise on timeout.

    Without os.waitid (macOS) this is Popen.wait, which reaps; end_group then takes its no-waitid branch, the old
    sweep, which signals the group even though the leader is reaped.
    """
    if not can_wait_unreaped():
        return process.wait(timeout=timeout)
    if exited_unreaped(process, timeout) is False:
        raise subprocess.TimeoutExpired(process.args, timeout)
    return None


def keep(sink, data):
    """Append data to sink up to MAX_OUTPUT bytes in all; what comes past the cap is read and dropped."""
    room = MAX_OUTPUT - sum(len(part) for part in sink)
    if room > 0:
        sink.append(data[:room])


def drain(pipe, sink):
    """Read what a non-blocking pipe holds now into sink; return False at end of file."""
    while True:
        try:
            data = os.read(pipe.fileno(), 65536)
        except BlockingIOError:
            return True
        if not data:
            return False
        keep(sink, data)


def read_into(pipe, sink):
    """Read a pipe into sink until end of file, or until it is closed under the reader (a thread's loop)."""
    raw = getattr(pipe, "buffer", pipe)
    raw = getattr(raw, "raw", raw)  # one read call returns what is there now, not a full buffer
    while True:
        try:
            data = raw.read(65536)
        except (OSError, ValueError):
            return
        if not data:
            return
        keep(sink, data)


def texts_of(process, chunks):
    """Return (stdout, stderr) from the bytes read from each pipe, decoded as the pipe would; None for no pipe."""
    texts = []
    for pipe in (process.stdout, process.stderr):
        raw = b"".join(list(chunks.get(pipe, [])))
        texts.append(None if pipe is None else raw.decode(pipe.encoding, pipe.errors or "strict")
                     if hasattr(pipe, "encoding") else raw)
    return tuple(texts)


def communicate_threads(process, timeout):
    """Without os.waitid: drain each pipe on a thread and return once the leader exits; raise TimeoutExpired.

    The leader is reaped (Popen.wait), as wait_leader does here. A grandchild holding a pipe open does not stall the
    caller: the readers get DRAIN seconds after the exit to reach end of file, then the caller sweeps the group.
    """
    pipes = [pipe for pipe in (process.stdout, process.stderr) if pipe is not None]
    chunks = {pipe: [] for pipe in pipes}
    readers = [threading.Thread(target=read_into, args=(pipe, chunks[pipe]), daemon=True) for pipe in pipes]
    for reader in readers:
        reader.start()
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        raise  # the pipes stay open for the caller's Popen.communicate
    except BaseException:
        for pipe in pipes:
            pipe.close()
        raise
    until = time.monotonic() + DRAIN
    for reader in readers:
        reader.join(max(0.0, until - time.monotonic()))
    return texts_of(process, chunks)


def communicate(process, timeout):
    """Return (stdout, stderr) once the leader exits, leaving it unreaped; raise TimeoutExpired at the limit.

    Pipes are drained while waiting, and after the leader exits until each is empty, but not waited on to end of
    file: a grandchild holding one open must not stall the caller, which sweeps the group next. Each pipe keeps at
    most MAX_OUTPUT bytes; the rest is read and dropped. On a timeout the pipes stay open for the caller's
    Popen.communicate; on any other exception they are closed.
    Without os.waitid (Windows, macOS) this is communicate_threads.
    """
    pipes = [pipe for pipe in (process.stdout, process.stderr) if pipe is not None]
    if not can_wait_unreaped():
        return communicate_threads(process, timeout)
    if not pipes:
        wait_leader(process, timeout)
        return None, None
    chunks = {pipe: [] for pipe in pipes}
    deadline = time.monotonic() + timeout
    try:
        with selectors.DefaultSelector() as selector:
            for pipe in pipes:
                os.set_blocking(pipe.fileno(), False)
                selector.register(pipe, selectors.EVENT_READ)
            while True:
                exited = exited_unreaped(process, 0)
                for key, _ in selector.select(0 if exited else 0.05):
                    if not drain(key.fileobj, chunks[key.fileobj]):
                        selector.unregister(key.fileobj)
                if exited is not False:
                    for pipe in pipes:
                        drain(pipe, chunks[pipe])
                    break
                if time.monotonic() >= deadline:
                    raise subprocess.TimeoutExpired(process.args, timeout)
    except subprocess.TimeoutExpired:
        raise
    except BaseException:
        for pipe in pipes:
            pipe.close()
        raise
    return texts_of(process, chunks)


JOB_KILL_ON_CLOSE = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
JOB_EXTENDED_LIMITS = 9  # JobObjectExtendedLimitInformation


def job_limits(ctypes):
    """Return a JOBOBJECT_EXTENDED_LIMIT_INFORMATION whose limit is: kill every process of the job when it closes."""
    big, word, size = ctypes.c_int64, ctypes.c_uint32, ctypes.c_size_t

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", big), ("PerJobUserTimeLimit", big), ("LimitFlags", word),
                    ("MinimumWorkingSetSize", size), ("MaximumWorkingSetSize", size), ("ActiveProcessLimit", word),
                    ("Affinity", size), ("PriorityClass", word), ("SchedulingClass", word)]

    class Counters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in ("Reads", "Writes", "Others", "ReadBytes", "WriteBytes",
                                                         "OtherBytes")]

    class Extended(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", Counters), ("ProcessMemoryLimit", size),
                    ("JobMemoryLimit", size), ("PeakProcessMemoryUsed", size), ("PeakJobMemoryUsed", size)]

    limits = Extended()
    limits.BasicLimitInformation.LimitFlags = JOB_KILL_ON_CLOSE
    return limits


def join_job(process):
    """On Windows, put a just-started child in its own Job Object, so end_group ends its whole tree; else nothing.

    A Windows tree dissolves when its leader exits, so taskkill /T cannot find the grandchildren; a job keeps them.
    Best effort: a process the child starts before it joins is not in the job. Any failure leaves taskkill alone.
    """
    if sys.platform != "win32":
        return
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.restype = ctypes.c_void_p
        job = kernel.CreateJobObjectW(None, None)
        if not job:
            return
        limits = job_limits(ctypes)
        if not (kernel.SetInformationJobObject(ctypes.c_void_p(job), JOB_EXTENDED_LIMITS, ctypes.byref(limits),
                                               ctypes.sizeof(limits))
                and kernel.AssignProcessToJobObject(ctypes.c_void_p(job), ctypes.c_void_p(int(process._handle)))):
            kernel.CloseHandle(ctypes.c_void_p(job))
            return
        process.job = (kernel, job)
    except (OSError, AttributeError, TypeError, ValueError):
        return


def end_job(process):
    """End every process in the child's Job Object and close it; nothing when the child has none."""
    held = getattr(process, "job", None)
    if not held:
        return
    process.job = None
    kernel, job = held
    with contextlib.suppress(OSError, AttributeError, TypeError, ValueError):
        kernel.TerminateJobObject(ctypes.c_void_p(job), 1)
    with contextlib.suppress(OSError, AttributeError, TypeError, ValueError):
        kernel.CloseHandle(ctypes.c_void_p(job))


def end_group(process, grace=True):
    """End a session and its process group: TERM, a grace period, then KILL; never wait without a limit.

    A group is signalled only while its leader is unreaped: a zombie leader keeps the pgid reserved, a reaped one
    frees it for an unrelated process. A normal exit is waited for with wait_leader or communicate, then swept here
    with grace=False, which reaps last. Without os.waitid (macOS) the old order stays, reuse window included.
    """
    if os.name == "nt":
        end_job(process)
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, timeout=30)
    elif not can_wait_unreaped():
        if grace:
            with contextlib.suppress(OSError):
                os.killpg(process.pid, signal.SIGTERM)
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(timeout=GRACE)
        with contextlib.suppress(OSError):
            os.killpg(process.pid, signal.SIGKILL)
    elif process.returncode is not None or exited_unreaped(process, 0) is None:
        project_trust.sweep_orphans()  # what it left under the driver is still the driver's own to end
        return  # reaped elsewhere: its pgid may already be someone else's, so signalling nothing is the safe choice
    else:
        for sig in (signal.SIGTERM, signal.SIGKILL)[0 if grace else 1:]:
            with contextlib.suppress(OSError):
                os.killpg(process.pid, sig)
            if sig == signal.SIGKILL or exited_unreaped(process, GRACE) is None:
                break
        exited_unreaped(process, GRACE)
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(timeout=GRACE)
    if not grace:  # a normal exit: communicate() did not close the pipes
        for pipe in (process.stdout, process.stderr):
            if pipe is not None:
                pipe.close()
    project_trust.sweep_orphans()  # a child that left the group (setsid) is ended too, where the driver adopts them


def output_of(path):
    """Return a session's captured output, or an empty text when it is missing or larger than the limit."""
    try:
        if os.path.getsize(path) > MAX_OUTPUT:
            return ""
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def run_command(argv, folder, env=None, base="", timeout=600, cwd=None):
    """Run an external check with __FOLDER__ and __BASE__ filled in; return its exit code, 2 when it cannot run.

    It starts in cwd (the driver's own folder when None).

    It runs in its own process group; on a timeout the whole group is ended, not only the direct child.
    """
    return run_command_text(argv, folder, env, base, timeout, cwd)[0]


def run_command_text(argv, folder, env=None, base="", timeout=600, cwd=None):
    """Run an external check as run_command does; return (exit code, what it printed, stdout then stderr)."""
    argv = [word.replace("__FOLDER__", folder).replace("__BASE__", base) for word in argv]
    flags = {"start_new_session": True} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    try:
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, encoding="utf-8", errors="replace", env=env, cwd=cwd, **flags)
    except OSError:
        return 2, ""
    join_job(process)
    try:
        out, err = communicate(process, timeout)
    except subprocess.TimeoutExpired:
        end_group(process)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.communicate(timeout=GRACE)
        return 2, ""
    except BaseException:
        end_group(process)
        raise
    end_group(process, grace=False)
    return process.returncode, f"{out or ''}\n{err or ''}"


def finding_lines(said, limit=400):
    """Return ': <the check's lines on one line>' cut at limit characters, or '' when it printed nothing."""
    lines = [line.strip() for line in said.splitlines() if line.strip()]
    lines = [line[1:].strip() if line.startswith("- ") else line for line in lines]
    text = " ".join(lines)
    return f": {text if len(text) <= limit else text[:limit - 3] + '...'}" if text else ""


def run_git(repo, *args):
    """Run a git command and return (exit code, output)."""
    result = loop_paths.run_in(repo, args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               check=False, timeout=300)
    return result.returncode, (result.stdout if result.returncode == 0 else result.stdout + result.stderr).strip()


def run_git_waiting(repo, *args):
    """Run a git command like run_git, waiting out another driver's index.lock; a lock held too long is returned."""
    return loop_paths.waiting_out_index_lock(lambda: run_git(repo, *args))


def split_folder(paths, name):
    """Return the folder of the project split a layout-2 command works on; no name, an unknown one or a single refuses.

    Nothing picks a split for the person: the driver of one split never reads or writes another's folder. A split
    whose split.md cannot be read refuses only a command that names it, and the other splits are still driven.
    """
    kinds, broken = {}, {}
    for found, folder in loop_paths.split_dirs(paths).items():
        try:
            kinds[found] = loop_paths.split_kind(folder)
        except loop_paths.NotSet as error:
            broken[found] = str(error)
    projects = sorted(found for found, kind in kinds.items() if kind == "project")
    if not name:
        raise Refused("this specs folder is laid out in splits: name the one to drive with --split "
                      f"({', '.join(projects) or 'it has no project split'})")
    if name in broken:
        raise Refused(broken[name])
    if name not in kinds:
        raise Refused(f"there is no split {name!r} in {paths['folder']} ({', '.join(projects) or 'none'})")
    if kinds[name] != "project":
        raise Refused(f"the split {name} is a single split: the driver runs project splits only "
                      f"({', '.join(projects) or 'none'})")
    return os.path.join(paths["folder"], name)


def context(args):
    """Return everything a command needs: paths, the backlog, the commands for the checks and sessions.

    Layout 1 keeps one project folder per repo. Layout 2 works on one named split: its documents, status and run
    files are the split's, and its lock, hash record, session folder and stop file are filed under loop_paths.run_key.
    """
    try:
        paths = loop_paths.resolve(args.repo, args.specs)
    except loop_paths.NotSet as error:
        raise Refused(str(error))
    split = getattr(args, "split", None)
    run_dir = os.path.join(loop_paths.home(), "project-run")
    if paths.get("layout") == 2:
        folder = split_folder(paths, split)
        if re.search(r"^[ \t]*legacy:[ \t]*yes[ \t]*$", read(os.path.join(folder, loop_paths.SPLIT_FILE)) or "",
                     re.MULTILINE | re.IGNORECASE):  # every entry path: start, resume, reopen, ship, unpark, accept
            raise Refused(f"the split {split} is a migrated, finished layout-1 project (legacy: yes in split.md): "
                          "the driver does nothing with it")
        try:
            key = loop_paths.run_key(paths, split)
        except loop_paths.NotSet as error:
            raise Refused(str(error))
    else:
        if split:
            raise Refused(f"--split names a layout-2 split, and {paths['folder']} is not laid out in splits")
        folder = os.path.join(paths["folder"], "project")
        key = f"{paths['project']}-{hashlib.sha256(paths['folder'].encode('utf-8')).hexdigest()[:10]}"
    return {
        **paths, "project_dir": folder, "agent": args.agent, "layout": paths.get("layout") or 1,
        "split": split if paths.get("layout") == 2 else None, "key": key,
        "agent_command": args.agent_command, "gh": split_command(args.gh),
        "backlog_check": split_command(args.backlog_check) if args.backlog_check else BACKLOG_CHECK,
        "preflight": split_command(args.preflight) if args.preflight else PREFLIGHT,
        "gate_check": split_command(args.gate_check) if args.gate_check else GATE_CHECK,
        "lock": os.path.join(run_dir, f"{key}.lock"),
        "state": os.path.join(run_dir, f"{key}.state.json"),
        "sessions_dir": os.path.join(run_dir, f"{key}-sessions"),
        "stop_file": os.path.join(run_dir, f"{key}.stop"),
        "status": os.path.join(folder, "status.json"), "status_md": os.path.join(folder, "status.md"),
    }


def layout2(ctx):
    """Say whether the context is of a layout-2 split."""
    return ctx.get("layout") == 2


def spec_dir(ctx, name):
    """Return the folder of an item's spec: a layout-1 spec folder of the project, a layout-2 feature of the split."""
    return os.path.join(ctx["project_dir"] if layout2(ctx) else ctx["folder"], name)


def check_folder(ctx):
    """Return the folder the approval check and the preflight read: the split (layout 2), else the project folder."""
    return ctx["project_dir"] if layout2(ctx) else ctx["folder"]


def start_time(pid):
    """Return a process's start time as text (Linux, Windows, macOS), or None when it cannot be read here."""
    return project_trust.start_time(pid)


def holder_alive(held):
    """Say whether the process a lock names is still the one that took it: alive, and the same start time if known."""
    return project_trust.same_process(held.get("pid"), held.get("start"), alive)


def take_lock(ctx):
    """Take the driver lock for this project, or raise Refused when a live driver holds it.

    The lock is a file with this process's pid and start time, created whole and atomically (a hard link of a
    finished temporary file, which fails if the lock exists). A stale lock is moved aside with one rename and
    removed only when what was moved is the stale content that was judged; a lock another driver just created is put
    back and respected.
    """
    folder = os.path.dirname(ctx["lock"])
    os.makedirs(folder, exist_ok=True)
    me = {"pid": os.getpid(), "start": start_time(os.getpid()), "at": now()}
    handle, mine = tempfile.mkstemp(dir=folder, prefix=".lock-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(json.dumps(me))
        for _ in range(40):
            try:
                os.link(mine, ctx["lock"])
                return
            except FileExistsError:
                pass
            held = read_json(ctx["lock"]) or {}
            if holder_alive(held):
                raise Refused(f"another driver (process {held['pid']}) holds the lock for this project; if no driver "
                              f"is running (the process id was reused), delete {ctx['lock']} and run the command again")
            break_stale(ctx["lock"], read(ctx["lock"]))
        raise Refused(f"could not take the driver lock {ctx['lock']}")
    finally:
        with contextlib.suppress(OSError):
            os.remove(mine)


def break_stale(path, judged):
    """Remove a lock judged stale, holding a breaker lock, so no two processes ever break and take it at once.

    Only a breaker removes a lock it did not take, and breakers go one at a time: while this one holds the breaker,
    the lock file can be replaced by nobody (a new holder's link fails while it exists), so what is removed is what
    was judged. A breaker left by a process that died is removed after BREAKER_SECONDS.
    """
    breaker = path + ".break"
    try:
        os.close(os.open(breaker, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        with contextlib.suppress(OSError):
            if time.time() - os.path.getmtime(breaker) > BREAKER_SECONDS:
                os.remove(breaker)
        time.sleep(0.05)
        return
    try:
        if judged is not None and read(path) == judged and not holder_alive(read_json(path) or {}):
            os.remove(path)
    except OSError:
        pass
    finally:
        with contextlib.suppress(OSError):
            os.remove(breaker)


BREAKER_SECONDS = 30


def drop_lock(ctx):
    """Release the driver lock if this process holds it."""
    held = read_json(ctx["lock"]) or {}
    if held.get("pid") == os.getpid() and held.get("start") == start_time(os.getpid()):
        with contextlib.suppress(OSError):
            os.remove(ctx["lock"])


def render(status):
    """Return status.md: one line of totals and a table of the items."""
    totals = status["totals"]
    least = "at least " if totals.get("tokens_lower_bound") else ""
    usd = ""
    if totals.get("sessions_costed") or totals.get("sessions_recovered"):
        usd = f" · usd {'at least ' if totals.get('usd_lower_bound') else ''}{totals.get('usd', 0.0):.4f}"
    modes = "".join(f" · permissions {name} {number}" for name, number in totals.get("modes", {}).items())
    lines = [f"# Project status: {status['project']}", "",
             f"Branch: {status['branch']} · started {totals['started_at']} · sessions {totals['sessions']} · tokens "
             f"{least + str(totals['tokens']) if totals['tokens'] is not None else 'unmeasured'} (cache reads "
             f"{totals.get('cache_read_tokens', 0)}){usd}{modes} · agent runs "
             f"{totals['agent_runs']} (self-reported, never a limit)"]
    if status.get("session"):
        held = status["session"]
        lines += ["", f"Session running ({held.get('permissions', 'strict')}): process {held.get('pid')} since "
                      f"{held.get('started_at')}, last heartbeat {held.get('heartbeat_at') or 'none yet'}, "
                      f"last progress {held.get('progress_at') or 'none yet'}"]
    if status["stopped"]:
        lines += ["", f"Stopped: {status['stopped']['reason']}. Needed: {status['stopped']['needs']}"]
    if status.get("probe_note"):
        lines += ["", f"Preflight: {status['probe_note']}"]
    if status.get("shipped"):
        lines += ["", f"Shipped at {str(status['shipped'].get('head'))[:12]}: its final pull request merged"]
    elif status.get("closed"):
        lines += ["", f"Closed at {str(status['closed'].get('head'))[:12]}: the final record describes that head; "
                      "a person reopens the split before any run"]
    if status.get("final_pr"):
        lines += ["", f"Final pull request: #{status['final_pr']}" + (" (incomplete)" if status["incomplete"] else "")]
    lines += ["", "| Item | State | Spec | Commit | Agent runs (self-reported) | Reason |",
              "| --- | --- | --- | --- | --- | --- |"]
    for name, item in status["items"].items():
        cells = [name, item["state"], item["spec"], item["commit"], item["agent_runs"], item["reason"]]
        lines.append("| " + " | ".join("" if cell is None else str(cell).replace("|", "/") for cell in cells) + " |")
    lines += project_guard.section_lines(status)
    return "\n".join(lines) + "\n"


LOCK_NAME = "tests-lock.json"  # the project tests lock: recorded once the driver has committed it


def synced(ctx, status=None):
    """Return what guards one write of the status or the hash record: project_step's project lock and merge
    (ctx["sync"]) when steps run beside each other; nothing for the driver, which is the only writer."""
    hook = (ctx or {}).get("sync")
    return hook(ctx, status) if hook else contextlib.nullcontext()


def tracked(ctx):
    """Return (name, path) of each file whose hash the driver records: the status files and the project tests lock."""
    return [("status.json", ctx["status"]), ("status.md", ctx["status_md"]), (LOCK_NAME, lock_path(ctx))]


RECORD = "the driver's hash record"
WHERE = "--repo PATH [--split SPLIT]"  # literal placeholders; the next-command sub-agent writes the real words


def item_words(ctx, item):
    """Return the words that name an item in a person's command: --item W001 in layout 1, --feature name in layout 2."""
    return f"--feature {item}" if layout2(ctx or {}) else f"--item {item}"


def changed_state(ctx):
    """Return the names of the recorded files the driver did not write; a file is judged once a hash is recorded.

    Within a run the hashes the driver wrote are held in memory (ctx["written"]), so a record rewritten or deleted
    under it is itself a change. A status.json with no hash in the record (deleted at rest) is one too.
    """
    if not ctx.get("state"):
        return []
    on_disk = (read_json(ctx["state"]) or {}).get("files")
    on_disk = on_disk if isinstance(on_disk, dict) else None
    written = ctx.get("written")
    kept = written if written is not None else on_disk or {}
    found = []
    if (written is not None and on_disk != written) or (
            written is None and os.path.exists(ctx["status"]) and not isinstance(kept.get("status.json"), list)):
        found.append(RECORD)
    for name, path in tracked(ctx):
        accepted = kept.get(name)
        if isinstance(accepted, list) and accepted and sha256(path) not in accepted:
            found.append(name)
    return found


def state_stop(ctx, names, kept):
    """Return the stop for changed status files, naming the item session that ran last; kept says where the copy is."""
    last = ctx.get("last_session") or (read_json(ctx["state"]) or {}).get("last_session") or {}
    who = (f"item {last.get('item')} session {last.get('session_id')}" if last.get("session_id")
           else "no item session has run yet")
    pending = (read_json(ctx["state"]) or {}).get("lock_update") if ctx.get("state") else None
    if pending and names == [LOCK_NAME]:
        return StateChanged(f"the driver stopped while adding {pending}'s tests to the project {LOCK_NAME}",
                            f"a person to check {LOCK_NAME}, then run project_run.py accept {WHERE} and "
                            f"resume; {kept}")
    reason = f"{' and '.join(names)} changed outside the driver"
    if RECORD in names:
        reason = f"{RECORD} is missing or was changed outside the driver" + "".join(
            f"; {name} changed outside the driver" for name in names if name != RECORD)
    return StateChanged(reason, f"a person to read what changed ({who} ran last); {kept}")


def keep_changed(ctx, names):
    """Copy the changed files next to the session files, outside the specs repo; return where, as a sentence."""
    os.makedirs(ctx["sessions_dir"], exist_ok=True)
    paths = {**dict(tracked(ctx)), RECORD: ctx["state"]}
    for name in names:
        source = paths[name]
        with contextlib.suppress(OSError):
            shutil.copyfile(source, os.path.join(ctx["sessions_dir"], f"changed-{os.path.basename(source)}"))
    return f"the changed copy is in {ctx['sessions_dir']}"


def check_state(ctx, keep=True):
    """Raise StateChanged when status.json or status.md was changed by anything but the driver."""
    with synced(ctx):
        names = changed_state(ctx)
    if names:
        raise state_stop(ctx, names, keep_changed(ctx, names) if keep else
                         f"then run project_run.py accept {WHERE} to accept the files as they are, and resume")


def lock_path(ctx):
    """Return the path of the project tests lock, beside status.json."""
    return os.path.join(os.path.dirname(ctx["status"]), LOCK_NAME)


def record_lock(ctx, only_if_unrecorded=False):
    """Record the project tests lock as it is now, or that it is absent, so any later change outside the driver shows.

    only_if_unrecorded (resume) leaves an existing record alone: a change made while the driver was down still stops.
    """
    if not ctx.get("state"):
        return
    if only_if_unrecorded and LOCK_NAME in ((read_json(ctx["state"]) or {}).get("files") or {}):
        return
    record_state(ctx, {LOCK_NAME: [sha256(lock_path(ctx))]})


def mark_lock_update(ctx, name):
    """Note in the hash record that the driver is adding an item's tests to the lock (None: the update is done)."""
    if not ctx.get("state"):
        return
    with synced(ctx):
        state = read_json(ctx["state"]) or {}
        state["lock_update"] = name
        write_record(ctx, state)


def write_record(ctx, state):
    """Write the hash record: each write counts one up and names the hash of the record it replaced.

    A step keeps the count and hash of its own last write (ctx["record_at"]), so project_sync.refresh tells a record
    another step wrote after it (a higher count, following its own) from one edited in place.
    """
    state["seq"] = (state.get("seq") if isinstance(state.get("seq"), int) else 0) + 1
    state["prev"] = sha256(ctx["state"])
    os.makedirs(os.path.dirname(ctx["state"]), exist_ok=True)
    write_atomic(ctx["state"], json.dumps(state, indent=2) + "\n")
    ctx["record_at"] = (state["seq"], sha256(ctx["state"]))


def record_state(ctx, files, replace=False, anchor=None, pending=None):
    """Save, outside the specs repo, the hashes accepted for the named files, the last session and the anchor.

    Files not named keep their record, unless replace: then only the named files are recorded. What this process
    wrote is also kept in memory, so the next check does not depend on the file. A pending save (the status hashes
    about to be written, with their anchor) is journalled until an anchor is recorded.
    """
    if not ctx.get("state"):
        return
    with synced(ctx):
        state = read_json(ctx["state"]) or {}
        before = ctx.get("written")
        if before is None:
            before = state.get("files") if isinstance(state.get("files"), dict) else {}
        state["files"] = {**({} if replace else before), **files}
        ctx["written"] = dict(state["files"])
        if anchor is not None:
            state["anchor"] = ctx["anchor"] = anchor
            state.pop("pending", None)
        if pending is not None:
            state["pending"] = pending
        if ctx.get("last_session"):
            state["last_session"] = ctx["last_session"]
        if ctx.get("plugin_files"):
            state["plugin_files"] = ctx["plugin_files"]  # the files behind the pin, by path
        if ctx.get("writer"):
            state["by"] = ctx["writer"]  # project_step: the process that wrote the record last
        write_record(ctx, state)


def save(ctx, status, force=False):
    """Write status.json and status.md in the project folder, and record their hashes outside the specs repo.

    A file changed since the driver's last write raises StateChanged first. With force (a stop or an error is being
    recorded) the driver's own status is written over it anyway, the changed copy is kept, and the stop says so.
    """
    with synced(ctx, status):
        names = changed_state(ctx)
        if names and not force:
            raise state_stop(ctx, names, keep_changed(ctx, names))
        if names:
            stop = state_stop(ctx, names, keep_changed(ctx, names))
            status["stopped"] = {"reason": stop.reason, "needs": stop.needs}
        totals = status["totals"]
        totals["agent_runs"] = sum(item["agent_runs"] for item in status["items"].values())
        totals["tokens_lower_bound"] = totals.get("sessions_measured", 0) < totals.get("sessions", 0) or bool(
            totals.get("sessions_recovered"))  # a session killed mid-message misses its last message
        totals["usd_lower_bound"] = totals.get("sessions_costed", 0) < totals.get("sessions", 0)
        texts = {"status.json": json.dumps(status, indent=2) + "\n", "status.md": render(status)}
        hashes = {name: hashlib.sha256(text.encode("utf-8")).hexdigest() for name, text in texts.items()}
        before = (read_json(ctx["state"]) or {}).get("files") or {} if ctx.get("state") else {}
        anchor = project_trust.anchor_of(status)
        record_state(ctx, {name: [*(before.get(name) or [])[-1:], hashes[name]] for name in texts},
                     pending={**hashes, "anchor": anchor})  # a save cut off from here on is completed by resume
        write_atomic(ctx["status"], texts["status.json"])
        write_atomic(ctx["status_md"], texts["status.md"])
        record_state(ctx, {name: [hashes[name]] for name in texts}, anchor=anchor)


def finish_save(ctx, status, record):
    """Return the anchor for a status read back: the journalled one when a save was cut off after writing it.

    That save is completed here (status.md rewritten from status.json, both hashes and the anchor recorded), so the
    driver's own interrupted write never reads as a hand edit. Any other status keeps the recorded anchor.
    """
    pending = record.get("pending")
    if not isinstance(pending, dict) or ctx.get("written") is not None or \
            pending.get("status.json") != sha256(ctx["status"]):
        return ctx.get("anchor") or record.get("anchor")
    text = render(status)
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != pending.get("status.md"):
        return record.get("anchor")  # not the status that save wrote: judged against the recorded anchor
    write_atomic(ctx["status_md"], text)
    record_state(ctx, {name: [pending[name]] for name in ("status.json", "status.md")}, anchor=pending.get("anchor"))
    return pending.get("anchor")


def stage(repo, names, what):
    """Stage the named files; return whether the index now differs from HEAD for them. A failed step raises Refused."""
    code, output = run_git_waiting(repo, "add", "--", *names)
    if code != 0:
        raise Refused(f"cannot stage {what} in the specs repo: {output}")
    code, output = run_git_waiting(repo, "diff", "--cached", "--quiet", "--", *names)
    if code not in (0, 1):
        raise Refused(f"cannot compare {what} with the specs repo's last commit: {output}")
    return code == 1


def publish(ctx, what, extra=()):
    """Commit (subject: what) and push only the status files (and any extra) to the specs repo; a failed push warns."""
    names = [os.path.relpath(path, ctx["specs"]) for path in (ctx["status"], ctx["status_md"], *extra)]
    if not stage(ctx["specs"], names, "the status files"):
        return
    code, output = run_git_waiting(ctx["specs"], "commit", "-m", loop_paths.subject("status", what=what), "--", *names)
    if code != 0:
        raise Refused(f"cannot commit the status files to the specs repo: {output}")
    if run_git(ctx["specs"], "rev-parse", "--abbrev-ref", "@{u}")[0] == 0 and run_git(ctx["specs"], "push")[0] != 0:
        print("warning: the status commit was not pushed", file=sys.stderr)


def load_status(ctx, guard=True):
    """Return the saved status; raise Refused when there is none, StateChanged when the driver did not write it."""
    if guard:
        check_state(ctx, keep=False)
    status = read_json(ctx["status"])
    if status is None:
        raise Refused(f"no status file at {ctx['status']}; use start")
    if guard and not status.get("plugin_sha256"):
        raise StateChanged("status.json holds no plugin pin, so the plugin the driver runs cannot be checked",
                           "a person to check the plugin folder; after updating the plugin on purpose, run "
                           f"project_run.py accept {WHERE}, which pins it as it is now, and resume")
    if guard and ctx.get("state"):
        record = read_json(ctx["state"]) or {}
        problem = project_trust.anchor_problem(status, finish_save(ctx, status, record))
        if problem:
            raise StateChanged(f"status.json does not match the driver's record: {problem}",
                               f"a person to read status.json; then run project_run.py accept {WHERE} to accept "
                               "it as it is, and resume")
        if isinstance(record.get("files"), dict) and ctx.get("written") is None:
            ctx["written"], ctx["anchor"] = dict(record["files"]), record.get("anchor")
    return status


def highest_spec(ctx):
    """Return the highest spec number in the project folder, 0 when there is none (a layout-2 feature has no number)."""
    if layout2(ctx):
        return 0
    return max([number for number, _ in loop_paths.numbered(ctx["folder"])] or [0])


def committed_item(ctx, name):
    """Return the item named in a spec folder's item.json as committed in the specs repo's HEAD, or None."""
    relative = os.path.relpath(os.path.join(ctx["folder"], name, "item.json"), ctx["specs"]).replace(os.sep, "/")
    code, text = run_git(ctx["specs"], "show", f"HEAD:{relative}")
    try:
        data = json.loads(text) if code == 0 else None
    except ValueError:
        return None
    return data.get("item") if isinstance(data, dict) else None


def spec_for(ctx, item, floor):
    """Return the one spec folder after `floor` whose committed item.json names this item; None for none or many.

    In layout 2 the spec folder is the feature's own folder, the approved input: it is never found by a number.
    """
    if layout2(ctx):
        path = spec_dir(ctx, item)  # a repair item has no feature.md: its folder is whatever its session made
        known = os.path.isdir(path) if item.startswith("repair-") else os.path.isfile(
            os.path.join(path, loop_paths.FEATURE_FILE))
        return path if known else None
    found = [name for number, name in loop_paths.numbered(ctx["folder"]) if number > floor
             and committed_item(ctx, name) == item]
    return os.path.join(ctx["folder"], found[0]) if len(found) == 1 else None


def result_of(spec, item, feature=False):
    """Return the valid result.json of a spec folder for this item, or None; in layout 2 it names the feature."""
    data = read_json(os.path.join(spec, "result.json")) if spec else None
    if not data or data.get("state") not in FINAL:
        return None
    if not feature:
        return data if data.get("item") == item else None
    named = {data.get(key) for key in ("item", "feature") if data.get(key) is not None}
    return data if named == {item} else None  # it may say item or feature, but a result naming two things refuses


def agent_runs(spec):
    """Return how many agent runs the spec folder's run log says (self-reported: shown, never a limit)."""
    total = 0
    for line in ((read(os.path.join(spec, ".run", "run-log.jsonl")) if spec else "") or "").splitlines():
        with contextlib.suppress(ValueError, AttributeError):
            total += json.loads(line).get("kind") == "agent"
    return total


def check_project(ctx, expected, preflight=False):
    """Check the approval, and the preflight when asked; raise Stopped when one fails, Refused when one cannot run."""
    check_pin(ctx)  # the approval check and the preflight are the plugin's scripts
    approval = os.path.join(ctx["project_dir"], "approval.json")
    seen = approved_of(ctx, approval)
    if seen is None:
        raise Refused(f"{approval} is missing: the project is not approved")
    if expected and seen != expected:
        raise Stopped("the approved documents changed after the run began" if layout2(ctx)
                      else "approval.json changed after the run began", "a person to check the project folder")
    load_preflight(ctx)
    check_run(ctx, ctx["backlog_check"], "check_backlog.py verify-approval", 600)
    if preflight:
        run_preflight(ctx)
    return seen


def approved_of(ctx, approval):
    """Return what a split or project approval holds: the approved content (layout 2), else the file's sha256.

    The content is the hash of the approved files, never of who approved or when: approving again with nothing
    changed leaves it as it was, so no run in flight stops for it. A file with no files map refuses.
    """
    if not layout2(ctx):
        return sha256(approval)
    try:
        return loop_paths.approved_content(approval)
    except loop_paths.NotSet as error:
        raise Refused(str(error))


def check_feature(ctx, status, feature, entry=None):
    """Raise Stopped unless the feature's own approval stands and was given against the split as it is approved now.

    The order is the design's: the split's approval is checked first (check_project), then the feature's committed
    approval.json, then its files, then that the split it was approved with is the split approved now. A split
    document edited after the feature was approved is found here, not at delivery.
    """
    folder = spec_dir(ctx, feature)
    if not os.path.isfile(os.path.join(folder, loop_paths.APPROVAL_FILE)):
        raise Stopped(f"the feature {feature} has no approval.json: it is written but not approved",
                      "a person to approve it (check_backlog.py approve)")
    try:
        record = read_json(os.path.join(folder, loop_paths.APPROVAL_FILE))
        findings = check_backlog.feature_approval_findings(folder)
    except (ValueError, OSError) as error:
        raise Refused(f"the approval of the feature {feature} cannot be read: {error}")
    if (entry or {}).get("own_spec"):  # the run's own spec stage writes spec.md: the one file tolerated, as unlisted
        findings = [one for one in findings if one != "spec.md was added after approval"]
    if not isinstance(record, dict) or record.get("split_content") != status.get("approval"):
        findings = [*findings, f"it was approved with split documents other than the ones approved now "
                    f"({str((record or {}).get('split_content'))[:12]} against {str(status.get('approval'))[:12]})"]
    if findings:
        raise Stopped(f"the approval of the feature {feature} no longer stands: {'; '.join(findings)}",
                      "a person to read what changed, then approve the feature again")


def check_run(ctx, argv, label, timeout, env=None, cwd=None):
    """Run one external check on the project folder; raise Refused when it cannot run, Stopped when it fails."""
    code = run_command(argv, check_folder(ctx), env, timeout=timeout, cwd=cwd)
    if code == 2:
        raise Refused(f"{label} could not run")
    if code != 0:
        raise Stopped(f"{label} no longer passes", "a person to fix what it reports, then resume")


def run_preflight(ctx, reason=None, status=None):
    """Run the preflight; with a status, count every probe session it (or an earlier one) started, pass or fail.

    The probe's dollar cap is what is left of the project's, as for an item session. The probe records its attempt
    before it runs, so one that fails, or is cut off, is still counted (with no report, at an unknown cost). With
    no status yet (at start) the records wait for count_probes. With a reason the preflight skips its agent probe
    (check 11) and says why, so it starts no session.
    """
    check_pin(ctx)
    os.makedirs(ctx["sessions_dir"], exist_ok=True)
    probe = os.path.join(ctx["sessions_dir"], PROBE_GLOB.replace("*", uuid.uuid4().hex))
    env = {k: v for k, v in os.environ.items() if k not in (NO_PROBE, PROBE_USD)}
    capped = (ctx.get("cfg") or {}).get("usd_cap") is not None
    usd = session_usd(ctx, {"totals": probe_totals(ctx, status)}) if capped else None
    env.update({PROBE_OUT: probe, **({NO_PROBE: reason} if reason else {}),
                **({PROBE_USD: exact("usd", usd)} if usd is not None else {}),
                **({loop_paths.ENV_SPECS: ctx["specs"]} if ctx.get("specs") else {})})  # the probe session inherits it
    try:
        # preflight.py's --repo defaults to "." so it starts in the production repo, not where the driver was started
        check_run(ctx, ctx["preflight"], "preflight", preflight_seconds(ctx), env, ctx.get("production"))
    finally:
        if status is not None:
            count_probes(ctx, status)


def probe_totals(ctx, status):
    """Return the totals with every probe record not yet counted added, renaming nothing: what the cap must see."""
    totals = {"sessions": 0, "sessions_measured": 0, "sessions_costed": 0, "usd": 0.0, "tokens": None,
              **json.loads(json.dumps((status or {}).get("totals") or {}))}
    counted = set((status or {}).get("probes_counted") or [])
    for path in sorted(glob.glob(os.path.join(glob.escape(ctx["sessions_dir"]), PROBE_GLOB))):
        if os.path.basename(path) not in counted:
            totals["sessions"] += 1
            add_usage(totals, output_of(path))
    return totals


def count_probes(ctx, status):
    """Count each probe session the preflight recorded, in the totals like any other session, once each.

    A record's name is kept in status["probes_counted"] with its debit, and the status holding both is saved before
    the record is renamed: a crash at any point leaves a record that is counted on resume, or one the saved status
    already names, which is then only renamed. Nothing is counted twice and nothing is lost.
    """
    counted = status.setdefault("probes_counted", [])
    found = sorted(glob.glob(os.path.join(glob.escape(ctx["sessions_dir"]), PROBE_GLOB)))
    fresh = [path for path in found if os.path.basename(path) not in counted]
    for path in fresh:
        status["totals"]["sessions"] += 1
        add_usage(status["totals"], output_of(path))  # an empty record: no report, so the totals are a lower bound
        counted.append(os.path.basename(path))
    if fresh and ctx.get("status"):
        save(ctx, status)  # the debit and the record's name together, before the record is renamed
    for path in found:
        os.replace(path, path[:-len(".out")] + ".counted")


def preflight_seconds(ctx):
    """Return how long the driver lets the preflight run: its per-command limit for every test command and the probe.

    preflight.md has no per-command limit; preflight.py gives each command and the probe COMMAND_SECONDS, so the
    driver allows that for each of them plus one more, and a margin for the checks that take no command.
    """
    return COMMAND_SECONDS * (len(ctx["cfg"]["suite"]) + 2) + MARGIN_SECONDS


def load_preflight(ctx):
    """Set the settings and allowed commands from preflight.md, read once and hash-checked against approval.json."""
    path = os.path.join(ctx["project_dir"], "preflight.md")
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
    except OSError as error:
        raise Refused(f"cannot read {path}: {error.strerror}")
    files = (read_json(os.path.join(ctx["project_dir"], "approval.json")) or {}).get("files")
    approved = files.get("preflight.md") if isinstance(files, dict) else None
    if hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest() != approved:
        raise Stopped("preflight.md does not match approval.json", "a person to check the project folder")
    text = raw.decode("utf-8", errors="replace")
    ctx["cfg"], ctx["commands"] = read_preflight(text), allowed_commands(text)
    if layout2(ctx) and ctx["cfg"]["branch"] != f"project/{ctx['split']}":
        raise Refused(f"preflight.md names the project branch {ctx['cfg']['branch']}, and the split {ctx['split']} "
                      f"delivers to project/{ctx['split']}: no other split's branch is ever shared")


def check_plugin(status, ctx=None):
    """Raise Stopped when the plugin's files are not the ones the project pinned at start (pinned now if none).

    With ctx the pin is also kept there, so a step that holds no status (a check, the preflight) is judged too.
    """
    problem = project_trust.plugin_problem(status, project_trust.PLUGIN)
    if ctx is not None and status.get("plugin_sha256"):
        ctx["plugin_sha256"] = status["plugin_sha256"]
    if problem:
        raise Stopped(problem, "a person to check the plugin folder; after updating the plugin on purpose, "
                               f"remove \"plugin_sha256\" from status.json, run project_run.py accept {WHERE}, "
                               "then resume")


def note_tip(status, tip):
    """Record a project branch range the driver did not deliver (the final record names it) and say so."""
    note = project_trust.note_outside(status, tip)
    if note:
        print(f"warning: {note}; the final record names the range until a person has read it")


def check_orphans(status):
    """Raise Stopped when processes kept starting under the driver after a step ended, past the sweep's limit.

    The note is also kept in status["orphans"], which resume does not clear, so the final record names it.
    """
    unsettled = project_trust.ADOPTED.pop("unsettled", None)
    if unsettled:
        status.setdefault("orphans", []).append({"at": now(), "what": unsettled})
        raise Stopped(unsettled, "a person to find and end the processes the last session or check left running, "
                                 "then remove the entry from \"orphans\" in status.json and run project_run.py accept")


def check_pin(ctx):
    """Raise Stopped before a step that runs plugin code when the plugin is not the pinned one; nothing unpinned."""
    if ctx.get("plugin_sha256"):
        check_plugin({"plugin_sha256": ctx["plugin_sha256"]})


def budget_stop(ctx, status):
    """Raise Stopped when the project budget is reached."""
    limits, totals, live = ctx["cfg"]["limits"], status["totals"], flying(ctx, status)
    if limits["sessions"] is not None and totals["sessions"] >= limits["sessions"]:
        raise Stopped(f"the project budget of {int(limits['sessions'])} sessions is reached", "a person to raise it")
    if limits["tokens"] is not None:
        if totals["sessions_measured"] + len(live) < totals["sessions"]:  # one that runs now reports when it ends
            raise Stopped("a session did not report its tokens, so the token budget cannot be checked",
                          "a person to remove the token limit or fix the report")
        if (totals["tokens"] or 0) >= limits["tokens"]:
            raise Stopped(f"the project budget of {int(limits['tokens'])} tokens is reached", "a person to raise it")
    cap = ctx["cfg"].get("usd_cap")
    if cap is not None:
        unreported = totals["sessions"] - totals.get("sessions_costed", 0) - len(live)
        per_session = ctx["cfg"].get("session_limits", {}).get("usd")
        if unreported > 0 and per_session is None:
            raise Stopped("a session did not report its cost and no per-session usd cap is set, so the usd budget "
                          "cannot be checked (an unreported session counts at the per-session cap when there is one)",
                          "a person to set a per-session usd cap, remove the usd cap, or fix the report")
        left = round(cap - totals.get("usd", 0.0) - max(unreported, 0) * (per_session or 0.0), 6)
        if left < MIN_USD:
            raise Stopped(f"the project budget of {cap:g} usd is reached", "a person to raise it")
        if round(left - sum(live), 6) < MIN_USD:  # each running session may spend its whole cap: nothing is left over
            raise NotNow(f"what is left of the project budget of {cap:g} usd is held by the sessions running now; "
                         "run the item once one has ended (a per-session usd cap leaves room for items beside "
                         "each other)")
    if limits["hours"] is not None:
        spent = datetime.datetime.now(datetime.timezone.utc) - loop_paths.parse_utc(totals["started_at"])
        if spent.total_seconds() / 3600 >= limits["hours"]:
            raise Stopped(f"the project budget of {limits['hours']:g} hours is reached", "a person to raise it")


def flying(ctx, status):
    """Return the dollars each session running now beside this one may still spend: reserved when it was launched.

    A project_step run records it on its claim (status["runs"]) under the project lock; it counts while the run or
    its session lives. A session whose run and process are both gone is unreported, as the driver counts it.
    """
    runs = status.get("runs") if isinstance(status.get("runs"), dict) else {}
    return [runs[name]["flying"] for name in live_runs(status, ctx)
            if isinstance(runs.get(name), dict) and type(runs[name].get("flying")) in (int, float)]


def capped_usd(per_session, left):
    """Return the lower of a per-session dollar cap and what is left of the project's, either of them None."""
    return per_session if left is None else left if per_session is None else min(per_session, left)


def session_usd(ctx, status):
    """Return the dollar cap for the next session: the per-session cap, or what is left of the project cap if less.

    With no status yet (the preflight at start) nothing has been spent, so all of the project cap is left.
    """
    per_session, cap = ctx["cfg"]["session_limits"]["usd"], ctx["cfg"].get("usd_cap")
    if cap is None:
        return per_session
    totals, live = (status or {}).get("totals") or {}, flying(ctx, status or {})
    unreported = max(totals.get("sessions", 0) - totals.get("sessions_costed", 0) - len(live), 0)
    left = max(round(cap - totals.get("usd", 0.0) - unreported * (per_session or 0.0) - sum(live), 6), 0.000001)
    return capped_usd(per_session, left)


def suite_of(ctx, status):
    """Return the test commands that apply now: those marked 'after the skeleton item' wait for a merged item."""
    cfg = ctx["cfg"]
    merged = any(entry["state"] == "merged" for entry in status.get("items", {}).values())
    return cfg["suite"] + (cfg.get("later", []) if merged else [])


def suite_checkout(ctx, folder, commit, steps=None):
    """Make the fresh clone the approved test commands run in (suite_clone.checkout); raise Refused when it fails."""
    try:
        return suite_clone.checkout(ctx["production"], folder, commit, steps)
    except suite_clone.Failed as error:
        raise Refused(str(error))


def cut_origin(tree):
    """Cut the clone off from the production clone and its remote (suite_clone.cut); raise Refused when it fails."""
    try:
        suite_clone.cut(tree)
    except suite_clone.Failed as error:
        raise Refused(str(error))


def box_argv(ctx, argv, tree):
    """Return argv run in the verify box (the box launcher replaces itself with the command); where the box is not
    available, say so once per run on stderr (the line run_in_checkout prints) and return argv as it was.

    ctx["suite_box"] records the state: the box's own line when it is on, else "not available (<reason>)".
    """
    ready, reason = verify_box.available()
    if ready:
        return [sys.executable, verify_box.__file__, "--checkout", tree, "--", *argv]
    unboxed(ctx, reason)
    return argv


def unboxed(ctx, reason):
    """Record that the suite ran without the box, and print the one line saying so the first time in a run."""
    state = f"not available ({reason})"
    if ctx.get("suite_box") != state:
        print(f"{verify_box.PREFIX}{state}; the command ran without it", file=sys.stderr, flush=True)
    ctx["suite_box"] = state


def box_failure(ctx, code, text):
    """Read the box's lines in a command's error text: record its state; return the line saying it would not start
    (the command did not run, which is not a failing suite), else None. A box that ran the command unboxed after
    all (its own check found it unsafe here) is recorded and said once, as an unavailable box is."""
    for line in text.splitlines():
        if code == 2 and line.startswith("error: cannot check: the verify box"):
            ctx["suite_box"] = "would not start"
            return line
        if line.startswith(f"{verify_box.PREFIX}not available ("):
            unboxed(ctx, line[len(verify_box.PREFIX) + len("not available ("):].split("); the command ran")[0])
        elif line.startswith(verify_box.PREFIX):
            ctx["suite_box"] = line
    return None


def run_suite(ctx, tree, commands=None):
    """Run the approved test commands in a checkout; return the first command that fails or times out, else None.

    Each runs in the verify box where Linux has Landlock (verify_box.py); elsewhere it runs as it did and one line
    says so. A command no shell on this system can run, or a box that would not start, raises Refused: the suite
    did not run, which is not a failing suite.
    """
    commands = ctx["cfg"]["suite"] if commands is None else commands
    if not commands:
        raise Refused("preflight.md names no test command to run on the project branch")
    flags = {"start_new_session": True} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    env = suite_clone.environment(tree=tree)
    for command in commands:
        try:
            argv = suite_clone.command_argv(command, env)
        except suite_clone.NoShell as error:
            raise Refused(f"{error}; that is not a failing suite, and nothing was recorded against the code")
        try:
            process = subprocess.Popen(box_argv(ctx, argv, tree), cwd=tree, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                       encoding="utf-8", errors="replace", env=env, **flags)
        except OSError:
            return command
        join_job(process)
        try:
            _, said = communicate(process, ctx["cfg"]["hours"] * 3600)
        except subprocess.TimeoutExpired:
            end_group(process)
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.communicate(timeout=GRACE)
            return command
        except BaseException:
            end_group(process)
            raise
        end_group(process, grace=False)
        failure = box_failure(ctx, process.returncode, said or "")
        if failure:
            raise Refused(f"{failure}; that is not a failing suite, and nothing was recorded against the code")
        if process.returncode != 0:
            return command
    return None


def project_tip(ctx, status):
    """Fetch, then return the commit the project branch is at (origin's when it has one)."""
    repo, branch = ctx["production"], status["branch"]
    code, output = run_git(repo, "fetch", "--quiet", "origin")
    if code != 0 and run_git(repo, "remote", "get-url", "origin")[0] == 0:
        raise Refused(f"cannot fetch origin, so the project branch tip may be stale: {output}")
    remote = run_git(repo, "rev-parse", "--verify", "--quiet", f"origin/{branch}")
    code, tip = remote if remote[0] == 0 else run_git(repo, "rev-parse", "--verify", "--quiet", branch)
    if code != 0:
        raise Refused(f"cannot find the project branch {branch}")
    return tip


def suite_state(ctx, status, tip=None):
    """Run the approved test commands on the project branch (or `tip`) in a fresh clone; return the failing one.

    Nothing is run while every command waits for the skeleton item. On a green run ctx["suite_tip"] names the commit.
    """
    tip = tip or project_tip(ctx, status)
    commands = suite_of(ctx, status)
    if not commands:
        if not ctx["cfg"].get("later"):
            raise Refused("preflight.md names no test command to run on the project branch")
        return None  # every command is marked 'after the skeleton item' and no item has merged
    if ctx.get("suite_green") == (tip, tuple(commands)):
        ctx["suite_tip"] = tip
        return None  # the driver itself ran these commands green on this exact commit in deliver()
    with tempfile.TemporaryDirectory() as folder:
        tree = suite_checkout(ctx, folder, tip)
        cut_origin(tree)
        failing = run_suite(ctx, tree, commands)
    if failing is None:
        ctx["suite_tip"] = tip
    return failing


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
    return {"state": "waiting", "spec": None, "commit": None, "agent_runs": 0, "reason": None,
            "attempts": 0, "elapsed": 0.0, "floor": None, "base": None}


def session_folder(ctx):
    """Return the folder an item session starts in: its own work checkout (layout 2), else the production clone."""
    return ctx.get("work") or ctx["production"]


def session_names(ctx, feature):
    """Return the variables that name a feature's session: its feature, and the app's project folder, which is its
    work checkout (the gate judges every call by it). Nothing in layout 1, or with no work checkout."""
    if not (layout2(ctx) and ctx.get("work")):
        return {}
    return {FEATURE_ENV: feature or "", "CLAUDE_PROJECT_DIR": os.path.realpath(ctx["work"])}


def session_environment(agent, named=(), env=None, override=None):
    """Return the variables an item session is launched with: session_env.json's names, the agent's, and the named.

    Names match exactly, without regard to case. The file is the allowlist: without it nothing launches (fail closed).
    An agent the file has no login names for, or a command given in its place (override), gets one note saying where
    to name its login variables; the launch goes on with the same names.
    """
    data = read_json(SESSION_ENV)
    if data is None or not isinstance(data.get("names"), dict):
        raise Refused(f"cannot read the session environment list {SESSION_ENV}; no session is started without it")
    login = (data.get("vendor") or {}).get(agent)
    if (login is None or override) and (agent, bool(override)) not in NOTED:
        NOTED.append((agent, bool(override)))
        print(f"note: the session's login variables are those of the agent {agent!r}, not of the command it runs: "
              "name any login variable it needs on preflight.md's '- Session environment:' line", file=sys.stderr)
    allowed = {name.upper() for name in [*data["names"], *(login or {}), *named]}
    return {name: value for name, value in (os.environ if env is None else env).items() if name.upper() in allowed}


def launch_environment(ctx, feature):
    """Return the whole environment an item session is launched with: the allowlisted variables, then the loop's own."""
    named = ctx["cfg"].get("session_env", [])
    return {**session_environment(ctx["agent"], named, override=ctx["agent_command"]),
            loop_paths.ENV_SPECS: ctx["specs"], run_in_checkout.ALLOWED: json.dumps(ctx["commands"]),
            gate_unread.ITEM_SESSION: "1", **session_names(ctx, feature)}


def run_session(ctx, status, prompt, entry=None):
    """Start one session in its own process group, wait up to what is left of the item's time; return whether it ended.

    The project budget is checked first, so no launch, a retry included, goes past it. The seconds the session
    runs are added to the item's `elapsed`, so the item's time limit holds across all of its sessions. Any exit,
    an interrupt included, ends the session's process group and clears status["session"] before it propagates.
    """
    with synced(ctx, status):  # steps: checked, counted, launched and recorded in one hold of the project lock
        budget_stop(ctx, status)
        check_plugin(status, ctx)  # the session's hook runs the plugin's gate
        totals = status["totals"]
        stem = os.path.join(ctx["sessions_dir"], f"session-{totals['sessions'] + 1:04d}")
        session_id = str(uuid.uuid4())
        held = next((name for name, one in status.get("items", {}).items() if one is entry), None)
        ctx["last_session"] = {"item": held, "session_id": session_id, "number": totals["sessions"] + 1}
        asked = ctx["cfg"].get("permissions", "auto")
        limits = {**ctx["cfg"]["session_limits"], "usd": session_usd(ctx, status)}  # an override is refused limits
        argv = session_argv(ctx["agent"], prompt, ctx["commands"], ctx["agent_command"], limits,
                            ctx["specs"], stem + ".settings.json", session_id, permissions=asked)
        mode = launch_mode(ctx["agent"], ctx["agent_command"], asked)  # recorded only as the driver set it
        os.makedirs(ctx["sessions_dir"], exist_ok=True)
        totals["sessions"] += 1
        totals.setdefault("modes", {})[mode] = totals.get("modes", {}).get(mode, 0) + 1
        flags = {"start_new_session": True} if os.name != "nt" else {
            "creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        if ctx.get("sync"):
            save(ctx, status)  # the count is on disk before the launch: a run killed from here on is still counted
        session_mark(ctx, held, launching=True, session_id=session_id)  # this trace, session started or not
        noted = hold_signals()  # a signal from the launch until the lock is let go waits; the try below acts on it
        try:
            with open(stem + ".out", "wb") as out, open(stem + ".err", "wb") as err:
                process = subprocess.Popen(argv, cwd=session_folder(ctx), stdin=subprocess.DEVNULL, stdout=out,
                                           stderr=err, env=launch_environment(ctx, held), **flags)
        except BaseException as error:
            release_signals(noted, act=False)
            if not isinstance(error, OSError):
                raise
            session_mark(ctx, held)
            raise Refused(f"cannot start the agent command {argv[0]}: {error.strerror}")
        begun = last_progress = time.monotonic()
        started = time.time() - 5
        before = (entry or {}).get("elapsed") or 0.0
        finished = True
        stall = ctx["cfg"].get("stall_minutes", STALL_MINUTES)

        def ended():
            """End the session's group after any exit, an interrupt included, and count what it reported."""
            end_group(process)
            (ctx.get("killed") or bool)()  # project_step: the kill is done, signals end the step again
            session_mark(ctx, held)
            status["session"] = None
            reserve(status, held, None)
            if entry is not None:
                entry["elapsed"] = before + time.monotonic() - begun
            with contextlib.suppress(Exception):
                count_session(totals, stem + ".out", session_id, started)
            with contextlib.suppress(Exception):
                save(ctx, status)

        try:
            session_mark(ctx, held, process, session_id=session_id)  # by pid: found whatever the status says
            join_job(process)
            status["session"] = {"pid": process.pid, "start": start_time(process.pid), "started_at": now(),
                                 "session_id": session_id,
                                 "permissions": mode, "progress_at": now()}
            reserve(status, held, limits["usd"] or 0.0, status["session"])
            if entry is not None:
                entry.setdefault("session_ids", []).append(session_id)
                entry.setdefault("session_modes", []).append(mode)
            mark = growth_mark(watched_files(ctx, entry, session_id)) if stall else ()
            save(ctx, status)  # the session is on record before the lock goes: no step ever misses it
        except BaseException:
            release_signals(noted, act=False)
            ended()
            raise
    try:
        release_signals(noted)  # one that came from the launch to the lock's release is raised here: ended() acts
        deadline = begun + max(0.0, min(ctx["cfg"]["hours"] * 3600 - before, project_seconds_left(ctx, status)))
        while True:
            try:
                wait_leader(process, max(0.0, min(HEARTBEAT, deadline - time.monotonic())))
                end_group(process, grace=False)
                break
            except subprocess.TimeoutExpired:
                if time.monotonic() >= deadline:
                    end_group(process)
                    finished = False
                    break
                if stall:
                    seen = growth_mark(watched_files(ctx, entry, session_id))
                    if seen != mark:
                        mark, last_progress = seen, time.monotonic()
                        status["session"]["progress_at"] = now()
                    elif time.monotonic() - last_progress >= stall * MINUTE:
                        end_group(process)
                        finished = False
                        if entry is not None:
                            entry["stalled"] = stall
                        break
                status["session"]["heartbeat_at"] = now()
                if entry is not None:
                    entry["elapsed"] = before + time.monotonic() - begun
                save(ctx, status)
    except BaseException:
        ended()
        raise
    session_mark(ctx, held)
    status["session"] = None
    if entry is not None:
        entry["elapsed"] = before + time.monotonic() - begun
    count_session(totals, stem + ".out", session_id, started)
    reserve(status, held, None)  # after the count: the session is in flight until it is counted, never unreported
    check_orphans(status)
    check_state(ctx)  # whatever the session did to the status files is found before the driver reads or rewrites them
    return finished


def reserve(status, item, usd, session=None):
    """Record on the item's run (project_step's claim) its live session and the dollars it may spend; None clears."""
    claim = (status.get("runs") or {}).get(item)
    if isinstance(claim, dict):
        claim.pop("flying", None)
        claim["session"] = session
        if usd is not None:
            claim["flying"] = usd


MARK = ".session.json"  # beside the sessions' output: one per item whose session is being launched or runs
LAUNCHES = "sessions"  # in the driver's hash record: the same per item, so a deleted marker hides no session


def session_mark(ctx, item, process=None, launching=False, session_id=None):
    """Record the launch of an item's session (launching, then the session by pid) in the hash record and in the
    item's marker; with neither, the launch is over and both are closed."""
    if item is None:
        return
    path = os.path.join(ctx["sessions_dir"], item + MARK)
    if process is None and not launching:
        with contextlib.suppress(OSError):
            os.remove(path)
        with contextlib.suppress(Exception):  # left open, it names a session that has ended: it blocks nothing
            record_launch(ctx, item, None)
        return
    launch = {"run": {"pid": os.getpid(), "start": start_time(os.getpid())}, "session_id": session_id, "at": now(),
              "session": process and {"pid": process.pid, "start": start_time(process.pid)}}
    record_launch(ctx, item, launch)  # the record first: the marker never names a session the record does not
    write_atomic(path, json.dumps(launch) + "\n")


def record_launch(ctx, item, launch):
    """Write an item's session launch into the driver's hash record, under the project lock; None closes it."""
    if not ctx.get("state"):
        return
    with synced(ctx):
        state = read_json(ctx["state"]) or {}
        kept = state.get(LAUNCHES) if isinstance(state.get(LAUNCHES), dict) else {}
        state[LAUNCHES] = {**{name: one for name, one in kept.items() if name != item},
                           **({item: launch} if launch else {})}
        write_record(ctx, state)  # "by" stays the process that wrote the file hashes: it is judged with them


def launches(ctx):
    """Return (item, launch) for each session launch on record: in the hash record, and in the markers."""
    ctx = ctx or {}
    kept = (read_json(ctx["state"]) or {}).get(LAUNCHES) if ctx.get("state") else None
    found = list(kept.items()) if isinstance(kept, dict) else []
    folder = ctx.get("sessions_dir")
    for name in sorted(os.listdir(folder)) if folder and os.path.isdir(folder) else []:
        if name.endswith(MARK):
            found.append((name[:-len(MARK)], read_json(os.path.join(folder, name))))
    return found


def launch_process(launch, part="session"):
    """Return the live process a launch names as its session (or its run), else None; pid and start time both."""
    proc = launch.get(part) if isinstance(launch, dict) else None
    if isinstance(proc, dict) and project_trust.same_process(proc.get("pid"), proc.get("start"), alive):
        return proc
    return None


def marked_runs(ctx):
    """Return the items whose launch names a live session, or never finished: that one fails closed.

    A launch happens whole under the project lock, so a launch without a session, read by a step that holds the
    lock, was left by a run killed while it launched: whether a session started cannot be known from here. The hash
    record holds each launch as the marker does, so a marker deleted from the home leaves the launch on record.
    """
    found = []
    for item, launch in launches(ctx):
        begun = not isinstance(launch, dict) or not isinstance(launch.get("session"), dict)
        if (begun or launch_process(launch)) and item not in found:
            found.append(item)
    return found


def hold_signals():
    """Note a termination signal instead of acting on it, while a session is launched and recorded and the project
    lock is let go; return what was noted."""
    noted = {"came": [], "handlers": {}}
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        number = getattr(signal, name, None)
        with contextlib.suppress(ValueError):  # not the main thread: no signal is delivered here, none is held
            if number is not None:
                noted["handlers"][number] = signal.signal(number, lambda number, frame: noted["came"].append(number))
    return noted


def release_signals(noted, act=True):
    """Put the handlers back; act now on the first signal that came meanwhile, as if it had just arrived.

    The signals are blocked while the handlers go back (where the platform can block them), so one that comes then
    reaches a handler only once all of them are back: never one put back while the others still only note.
    """
    numbers = set(noted["handlers"])
    blocked = signal.pthread_sigmask(signal.SIG_BLOCK, numbers) if numbers and hasattr(signal, "pthread_sigmask") \
        else None
    try:
        for number, handler in noted["handlers"].items():
            signal.signal(number, signal.SIG_DFL if handler is None else handler)
    finally:
        if blocked is not None:
            signal.pthread_sigmask(signal.SIG_SETMASK, blocked)
    if act and noted["came"]:
        signal.raise_signal(noted["came"][0])


def count_session(totals, output_path, session_id, started):
    """Count a session in the totals: from its output, or, when that holds no usage, from its transcripts."""
    output = output_of(output_path)
    add_usage(totals, output, None if usage_of(output) is not None else recover_usage(session_id, started))


def add_usage(totals, output, recovered=None):
    """Add the tokens and cost a session's output reports to the totals; a session that reports none is unmeasured.

    `recovered` is what its transcripts record, used only when the output reports no usage. Its cost is the
    cost-state of the main transcript; with none, the session stays uncosted and the usd total a lower bound.
    """
    measured = usage_of(output)
    if measured is None and recovered:
        measured = (recovered["tokens"], recovered["cache_read"])
        totals["sessions_recovered"] = totals.get("sessions_recovered", 0) + 1
    if measured is not None:
        totals["sessions_measured"] += 1
        totals["tokens"] = (totals["tokens"] or 0) + measured[0]
        totals["cache_read_tokens"] = totals.get("cache_read_tokens", 0) + measured[1]
    cost = cost_of(output)
    if cost is None and recovered and usage_of(output) is None:
        cost = recovered["cost"]
    if cost is not None:
        totals["sessions_costed"] = totals.get("sessions_costed", 0) + 1
        totals["usd"] = totals.get("usd", 0.0) + cost


def project_seconds_left(ctx, status):
    """Return the seconds left of the project's hours budget, infinity when it has none."""
    hours = ctx["cfg"]["limits"]["hours"]
    if hours is None:
        return math.inf
    spent = datetime.datetime.now(datetime.timezone.utc) - loop_paths.parse_utc(status["totals"]["started_at"])
    return hours * 3600 - spent.total_seconds()


def committed_text(ctx, spec, name):
    """Return a spec folder file as committed in the specs repo's HEAD, or None."""
    relative = os.path.relpath(os.path.join(spec, name), ctx["specs"]).replace(os.sep, "/")
    code, text = run_git(ctx["specs"], "show", f"HEAD:{relative}")
    return text if code == 0 else None


def is_ancestor(repo, older, newer):
    """Say whether a commit is the other commit or one of its ancestors."""
    return run_git(repo, "merge-base", "--is-ancestor", older, newer)[0] == 0


def prepare_gate(ctx, tree, branch, tip):
    """Make the fresh checkout look like the production repo to the gate: its origin, and the project branch at tip."""
    repo = ctx["production"]
    code, url = run_git(repo, "remote", "get-url", "origin")
    if code != 0:
        raise Refused("loop_gate.py check merge needs the production repo to have an origin")
    loop_paths.trust_local(repo)  # the production repo itself, the driver's own path
    if layout2(ctx) and not (loop_paths.SCHEME.match(url) or loop_paths.SCP.match(url) or os.path.isabs(url)):
        url = os.path.normpath(os.path.join(repo, url))  # a relative origin is read from the production repo's folder
    for command in (("remote", "set-url", "origin", url),
                    ("fetch", "--quiet", repo, f"+{tip}:refs/remotes/origin/{branch}")):
        code, output = run_git(tree, *command)
        if code != 0:
            raise Refused(f"cannot prepare the checkout for the gate: {output}")


LOCKER = os.path.join(HERE, "check_tests_locked.py")


def lock_folder(ctx, spec):
    """Return the folder that holds the project tests lock for an item's spec folder: the split, else project/."""
    return ctx["project_dir"] if layout2(ctx) else os.path.join(os.path.dirname(spec), "project")


def lock_refusal(ctx, spec, commit):
    """Return the finding text when the commit breaks a test an earlier item locked in the project lock, else None."""
    try:
        project_dir = lock_folder(ctx, spec)
        number = None if layout2(ctx) else loop_paths.SPEC_FOLDER.match(os.path.basename(os.path.abspath(spec)))
        found = check_tests_locked.project_lock_problems(ctx["production"], project_dir, commit,
                                                         int(number.group(1)) if number else None)
    except (OSError, subprocess.SubprocessError, SystemExit, loop_paths.NotSet) as error:  # stop() is SystemExit
        raise Refused(f"the project tests lock could not be checked: {error}")
    return "; ".join(found) or None


def locked_test_changed(ctx, spec, tip, commit):
    """Return the first project-locked file the item's range changes, else None; no person is present to approve it."""
    lock, bad = check_tests_locked.project_lock(lock_folder(ctx, spec))
    if bad:
        raise Refused(bad)
    code, output = run_git(ctx["production"], "diff", "--name-only", "--no-renames", "-z", f"{tip}..{commit}")
    if code != 0:
        raise Refused(f"cannot list the files the item changes: {output}")
    held = check_tests_locked.locked_files(lock)
    changed = [name for name in sorted(output.split("\0")) if name in held]
    if changed and project_unpark.accepted(spec, commit, ctx.get("state")):
        changed = project_unpark.uncovered(spec, commit, changed, ctx["production"])  # only what that lock approves
    return changed[0] if changed else None


ITEM_LOCKS = "item_locks"  # in the driver's hash record: each item's locked files and the first hash recorded


def kept_item_locks(ctx):
    """Return the first locked hashes the driver recorded, by spec folder; raise Refused when the record was changed.

    Within a run the record is held in memory too, so a record rewritten under the driver stops it.
    """
    on_disk = (read_json(ctx["state"]) or {}).get(ITEM_LOCKS) if ctx.get("state") else None
    on_disk = on_disk if isinstance(on_disk, dict) else {}
    held = ctx.get(ITEM_LOCKS)
    if held is None:
        return json.loads(json.dumps(on_disk))
    if ctx.get("state") and on_disk != held:
        raise Refused(f"the locked test hashes in {RECORD} were changed outside the driver")
    return json.loads(json.dumps(held))


def record_item_lock(ctx, spec):
    """At the end of an item session, record in the driver's own record the first hash of each file its lock holds.

    The committed lock and the one in the folder are both read; a hash already recorded is never replaced.
    """
    if not spec:
        return
    name, locks = os.path.basename(spec), []
    with contextlib.suppress(check_tests_locked.UnreadableLock):
        locks.append(check_tests_locked.committed_lock(os.path.dirname(spec), name, strict=True))
    with contextlib.suppress(OSError, ValueError, check_tests_locked.InvalidLock):
        with open(check_tests_locked.lock_path(spec), "rb") as handle:
            locks.append(check_tests_locked.parse_lock(handle.read()))
    with synced(ctx):
        kept = project_trust.first_lock_hashes(kept_item_locks(ctx), name, [lock for lock in locks if lock])
        if not kept[name]:
            kept.pop(name)
        ctx[ITEM_LOCKS] = kept
        if ctx.get("state"):
            state = read_json(ctx["state"]) or {}
            state[ITEM_LOCKS] = kept
            write_record(ctx, state)


def unlocked_tests(ctx, spec, lock, tip, commit):
    """Return the test files (check_sizing's patterns) the item's range adds or changes that no tests lock holds."""
    code, output = run_git(ctx["production"], "diff", "--name-only", "--no-renames", "--diff-filter=AMT", "-z",
                           f"{tip}..{commit}")
    if code != 0:
        raise Refused(f"cannot list the files the item changes: {output}")
    project, bad = check_tests_locked.project_lock(lock_folder(ctx, spec))
    if bad:
        raise Refused(bad)
    held = {**check_tests_locked.locked_files(project), **check_tests_locked.locked_files(lock or {"tasks": {}})}
    return [name for name in output.split("\0") if name and check_sizing.is_test(name) and name not in held]


def first_committed(ctx, lock, tip, commit):
    """Return {locked file: its first content} for each locked file whose lock hash is not its content at the first
    commit of tip..commit that adds or changes it: a lock rewritten after the test was committed, unless a recorded
    change explains it (project_trust.lock_park)."""
    found = {}
    for name, value in sorted(check_tests_locked.locked_files(lock or {"tasks": {}}).items()):
        code, output = run_git(ctx["production"], "log", "--reverse", "--format=%H", f"{tip}..{commit}", "--", name)
        if code != 0:
            raise Refused(f"cannot read the item's commits of {name}: {output}")
        seen = (check_tests_locked.digest_at(ctx["production"], one, name) for one in output.split())
        first = next((digest for digest in seen if digest), None)  # a commit that deletes it holds no content
        if first and first != value:
            found[name] = first
    return found


def tests_lock_park(ctx, item, entry, spec, tip, commit):
    """Return why the item parks over its own tests lock: a recorded change (the rule ci --merge applies), a hash
    other than the driver's first one or the one first committed, or a test file no lock holds.

    The lock judged is the one committed in the specs repo, which a person and the merge check read. A person accepts
    it by setting the item's tests_accepted to its hash in status.json. A change an agent approved whose chain
    explains every hash does not park: it is listed for the person who merges (test_changes, finish, the record).
    """
    try:
        content = check_tests_locked.committed_lock_bytes(os.path.dirname(spec), os.path.basename(spec))
    except check_tests_locked.UnreadableLock as error:  # git failed: not "the item has no committed lock"
        return f"git could not read its committed tests lock ({error}); a person must look"
    digest = hashlib.sha256(content).hexdigest() if content is not None else None
    try:
        lock = check_tests_locked.parse_lock(content) if content is not None else None
    except (check_tests_locked.InvalidLock, UnicodeDecodeError):
        return "its committed tests lock is not a lock 'lock' writes; a person must look"
    first = kept_item_locks(ctx).get(os.path.basename(spec)) or {}
    committed = first_committed(ctx, lock, tip, commit)
    found = project_trust.lock_park(first, lock, entry.get("tests_accepted"), digest,
                                    unlocked_tests(ctx, spec, lock, tip, commit), committed)
    if not found:
        listed = project_trust.reviewed_at_merge(first, lock, committed if isinstance(committed, dict) else {})
        ctx["test_changes"] = (item, listed or [])  # deliver records them once the branch has moved
        return None
    accept_it = (f"once its change is approved, a person runs project_run.py unpark {item_words(ctx, item)} "
                 f"{WHERE}, then project_run.py resume {WHERE} (the committed lock's sha256 is {digest})"
                 ) if digest else \
        "the item has no committed tests lock: a session commits its lock (check_tests_locked.py lock), or a " \
        "person delivers it"
    return f"{found}: a person must look; {accept_it}"


ABSENT = "absent"  # an item's verified tests lock: the item locked none
TEST_CHANGE = ("file", "reason", "approved_by", "from", "to")  # an agent-approved test change, as status.json keeps it


def spec_lock(spec):
    """Return the sha256 of an item's tests-lock.json, or ABSENT when it has none: what its delivery checks read."""
    return sha256(os.path.join(spec, "tests-lock.json")) or ABSENT


def add_to_project_lock(ctx, spec, name, verified=None):
    """Copy the delivered item's lock entries into the project lock and commit that file in the specs repo.

    verified is the item lock its delivery checks read (spec_lock), recorded with the delivery: only that lock is
    promoted, so one that changed or vanished after the checks stops here instead of being added or skipped.
    """
    if verified is not None and spec_lock(spec) != verified:
        raise Refused(f"the item {name}'s tests-lock.json is not the one its delivery checks read (it changed or "
                      "was removed after them); a person restores it from the specs repo, then resume")
    if not os.path.exists(os.path.join(spec, "tests-lock.json")):
        return
    check_pin(ctx)  # project-add is the plugin's script
    check_state(ctx)  # a lock changed outside the driver stops here, before the driver commits it as its own
    mark_lock_update(ctx, name)  # a crash from here to the record is reported as the driver's own unfinished update
    code = run_command([*PYTHON, LOCKER, "project-add", spec], spec)
    if code != 0:
        raise Refused(f"the item {name} was delivered but project-add could not add its tests to the project lock")
    path = os.path.join(lock_folder(ctx, spec), LOCK_NAME)
    lock = os.path.relpath(path, ctx["specs"])
    unchanged = not stage(ctx["specs"], [lock], "the project tests lock")
    message = loop_paths.subject("tests_lock", name=name)
    if not unchanged and run_git(ctx["specs"], "commit", "-m", message, "--", lock)[0] != 0:
        raise Refused("cannot commit the project tests lock to the specs repo")
    committed = run_git(ctx["specs"], "rev-parse", "--verify", "--quiet", f"HEAD:./{lock.replace(os.sep, '/')}")
    written = run_git(ctx["specs"], "hash-object", "--", lock)
    if committed[0] != 0 or written[0] != 0 or committed[1] != written[1]:
        raise Refused("the project tests lock in the specs repo's last commit is not the one project-add wrote")
    record_state(ctx, {LOCK_NAME: [sha256(path)]})  # the lock as the driver last committed it
    mark_lock_update(ctx, None)
    if unchanged:
        return
    if run_git(ctx["specs"], "rev-parse", "--abbrev-ref", "@{u}")[0] == 0 and run_git(ctx["specs"], "push")[0] != 0:
        print("warning: the project tests lock commit was not pushed", file=sys.stderr)


def foreign_since(repo, status, start, tip):
    """Return a commit after `start`, up to `tip`, that no driver delivered and no person has accepted, else None.

    A driver's delivery is a merged item's commits (its base..commit in status.json, which every feature's driver of
    the project writes under the anchor and the hash record). A commit is accepted once the range that holds it is no
    longer in status["outside"], where a person removed it. Anything git cannot read is not provably the driver's.
    """
    code, text = run_git(repo, "rev-list", tip, f"^{start}")
    if code != 0:
        return tip
    held = set()
    for entry in status["items"].values():
        base, commit = entry.get("base"), entry.get("commit")
        if entry.get("state") == "merged" and FULL.match(str(base)) and FULL.match(str(commit)):
            held.update(run_git(repo, "rev-list", commit, f"^{base}")[1].split())
    kept = set()
    for one in status.get("outside") or []:
        if isinstance(one, dict) and FULL.match(str(one.get("from"))) and FULL.match(str(one.get("to"))):
            code, text_in = run_git(repo, "rev-list", one["to"], f"^{one['from']}")
            kept.update(text_in.split() if code == 0 else [one["to"]])
    return next((sha for sha in text.split() if sha not in held and sha in kept), None)


def deliver(ctx, status, item, result, spec):
    """Check a merged claim from git, run the checks on a fresh checkout, fast-forward the project branch.

    Return None when the item is delivered, else (state, reason): failed, or parked (branch moved, locked test changed).
    """
    repo, branch, name = ctx["production"], status["branch"], os.path.basename(spec)
    if branch == ctx["cfg"]["default"]:
        raise Refused(f"the project branch {branch} is the default branch; the driver never pushes there")
    commit = str(result.get("commit") or "").lower()
    if not FULL.match(commit):
        return "failed", "result.json names no full 40-hex commit"
    if not ctx["cfg"]["suite"] and not ctx["cfg"].get("later"):
        raise Refused("preflight.md names no test command, so an item cannot be delivered without running a suite")
    tip = project_tip(ctx, status)
    if layout2(ctx):  # the session pushed from its own checkout: this clone has not seen the branch
        code, output = run_git(repo, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "origin",
                               f"+refs/heads/loop/{name}:refs/remotes/origin/loop/{name}")
        if code != 0:
            return "failed", f"the item branch loop/{name} is not pushed"
    code, pushed = run_git(repo, "rev-parse", "--verify", "--quiet", f"origin/loop/{name}")
    if code != 0:
        return "failed", f"the item branch loop/{name} is not pushed"
    if pushed != commit:
        return "failed", f"loop/{name} is at {pushed[:12]}, not the commit {commit[:12]} that result.json names"
    named = COMMIT.search(committed_text(ctx, spec, "verify.md") or "")
    if not named or named.group(1).lower() != commit:
        return "failed", "the committed verify.md does not name the full 40-hex tip of the item branch"
    holder = next((other for other, entry in status["items"].items() if other != item and entry["state"] == "merged"
                  and entry.get("commit") == commit), None)
    if holder:
        return "failed", f"commit {commit[:12]} is already held by {holder}"
    own = status.get("delivered_tip") == commit  # the driver delivered this commit itself (a rerun), before any note
    note_tip(status, tip)
    if is_ancestor(repo, commit, tip) and not own:
        return "parked", (f"the item's commit {commit[:12]} is already on {branch}: it reached the project branch "
                          "without the driver, so none of the driver's checks ran on it")
    start = status["items"][item].get("base")
    if start and is_ancestor(repo, start, commit) and not is_ancestor(repo, start, tip):  # a branch only moves forward
        return "parked", (f"the project branch was at {start} when the item started and is at {tip} now, which does "
                          "not contain it: the base ref moved by something other than a delivery")
    if (start and not is_ancestor(repo, start, commit)) or not is_ancestor(repo, tip, commit):
        return "parked", "project branch moved"
    ctx.pop("test_changes", None)  # set by tests_lock_park below for this delivery only
    verified = spec_lock(spec)  # the item lock the checks below read; only this one is promoted
    broken = lock_refusal(ctx, spec, commit)
    if broken:
        return "failed", f"the project tests lock refuses the item tip: {broken}"
    changed = locked_test_changed(ctx, spec, tip, commit)
    held = tests_lock_park(ctx, item, status["items"][item], spec, tip, commit) if not changed else None
    if changed or held:
        ctx["lock_park"] = item  # a park unpark is for: the loop's stop names it
    if changed:
        return "parked", f"changes an earlier item's locked test {changed}; a person must approve the correction"
    if held:
        return "parked", held
    loop_paths.trust_local(repo)
    with tempfile.TemporaryDirectory() as folder:  # the commit checked above, never the ref read again
        tree = suite_checkout(ctx, folder, commit, (
            ("fetch", "--quiet", repo, f"+{commit}:refs/remotes/origin/loop/{name}"),
            ("checkout", "--quiet", "-B", f"loop/{name}", commit),
            # the commit is the one fetched into that remote ref just above: the gate sees it pushed, which it was
            ("branch", "--quiet", f"--set-upstream-to=origin/loop/{name}")))
        prepare_gate(ctx, tree, branch, tip)  # the gate and guard need no test output: they run first
        check_plugin(status, ctx)  # the gate, the guard scan and the lock check below are the plugin's pinned files
        gate, said = run_command_text(ctx["gate_check"], tree, {**os.environ, loop_paths.ENV_SPECS: ctx["specs"]},
                                      branch)
        if gate == 2:
            raise Refused("loop_gate.py check merge could not run")
        if gate != 0:
            return "failed", f"loop_gate.py check merge refuses the item tip{finding_lines(said)}"
        refused = project_guard.at_merge(ctx["cfg"], item, status["items"][item], tree, tip, commit, spec,
                                         delivered=own)
        if refused:
            return "parked", refused
        commands = suite_of(ctx, status)
        cut_origin(tree)  # the item's tests reach neither the real remote nor the production clone
        failing = run_suite(ctx, tree, commands) if commands else None
        check_orphans(status)
        if failing:
            return "failed", f"the suite fails on the item tip: {failing}"
    if spec_lock(spec) != verified:
        return "parked", "the item's tests-lock.json changed while its delivery checks ran; a person must check it"
    foreign = foreign_since(repo, status, start, tip) if start and tip != start else None
    if foreign:  # a person's accept clears it; a rerun or a catch-up does not
        return "parked", (f"project branch moved outside the driver: it was at {start} when the item started and is at "
                          f"{tip} now; {foreign} is a commit no driver delivered, and its checks did not run on it")
    entry = status["items"][item]
    entry.update(delivering=commit, spec=name, spec_lock=verified)  # saved before the branch moves: resume reconciles
    if ctx.get("status"):
        save(ctx, status)
    if run_git(repo, "remote", "get-url", "origin")[0] == 0:
        code, output = run_git(repo, "push", "origin", f"{commit}:refs/heads/{branch}")
    else:
        code, output = run_git(repo, "update-ref", f"refs/heads/{branch}", commit, tip)
    entry.pop("delivering")
    if code != 0:
        return "failed", f"the fast-forward of {branch} was refused: {output.splitlines()[-1] if output else ''}"
    status["delivered_tip"] = commit  # the next delivery and the final record compare the branch with this
    listed = ctx.pop("test_changes", None)
    entry.pop("test_changes", None)
    if listed and listed[0] == item and listed[1]:
        entry["test_changes"] = [{key: change[key] for key in TEST_CHANGE} for change in listed[1]]
    found = project_verify.tool_configs_changed(repo, tip, commit)  # a fact for the person who merges
    entry.pop("tool_configs", None)
    if found:
        entry["tool_configs"] = found
    added = project_verify.packages_added(repo, tip, commit)  # a fact for the person who merges; it parks nothing
    entry.pop("packages", None)
    if added:
        entry["packages"] = added
    ctx["suite_green"] = (commit, tuple(suite_of(ctx, status)))  # the suite, the gate and the push passed on commit
    entry["lock_pending"] = True  # the branch has moved; merged once its lock is in
    add_to_project_lock(ctx, spec, name, verified)
    entry.pop("lock_pending")
    entry.pop("spec_lock")
    return None


def deliver_item(ctx, status, item, entry, result, spec):
    """Deliver a merged result and set the item's state; an error ends the item first, then goes on to stop the driver.

    An error before the branch moved parks the item as not delivered. One after it (the tests lock update or its
    specs commit failed) leaves the item merged with `lock_pending`, which resume retries.
    """
    try:
        outcome = deliver(ctx, status, item, result, spec)
    except Exception as error:
        if entry.get("lock_pending"):
            entry.update(state="merged", reason=f"on the project branch; its tests lock update is pending: {error}; "
                         "resume retries it")
        else:
            entry.update(state="parked", reason=f"result.json says merged but it was not delivered: {error}")
        end_item(ctx, status, item, entry, spec)
        raise
    if outcome:
        entry["state"], entry["reason"] = outcome[0], f"result.json says merged but {outcome[1]}" \
            if outcome[0] == "failed" else outcome[1]
        if layout2(ctx) and outcome == ("parked", MOVED):
            entry["moved"] = True  # the driver found the project branch ahead: the next run is a catch-up
            entry["attempts"] = max(entry["attempts"] - 1, 0)  # that session had a result: no ending without one
    else:
        entry["state"] = "merged"


def reconcile_delivery(ctx, status):
    """Settle an item whose delivery was cut off: merged with its lock pending if the branch holds it, else redo it."""
    for item, entry in status["items"].items():
        commit = entry.pop("delivering", None)
        if not commit:
            continue
        if is_ancestor(ctx["production"], commit, project_tip(ctx, status)):
            status["delivered_tip"] = commit  # a tip past it was moved by someone else: the loop's check says so
            entry.update(state="merged", lock_pending=True, reason="on the project branch; its tests lock update is "
                         "pending: the driver stopped while delivering; resume retries it")
            name = entry.get("spec")
            spec = spec_dir(ctx, name) if name else None
            if spec and os.path.isdir(spec):
                end_item(ctx, status, item, entry, spec)
                continue
            record_end(ctx, status, item, "merged")
            settle(status, ctx["backlog"])
        save(ctx, status)


def retry_locks(ctx, status):
    """Add the tests lock entries of each item that reached the project branch but could not be added; idempotent."""
    pending = [(item, entry) for item, entry in status["items"].items() if entry.get("lock_pending")]
    for item, entry in pending:
        if not entry.get("spec"):
            raise Refused(f"the item {item} is on the project branch with its tests lock update pending, but no spec "
                          "folder is recorded for it")
        spec = spec_dir(ctx, entry["spec"])
        if not os.path.isdir(spec):
            raise Refused(f"the item {item} is on the project branch but its spec folder {entry['spec']} is "
                          "missing, so its tests lock update cannot be retried: restore the folder from the specs "
                          f"repo, or, if the item locked no tests, delete `lock_pending` from items.{item} in "
                          "status.json, run `accept`, then `resume`")
        add_to_project_lock(ctx, spec, entry["spec"], entry.get("spec_lock"))  # none recorded before this field
        entry.pop("lock_pending")
        entry.pop("spec_lock", None)
        entry["reason"] = None
        print(f"{item}: the project tests lock update that was pending is done")
    if pending:
        save(ctx, status)
        publish(ctx, "tests lock updates done")


def ended_now():
    """Return the time in UTC to the microsecond, so endings sort as text in the order they happened."""
    return loop_paths.utc_now(fraction=True)


def record_end(ctx, status, item, state):
    """Count an item that ended, for the Stop after rule.

    Layout 1 keeps a counter. Layout 2 appends {feature, state, ended_at} to status["ended"] and derives the streak
    from the list: the trailing run of failed or parked endings, in time order. A counter two processes each change
    loses an ending (the last write wins); a list the processes both add to, merged by project_sync, does not.
    """
    if not layout2(ctx):
        status["streak"] = 0 if state == "merged" else status["streak"] + 1
        return
    if (status["items"].get(item) or {}).get("moved"):
        return  # a branch that moved is ordinary work, not a failure: it counts in no streak (and ends nothing)
    status.setdefault("ended", []).append({"feature": item, "state": state, "ended_at": ended_now()})
    status["ended"].sort(key=project_trust.ended_key)  # the list is kept in the order the endings happened
    status["streak"] = project_trust.derived_streak(status["ended"])


def end_item(ctx, status, item, entry, spec):
    """Record an item's spec and runs, count the streak, settle the items after it, save and publish."""
    entry["spec"] = os.path.basename(spec) if spec else None
    entry["agent_runs"] = agent_runs(spec)
    record_end(ctx, status, item, entry["state"])
    settle(status, ctx["backlog"])
    save(ctx, status)
    if spec and entry.get("guard_scan"):
        project_guard.write_summary(spec, entry["guard_scan"])
    result = os.path.join(spec, "result.json") if spec else None
    extra = [path for path in (result, project_guard.summary_path(spec, entry)) if path and os.path.isfile(path)]
    publish(ctx, f"{item} {entry['state']}", extra)
    print(f"{item}: {entry['state']}" + (f" ({entry['reason']})" if entry["reason"] else ""))


def progressed(ctx, spec):
    """Say whether a reserved spec folder holds any work: an agent run, a spec file, or an item branch.

    In layout 2 the folder is the approved input, so an approved spec.md is no sign of work: only the files a run
    writes (plan, verify, tests lock) are.
    """
    names = PROGRESS if not layout2(ctx) else tuple(name for name in PROGRESS if name != "spec.md")
    if agent_runs(spec) > 0 or any(os.path.exists(os.path.join(spec, name)) for name in names):
        return True
    name, repo = os.path.basename(spec), ctx["production"]
    code, output = run_git(repo, "fetch", "--quiet", "origin")
    if code != 0:
        raise Refused(f"cannot fetch origin to look for the item branch loop/{name}: {output}")
    return any(run_git(repo, "rev-parse", "--verify", "--quiet", ref.format(name))[0] == 0
               for ref in ("refs/heads/loop/{}", "refs/remotes/origin/loop/{}"))


def own_result(ctx, entry, spec, item):
    """Return the item's result.json, in layout 2 only once a session of this driver has run for it.

    A result.json already in a feature folder before the driver's first session was not made by that session.
    """
    if layout2(ctx) and not (entry.get("attempts") or entry.get("session_ids")):  # no session has run for it yet
        return None
    return result_of(spec, item, layout2(ctx))


def drive_item(ctx, status, item, prompt):
    """Run sessions for one item until it has a result or has ended twice without one; set its state.

    The item stays `running` until deliver() returns None; only then is it `merged`. When deliver() raises, the item
    is parked with the reason, the items after it are blocked by settle(), and the error goes on to stop the driver.
    The item's time limit covers all its sessions (`elapsed`), and a session is counted in `attempts` when it
    starts, so neither resets when the driver restarts.
    """
    entry, spec = open_item(ctx, status, item)
    while not own_result(ctx, entry, spec, item):
        why, spec = attempt_check(ctx, entry, spec)
        if why:
            entry.update(state="failed", reason=why)
            break
        check_item(ctx, status, item, entry)  # the agent does not check at step 0
        catching = layout2(ctx) and entry.pop("catch_up", None)  # marks the prompt only; the count is below
        entry["attempts"] += 1
        save(ctx, status)
        print(f"{item}: starting a " + ("catch-up " if catching else "") + f"session (attempt {entry['attempts']})")
        run_session(ctx, status, prompt, entry)
        spec = spec_for(ctx, item, entry["floor"])
        record_item_lock(ctx, spec)  # the first hash of each locked test, kept outside the specs repo
        stalled = entry.pop("stalled", None)
        if stalled:
            entry.update(state="failed", reason=f"stalled: no progress for {stalled} minutes; raise `Stall after:` in "
                         "preflight.md if this project's commands or replies run longer")
            break
        save(ctx, status)
    else:
        with synced(ctx, status):  # steps: deliveries one at a time, each on the status as it is now
            judge_result(ctx, status, item, entry, spec)
            end_item(ctx, status, item, entry, spec)
        return
    with synced(ctx, status):
        end_item(ctx, status, item, entry, spec)


def open_item(ctx, status, item):
    """Mark an item running, its spec floor and base recorded once, and save; return (its entry, its spec folder)."""
    entry = status["items"][item]
    entry["state"] = "running"
    if layout2(ctx):
        mark_feature(ctx, status, item, entry)
    if entry.get("floor") is None:
        entry["floor"] = highest_spec(ctx)
    if entry.get("base") is None:
        entry["base"] = project_tip(ctx, status)
    save(ctx, status)
    return entry, spec_for(ctx, item, entry["floor"])


def registered_repair(status, item):
    """Say whether the item is the repair item the driver registered (status["repair"]), not a name that looks so."""
    return (status.get("repair") or {}).get("item") == item


def mark_feature(ctx, status, item, entry):
    """At a feature's first run: judge its approval, name its folder in the entry, and note whether the run writes spec.

    A feature approved with a spec.md runs on that file as approved. One approved without it lets the run's own
    spec stage write spec.md (own_spec): that one unlisted file is tolerated by check_feature, and nothing else is.
    """
    entry["spec"] = item
    if registered_repair(status, item) or entry.get("own_spec") is not None:
        return
    if os.path.exists(os.path.join(spec_dir(ctx, item), "result.json")):  # nothing the driver did not ask for counts
        raise Stopped(f"the feature {item} holds a result.json before the driver's first session for it: a stale, "
                      "moved or foreign result is never counted", "a person to look at the folder and remove it")
    check_feature(ctx, status, item, entry)
    record = read_json(os.path.join(spec_dir(ctx, item), loop_paths.APPROVAL_FILE)) or {}
    entry["own_spec"] = "spec.md" not in (record.get("files") or {})


def attempt_check(ctx, entry, spec):
    """Return (why the item fails before another session, else None; its spec folder, None when that one is dead)."""
    if entry["attempts"] >= 2:
        return "ended twice without a result", spec
    if entry.get("elapsed") and entry["elapsed"] >= ctx["cfg"]["hours"] * 3600:
        return f"the item's time limit of {ctx['cfg']['hours']:g} hours is used up", spec
    if entry["attempts"] and spec and not layout2(ctx) and not progressed(ctx, spec):
        entry["floor"], spec = highest_spec(ctx), None  # the next session reserves its own folder; this one is dead
    return None, spec


def check_item(ctx, status, item, entry):
    """Check the project's approval, and in layout 2 the feature's own too, before a session or a delivery."""
    check_project(ctx, status["approval"])
    if layout2(ctx) and not registered_repair(status, item):
        check_feature(ctx, status, item, entry)


def judge_result(ctx, status, item, entry, spec):
    """Set the item's state from its result.json; a merged claim is checked and delivered (deliver_item)."""
    result = result_of(spec, item, layout2(ctx))
    entry.pop("moved", None)  # set only by the driver's own delivery below, never from the session's text
    entry.update(commit=result.get("commit"), reason=result.get("reason"), state="running")
    if any(key in result for key in OLD_KEYS):
        entry.update(state="failed", reason="result.json uses the old contract (pr, verified_commit); "
                                            "it now carries commit")
    elif result["state"] != "merged":
        entry["state"] = result["state"]
    else:
        check_item(ctx, status, item, entry)  # the approval as the session left it, before anything is delivered
        deliver_item(ctx, status, item, entry, result, spec)


def unpark_accepts(ctx, item, entry):
    """Say whether `unpark` is for this park: a tests-lock park, a spec folder, a full commit, an approved lock."""
    if ctx.pop("lock_park", None) != item:
        return False
    spec = spec_dir(ctx, entry["spec"]) if entry.get("spec") else ""
    if not (os.path.isdir(spec) and FULL.match(str(entry.get("commit") or "").lower())):
        return False
    try:
        project_unpark.approved_lock(spec, item)
    except ValueError:
        return False
    return True


def stop_at_park(ctx, status, item):
    """Raise Stopped when the item just ended parked, whatever `Stop after` says; a failed item goes on (the streak).

    The project branch then stays where the park left it, so after unpark and resume the item's checks see the same
    tip and the later items run after it.
    """
    entry = status["items"][item]
    if entry["state"] != "parked":
        ctx.pop("lock_park", None)
        return
    needs = "a person to read the reason"
    if unpark_accepts(ctx, item, entry):
        needs += (f"; once its change is approved, a person runs project_run.py unpark {item_words(ctx, item)} "
                  f"{WHERE}, then project_run.py resume {WHERE}")
    reason = f"{item} is parked: {entry.get('reason') or 'its result.json gives no reason'}"
    if status["streak"] >= ctx["cfg"]["stop_after"]:  # the Stop after run is reached too: the record says both
        reason += f"; {status['streak']} items in a row are failed or parked"
    raise Stopped(reason, needs)


def split_state(status):
    """Return open, closed (finish wrote the record for a head) or shipped (its final pull request merged)."""
    return "shipped" if status.get("shipped") else "closed" if status.get("closed") else "open"


def refuse_closed(status, doing):
    """Raise Refused while a layout-2 split is closed or shipped: no run, delivery or new feature moves its branch.

    A record and a pull request describe the head finish wrote them for, so nothing may move it until a person
    reopens the split. A shipped split is over: its final pull request merged.
    """
    state = split_state(status)
    if state == "open":
        return
    head = (status.get("closed") or {}).get("head")
    if state == "shipped":
        raise Refused(f"the split is shipped, so {doing} is refused: its final pull request merged")
    raise Refused(f"the split is closed at {str(head)[:12]}, so {doing} is refused: a person runs `reopen` to start "
                  "work on it again (its final record describes that head)")


def next_repair(status):
    """Return the next repair item's id: R001 in layout 1, repair-1 in layout 2 (a name no feature may take)."""
    if status.get("ended") is not None:
        return f"repair-{sum(1 for name in status['items'] if name.startswith('repair-')) + 1}"
    return f"R{sum(1 for name in status['items'] if name.startswith('R')) + 1:03d}"


def leave_on_project_branch(ctx, status, tip):
    """Check the project branch out in the production clone, so a record is committed where the gate allows it."""
    repo, branch = ctx["production"], status["branch"]
    if run_git(repo, "rev-parse", "--abbrev-ref", "HEAD")[1] == branch and run_git(repo, "rev-parse", "HEAD")[1] == tip:
        return
    local = run_git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
    if local[0] == 0 and not is_ancestor(repo, local[1], tip):
        print(f"warning: the local {branch} is not behind the project branch head; the clone is left where it is",
              file=sys.stderr)
        return
    code, output = run_git(repo, "checkout", "--quiet", "-B", branch, tip)
    if code != 0:
        print(f"warning: the production clone could not be left on {branch}: {output}", file=sys.stderr)


def finish(ctx, status, checked=False):
    """Leave the clone on the project branch, prepare the final record and print the next steps; open nothing.

    The driver commits the draft record to the specs repo (publish below); the judge commits the judged one.

    Return 0 when the project is complete and the record stands, 1 otherwise (the reason is in the status).
    """
    check_plugin(status, ctx)  # the record is built and judged by the plugin's scripts
    status["incomplete"] = any(item["state"] != "merged" for item in status["items"].values())
    tip = project_tip(ctx, status)
    note_tip(status, tip)
    for name, item in status["items"].items():
        if item["state"] == "merged" and not (FULL.match(str(item.get("commit"))) and is_ancestor(
                ctx["production"], item["commit"], tip)):
            raise Refused(f"status.json says {name} is merged, but git does not have its commit on {status['branch']}")
    leave_on_project_branch(ctx, status, tip)
    tested = ctx.get("suite_tip") in (None, tip)  # a green run of the loop on an earlier tip is run again
    failing = None if checked and tested else suite_state(ctx, status, tip)
    record = os.path.join(check_folder(ctx), project_verify.RECORD)
    commands = [(command, f"exit 0 on {tip[:12]}") for command in suite_of(ctx, status)]
    if failing is None and commands and not record_stands(ctx, status):
        try:
            write_atomic(record, project_verify.build(check_folder(ctx), ctx["production"], commands))
        except project_verify.CannotCheck as error:
            raise Refused(f"the final record could not be built: {error}")
    if layout2(ctx) and failing is None and commands:  # the record stands for this head: nothing may move it now
        close_split(status, tip)
    if failing:
        status["stopped"] = {"reason": f"the project branch is red ({failing})", "needs": "a person to fix it"}
    elif not commands:
        status["incomplete"] = True
        status["stopped"] = {"reason": "the project is not green: every test command is deferred until an item "
                                       "merges, and none was run", "needs": "a person to run the tests before "
                                                                            "opening the pull request"}
    elif status["incomplete"]:
        status["stopped"] = {"reason": "the project is incomplete: items are failed, parked or blocked",
                             "needs": "a person to read the status and the record before opening the pull request"}
    status["verify_checkouts_left"] = verify_sweep.run(ctx)
    save(ctx, status)
    publish(ctx, "final record", (record,) if failing is None and commands else ())
    print(f"finish: exit {1 if status['stopped'] else 0}; the record is {record}; "
          "the project-lead skill's finish-report sub-agent tells the person what is next")
    return 1 if status["stopped"] else 0


def close_split(status, head):
    """Record that finish wrote the final record for this head: the split is closed at it until a person reopens it.

    Closing the same head again keeps the first time, so a finish run twice leaves one mark.
    """
    if (status.get("closed") or {}).get("head") != head:
        status["closed"] = {"head": head, "at": now()}


def reopen_split(ctx, status):
    """Reverse finish: clear the close so runs may start again, and keep the head the record was written for.

    Only a closed split reopens, a shipped one never does. The record stays on disk as the history of that head; it
    describes a head the branch is about to leave, so the final pull request is refused until finish writes a new one.
    """
    if status.get("shipped"):
        raise Refused("the split is shipped: its final pull request merged, and a shipped split is never reopened")
    if not status.get("closed"):
        raise Refused("the split is open: there is no finish to reverse")
    status.setdefault("reopened", []).append({**status["closed"], "reopened_at": now()})
    status.pop("closed")


def ship_split(status):
    """Record that the split's final pull request merged: it takes no feature and no run from now on.

    Only a closed split ships (open to closed to shipped); the person says the pull request merged, the driver asks
    GitHub nothing.
    """
    if status.get("shipped"):
        raise Refused("the split is shipped already")
    if not status.get("closed"):
        raise Refused("the split is open: run finish first, open the final pull request, then ship once it merged")
    status["shipped"] = {"head": status["closed"]["head"], "at": now()}


def record_stands(ctx, status):
    """Say whether the record on disk is current for the branch head, so a filled-in one is never overwritten."""
    try:
        return os.path.exists(os.path.join(check_folder(ctx), project_verify.RECORD)) and not project_verify.findings(
            check_folder(ctx), ctx["production"], saved=False, stubs=False)
    except project_verify.CannotCheck:
        return False


def loop(ctx, status, backlog, preflight=False):
    """Run the loop once per item until the project is done or a stop condition holds; return the exit code.

    The preflight (a whole-suite run and an agent session) runs once, before the first item when asked.
    """
    while True:
        status["stopped"] = None
        try:
            stop_requested(ctx, status)
            item, prompt = next_item(ctx, status, backlog, preflight)
            preflight = False
            if item is None:
                return finish(ctx, status, checked=prompt)
            drive_item(ctx, status, item, prompt)
            stop_at_park(ctx, status, item)
        except Stopped as stop:
            status["stopped"] = stop_entry(stop)
            save(ctx, status, force=True)
            stop = Stopped(status["stopped"]["reason"], status["stopped"]["needs"])
            publish(ctx, f"stopped, {stop.reason}")
            print(f"stopped: {stop.reason}; needed: {stop.needs}")
            return 1
        except Refused as error:
            status["stopped"] = {"reason": str(error), "needs": "a person to fix what stopped the driver"}
            save(ctx, status, force=True)
            raise


PERSON = "person"  # in a stop request: a person left it, from their own terminal
PERSON_STOP = "person_stop"  # in status.json: a person stopped the project; no later stop or resume removes it


def stop_requested(ctx, status):
    """Raise the stop a stop request asks for, and remove the request.

    A person's request is recorded as a fact of its own (status[PERSON_STOP]), apart from the latest stop's reason:
    whatever stops or parks the project afterwards, it stays until that person lifts it.
    """
    if not os.path.exists(ctx["stop_file"]):
        return
    person = PERSON in (read(ctx["stop_file"]) or "").split()
    with contextlib.suppress(OSError):
        os.remove(ctx["stop_file"])
    if person:
        status[PERSON_STOP] = {"at": now()}
    raise Stopped("a stop request was left by a person" if person else "a stop request was left",
                  f"the person to run project_run.py resume --lift-stop {WHERE} in their own terminal, or to allow it "
                  "at the app's "
                  "permission prompt; then resume" if person else "a person to resume")


def stop_entry(stop):
    """Return what status.json records for a stop: its reason and what is needed."""
    return {"reason": stop.reason, "needs": stop.needs}


def person_stop(ctx, status, doing):
    """Refuse to go past a stop a person made, in a step or in an agent's shell: the person lifts it.

    In a person's own terminal the driver goes on, and the person who runs it has lifted the stop by doing so.
    """
    if not status.get(PERSON_STOP):
        return
    if ctx.get("sync") or check_backlog.agent_signal():
        raise Refused(f"a person stopped the project, so a person lifts the stop before {doing}: the person runs "
                      f"project_run.py resume --lift-stop {WHERE} in their own terminal, or allows it at the app's "
                      "permission prompt")
    status.pop(PERSON_STOP)


def refuse_amending(status):
    """Raise Refused while an amendment is open: no item starts and no resume goes on until a person re-pins."""
    if isinstance(status.get("amending"), dict):
        raise Refused("an amendment is open: finish it, approve, then `project_run.py resume --approval <hash>`")


def next_item(ctx, status, backlog, preflight=False):
    """Make every check the driver makes before it starts an item; return (item, its session prompt).

    A red project branch registers a repair item and returns it. With nothing left to start it returns (None,
    whether the suite just ran green on the tip), status saved: finish comes next. A stop condition raises Stopped.
    """
    refuse_closed(status, "starting an item")
    refuse_amending(status)
    check_project(ctx, status["approval"])
    reconcile_delivery(ctx, status)
    retry_locks(ctx, status)
    try:
        budget_stop(ctx, status)  # before the preflight: its probe is a paid session
    except Stopped:
        settle(status, backlog)
        repair = status.get("repair")
        if not (repair and status["items"][repair["item"]]["state"] == "running") and not any(
                status["items"][item["id"]]["state"] in ("running", "ready") for item in backlog):
            save(ctx, status)
            return None, False  # nothing is left to start: the spent budget still gets its record
        raise
    if preflight:
        run_preflight(ctx, status=status)
        save(ctx, status)
    if status["streak"] >= ctx["cfg"]["stop_after"]:
        raise Stopped(f"{status['streak']} items in a row are failed or parked", "a person to read the reasons")
    repair = status.get("repair")
    if repair and status["items"][repair["item"]]["state"] == "running":
        return repair["item"], repair["prompt"]
    name = check_tip(ctx, status)
    if name:
        return name, status["repair"]["prompt"]
    settle(status, backlog)
    ready = next((item for item in backlog if status["items"][item["id"]]["state"] in ("running", "ready")), None)
    if ready is None:
        save(ctx, status)
        return None, True
    return ready["id"], item_prompt(status, ready["id"])


def item_prompt(status, item):
    """Return the fixed prompt an item's session is started with: a repair item's own, else the backlog item's."""
    repair = status.get("repair") or {}
    if repair.get("item") == item:
        return repair["prompt"]
    if status.get("ended") is not None:  # layout 2: the feature is named, never numbered
        catch = " --catch-up" if (status["items"].get(item) or {}).get("catch_up") else ""
        return f"/engineering-loop:run --feature {item} --base {status['branch']} --no-questions{catch}"
    return f"/engineering-loop:run --item {item} --base {status['branch']} --no-questions"


def check_tip(ctx, status):
    """Run the approved suite on the project branch tip; return the repair item it registers when red, else None.

    A green tip clears the repair; a red one after a repair run stops: one repair run per failure.
    """
    repair = status.get("repair")
    check_orphans(status)
    tip = project_tip(ctx, status)
    note_tip(status, tip)
    check_plugin(status, ctx)
    failing = suite_state(ctx, status, tip)
    if failing is None:
        ctx["tip_checked"] = tip  # the commit the suite ran on (or every command was deferred on), not a later one
        status["repair"] = None  # one repair run per failure: any green clears it, only back-to-back reds stop
        return None
    if repair:
        raise Stopped(f"the project branch is red ({failing}) after a repair run", "a person to fix the project branch")
    name = next_repair(status)
    status["items"][name] = new_item()
    status["repair"] = {"item": name, "prompt": (
        f'/engineering-loop:run "Repair the red project branch: `{failing}` fails" {item_words(ctx, name)} '
        f"--base {status['branch']} --no-questions")}
    return name


def prepare(args):
    """Return the context, with the backlog read, for start and resume."""
    ctx = context(args)
    if layout2(ctx):
        backlog = parse_features(ctx["project_dir"])
        if not backlog:
            raise Refused(f"the split {ctx['split']} has no approved feature to run (a feature is approved with "
                          "check_backlog.py approve, and one marked dropped never runs)")
        for item in backlog:  # one name, one folder over every split: a duplicate refuses the whole run, none is picked
            try:
                loop_paths.feature_dir(ctx, item["id"])
            except loop_paths.NotSet as error:
                raise Refused(str(error))
    else:
        backlog = parse_backlog(read(os.path.join(ctx["project_dir"], "backlog.md")) or "")
        if not backlog:
            raise Refused("backlog.md has no items")
    ctx["backlog"] = backlog
    return ctx, backlog


def publish_branch(ctx, status):
    """Create the project branch at its recorded start commit and push it; idempotent, so resume retries it."""
    base = status.get("publish_base")
    if not base:
        return
    repo, branch = ctx["production"], status["branch"]
    local = run_git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
    if local[0] != 0:
        code, output = run_git(repo, "branch", branch, base)
        if code != 0:
            raise Refused(f"git branch failed: {output}; resume retries it")
    elif local[1] != base:
        raise Refused(f"the local branch {branch} is at {local[1][:12]}, not at the start commit {base[:12]} this "
                      "project recorded; a person must check it (the driver never deletes a branch)")
    if run_git(repo, "remote", "get-url", "origin")[0] == 0:
        code, output = run_git(repo, "push", "origin", f"{branch}:refs/heads/{branch}")
        if code != 0:
            raise Refused(f"git push of {branch} failed: {output}; fix what refused it, then run resume to retry")
    status.pop("publish_base")
    save(ctx, status)


def start(args):
    """Create the project branch and a first status, then run the loop."""
    ctx, backlog = prepare(args)
    take_lock(ctx)
    try:
        return loop(ctx, open_project(ctx, backlog), backlog)
    finally:
        drop_lock(ctx)


def plugin_files_now():
    """Return {path: sha256} of the plugin's files as they are; raise Refused when one cannot be read."""
    try:
        return project_trust.plugin_hashes()
    except OSError as error:
        raise Refused(f"the plugin's files cannot be read to pin them: {error}")


def refuse_without_agent(ctx):
    """Raise Refused when the program that starts an item session is not on the path (preflight only says skipped)."""
    override = ctx["agent_command"]
    program = split_command(override)[0] if override else headless_entry(ctx["agent"])["command"][0]
    if shutil.which(program) is None:
        raise Refused(f"no agent tool on the path: {program} was not found, so no item session could start; install "
                      "it, or name the command with --agent-command")


def open_project(ctx, backlog):
    """Pin the plugin, check the approval, run the preflight, create and publish the project branch; return status.

    The caller holds the driver lock. A stop condition here refuses: no project starts on a failing check.
    """
    ctx["plugin_files"] = plugin_files_now()  # kept in the record: accept names what changed since
    pinned = ctx["plugin_sha256"] = project_trust.plugin_digest(hashes=ctx["plugin_files"])  # before the probe
    if os.path.exists(ctx["status"]):
        raise Refused("a status file exists: use resume, not start (resume also retries a project branch "
                      "that was created but not yet pushed)")
    refuse_without_agent(ctx)
    with contextlib.suppress(OSError, KeyError):
        os.remove(ctx["state"])  # a record left by an earlier project of this name does not judge the new one
    record_lock(ctx)  # before the preflight's probe session: from here on, only the driver writes the lock
    try:
        approval = check_project(ctx, None)
        run_preflight(ctx)  # its probe is counted below, once the status exists, or by the next start
    except Stopped as stop:
        raise Refused(f"{stop.reason}; {stop.needs}")
    branch, repo, default = ctx["cfg"]["branch"], ctx["production"], ctx["cfg"]["default"]
    run_git(repo, "fetch", "--quiet", "origin")
    if run_git(repo, "rev-parse", "--verify", "--quiet", branch)[0] == 0 or run_git(
            repo, "rev-parse", "--verify", "--quiet", f"origin/{branch}")[0] == 0:
        raise Refused(f"the branch {branch} already exists")
    base = f"origin/{default}" if run_git(repo, "rev-parse", "--verify", "--quiet", f"origin/{default}")[0] == 0 \
        else default
    code, start_base = run_git(repo, "rev-parse", "--verify", "--quiet", base)
    if code != 0:
        raise Refused(f"cannot find the default branch {default}")
    status = {"project": ctx["project"], "branch": branch, "approval": approval,
              "items": {item["id"]: new_item() for item in backlog},
              "totals": {"agent_runs": 0, "tokens": None, "cache_read_tokens": 0, "sessions": 0,
                         "sessions_measured": 0, "sessions_costed": 0, "usd": 0.0,
                         "started_at": now()}, "stopped": None, "streak": 0, "repair": None, "session": None,
              "incomplete": False, "final_pr": None, "publish_base": start_base,
              "delivered_tip": start_base, "plugin_sha256": pinned,
              **({"ended": [], "approvals": first_approval(ctx, approval)} if layout2(ctx) else {})}
    count_probes(ctx, status)
    save(ctx, status)  # before the push: a refused first publication is retried by resume, never stranded
    publish_branch(ctx, status)
    publish(ctx, "started")
    return status


def first_approval(ctx, approval):
    """Return a split's approval chain at start: one entry, the approval the run begins under."""
    record = read_json(os.path.join(ctx["project_dir"], "approval.json")) or {}
    return [{"n": 1, "hash": approval, "by": record.get("approved_by"), "at": record.get("approved_at"),
             "amendment": None}]


def resume(args):
    """Run the loop from the saved status; with --lift-stop only lift a person's stop, with --approval re-pin it."""
    if getattr(args, "lift_stop", False) and getattr(args, "approval", None):
        raise Refused("--lift-stop and --approval are two person's steps: run them one at a time")
    if getattr(args, "lift_stop", False):
        return lift_stop(args)
    if getattr(args, "approval", None):
        return re_pin(args)
    ctx, backlog = prepare(args)
    take_lock(ctx)
    try:
        return loop(ctx, reopen_project(ctx, backlog), backlog, preflight=True)
    finally:
        drop_lock(ctx)


def reopen_project(ctx, backlog, one_session=True):
    """Load the saved status through every check resume makes before the loop runs again; return it.

    The caller holds the driver lock. Without one_session a live item session does not refuse: project_step runs
    items beside each other and checks each item's own run instead.
    """
    status = load_status(ctx)
    check_plugin(status, ctx)  # before anything of the plugin runs again
    refuse_amending(status)
    record_lock(ctx, only_if_unrecorded=True)  # a record from before the lock was recorded at start
    session = status.get("session") or {}
    if one_session and project_trust.same_process(session.get("pid"), session.get("start"), alive):
        raise Refused(f"a session (process {session['pid']}) from the earlier driver is still running; if that "
                      "process is not a session of this project (the id was reused), set \"session\" in "
                      f"status.json to null, run project_run.py accept {WHERE}, then resume")
    person_stop(ctx, status, "resume" if one_session else "this step")  # each step, the driver's resume
    if one_session:
        refuse_live(ctx, status, "resume")  # project_step's runs beside each other: every one of them, not one slot
        status["session"] = None
    unknown = [item["id"] for item in backlog if item["id"] not in status["items"]]
    if unknown and layout2(ctx):  # a feature approved after the split started: it gets its own entry, never a guess
        refuse_closed(status, f"adding {', '.join(unknown)}")
        for name in unknown:
            status["items"][name] = new_item()
        save(ctx, status)
    elif unknown:
        raise Refused(f"the backlog has items the status does not know: {', '.join(unknown)}")
    for entry in status["items"].values():
        entry.setdefault("attempts", 0)
        entry.setdefault("elapsed", 0.0)
        entry.setdefault("floor", None)
        entry.setdefault("base", None)
    status["totals"].setdefault("cache_read_tokens", 0)
    status["totals"].setdefault("sessions_costed", 0)
    status["totals"].setdefault("usd", 0.0)
    publish_branch(ctx, status)
    restored, notes = project_guard.restore_summaries(ctx["folder"], ctx["specs"], status)
    for note in notes:
        print(note)
    if restored:
        print(f"resume: rewrote the guard scan block of {len(restored)} run summary(ies) from status.json")
        publish(ctx, "guard scan run summaries restored", restored)
    return status


def show(args):
    """Print the status as status.md would show it."""
    ctx = context(args)
    print(render(load_status(ctx, guard=False)), end="")
    return 0


def person_check(word, args):
    """Refuse a person's step in an agent's shell unless the person allowed this command line at the app's permission
    prompt (person_step); in a person's own terminal it runs as it always has."""
    signal = check_backlog.agent_signal()
    if signal:
        why = person_step.use_grant("project_run.py", getattr(args, "words", None) or [word])
        if why:
            raise Refused(person_step.refusal(word, signal, why))


def accept(args):
    """Record the hashes of the status files and the project tests lock as they are now: accepting a hand edit.

    It is a person's step: refused in an agent's shell without the person's Allow at the app's prompt, while a live
    driver holds the lock, and on a status.json that is not a JSON object. With no plugin pin it pins the plugin files
    on disk now, which trusts them.
    """
    person_check("accept", args)
    ctx = context(args)
    if not os.path.exists(ctx["status"]):
        raise Refused(f"no status file at {ctx['status']}; nothing to accept")
    take_lock(ctx)
    try:
        status = read_json(ctx["status"])
        if not isinstance(status, dict):
            raise Refused(f"{ctx['status']} is not a JSON object; correct it by hand, then accept")
        if not status.get("plugin_sha256"):  # a person's decision to trust the plugin files on disk now
            now = ctx["plugin_files"] = plugin_files_now()
            before = (read_json(ctx["state"]) or {}).get("plugin_files") if ctx.get("state") else None
            status["plugin_sha256"] = project_trust.plugin_digest(hashes=now)
            write_atomic(ctx["status"], json.dumps(status, indent=2) + "\n")
            print(f"pinned the plugin files as they are on disk now ({status['plugin_sha256'][:12]}): you trust them")
            if isinstance(before, dict):
                changed = project_trust.plugin_changes(before, now)
                print(f"changed since the last pin: {', '.join(changed) or 'nothing'}")
            else:
                print("no earlier pin's files are recorded, so what changed cannot be shown")
        names = changed_state(ctx)
        files = {name: [sha256(path)] for name, path in tracked(ctx) if os.path.exists(path) or name == LOCK_NAME}
        record_state(ctx, files, replace=True,  # an absent lock is recorded as absent
                     anchor=project_trust.anchor_of(status))
        mark_lock_update(ctx, None)
    finally:
        drop_lock(ctx)
    print(f"accepted: {', '.join(names)} changed since the driver wrote it" if names
          else "nothing changed since the driver wrote the status files; recorded them as they are")
    print(f"next: project_run.py resume {WHERE}")
    return 0


def named_item(ctx, args):
    """Return the item a person's command names: --feature in layout 2, --item in layout 1; the other one refuses."""
    feature, item = getattr(args, "feature", None), getattr(args, "item", None)
    if layout2(ctx):
        if item or not feature:
            raise Refused("this project is laid out in splits: name the feature with --feature (and the split with "
                          "--split); --item is for layout 1")
        return feature
    if feature or not item:
        raise Refused("this project is not laid out in splits: name the item with --item (--feature is for layout 2)")
    return item


def unpark(args):
    """Accept, as a person, a parked item's approved tests lock, so resume delivers the item; every check runs again.

    It is a person's step, as accept is: refused in an agent's shell without the person's Allow at the app's prompt,
    and while a live driver holds the lock. The acceptance is the item's tests_accepted (the committed lock's
    sha256), saved through the driver so its hash record holds it; it holds only while the lock and the item's commit
    are unchanged.
    """
    person_check("unpark", args)
    ctx = context(args)
    item = named_item(ctx, args)
    take_lock(ctx)
    try:
        status = load_status(ctx)
        entry = status["items"].get(item)
        if not isinstance(entry, dict) or entry.get("state") != "parked":
            raise Refused(f"{item} is not a parked item of this project ({(entry or {}).get('state')})")
        spec = spec_dir(ctx, entry["spec"]) if entry.get("spec") else ""
        commit = str(entry.get("commit") or "").lower()
        if not (os.path.isdir(spec) and FULL.match(commit)):
            raise Refused(f"{item} has no spec folder or full commit recorded, so there is nothing to deliver")
        print(f"{item} was parked: {entry.get('reason')}")
        try:
            digest, approved = project_unpark.approved_lock(spec, item)
        except ValueError as error:
            raise Refused(str(error))
        for one in approved:
            print(f"- {one['file']}: {one['from'][:12]} -> {one['to'][:12]}, approved by {one['approved_by']}: "
                  f"{one['reason']}")
        entry.update(tests_accepted=digest, state="running", reason=None)  # the acceptance tests_lock_park reads
        save(ctx, status)
        publish(ctx, f"{item} unparked by a person")
    finally:
        drop_lock(ctx)
    print(f"accepted {item}'s tests lock (sha256 {digest[:12]}) for commit {commit[:12]}")
    print(f"next: project_run.py resume {WHERE}; the item's checks all run again "
          "before it is delivered")
    return 0


def change_split(args, word, change, note):
    """Run a person's step that changes the state of a layout-2 split (reopen, ship): lock, check, change, save."""
    person_check(word, args)
    ctx = context(args)
    if not layout2(ctx):
        raise Refused(f"{word} is for a split of a layout-2 specs folder; this project is not laid out in splits")
    take_lock(ctx)
    try:
        status = load_status(ctx)
        refuse_live(ctx, status, word)
        change(ctx, status)
        save(ctx, status)
        publish(ctx, f"{note}")
    finally:
        drop_lock(ctx)
    print(f"{word}: the split {ctx['split']} is now {split_state(status)}")
    return 0


def reopen(args):
    """Reverse a finish, as a person: the split takes runs again, and the next finish writes a new record."""
    return change_split(args, "reopen", lambda ctx, status: reopen_split(ctx, status), "split reopened by a person")


def ship(args):
    """Record, as a person, that the split's final pull request merged: the split takes no feature or run again."""
    return change_split(args, "ship", lambda ctx, status: ship_split(status), "split shipped, its pull request merged")


def lift_stop(args):
    """Lift, as a person, a stop a person made, so resume carries on; it runs no item and starts no session.

    It is a person's step, as unpark is: refused in an agent's shell without the person's Allow at the app's prompt,
    and while a live driver holds the lock. Only the person's stop is removed: what else stopped the project stays
    on record for the next resume.
    """
    person_check("resume", args)
    ctx = context(args)
    take_lock(ctx)
    try:
        status = load_status(ctx)
        if not status.get(PERSON_STOP):
            print("no stop made by a person is on record; nothing to lift")
            return 0
        made = status.pop(PERSON_STOP)
        if "by a person" in str((status.get("stopped") or {}).get("reason")):
            status["stopped"]["needs"] = "the stop was lifted by a person: resume"
        save(ctx, status)
        publish(ctx, "a person lifted their stop")
    finally:
        drop_lock(ctx)
    print(f"lifted: the stop a person made at {made.get('at') if isinstance(made, dict) else made}")
    print(f"next: project_step.py resume (the lead session), or project_run.py resume {WHERE} (the driver)")
    return 0


def read_exact(path):
    """Return a file's text with its line endings as they are (CRLF stays CRLF), or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()
    except OSError:
        return None


def amendment_block(split):
    """Return (number, text) of the last `## A<n>:` block of the split's amendments.md, or None when it has none."""
    blocks = re.findall(r"^## A(\d+):[^\n]*\n(.*?)(?=^## |\Z)", read(os.path.join(split, "amendments.md")) or "",
                        re.MULTILINE | re.DOTALL)
    return (int(blocks[-1][0]), blocks[-1][1]) if blocks else None


def block_field(block, label):
    """Return what a `- Label: value` line of an amendment block says, or ''."""
    found = re.search(rf"^- {label}:[ \t]*(.*)$", block, re.MULTILINE)
    return found.group(1).strip() if found else ""


def changed_names(block):
    """Return the names the block's `Features changed` field holds, over its continuation lines, in any separator."""
    found = re.search(r"^- Features changed:(.*?)(?=^- |^## |\Z)", block, re.MULTILINE | re.DOTALL)
    return set(re.findall(r"[\w.-]+", found.group(1))) if found else set()


def merged_problems(ctx, status, name, chain, named):
    """Return why a merged feature is no longer as it merged: its approval, files, item.json or the amendment."""
    folder = spec_dir(ctx, name)
    item = read_json(os.path.join(folder, loop_paths.ITEM)) or {}
    try:
        found = check_backlog.feature_approval_findings(folder, chain)
        content = loop_paths.approved_content(os.path.join(folder, loop_paths.APPROVAL_FILE))
    except (ValueError, OSError, loop_paths.NotSet) as error:
        return [f"its approval cannot be read ({error})"]
    if status["items"][name].get("own_spec"):  # the run's own spec stage wrote spec.md: the one file tolerated
        found = [one for one in found if one != "spec.md was added after approval"]
    if item.get("feature_content") != content:
        found.append("its feature approval is not the one its item.json recorded when it ran")
    if item.get("split_content") not in chain:
        found.append("its item.json names a split approval outside the chain")
    if name in named:
        found.append("the amendment lists it under Features changed: a merged feature changes only by a new feature")
    return found


def repin_conditions(ctx, status, backlog, given):
    """Return (approved content, approval.json record, last amendment block) once conditions 1-6 hold, else raise."""
    def refuse(number, why):
        return Refused(f"resume --approval refused, condition {number}: {why}")

    if not isinstance(status.get("amending"), dict):
        raise refuse(1, "no amendment is open (project_run.py amend opens one)")
    session = status.get("session") or {}
    try:
        if project_trust.same_process(session.get("pid"), session.get("start"), alive):
            raise Refused(f"a session (process {session['pid']}) is still running")
        refuse_live(ctx, status, "re-pinning")
    except Refused as error:
        raise refuse(1, str(error))
    text = read(os.path.join(ctx["project_dir"], "approval.json")) or ""  # one read: the hash and the record's by, at
    now = approval_chain.content_of(text)
    try:
        record = json.loads(text)
    except ValueError:
        record = None
    if now is None:
        raise refuse(2, "approval.json is missing or holds no files map: there is no approved content on disk")
    if not (re.fullmatch(r"[0-9a-f]{12,64}", given) and now.startswith(given)):
        raise refuse(2, f"{given} is not the start of the approved content on disk now ({now[:12]})")
    if now == status["approval"]:
        raise refuse(2, "the approved content is the pin already: nothing was changed and approved")
    try:
        check_project(ctx, None)
    except Stopped as halt:
        raise refuse(3, f"{halt.reason}; {halt.needs}")
    last = amendment_block(ctx["project_dir"])
    chain = approval_chain.chain(status)
    if not last or block_field(last[1], "Previous approval") != status["approval"] or last[0] != len(chain):
        raise refuse(4, f"the last block of amendments.md must be A{len(chain)} and name the pin "
                        f"{status['approval'][:12]} as its Previous approval")
    held = approval_chain.contents(status)
    named = changed_names(last[1])
    merged = approval_chain.merged(status)
    for name in sorted(one for one in merged if not one.startswith("repair-")):
        found = merged_problems(ctx, status, name, held, named)
        if found:
            raise refuse(5, f"merged feature {name} is not intact: {'; '.join(found)}")
    for item in (one for one in backlog if one["id"] not in merged):
        try:
            stale = check_backlog.feature_approval_findings(spec_dir(ctx, item["id"]))
        except (ValueError, OSError) as error:
            stale = [str(error)]
        if stale:
            raise refuse(6, f"feature {item['id']} needs approval again ({'; '.join(stale)}): the person runs "
                            f"check_backlog.py approve {ctx['project_dir']} --features {item['id']}")
    return now, record if isinstance(record, dict) else {}, last


def files_changed(status, new):
    """Return the files that differ between the approval the amendment opened under and the new one, as a line.

    The earlier files map is the one amend recorded as `previous_files`; it is used only when it hashes to the pin, so
    a hand edit of status.json cannot put other files in what a person reads before allowing the re-pin.
    """
    old = (status.get("amending") or {}).get("previous_files")
    if not isinstance(old, dict) or approval_chain.content_of(json.dumps({"files": old})) != status["approval"]:
        return "not recorded for this amendment (amend writes them with the amendment)"
    new = new if isinstance(new, dict) else {}
    found = [(name, "added") for name in new if name not in old] + [(name, "removed") for name in old
                                                                     if name not in new] + [
        (name, "changed") for name in new if name in old and new[name] != old[name]]
    return ", ".join(f"{shown_name(name)} ({how})" for name, how in sorted(found)) or "none"


def shown_name(name):
    """Return a file name with every control character (a newline and a tab too) as a visible \\x escape."""
    return "".join(f"\\x{ord(one):02x}" if one in "\t\n" else project_verify.visible(one) for one in str(name))


def re_pin(args):
    """Re-pin, as a person, the run to the approval an amendment ended in, so resume carries on under it; no item runs.

    It is a person's step, as lift_stop is. It re-pins only when conditions 1-6 hold (repin_conditions), else it
    refuses and names the one that failed. It appends the chain entry, clears the open amendment and saves.
    """
    person_check("resume", args)
    ctx = context(args)
    if not layout2(ctx):
        raise Refused("resume --approval is for a split of a layout-2 specs folder; this project is not in splits")
    backlog = parse_features(ctx["project_dir"])
    take_lock(ctx)
    try:
        status = load_status(ctx)
        check_plugin(status, ctx)
        now, record, last = repin_conditions(ctx, status, backlog, args.approval)
        number = last[0] + 1
        what = f"A{last[0]}: {block_field(last[1], 'What')}"
        status["approvals"] = [*approval_chain.chain(status), {
            "n": number, "hash": now, "by": record.get("approved_by"), "at": record.get("approved_at"),
            "amendment": what}]
        changed = files_changed(status, record.get("files"))
        status["approval"] = now
        status.pop("amending")
        save(ctx, status)
        publish(ctx, f"approval {number}")
    finally:
        drop_lock(ctx)
    print(f"re-pinned: the run is under approval {number} ({now[:12]}); amendment {what}")
    print(f"changed files: {changed}")
    print("to run: " + (", ".join(item["id"] for item in backlog if status["items"].get(item["id"], {}).get(
        "state") != "merged") or "none"))
    print(f"next: project_step.py resume (the lead session), or project_run.py resume {WHERE} (the driver)")
    return 0


AMEND_RULE = check_backlog.AMEND_RULE


def amend_skeleton(number, previous, states):
    """Return the block amend appends to amendments.md: the facts it writes, and placeholders for the person to fill.

    `states` maps each feature to its state in status.json; check_backlog.amendment_findings refuses the block while a
    placeholder is left. Merged features change only by a new feature; the others, parked and failed ones too, may be
    amended.
    """
    merged = [name for name, state in states.items() if state == "merged"]
    open_ones = [f"{name} ({state})" for name, state in states.items() if state != "merged"]
    title, what, why, changed, covers = check_backlog.AMEND_PLACEHOLDERS
    return (f"## A{number}: {title}\n- Date: {now()[:10]}\n- Previous approval: {previous}\n"
            f"- Merged features (they change only by a new feature): {', '.join(merged) or 'none'}\n"
            f"- Amendable features (not merged): {', '.join(open_ones) or 'none'}\n"
            f"- What: {what}\n- Why: {why}\n- Features changed: {changed}\n- Merged work: {covers}\n")


def amend(args):
    """Open, as a person, an amendment of the approved split; it edits no document and starts no session.

    It is a person's step, as accept is. It refuses on a layout-1 project, while a driver, a run or a session lives, on
    a closed or shipped split and while an amendment is open. Then it appends the skeleton block to amendments.md (the
    next number, the date, the pin, the features and their states) and records `amending` in status.json, so resume and
    the next item refuse until `resume --approval` re-pins the amended approval.
    """
    if args.cancel:
        return cancel(args)
    person_check("amend", args)
    try:
        layout = loop_paths.resolve(args.repo, args.specs).get("layout")
    except loop_paths.NotSet as error:
        raise Refused(str(error))
    if layout != 2:
        raise Refused("amend is for a split of a layout-2 specs folder; this project is laid out in layout 1 "
                      "(backlog.md): migrate it to splits first")
    ctx = context(args)
    backlog = parse_features(ctx["project_dir"])
    path = os.path.join(ctx["project_dir"], check_backlog.AMENDMENTS)
    take_lock(ctx)
    try:
        status = load_status(ctx)
        refuse_closed(status, "an amendment")
        if isinstance(status.get("amending"), dict):
            raise Refused(f"amendment A{status['amending'].get('n')} is already open: finish it, approve, then "
                          "`project_run.py resume --approval <hash>`")
        session = status.get("session") or {}
        if project_trust.same_process(session.get("pid"), session.get("start"), alive):
            raise Refused(f"a session (process {session['pid']}) is still running: amend once it has ended")
        refuse_live(ctx, status, "an amendment")
        try:
            number = len(approval_chain.chain(status))
        except approval_chain.ChainError as error:
            raise Refused(str(error))
        last = amendment_block(ctx["project_dir"])
        if (last[0] if last else 0) != number - 1:
            raise Refused(f"amendments.md ends at A{last[0] if last else 0} and the run holds {number} approval(s), so "
                          f"the next block is A{number}. {AMEND_RULE}")
        if os.path.islink(path):
            raise Refused(f"{path} is a symbolic link: a person replaces it with the file")
        states = {name: (entry or {}).get("state") for name, entry in status["items"].items()
                  if not name.startswith("repair-")}
        states.update({item["id"]: "approved, not started" for item in backlog if item["id"] not in states})
        files = (read_json(os.path.join(ctx["project_dir"], "approval.json")) or {}).get("files")
        status["amending"] = {"n": number, "previous": status["approval"],
                              **({"previous_files": files} if isinstance(files, dict) else {})}
        before = read_exact(path)
        kept = (before if before.endswith("\n") else before + "\n") + "\n" if before else ""
        write_atomic(path, kept + amend_skeleton(number, status["approval"], dict(sorted(states.items()))))
        try:
            save(ctx, status)
        except BaseException:
            if before is None:
                os.remove(path)
            else:
                write_atomic(path, before)
            raise
        publish(ctx, f"amendment A{number} opened")
    finally:
        drop_lock(ctx)
    print(f"amend: A{number} is open in {path} (it follows approval {number}, {status['approval'][:12]})")
    print("to do: change the split's documents and its unstarted features (a merged feature changes only by a new "
          "feature), fill in the block, then check_backlog.py check and approve")
    print(f"       {ctx['project_dir']} --by NAME --features THE_UNSTARTED_ONES, then "
          f"project_run.py resume --approval HASH {WHERE}")
    return 0


def cancel_texts(text):
    """Return the texts amendments.md may have held before its last block, as amend padded them, else None."""
    starts = [one.start() for one in re.finditer(r"^## A\d+:", text, re.MULTILINE)]
    head = text[:starts[-1]] if starts else None
    if head is None:
        return None
    return [head[:len(head) - cut] for cut in (0, 1, 2) if cut == 0 or head.endswith("\n" * cut)]


def cancel_features(ctx, status, backlog):
    """Return what differs in the features' own documents from their approvals, as `feature: finding` lines."""
    held, found = approval_chain.contents(status), []
    for item in backlog:
        name = item["id"]
        merged = name in approval_chain.merged(status)
        try:
            problems = (merged_problems(ctx, status, name, held, set()) if merged
                        else check_backlog.feature_approval_findings(spec_dir(ctx, name)))
        except (ValueError, OSError) as error:
            problems = [str(error)]
        found += [f"feature {name}: {one}" for one in problems]
    return found


def cancel_findings(folder, approved, texts):
    """Return (the text to restore or None, what differs): the split against the pin once the last block is gone."""
    found = [one for one in check_backlog.approval_findings(folder) if not one.startswith(check_backlog.AMENDMENTS)]
    held = approved.get(check_backlog.AMENDMENTS)
    for text in texts:
        if (hashlib.sha256(text.encode("utf-8").replace(b"\r\n", b"\n")).hexdigest() == held) if held else not text:
            return text, found
    return None, found + [f"{check_backlog.AMENDMENTS} cannot be restored to what the pin approved "
                          f"({'absent from the files' if not held else 'its approved hash'} does not match)"]


def cancel(args):
    """Cancel, as a person, the open amendment, so the run goes on under its pin; it re-pins nothing and starts nothing.

    It refuses with the reason when no amendment is open, a driver, run or session lives, the split is closed or
    shipped, approval.json is no longer the pin (the person re-approved: resume --approval is the way on), the last
    block of amendments.md is not the one amend wrote, or the split (its features' documents too) with that block
    removed is not what the pin approved (it names the files; restoring them is the person's). Then it removes the
    block, clears `amending` and saves, undoing the file if the save fails.
    """
    person_check("amend", args)
    ctx = context(args)
    if not layout2(ctx):
        raise Refused("amend --cancel is for a split of a layout-2 specs folder; this project is not in splits")
    path = os.path.join(ctx["project_dir"], check_backlog.AMENDMENTS)
    take_lock(ctx)
    try:
        status = load_status(ctx)
        opened = status.get("amending")
        if not isinstance(opened, dict):
            raise Refused("no amendment is open: there is nothing to cancel (project_run.py amend opens one)")
        session = status.get("session") or {}
        if project_trust.same_process(session.get("pid"), session.get("start"), alive):
            raise Refused(f"a session (process {session['pid']}) is still running: cancel once it has ended")
        refuse_live(ctx, status, "cancelling an amendment")
        refuse_closed(status, "cancelling an amendment")
        approval = read(os.path.join(ctx["project_dir"], "approval.json")) or ""
        now = approval_chain.content_of(approval)
        if now != status["approval"]:
            raise Refused(f"approval.json holds {'content ' + now[:12] if now else 'no files map'}, not the pin "
                          f"({status['approval'][:12]}): the documents were approved again, so cancel would drop "
                          "that approval unseen; the way on is `project_run.py resume --approval "
                          f"{(now or 'HASH')[:12]}`")
        last = amendment_block(ctx["project_dir"])
        if not last or last[0] != opened.get("n") or block_field(last[1], "Previous approval") != status["approval"]:
            raise Refused(f"the last block of amendments.md is not A{opened.get('n')} naming the pin "
                          f"{status['approval'][:12]} as its Previous approval: it is not the record amend wrote, "
                          "so cancel will not remove it")
        before = read_exact(path)
        files = json.loads(approval)["files"]
        try:
            text, differ = cancel_findings(ctx["project_dir"], files, cancel_texts(before))
            differ += cancel_features(ctx, status, parse_features(ctx["project_dir"]))
        except (ValueError, OSError) as error:
            raise Refused(f"cannot check the split against its approval: {error}")
        if differ or text is None:
            raise Refused("cancel refused: without the last block the split is not what the pin approved: "
                          f"{'; '.join(differ)}. Restore those files (for example from git) and cancel again")
        del status["amending"]
        if check_backlog.AMENDMENTS in files:
            write_atomic(path, text)
        else:
            os.remove(path)
        try:
            save(ctx, status)
        except BaseException:
            write_atomic(path, before)
            raise
        publish(ctx, f"amendment A{opened.get('n')} cancelled")
    finally:
        drop_lock(ctx)
    print(f"cancelled: amendment A{opened.get('n')} is removed from {path}; the run stays under approval "
          f"{len(approval_chain.chain(status))} ({status['approval'][:12]})")
    print(f"next: project_step.py resume (the lead session), or project_run.py resume {WHERE} (the driver)")
    return 0


def clear_session(args):
    """Close, as a person, the session launch a killed run left for an item, once its processes have ended.

    It is a person's step, as unpark is. It refuses while the run or the session the launch names is alive (process
    id and start time, so a reused id is not taken for it); then it removes the launch from the hash record and the
    item's marker. A launch that names no session (the run was killed while it launched) is closed on the person's
    word that no session of the item is left: the step says so, with the session id to look for.
    """
    person_check("clear-session", args)
    ctx = context(args)
    item = named_item(ctx, args)
    take_lock(ctx)
    try:
        found = [launch for name, launch in launches(ctx) if name == item]
        claim = ((read_json(ctx["status"]) or {}).get("runs") or {}).get(item)
        if not found and not isinstance(claim, dict):
            print(f"no session launch of {item} is on record; nothing to clear")
            return 0
        for launch in [*found, {"run": claim, "session": (claim or {}).get("session")}]:
            for part in ("run", "session"):
                proc = launch_process(launch, part)
                if proc:
                    raise Refused(f"the {part} of {item} (process {proc['pid']}) is still alive: end it, then "
                                  "run clear-session again")
        unknown = [str((launch or {}).get("session_id") if isinstance(launch, dict) else None) for launch in found
                   if not isinstance(launch, dict) or not isinstance(launch.get("session"), dict)]
        record_launch(ctx, item, None)
        with contextlib.suppress(OSError):
            os.remove(os.path.join(ctx["sessions_dir"], item + MARK))
    finally:
        drop_lock(ctx)
    print(f"cleared: the session launch of {item} is closed on record")
    if unknown:
        print(f"the run was killed while it launched session {unknown[0]}, so no process was recorded for it: this "
              "step could not check it, and trusts that you found no agent session of the item still running")
    print("next: resume")
    return 0


def stop(args):
    """Leave a stop request for a running driver; one left from a person's own terminal is a person's stop."""
    ctx = context(args)
    held = read_json(ctx["lock"]) or {}
    runs = live_runs(read_json(ctx["status"]) or {}, ctx)
    if not holder_alive(held) and not runs:
        print("no driver is running for this project, and no project step run; nothing to stop")
        return 0
    agent = check_backlog.agent_signal()
    if not (agent and PERSON in (read(ctx["stop_file"]) or "").split()):  # an agent's never replaces a person's
        write_atomic(ctx["stop_file"], f"{now()} {'agent' if agent else PERSON}\n")
    who = f"the driver (process {held['pid']})" if holder_alive(held) else f"the runs of {', '.join(runs)}"
    print(f"stop requested: {who} stops after the current item; no new item starts")
    return 0


def live_runs(status, ctx=None):
    """Return the items whose project_step run, or the item session it started, is still alive.

    With ctx the session markers count too: a session whose run was killed before the status recorded it.
    """
    found = marked_runs(ctx)
    for name, one in ((status or {}).get("runs") or {}).items():
        one = one if isinstance(one, dict) else {}
        if any(project_trust.same_process(proc.get("pid"), proc.get("start"), alive)
               for proc in (one, one.get("session") or {}) if isinstance(proc, dict)) and name not in found:
            found.append(name)
    return found


def refuse_live(ctx, status, doing):
    """Raise Refused while any item's run or session lives: nothing is launched or closed beside it."""
    live = live_runs(status, ctx)
    if live:
        raise Refused(f"items are still running ({', '.join(live)}): {doing} once their runs have ended; if a run "
                      f"was killed while it launched its session, a person runs project_run.py clear-session "
                      f"{item_words(ctx, live[0])} {WHERE}, "
                      f"which closes the launch on record (the hash record and the item's {MARK} file) once its "
                      "process has ended, then resumes")


def final(args):
    """Write the final record for a project whose items have run and print the pull request command; open nothing."""
    ctx, _ = prepare(args)
    take_lock(ctx)
    try:
        return close_project(ctx)
    finally:
        drop_lock(ctx)


def close_project(ctx):
    """Check the saved status, the approval and the preflight (no probe), then finish; the caller holds the lock."""
    status = load_status(ctx)
    check_plugin(status, ctx)  # before anything of the plugin runs again
    if status.get("shipped"):
        refuse_closed(status, "finish")
    refuse_amending(status)
    person_stop(ctx, status, "finish")
    refuse_live(ctx, status, "finish")
    status["stopped"] = None
    try:
        check_project(ctx, status["approval"])
        run_preflight(ctx, "finish starts no session")
    except Stopped as halt:
        raise Refused(f"{halt.reason}; {halt.needs}")
    pending = [item for item, entry in status["items"].items() if entry.get("lock_pending")]
    if pending:
        raise Refused(f"the tests lock update of {', '.join(pending)} is pending: run resume before finish")
    return finish(ctx, status)


def main(argv=None):
    """Run a command; exit 0 when the project is complete, 1 when a stop condition stopped it, 2 when it cannot run."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)  # a person's step is its exact words
    commands = parser.add_subparsers(dest="command", required=True)
    for name, function, text in (
        ("start", start, "create the project branch and run every item"),
        ("resume", resume, "carry on from status.json; a stop a person made is lifted by that person first"),
        ("status", show, "print the status"),
        ("accept", accept, "accept status.json, status.md and the project tests lock as they are after a hand edit; "
                           "with no plugin pin in status.json it pins the plugin files on disk now, a person's "
                           "decision to trust them, and names the files changed since the last pin"),
        ("amend", amend, "open, as a person, an amendment of an approved layout-2 split: write its record's skeleton "
                         "in amendments.md; resume and the next item refuse until resume --approval re-pins it"),
        ("unpark", unpark, "accept a parked item's committed tests lock as a person (its tests_accepted in "
                           "status.json), so resume delivers it after every check runs again"),
        ("clear-session", clear_session, "close, as a person, the session launch a killed run left for an item, "
                                         "once the run and its session have ended"),
        ("stop", stop, "ask the running driver to stop after the current item"),
        ("finish", final, "write the final record and print the pull request command; it starts no session"),
        ("reopen", reopen, "reverse a finish of a layout-2 split, as a person, so it takes runs again"),
        ("ship", ship, "record, as a person, that a layout-2 split's final pull request merged"),
    ):
        sub = commands.add_parser(name, help=text, allow_abbrev=False)
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
        sub.add_argument("--specs", help="use this specs repo instead of the saved one")
        sub.add_argument("--agent", default="claude", help="the agent tool whose headless command starts sessions")
        sub.add_argument("--agent-command", help="start sessions with this command line; __PROMPT__ and __ALLOWED__ "
                                                 "stand for the prompt and the allowed tools, __MODE__ for the "
                                                 "agent's permission mode word (strict needs it)")
        sub.add_argument("--gh", default="gh", help="the gh command line")
        sub.add_argument("--backlog-check", help="command line of the approval check; __FOLDER__ is the project folder")
        sub.add_argument("--preflight", help="command line of the preflight check; __FOLDER__ is the project folder; "
                                           "test and sandbox only; skips the real check")
        sub.add_argument("--gate-check", help="command line of the merge check run on an item's tip; __FOLDER__ is "
                                              "the fresh checkout, __BASE__ the project branch; "
                                              "test and sandbox only; skips the real check")
        sub.add_argument("--split", help="layout 2: the split to drive (a folder of the project holding split.md)")
        if name in ("unpark", "clear-session"):
            which = sub.add_mutually_exclusive_group(required=True)
            which.add_argument("--item", help="layout 1: the item, as status.json names it (W001, R001)")
            which.add_argument("--feature", help="layout 2: the feature, as status.json names it")
        if name == "amend":
            sub.add_argument("--cancel", action="store_true", help="close the open amendment without re-pinning, only "
                             "when the split is back to what the pin approved")
        if name == "resume":
            sub.add_argument("--lift-stop", action="store_true", help="only lift a stop a person made, as that "
                                                                      "person; run no item")
            sub.add_argument("--approval", metavar="HASH", help="layout 2, as a person: re-pin the run to the "
                             "amended approval whose content starts with HASH (12 or more hex digits); run no item")
        sub.set_defaults(run=function)
    args = parser.parse_args(argv)
    args.words = list(sys.argv[1:] if argv is None else argv)  # the command line a person's grant names
    adopted = args.command in ("start", "resume", "finish") and project_trust.adopt_orphans()
    try:
        return args.run(args)
    except Stopped as halt:
        print(f"stopped: {halt.reason}; needed: {halt.needs}")
        return 1
    except Refused as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    finally:
        if adopted:
            project_trust.release_orphans()


if __name__ == "__main__":
    sys.exit(main())
