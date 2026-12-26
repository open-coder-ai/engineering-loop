"""Constants, run-log reading and writing, and repair of collect_run_summary."""
import contextlib
import hashlib
import io
import json
import os
import re
import threading

import loop_paths
import records_looked
import records_step
from collect_run_summary_lock import hold
from collect_run_summary_usage import fill_late_tokens
from loop_md import read_text, stop
from records_witness_store import ACCEPT

STAGES = ("spec", "plan", "build", "verify", "ship")
REVIEWERS = ("reviewer-agent", "security-reviewer-agent", "close-security-reviewer-agent")
MODEL_GROUPS = {
    "explore": ("explorer-agent",),
    "write": ("planner-agent", "test-author-agent", "implementer-agent", "builder-agent", "coder-agent"),
    "review": ("spec-critic-agent", "plan-reviewer-agent", "plan-challenger-agent", "reviewer-agent",
               "security-reviewer-agent", "close-security-reviewer-agent", "verifier-agent",
               "backlog-challenger-agent", "design-reviewer-agent", "runs-on-reviewer-agent",
               "reader-agent"),
}
REQUIRED = {
    "start": ("stage", "agent"),
    "cancelled": ("stage", "agent"),
    "agent": ("stage", "agent"),
    "usage": ("stage", "agent", "tokens"),
    "skip": ("stage", "agent", "why"),
    "fix-round": ("stage",),
    "stage": ("stage",),
    "refusal": ("policy", "agent", "where"),
    "task": ("task", "path", "declared", "actual"),
    "question": (),
    "lead": ("model",),
    "guardrails": ("policies",),
    "fingerprint": ("task", "fingerprint"),
    "red": ("task", "test", "output"),
    "triage": ("total", "fix", "leave"),
    "finding-check": ("task", "reproduced", "security_routed", "sent_back"),
    "send-back": ("task", "sent_back", "lines"),
    "recheck": ("task", "sent_back", "withdrawn", "stood"),
    "plan-gap": ("task", "why"),
    "spec-gap": ("task", "why"),
    "fix-task": ("task", "why"),
    "repair": ("line", "dropped_bytes", "dropped_sha256"),
}
PLAN_GAP_LIMIT = 3


PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


FIELDS = (
    "stage", "agent", "task", "why", "blocking", "non_blocking", "tokens", "wrong_report", "policy", "where",
    "rounds", "needed_person", "path", "declared", "actual", "commit", "policies", "count", "model", "findings_file",
    "fingerprint", "test", "output", "total", "fix", "leave", "reproduced", "security_routed", "sent_back",
    "withdrawn", "stood", "lines", "reply", "withdrawn_lines",
    "read", "code_added", "code_removed", "test_added", "test_removed", "pack_item", "line", "dropped_bytes",
    "dropped_sha256", "plan_template", "head",
)


def log_path(spec_dir):
    """Return the path of the run log inside the spec folder."""
    return os.path.join(spec_dir, ".run", "run-log.jsonl")


LOG_LOCK_WAIT = 3  # seconds: a write to the log takes a moment, and the agent pre-hook is killed at 10 s
_held = set()  # (lock path, thread) of the log locks held: a repair inside an append asks for the one it holds


@contextlib.contextmanager
def log_lock(spec_dir):
    """Hold the run log's lock, so an append and a rewrite of the whole log (repair, amend) cannot lose each other's
    write. The process that holds it may ask again (an append mends a cut line through repair)."""
    path = os.path.join(os.path.dirname(log_path(spec_dir)), "log.lock")
    mine = (path, threading.get_ident())
    if mine in _held:
        yield
        return
    with hold(path, LOG_LOCK_WAIT, "run log", f"another write to the run log holds {path}; remove it if no run is "
                                              "writing the log"):
        _held.add(mine)
        try:
            yield
        finally:
            _held.discard(mine)


def mend_cut_line(spec_dir):
    """Repair a log whose last line has no line end (a killed append) before a new event is joined to it: a whole
    event gets its line end, a cut one is dropped and the drop recorded, as `repair` does; stop when it cannot."""
    path = log_path(spec_dir)
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                return
            handle.seek(-1, os.SEEK_END)
            if handle.read(1) == b"\n":
                return
    except FileNotFoundError:
        return
    args = type("Args", (), {"spec_dir": spec_dir})
    with contextlib.redirect_stdout(io.StringIO()):
        if repair(args) != 0:
            then = "" if records_step.own(path) else ", then run 'repair'"
            stop(f"{path} ends in a cut line and another line is bad too; {way_on(path)}{then}")


def way_on(path):
    """Say how a log with a bad line that is not a cut last one is mended: an edit of a log the loop's home keeps a copy
    of is put back, so there the person's step drops the line."""
    if not records_step.own(path):
        return "a person edits the file"
    return f"a person runs: {ACCEPT.format()} --repo \"{records_step.records_of(path)}\""


