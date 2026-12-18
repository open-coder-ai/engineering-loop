#!/usr/bin/env python3
"""Per-agent setup: detect the coding agent and the OS, show the native settings, the Chock offer and what the loop
relies on, and write the native settings only at the person's yes. The table is guardrails_agents.json.

Usage: agent_setup.py show [--repo REPO] [--agent KEY] [--os linux|macos|windows]
       agent_setup.py apply [--repo REPO] --native yes|no --chock yes|no [--agent KEY] [--os linux|macos|windows]

`show` prints, and changes nothing. `apply` records the person's two answers in `.claude/engineering-loop-setup.json`
and, on `--native yes`, merges the native settings into the project's `.claude/settings.json` (Claude Code only in
this release): it adds, never removes, and never replaces a value the person set. It installs nothing: the Chock
offer is a list of commands for the person to run. The loop's gates stay on for every agent and every OS.
"""
import argparse
import json
import os
import sys

import loop_md
import process_ancestry
from loop_md import console_replace

HERE = os.path.dirname(os.path.abspath(__file__))
TABLE = os.path.join(HERE, "guardrails_agents.json")
SETTINGS = os.path.join(".claude", "settings.json")
RECORD = os.path.join(".claude", "engineering-loop-setup.json")
CLAUDE_MARKER = "CLAUDECODE"  # the marker an agent's shell carries, as check_backlog_scope reads it
PROGRAM_KEY = {"cursor-agent": "cursor"}  # an agent's program name where the table's key differs
OSES = ("linux", "macos", "windows")


class Refused(Exception):
    """A step the setup will not take; the message says why and what to do."""


def table():
    """Return the guardrails table."""
    with open(TABLE, encoding="utf-8") as handle:
        return json.load(handle)


def os_kind(system=None, release=None):
    """Return linux, macos or windows; WSL2 is linux (it has the sandbox)."""
    name = sys.platform if system is None else system
    if name.startswith("win"):
        return "windows"
    return "macos" if name == "darwin" else "linux"


def detect(env=None, walker=None):
    """Return (agent key, how) for the agent this runs in, from the marker or the parent processes; (None, why) when
    neither says, and never a guess: a repo's folders show what a person tried once, not what runs now."""
    env = os.environ if env is None else env
    if env.get(CLAUDE_MARKER) == "1":
        return "claude", f"{CLAUDE_MARKER}=1"
    try:
        kind, name = (walker or (lambda: process_ancestry.walk(process_ancestry.reader(), os.getppid())))()
    except process_ancestry.Unreadable as error:
        return None, f"its parent processes could not be read ({error})"
    if kind == "agent":
        key = PROGRAM_KEY.get(name, name)
        if key in table()["agents"]:
            return key, f"an agent process, {name}, is among its parents"
        return None, f"{name} is among its parents, and the table has no row for it"
    if kind == "unreadable":
        return None, f"its parent process {name} could not be read"
    return None, "no agent marker and no agent among the parent processes"


def native_settings(agent, osk, data=None):
    """Return the native settings to write for this agent on this OS, or None where this release writes none."""
    wanted = (data or table())["claude_native"]
    if agent != "claude":
        return None
    found = {"permissions": {"deny": list(wanted["deny"]), **wanted["permissions"]}}
    if osk not in wanted["sandbox_not_on"]:
        found["sandbox"] = dict(wanted["sandbox"])
    return found


def merged(existing, wanted):
    """Return (settings, changes): `existing` plus what `wanted` adds. A list gains its missing items; a value the
    person already set is kept, and a differing one is named in the changes as kept."""
    out = json.loads(json.dumps(existing))
    changes = []

    def walk(have, want, path):
        for key, value in want.items():
            here = f"{path}.{key}" if path else key
            if isinstance(value, dict):
                if not isinstance(have.get(key, {}), dict):
                    changes.append(f"kept {here} (yours is not an object)")
                    continue
                walk(have.setdefault(key, {}), value, here)
            elif isinstance(value, list):
                if not isinstance(have.get(key, []), list):
                    changes.append(f"kept {here} (yours is not a list)")
                    continue
                current = have.setdefault(key, [])
                for item in value:
                    if item not in current:
                        current.append(item)
                        changes.append(f"add {here}: {item}")
            elif key not in have:
                have[key] = value
                changes.append(f"add {here} = {json.dumps(value)}")
            elif have[key] != value:
                changes.append(f"kept {here} = {json.dumps(have[key])} (the table says {json.dumps(value)})")

    walk(out, wanted, "")
    return out, changes


def read_json(path):
    """Return the object a settings file holds ({} when it is absent); Refused when it is not an object."""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError) as error:
        raise Refused(f"{path} is not readable JSON ({error}): nothing was written; fix or move it, then run again")
    if not isinstance(found, dict):
        raise Refused(f"{path} does not hold a JSON object: nothing was written")
    return found


