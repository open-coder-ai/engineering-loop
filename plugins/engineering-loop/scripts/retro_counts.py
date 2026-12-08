"""Count what repeats across the run logs under a folder, and add proposed entries to a retro ledger."""
import argparse
import datetime
import json
import os
import stat
import sys
import time

from collect_run_summary import REQUIRED
from loop_md import MAX_BYTES, READ_SECONDS, console_replace, read_bounded, read_text, stop, write_atomic

LOG_NAME = "run-log.jsonl"
STATUSES = ("proposed", "applied", "rejected")
SHOWN_UNREAD = 20  # unread lines printed in full per log; the rest of that log's unread lines are counted on one line
EXCERPT = 80
TIME_FORMAT = "%Y-%m-%d %H:%M UTC"
NOT_COUNTED = ("not counted: the same check-pack item with a blocking finding, and the pack item of a withdrawal: "
               "the run log records no check-pack item (collect_run_summary.py has no field for one)")
STRINGS = ("fingerprint", "policy", "agent", "reply", "findings_file", "time")


class OutOfTime(Exception):
    """The run passed its deadline."""


def find_logs(folder, deadline):
    """Return the path of every file named run-log.jsonl under the folder, at any depth, in sorted order."""
    found = []
    for root, dirs, files in os.walk(folder):
        if time.monotonic() > deadline:
            raise OutOfTime
        dirs.sort()
        found.extend(os.path.join(root, name) for name in sorted(files) if name == LOG_NAME)
    return found


def run_id(folder, path):
    """Return a run's id: its spec folder (the folder holding .run) relative to the folder given."""
    parent = os.path.dirname(path)
    if os.path.basename(parent) == ".run":
        parent = os.path.dirname(parent)
    relative = os.path.relpath(parent, folder).replace(os.sep, "/")
    return relative if relative != "." else os.path.basename(os.path.abspath(folder)) or "."


def read_log(path):
    """Return (bytes, '') for a log, or (None, why) when it is not a regular file, is over the cap or stalls."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None, "not a regular file"
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    except OSError as error:
        return None, error.strerror
    try:
        data = read_bounded(descriptor)
    except OSError as error:
        return None, error.strerror
    finally:
        os.close(descriptor)
    if data is None:
        return None, f"no data within {READ_SECONDS} s"
    if len(data) > MAX_BYTES:
        return None, f"over {MAX_BYTES // 1024 // 1024} MB"
    return data, ""


def event_or_why(raw):
    """Return (event, '') for a line written by collect_run_summary.py, or (None, why it cannot be read)."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, "not UTF-8"
    try:
        event = json.loads(text)
    except (ValueError, RecursionError):
        return None, "not JSON"
    if not isinstance(event, dict):
        return None, "not a JSON object"
    kind = event.get("kind")
    if not isinstance(kind, str) or kind not in REQUIRED:
        return None, "no kind that collect_run_summary.py records"
    missing = [name for name in REQUIRED[kind] if event.get(name) is None]
    if missing:
        return None, f"{kind} without {', '.join(missing)}"
    wrong = [name for name in STRINGS if name in event and not isinstance(event[name], str)]
    if "withdrawn" in event and (not isinstance(event["withdrawn"], int) or isinstance(event["withdrawn"], bool)):
        wrong.append("withdrawn")
    if wrong:
        return None, f"{kind} with {', '.join(wrong)} of the wrong type"
    return event, ""


def parse_log(data, deadline):
    """Return (events, [(line number, why, excerpt)]) for a log's bytes; every line that is not an event is listed."""
    events, unread = [], []
    for number, raw in enumerate(data.split(b"\n"), 1):
        if time.monotonic() > deadline:
            raise OutOfTime
        raw = raw.rstrip(b"\r")
        if not raw.strip():
            continue
        event, why = event_or_why(raw)
        if event is None:
            unread.append((number, why, raw[:EXCERPT].decode("utf-8", "replace")))
        else:
            events.append(event)
    return events, unread


