"""Read the preflight record's settings and the backlog's features as text, with no side effect."""
import decimal
import math
import os
import re
import sys

import check_backlog
import loop_features
import loop_paths
import project_guard
import verify_box
from project_run_base import Refused


ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
WORK_ID = re.compile(r"^W\d+$")
SETTING = r"^\s*-\s*{}:\s*(.*)$"
# Longer than the 13 minutes of silence between two requests that run 2 measured, and than COMMAND_SECONDS (900 s):
# a silent command or a sub-agent waiting on the model writes no rows, so a shorter default would stop working sessions.
STALL_MINUTES = 20
PERMISSIONS = ("strict", "auto")
STALL = re.compile(r"^\[?\s*(\d+|none)\s*\]?\s*(?:minutes?)?$", re.IGNORECASE)
SUITE = ("Install", "Unit tests", "Integration tests", "End-to-end tests", "Lint / format / type check", "Rule tests")
PREFIX = re.compile(r"^[A-Za-z0-9_./][A-Za-z0-9_./-]*( [A-Za-z0-9_./-]+)*$")
TOOLS = ("bash", "read", "edit", "write", "glob", "grep", "webfetch", "websearch", "skill", "agent", "task",
         "notebookedit", "todowrite")
BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
LATER = "after the skeleton item"
PYTHON = re.compile(r"^(?:py(?:\.exe)?|python3?(?:\.\d+)?(?:\.exe)?|"
                    r"\.venv[/\\](?:bin[/\\]python3?(?:\.\d+)?|Scripts[/\\]python(?:\.exe)?))$")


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
    problems = []  # every line wrong or missing, named in one refusal
    branch = (field(text, "Project branch") or "").strip("[]` ")
    if not loop_paths.PROJECT_BRANCH.match(branch):
        problems.append("preflight.md has no 'Project branch:' naming a branch such as project/demo (project/ then "
                        f"lowercase letters, digits, single hyphens: what item sessions accept); got {branch!r}")
    default = (field(text, "Default branch") or "main").strip("[]` ")
    if not BRANCH.match(default):
        problems.append(f"preflight.md names the default branch {default!r}, which is not a plain branch name")
    hours = check_backlog.item_hours(field(text, "Time limit per item"))
    if hours is None:
        problems.append("preflight.md has no 'Time limit per item: [n] hours' line with a positive number of hours")
    budget = setting(text, "Budget")
    problems += check_backlog.budget_problems(budget) if budget is not None else [  # the approval's own parse
        "preflight.md has no 'Budget: per item [n] agent runs \u00b7 project [n] sessions \u00b7 "
        "[n or none] tokens \u00b7 [n or none] hours' line"]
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


def boxed_only(commands, permissions):
    """Return the commands without the python ones where strict runs python only through the verify box (W2-30).

    In strict, with the box here, a python command the preflight allows gets no Bash rule: the session runs it through
    run_in_checkout.py, which boxes it. Without the box the commands stay, and one line says why, as suite_box does.
    auto is unchanged.
    """
    python = [name for name in commands if PYTHON.match(name.split(" ")[0])]
    if permissions != "strict" or not python:
        return commands
    ready, reason = verify_box.available()
    if not ready:
        print(f"{verify_box.PREFIX}not available ({reason}); python commands run without it", file=sys.stderr,
              flush=True)
        return commands
    return [name for name in commands if name not in python]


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


def exact(unit, value):
    """Return a limit as written, never rounded: a whole number of turns, a plain decimal amount."""
    return str(int(value)) if unit == "turns" else format(decimal.Decimal(repr(value)), "f")


def script_rules(entry, roots, skills, scripts, subs):
    """Return the rules of the named scripts: through each skill's folder, then by the plain path of each."""
    rules = []
    for where in roots[:1] if "\\" in roots[0] else roots:  # Windows: skill folders by the root as given only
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