def add_event(spec_dir, kind, values):
    """Append one event of a kind to the run log, refusing it when a field the kind needs is missing."""
    missing = [name for name in REQUIRED[kind] if values.get(name) is None]
    if missing:
        stop(f"{kind} needs: {', '.join('--' + name.replace('_', '-') for name in missing)}")
    event = {"kind": kind, "time": loop_paths.utc_now()}
    event.update({name: values[name] for name in FIELDS
                  if values.get(name) is not None and values[name] is not False and values[name] != []})
    os.makedirs(os.path.dirname(log_path(spec_dir)), exist_ok=True)
    with log_lock(spec_dir):
        if kind != "repair":
            mend_cut_line(spec_dir)
        records_step.log_append(log_path(spec_dir), json.dumps(event, sort_keys=True) + "\n")
    return event


def given(args):
    """Return the event fields a command line set."""
    return {name: getattr(args, name, None) for name in FIELDS}


MAX_NUMBER = 999_999_999


def repair_fields_ok(event):
    """Say whether a repair event's fields have the types repair writes: two counts and a SHA-256."""
    line, size, digest = event.get("line"), event.get("dropped_bytes"), event.get("dropped_sha256")
    return (all(type(number) is int for number in (line, size)) and 1 <= line <= MAX_NUMBER and 0 <= size <= MAX_NUMBER
            and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest) is not None)


def parse_event(line):
    """Return the event a run-log line holds, or None when the line is not one or a repair with wrong field types."""
    try:
        event = json.loads(line)
        event["kind"]
    except (ValueError, KeyError, TypeError):
        return None
    return None if event["kind"] == "repair" and not repair_fields_ok(event) else event


def load(spec_dir):
    """Return the run log's events (a return's late `usage` tokens filled in), or stop when a line is not an event."""
    try:
        lines = read_text(log_path(spec_dir)).splitlines()
    except UnicodeDecodeError:
        stop(f"{log_path(spec_dir)} is not valid UTF-8; a cut last line is dropped by 'repair'")
    events = []
    last = max((number for number, line in enumerate(lines, 1) if line.strip()), default=0)
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        event = parse_event(line)
        if event is None:
            hint = "; a cut last line is dropped by 'repair'" if number == last else f"; {way_on(log_path(spec_dir))}"
            stop(f"{log_path(spec_dir)} line {number} is not an event written by 'record'{hint}")
        events.append(event)
    return fill_late_tokens(events)


def repair(args):
    """Drop a cut last line of the run log and say so; any other bad line is left for a person."""
    with log_lock(args.spec_dir):
        return repair_locked(args)


def repair_locked(args):
    """Do repair's read and rewrite of the log; the caller holds the log lock."""
    path = log_path(args.spec_dir)
    if not os.path.exists(path):
        print(f"repair: no run log at {path}; nothing to repair")
        return 0
    with open(path, "rb") as handle:
        data = handle.read()
    raw = data.split(b"\n")
    if raw and raw[-1] == b"":
        raw.pop()

    def event_of(line):
        try:
            return parse_event(line.decode("utf-8"))
        except UnicodeDecodeError:
            return None

    full = [(number, line) for number, line in enumerate(raw, 1) if line.strip()]
    bad = [number for number, line in full if event_of(line) is None]
    last = full[-1][0] if full else 0
    if bad and bad != [last]:
        print(f"repair: REFUSED, line {bad[0]} of {path} is not an event and is not the last line; only a cut last "
              f"line is dropped. Nothing changed; {way_on(path)}")
        return 1
    kept = [line.rstrip(b"\r") for number, line in full if number not in bad]
    text = b"".join(line + b"\n" for line in kept)
    if not bad and data == text:
        print("repair: the run log is whole; nothing to repair")
        return 0
    records_step.log_write(path, text.decode("utf-8"))
    if not bad:
        print(f"repair: the last line of {path} had no line end; added it; kept {len(kept)} event(s)")
        return 0
    dropped = raw[bad[0] - 1]
    add_event(args.spec_dir, "repair", {"line": bad[0], "dropped_bytes": len(dropped),
                                        "dropped_sha256": hashlib.sha256(dropped).hexdigest()})
    print(f"repair: dropped line {bad[0]} of {path} ({len(dropped)} bytes, not an event: a write cut short); "
          f"kept {len(kept)} event(s) and recorded the drop in the log")
    return 0


def load_or_empty(spec_dir):
    """Return the run log's events, or none when there is no log yet."""
    records_step.before(spec_dir)
    return events_of(spec_dir)


def has_log(spec_dir, filled=False):
    """Say whether the spec folder has a run log; with `filled`, whether anything is in it."""
    path = log_path(spec_dir)
    if not records_looked.there(path) or not filled:
        return records_looked.there(path)
    with records_looked.raw(path) as handle:
        return bool(handle.read(1))


def events_of(spec_dir):
    """Return the run log's events, or none when there is no log; the records were looked at before."""
    return load(spec_dir) if has_log(spec_dir) else []
