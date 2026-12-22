"""Read the Claude Code transcripts of one run and print what went wrong, each claim with its file and line.

Transcripts are hostile input: they are read as data, line by line, with a cap on a line, on a file and on time, and
nothing in them is ever run or followed (instruction-like text is reported, not obeyed). What is printed goes through
scrub_content (hidden text) and the guardrail secret patterns first. Known limits: best-effort; a secret the patterns
do not know is printed, and so is any other text in the first 120 characters of a command or the first line of a result.
"""
import argparse
import contextlib
import gate_has_project
import json
import os
import re
import sys
import time
from collections import deque

from loop_md import console_replace
from run_trace_agents import reader_of
from run_trace_labels import GATE  # noqa: F401
from run_trace_read import MAX_SECONDS, Cannot, Notes, agent_of, rows_of  # noqa: F401
from run_trace_text import clean, stripped  # noqa: F401
from run_trace_trace import Trace, report

on_run = gate_has_project.Part("project_run")

MAX_FILES = 200
SESSION = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
PLAIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
ITEM = re.compile(r"^[A-Za-z]\d{1,9}$")


def item_sessions(project, item):
    """Return (session ids, spec folder) the driver recorded for an item in the project's status.json."""
    path = os.path.join(project, "status.json")
    try:
        with open(path, "rb") as handle:
            status = json.loads(handle.read(on_run.MAX_OUTPUT + 1)[:on_run.MAX_OUTPUT])
    except (OSError, ValueError, RecursionError) as error:
        raise Cannot(f"cannot read {path}") from error
    entry = status.get("items", {}).get(item) if isinstance(status, dict) and isinstance(status.get("items"),
                                                                                       dict) else None
    if not isinstance(entry, dict):
        raise Cannot(f"{path} has no item {item}")
    ids = [value for value in entry.get("session_ids") or [] if isinstance(value, str)]
    spec = entry.get("spec")
    if spec is None or spec == "":
        return ids, None
    if not isinstance(spec, str) or not PLAIN.match(spec) or spec in (".", ".."):
        raise Cannot("the spec folder status.json names is not a plain folder name")
    return ids, os.path.join(project, spec)


def collect(ids):
    """Return the transcripts of the sessions, each with its agent name, or raise Cannot when there are none."""
    bad = [value for value in ids if not SESSION.match(value)]
    if bad:
        raise Cannot("a session id is not a plain id: " + clean(bad[0], 40))
    root = on_run.projects_root()
    found, missing = {}, Notes()
    for session in dict.fromkeys(ids):
        paths = on_run.transcripts_of(session)
        if not paths:
            missing.append(session)
        for path in paths:
            found[path] = agent_of(path, root)
    if not found:
        raise Cannot("no transcript found for " + ", ".join(ids) + f" under {root}")
    if len(found) > MAX_FILES:
        raise Cannot(f"{len(found)} transcripts: over {MAX_FILES}")
    return sorted(found.items()), missing


def read_file(path, trace, deadline):
    """Read one transcript file of any supported agent into the trace and return the report's label for it."""
    reader = reader_of(path, deadline)
    trace.add(path, reader.NAME, deadline, None if reader.rows is None else reader.rows(path, deadline, trace.skipped))
    return f"{reader.NAME} transcript"


def write_report(spec, session, text):
    """Write the report under the spec folder's .run/handoff/ and return its path."""
    folder = os.path.join(spec, ".run", "handoff")
    if not PLAIN.match(session):
        raise Cannot("the session id is not a plain name")
    project = os.path.realpath(os.path.dirname(spec))
    if os.path.dirname(os.path.realpath(spec)) != project:
        raise Cannot(f"{spec} is not a folder directly inside the project")
    for part in (spec, os.path.join(spec, ".run"), folder):
        if os.path.islink(part):
            raise Cannot(f"{part} is a link")
    try:
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"run-trace-{session}.txt")
        on_run.write_atomic(path, text)
    except OSError as error:
        raise Cannot(f"cannot write under {spec}: {error.strerror}") from error
    return path


def main(argv=None):
    """Run the command; exit 0 when a report was made, 2 when nothing can be reported."""
    console_replace()
    parser = argparse.ArgumentParser(description="Diagnose one run from its Claude Code transcripts. Exit 2 when no "
                                     "transcript is found or one cannot be read; it never guesses.")
    commands = parser.add_subparsers(dest="command", required=True)
    summary = commands.add_parser("summary", help="print the tool calls, repeats, gaps and tokens of one run")
    what = summary.add_mutually_exclusive_group(required=True)
    what.add_argument("--session", help="the session id")
    what.add_argument("--item", help="the item, as status.json names it (W012)")
    what.add_argument("--file", help="one transcript file of a supported agent (format judged from its first rows)")
    summary.add_argument("project", nargs="?", default=".", help="with --item: the project folder (default: here)")
    summary.add_argument("--agent", default="claude", help="the agent tool whose transcripts are read")
    summary.add_argument("--write", action="store_true", help="with --item: also write it under .run/handoff/")
    args = parser.parse_args(argv)
    try:
        if args.agent != "claude" and not args.file:
            raise Cannot(f"transcript layout unknown for {clean(args.agent, 40)}")
        spec, trace = None, Trace()
        deadline = time.monotonic() + MAX_SECONDS
        if args.file:
            label = read_file(args.file, trace, deadline)
        else:
            if args.item:
                if not ITEM.match(args.item):
                    raise Cannot("the item is not a plain id like W012")
                ids, spec = item_sessions(args.project, args.item)
                if not ids:
                    raise Cannot(f"status.json records no session for {args.item}")
            else:
                ids = [args.session]
            found, trace.missing = collect(ids)
            for path, agent in found:
                trace.add(path, agent, deadline)
            label = args.item or args.session
        text = "\n".join(report(trace, label)) + "\n"
        if args.write:
            if not spec:
                raise Cannot("--write needs --item (the spec folder is where the report goes)")
            print(f"written: {write_report(spec, ids[-1], text)}", file=sys.stderr)
    except (RecursionError, OverflowError) as error:
        print(f"error: cannot check, {type(error).__name__}", file=sys.stderr)
        return 2
    except Cannot as error:
        print(f"error: cannot check, {error}", file=sys.stderr)
        return 2
    with contextlib.suppress(BrokenPipeError):
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
