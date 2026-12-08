"""Count what repeats across the run logs under a folder, and add proposed entries to a retro ledger."""
import argparse
import codecs
import contextlib
import datetime
import hashlib
import json
import math
import os
import stat
import sys
import time

import loop_paths
from collect_run_summary import REQUIRED
from loop_md import MAX_BYTES, READ_SECONDS, console_replace, read_bounded, stop, write_atomic

LOG_NAME = "run-log.jsonl"
STATUSES = ("proposed", "applied", "rejected")
SHOWN_UNREAD = 20  # unread lines printed per log; the rest of that log's unread lines are counted on one line
TIME_FORMAT = "%Y-%m-%d %H:%M UTC"
WRITE_TRIES = 3
NOT_COUNTED = ("not counted: the same check-pack item with a blocking finding, and the pack item of a withdrawal: "
               "the run log records no check-pack item (collect_run_summary.py has no field for one)")
STRINGS = ("fingerprint", "policy", "agent", "reply", "findings_file", "time")
EXIT_CODES = """exit codes:
  0  counted; unread lines, when there are any, are listed as unread: lines
  1  refused: --status other than proposed; nothing written
  2  cannot check: no folder, no run log under it, a log or the ledger cannot be read or trusted, the time limit
     passed, or the ledger cannot be written; the ledger is then left as it was

A run is one run log. A log whose events (kind, fields and time) are the start of, or all of, another log's events
is a copy or backup of that run and is counted once with it; the duplicate: lines name them. A line whose time is not
in the writer's form is unread. A ledger date is UTC: YYYY-MM-DD means the end of that day, or give
YYYY-MM-DD HH:MM UTC. A rejected row is printed again only for a run with an event strictly later than the rejection."""


class OutOfTime(Exception):
    """The run passed its deadline."""


def clean(text):
    """Return text with every character that is not printable (a newline, ESC, NUL, U+202E) and the backslash escaped,
    so a value from a log or a path stays on one line and prints nothing but itself."""
    return "".join("\\\\" if char == "\\" else char if char.isprintable()
                   else char.encode("unicode_escape").decode("ascii") for char in str(text))


def find_logs(folder, deadline):
    """Return the path of every file named run-log.jsonl under the folder, at any depth, in sorted order."""
    found = []
    for root, dirs, files in os.walk(folder):
        if time.monotonic() > deadline:
            raise OutOfTime
        dirs.sort()
        found.extend(os.path.join(root, name) for name in sorted(files) if name == LOG_NAME)
    return found


def folder_id(folder, path):
    """Return a log's place: its spec folder (the folder holding .run) relative to the folder given, escaped."""
    parent = os.path.dirname(path)
    if os.path.basename(parent) == ".run":
        parent = os.path.dirname(parent)
    relative = os.path.relpath(parent, folder).replace(os.sep, "/")
    return clean(relative if relative != "." else os.path.basename(os.path.abspath(folder)) or ".")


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


def when(text, end_of_day=False):
    """Return a datetime for a run-log time or a ledger date (UTC), or None when it is neither."""
    for form in (TIME_FORMAT, "%Y-%m-%d"):
        try:
            moment = datetime.datetime.strptime(text, form) if isinstance(text, str) else None
        except ValueError:
            continue
        if moment and form == "%Y-%m-%d" and end_of_day:
            moment = moment.replace(hour=23, minute=59)
        return moment
    return None


def event_or_why(raw):
    """Return (event, '') for a line written by collect_run_summary.py, or (None, why it cannot be read)."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, "not UTF-8"
    try:
        event = json.loads(text)
    except (ValueError, RecursionError):
        return None, "not JSON (a cut line or another writer)"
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
    if event.get("time") is None or len(event["time"]) != 20 or when(event["time"]) is None:
        return None, f"{kind} without a time in the writer's form ({TIME_FORMAT})"
    return event, ""


def parse_log(data, deadline):
    """Return (events, the first SHOWN_UNREAD unread lines as (number, why), unread count) for a log's bytes."""
    events, unread, total = [], [], 0
    if data.startswith(codecs.BOM_UTF8):
        data = data[len(codecs.BOM_UTF8):]
    for number, raw in enumerate(data.split(b"\n"), 1):
        if time.monotonic() > deadline:
            raise OutOfTime
        raw = raw.rstrip(b"\r")
        if not raw.strip():
            continue
        event, why = event_or_why(raw)
        if event is not None:
            events.append(event)
            continue
        total += 1
        if len(unread) < SHOWN_UNREAD:
            unread.append((number, why))
    return events, unread, total