def reviewer_of(events):
    """Return {findings file: agent} from the start records, so a recheck's reply file names the agent that wrote it."""
    return {event["findings_file"]: event["agent"] for event in events
            if event["kind"] == "start" and "findings_file" in event}


def row_keys(events):
    """Return {row key: [event times]} for one run: each repeated thing this run shows, with when it was recorded."""
    keys, reviewers = {}, reviewer_of(events)
    for event in events:
        kind, key = event["kind"], None
        if kind == "fingerprint":
            key = f"failure fingerprint {event['fingerprint']}"
        elif kind in ("plan-gap", "spec-gap"):
            key = f"{kind.upper().replace('-', ' ')} from {event.get('agent', 'an agent not recorded')}"
        elif kind == "refusal":
            key = f"gate rule {event['policy']} refusing"
        elif kind == "recheck" and event.get("withdrawn", 0) > 0:
            key = f"withdrawn finding of {reviewers.get(event.get('reply'), 'a reviewer not recorded')}"
        if key:
            keys.setdefault(key, []).append(event.get("time", ""))
    return keys


def when(text, end_of_day=False):
    """Return a datetime for a run-log time or a ledger date, or None when it is neither."""
    for form in (TIME_FORMAT, "%Y-%m-%d"):
        try:
            moment = datetime.datetime.strptime(text, form) if isinstance(text, str) else None
        except ValueError:
            continue
        if moment and form == "%Y-%m-%d" and end_of_day:
            moment = moment.replace(hour=23, minute=59)
        return moment
    return None


def read_ledger(path):
    """Return the ledger's entries; stop (cannot check) when the file is not a ledger this script can trust."""
    if not os.path.exists(path):
        return []
    try:
        ledger = json.loads(read_text(path))
    except (ValueError, RecursionError):
        stop(f"cannot check {path}: not JSON")
    entries = ledger.get("entries") if isinstance(ledger, dict) else None
    if not isinstance(entries, list):
        stop(f"cannot check {path}: no \"entries\" list")
    for number, entry in enumerate(entries, 1):
        if not isinstance(entry, dict) or not isinstance(entry.get("key"), str) or entry.get("status") not in STATUSES:
            stop(f"cannot check {path}: entry {number} has no key or a status other than {', '.join(STATUSES)}")
        if entry["status"] == "rejected" and (when(entry.get("date")) is None or not entry.get("reason")):
            stop(f"cannot check {path}: entry {number} is rejected without a date (YYYY-MM-DD) and a reason")
        if entry["status"] == "applied" and not entry.get("commit"):
            stop(f"cannot check {path}: entry {number} is applied without a commit")
    return entries


def ledger_state(entries, key, runs):
    """Return (note, show, add) for a row: what the ledger says, whether to print the row, whether to propose it."""
    mine = [entry for entry in entries if entry["key"] == key]
    applied = [entry for entry in mine if entry["status"] == "applied"]
    if applied:
        return f"ledger: applied in {applied[-1]['commit']}", True, False
    proposed = [entry for entry in mine if entry["status"] == "proposed"]
    if proposed:
        return f"ledger: proposed {proposed[-1].get('date', '')}".rstrip(), True, False
    rejected = [entry for entry in mine if entry["status"] == "rejected"]
    if not rejected:
        return "ledger: new, proposed", True, True
    latest = max(when(entry["date"], end_of_day=True) for entry in rejected)
    newer = sorted(run for run, times in runs.items() if any((when(t) or latest) > latest for t in times))
    if newer:
        return f"ledger: rejected, raised again: run(s) newer than the rejection: {', '.join(newer)}", True, True
    return "", False, False