def write_json(path, found):
    """Write a JSON file whole or not at all, making its folder."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    loop_md.write_atomic(path, json.dumps(found, indent=2) + "\n")


def gate_lines(agent, data):
    """Return the guarantees whose call is a loop gate for this agent (every one, for an agent not detected)."""
    names = data["guarantees"]
    cells = data["agents"][agent]["guarantees"] if agent else {}
    return [f"{number}. {name}" for number, name in names.items()
            if not agent or any(c["kind"] == "loop" for c in cells[number])]


def offer_lines(agent, osk, data):
    """Return the opt-in Chock offer for the agent, command by command, or [] where it has none."""
    offer = data["agents"].get(agent, {}).get("chock_offer") if agent else None
    if not offer:
        return []
    ids = list(offer["ids"])
    if osk == "windows":
        ids += offer.get("extra_native_windows", [])
    where = "plugin hooks (pre-tool, fail open)" if offer["route"] == "plugin" else "git-hook and CI gates"
    lines = [f"Chock is an opt-in and is never installed here. Policies for {data['agents'][agent]['display']}, "
             f"as {where}: {', '.join(ids)}", "Run these yourself, <id> is a policy above:"]
    lines += [f"  {command}" for command in offer["commands"]]
    lines += [f"Note: {offer['note']}"] if offer.get("note") else []
    return lines + [f"Remove: {offer['remove']}"]


def show_lines(agent, how, osk, repo, data=None):
    """Return the lines `show` prints: agent and OS, native settings, the Chock offer, the gates, what it relies on."""
    data = data or table()
    out = [f"Agent: {data['agents'][agent]['display'] if agent else 'not detected'} ({how}); OS: {osk}"]
    wanted = native_settings(agent, osk, data)
    if wanted:
        _, changes = merged(read_json(os.path.join(repo, SETTINGS)), wanted)
        out += [f"Native settings for {SETTINGS} (each shown; you are asked once):"]
        out += [f"  {line}" for line in changes] or ["  already in place"]
        if "sandbox" not in wanted:
            out += ["  no sandbox on native Windows: the loop gates below stay on"]
    elif agent:
        out += [f"Native settings: none are written for {data['agents'][agent]['display']} in this release;"
                " its table row is in guardrails_agents.json"]
    else:
        out += ["Native settings: none; the agent is not known, so every loop gate applies"]
    if agent and osk == "windows":
        out += [f"Native Windows, per the table: {data['agents'][agent]['native_windows']}"]
    out += offer_lines(agent, osk, data)
    out += ["The loop gates that stay on:"] + [f"  {line}" for line in gate_lines(agent, data)]
    out += ["The loop relies on your repo protection and builds, configures and enforces none of it:"]
    return out + [f"  - {line}" for line in data["relies_on"]]


def apply(repo, native, chock, agent, osk, data=None):
    """Write the person's answers, and the native settings on a yes; return the lines to print."""
    data = data or table()
    out = []
    wanted = native_settings(agent, osk, data) if native else None
    if wanted:
        path = os.path.join(repo, SETTINGS)
        found, changes = merged(read_json(path), wanted)
        if any(line.startswith("add ") for line in changes):
            write_json(path, found)
        out += [f"{SETTINGS}: {line}" for line in changes] or [f"{SETTINGS}: already in place"]
    record = {"agent": agent or "not detected", "os": osk, "native_settings": "applied" if wanted else
              ("declined" if not native else "none for this agent"), "chock_offer": "yes" if chock else "no"}
    write_json(os.path.join(repo, RECORD), record)
    return out + [f"recorded in {RECORD}: native settings {record['native_settings']}, "
                  f"Chock offer {record['chock_offer']}"]


def main(argv=None):
    """Run `show` or `apply`; return the exit code."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("show", "apply"):
        one = sub.add_parser(name)
        one.add_argument("--repo", default=".")
        one.add_argument("--agent", choices=sorted(table()["agents"]), help="name the agent instead of detecting it")
        one.add_argument("--os", dest="osk", choices=OSES)
        if name == "apply":
            one.add_argument("--native", required=True, choices=("yes", "no"))
            one.add_argument("--chock", required=True, choices=("yes", "no"))
    args = parser.parse_args(argv)
    osk = args.osk or os_kind()
    agent, how = (args.agent, "named") if args.agent else detect()
    repo = os.path.realpath(args.repo)
    try:
        lines = (show_lines(agent, how, osk, repo) if args.command == "show" else
                 apply(repo, args.native == "yes", args.chock == "yes", agent, osk))
    except Refused as error:
        print(f"agent_setup: {error}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