def digests(events):
    """Return one hash per event, in order: what the log itself says, so a copy of it hashes the same."""
    return [hashlib.sha256(json.dumps(event, sort_keys=True).encode()).digest() for event in events]


def same_runs(logs):
    """Group the logs (place, digests, keys) into runs: a log whose events are the start of, or all of, another log's
    events is a copy of that run (a backup taken then, or now); return [(id, keys, [copies' places])]."""
    runs = []
    for place, marks, keys in sorted(logs, key=lambda log: -len(log[1])):  # stable: the first place in order leads
        for run in runs:
            if run["marks"][:len(marks)] == marks:
                run["copies"].append(place)
                break
        else:
            runs.append({"id": place, "marks": marks, "keys": keys, "copies": []})
    return [(run["id"], run["keys"], run["copies"]) for run in runs]


def row_keys(events):
    """Return {row key: [event times]} for one run: each repeated thing this run shows, with when it was recorded."""
    keys, reviewers = {}, {event["findings_file"]: event["agent"] for event in events
                           if event["kind"] == "start" and "findings_file" in event}
    for event in events:
        kind, key = event["kind"], None
        if kind == "fingerprint":
            key = f"failure fingerprint {clean(event['fingerprint'])}"
        elif kind in ("plan-gap", "spec-gap"):
            key = f"{kind.upper().replace('-', ' ')} from {clean(event.get('agent', 'an agent not recorded'))}"
        elif kind == "refusal":
            key = f"gate rule {clean(event['policy'])} refusing"
        elif kind == "recheck" and event.get("withdrawn", 0) > 0:
            key = f"withdrawn finding of {clean(reviewers.get(event.get('reply'), 'a reviewer not recorded'))}"
        if key:
            keys.setdefault(key, []).append(event["time"])
    return keys


def count(folder, threshold, seconds):
    """Count the run logs under the folder; return a dict of what was read, what was not, the runs and the rows."""
    deadline = time.monotonic() + seconds
    seen = {"logs": find_logs(folder, deadline), "failed": [], "unread": [], "unread_total": 0, "copies": []}
    logs = []
    for path in seen["logs"]:
        place = folder_id(folder, path)
        data, why = read_log(path)
        if data is None:
            seen["failed"].append((place, why))
            continue
        events, unread, total = parse_log(data, deadline)
        seen["unread"].append((place, unread, total))
        seen["unread_total"] += total
        if events:
            logs.append((place, digests(events), row_keys(events)))
    per_key = {}
    for run_id, keys, copies in same_runs(logs):
        seen["copies"].extend((place, run_id) for place in copies)
        for key, times in keys.items():
            per_key.setdefault(key, {})[run_id] = times
    seen["rows"] = sorted(((key, found) for key, found in per_key.items() if len(found) >= threshold),
                          key=lambda row: (-len(row[1]), row[0]))
    return seen


def ledger_bytes(path):
    """Return the ledger's bytes, or None when there is none; stop when it is a link, not a file, or unreadable."""
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return None
    except OSError as error:
        stop(f"cannot check {clean(path)}: {error.strerror}")
    if stat.S_ISLNK(mode) or not stat.S_ISREG(mode):
        stop(f"cannot check {clean(path)}: the ledger must be a regular file, not a link or another kind of file")
    data, why = read_log(path)
    if data is None:
        stop(f"cannot check {clean(path)}: {why}")
    return data