def count(folder, threshold, seconds):
    """Return (logs read, logs that could not be checked, unread lines, rows) for the run logs under the folder."""
    deadline = time.monotonic() + seconds
    per_key, unread, failed = {}, [], []
    logs = find_logs(folder, deadline)
    for path in logs:
        run = run_id(folder, path)
        data, why = read_log(path)
        if data is None:
            failed.append((run, why))
            continue
        events, bad = parse_log(data, deadline)
        unread.extend((run, number, reason, excerpt) for number, reason, excerpt in bad)
        for key, times in row_keys(events).items():
            per_key.setdefault(key, {}).setdefault(run, []).extend(times)
    rows = sorted(((key, runs) for key, runs in per_key.items() if len(runs) >= threshold),
                  key=lambda row: (-len(row[1]), row[0]))
    return logs, failed, unread, rows


def print_unread(unread):
    """Print every unread line: the first SHOWN_UNREAD per log in full, the rest of that log counted on one line."""
    shown = {}
    for run, number, why, excerpt in unread:
        shown[run] = shown.get(run, 0) + 1
        if shown[run] <= SHOWN_UNREAD:
            print(f"unread: {run} line {number}: {why}: {excerpt!r}")
    for run, total in shown.items():
        if total > SHOWN_UNREAD:
            print(f"unread: {run}: {total - SHOWN_UNREAD} more unread line(s), not shown")


def main(argv=None):
    """Print one row per thing repeated in the threshold's number of runs or more; propose new rows in the ledger."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", help="the folder to search for run logs (run-log.jsonl), at any depth")
    parser.add_argument("--threshold", type=int, default=3, help="the fewest runs a row needs (default 3)")
    parser.add_argument("--ledger", help="a JSON ledger file: rows not in it are added as proposed")
    parser.add_argument("--status", default="proposed",
                        help="the status of the entries added: only proposed; a person writes applied and rejected")
    parser.add_argument("--seconds", type=float, default=60, help="the time limit for the whole run (default 60)")
    args = parser.parse_args(argv)
    if args.status != "proposed":
        print(f"retro counts: REFUSED, nothing written (status {args.status!r}: the script adds proposed entries "
              "only; a person writes applied, with the commit, and rejected, with the date and the reason)")
        return 1
    if args.threshold < 1 or not os.path.isdir(args.folder):
        stop(f"cannot check: {args.folder} is not a folder" if args.threshold >= 1 else "--threshold is at least 1")
    entries = read_ledger(args.ledger) if args.ledger else []
    try:
        logs, failed, unread, rows = count(args.folder, args.threshold, args.seconds)
    except OutOfTime:
        stop(f"cannot check {args.folder}: over the time limit of {args.seconds:g} s; nothing counted or written")
    if not logs:
        stop(f"cannot check {args.folder}: no {LOG_NAME} under it, so there is nothing to count")
    print(f"retro counts: {len(logs) - len(failed)} run log(s) read under {args.folder}, "
          f"{len(unread)} unread line(s), a row needs {args.threshold} run(s) or more")
    for run, why in failed:
        print(f"cannot check: {run}: {why}")
    print_unread(unread)
    added, held = [], 0
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    for key, runs in rows:
        note, show, add = ledger_state(entries, key, runs) if args.ledger else ("", True, False)
        if not show:
            held += 1
            continue
        line = f"- {key}: {len(runs)} runs: {', '.join(sorted(runs))}"
        print(line + (f" ({note})" if note else ""))
        if add:
            added.append({"key": key, "proposal": line[2:], "runs": sorted(runs), "status": "proposed", "date": today})
    if not rows:
        print(f"no row: nothing repeated in {args.threshold} or more runs")
    print(NOT_COUNTED)
    if failed:
        print(f"retro counts: {len(failed)} run log(s) could not be checked; the counts leave them out "
              "and the ledger is not written")
        return 2
    if args.ledger:
        if held:
            print(f"ledger: {held} row(s) not printed: rejected, and no run newer than the rejection")
        if added:
            write_atomic(args.ledger, json.dumps({"entries": entries + added}, indent=2, sort_keys=True) + "\n")
        print(f"ledger: {len(added)} proposed entr{'y' if len(added) == 1 else 'ies'} added to {args.ledger}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