def parse_ledger(path, data):
    """Return (the ledger's other top-level fields, its entries); stop (cannot check) when it cannot be trusted."""
    if data is None:
        return {}, []
    try:
        ledger = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        stop(f"cannot check {clean(path)}: not JSON in UTF-8")
    entries = ledger.get("entries") if isinstance(ledger, dict) else None
    if not isinstance(entries, list):
        stop(f"cannot check {clean(path)}: no \"entries\" list")
    for number, entry in enumerate(entries, 1):
        if not isinstance(entry, dict) or not isinstance(entry.get("key"), str) or entry.get("status") not in STATUSES:
            stop(f"cannot check {clean(path)}: entry {number} has no key or a status other than {', '.join(STATUSES)}")
        if entry["status"] == "rejected" and (when(entry.get("date")) is None or not entry.get("reason")):
            stop(f"cannot check {clean(path)}: entry {number} is rejected without a UTC date (YYYY-MM-DD) and a reason")
        if entry["status"] == "applied" and not entry.get("commit"):
            stop(f"cannot check {clean(path)}: entry {number} is applied without a commit")
    return {name: value for name, value in ledger.items() if name != "entries"}, entries


def ledger_state(entries, key, runs):
    """Return (note, show, add) for a row: what the ledger says, whether to print the row, whether to propose it.

    applied wins; then any rejection holds the row back unless a run has an event strictly later than the latest
    rejection; then proposed. A re-raised row is proposed again unless a proposed entry already names those runs."""
    mine = [entry for entry in entries if entry["key"] == key]
    applied = [entry for entry in mine if entry["status"] == "applied"]
    if applied:
        return f"ledger: applied in {clean(applied[-1]['commit'])}", True, False
    proposed = [entry for entry in mine if entry["status"] == "proposed"]
    rejected = [entry for entry in mine if entry["status"] == "rejected"]
    if rejected:
        latest = max(when(entry["date"], end_of_day=True) for entry in rejected)
        newer = sorted(run for run, times in runs.items() if any(when(moment) > latest for moment in times))
        if not newer:
            return "", False, False
        covered = any(set(newer) <= set(entry.get("runs") or ()) for entry in proposed)
        return f"ledger: rejected, raised again: run(s) newer than the rejection: {', '.join(newer)}", True, not covered
    if proposed:
        return f"ledger: proposed {clean(proposed[-1].get('date', ''))}".rstrip(), True, False
    return "ledger: new, proposed", True, True


@contextlib.contextmanager
def ledger_lock(path):
    """Hold the ledger's lock file beside it, so two runs never write the ledger at once (the budget lock's way)."""
    lock, last = path + ".lock", None
    for _ in range(1200):
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except OSError as error:
            if not loop_paths.lock_busy(error):
                stop(f"cannot write {clean(path)}: its lock {clean(lock)} cannot be created ({error.strerror}); "
                     "nothing written")
            last = error
            with contextlib.suppress(OSError):
                if time.time() - os.path.getmtime(lock) > 120:
                    os.remove(lock)
            time.sleep(0.05)
    else:
        stop(loop_paths.lock_message(lock, last, f"cannot write {clean(path)}: another run holds {clean(lock)}; "
                                                 "nothing written"))
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            os.remove(lock)


def decide(rows, entries):
    """Return [(row line, show)] and the entries to add, from the ledger's entries as they are now."""
    lines, added = [], []
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    for key, runs in rows:
        note, show, add = ledger_state(entries, key, runs)
        line = f"- {key}: {len(runs)} runs: {', '.join(sorted(runs))}"
        lines.append((line + (f" ({note})" if note else ""), show))
        if add:
            added.append({"key": key, "proposal": line[2:], "runs": sorted(runs), "status": "proposed", "date": today})
    return lines, added


def write_ledger(path, rows):
    """Under the lock, re-read the ledger, add the new proposed entries, and change no entry already there.

    Return (row lines, entries confirmed in the file); stop when it cannot be written or keeps changing under us."""
    with ledger_lock(path):
        for _ in range(WRITE_TRIES):
            before = ledger_bytes(path)
            top, entries = parse_ledger(path, before)
            lines, added = decide(rows, entries)
            if not added:
                return lines, []
            if ledger_bytes(path) != before:
                continue  # a person saved it meanwhile: read it again
            text = json.dumps({**top, "entries": entries + added}, indent=2, sort_keys=True) + "\n"
            try:
                write_atomic(path, text)
            except OSError as error:
                stop(f"cannot write {clean(path)}: {error.strerror}; nothing written")
            _, written = parse_ledger(path, ledger_bytes(path))
            return lines, [entry for entry in added if entry in written]
    stop(f"cannot write {clean(path)}: it changed during each of {WRITE_TRIES} tries; nothing written")


def report(seen, threshold):
    """Print what was read, what was not, the copies and the unread lines."""
    print(f"retro counts: {len(seen['logs']) - len(seen['failed'])} run log(s) read, "
          f"{len(seen['copies'])} copied log(s) counted once, {seen['unread_total']} unread line(s), "
          f"a row needs {threshold} run(s) or more")
    for place, why in seen["failed"]:
        print(f"cannot check: {place}: {why}")
    for place, first in seen["copies"]:
        print(f"duplicate: {place} holds the same events as the start of {first}: a copy of that run, counted once")
    for place, unread, total in seen["unread"]:
        for number, why in unread:
            print(f"unread: {place} line {number}: {why}")
        if total > len(unread):
            print(f"unread: {place}: {total - len(unread)} more unread line(s), not shown")


def main(argv=None):
    """Print one row per thing repeated in the threshold's number of runs or more; propose new rows in the ledger."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__, epilog=EXIT_CODES,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", help="the folder to search for run logs (run-log.jsonl), at any depth")
    parser.add_argument("--threshold", type=int, default=3, help="the fewest runs a row needs (default 3)")
    parser.add_argument("--ledger", help="a JSON ledger file (a regular file, not a link): rows not in it are added "
                                         "as proposed")
    parser.add_argument("--status", default="proposed",
                        help="the status of the entries added: only proposed; a person writes applied and rejected")
    parser.add_argument("--seconds", type=float, default=60, help="the time limit for the whole run (default 60)")
    args = parser.parse_args(argv)
    if args.status != "proposed":
        print(f"retro counts: REFUSED, nothing written (status {clean(args.status)!r}: the script adds proposed "
              "entries only; a person writes applied, with the commit, and rejected, with the date and the reason)")
        return 1
    if args.threshold < 1 or not math.isfinite(args.seconds) or args.seconds < 0:
        stop("--threshold is at least 1 and --seconds a finite number, 0 or more")
    if not os.path.isdir(args.folder):
        stop(f"cannot check: {clean(args.folder)} is not a folder")
    if args.ledger:
        parse_ledger(args.ledger, ledger_bytes(args.ledger))  # an untrusted ledger stops before any counting
    try:
        seen = count(args.folder, args.threshold, args.seconds)
    except OutOfTime:
        stop(f"cannot check {clean(args.folder)}: over the time limit of {args.seconds:g} s; "
             "nothing counted or written")
    if not seen["logs"]:
        stop(f"cannot check {clean(args.folder)}: no {LOG_NAME} under it, so there is nothing to count")
    report(seen, args.threshold)
    rows, added = seen["rows"], []
    if not args.ledger:
        lines = [(f"- {key}: {len(runs)} runs: {', '.join(sorted(runs))}", True) for key, runs in rows]
    elif seen["failed"]:
        lines, _ = decide(rows, parse_ledger(args.ledger, ledger_bytes(args.ledger))[1])
    else:
        lines, added = write_ledger(args.ledger, rows)
    for line, show in lines:
        if show:
            print(line)
    if not rows:
        print(f"no row: nothing repeated in {args.threshold} or more runs")
    print(NOT_COUNTED)
    if seen["failed"]:
        print(f"retro counts: {len(seen['failed'])} run log(s) could not be checked; the counts leave them out "
              "and the ledger is not written")
        return 2
    if args.ledger:
        held = sum(1 for _, show in lines if not show)
        if held:
            print(f"ledger: {held} row(s) not printed: rejected, and no run newer than the rejection")
        print(f"ledger: {len(added)} proposed entr{'y' if len(added) == 1 else 'ies'} added to {clean(args.ledger)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
