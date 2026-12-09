"""Add the retro's proposed rows to a retro ledger, keeping the ledger append-only. The skill counts; this checks."""
import argparse
import codecs
import contextlib
import datetime
import hashlib
import json
import math
import os
import re
import stat
import sys
import tempfile
import time

try:
    import fcntl
except ImportError:  # Windows: msvcrt locks a byte instead; either lock goes when its process dies
    fcntl = None
    import msvcrt

from collect_run_summary import REQUIRED
import loop_paths
import person_step
from loop_md import MAX_BYTES, READ_SECONDS, console_replace, read_bounded, stop

LOG_NAME = "run-log.jsonl"
STATUSES = ("proposed", "applied", "rejected")
SHOWN_UNREAD = 20  # unread lines printed per log; the rest of that log's unread lines are counted on one line
LOCK_SECONDS = 30  # how long the record of known ledgers waits for another run
TERMINAL = "CON" if os.name == "nt" else "/dev/tty"  # a person at a terminal answers accept-ledger
KNOWN_NAME = "retro-ledger-seen.json"  # in the loop's home: each ledger's entry count and digest, last written
TIME_FORMAT = "%Y-%m-%d %H:%M UTC"
WRITE_TRIES = 3
NOT_COUNTED = ("not counted: the same check-pack item with a blocking finding, and the pack item of a withdrawal: "
               "the run log records no check-pack item (collect_run_summary.py has no field for one)")
MAX_TEXT = 200  # the most characters in a row's key or a run id
# a whole folder name that holds copies of runs, never a run itself: checked only between the folder given and a spec
# folder, never on the spec folder (an item's slug such as 002-fix-copy or 011-copy) nor above the folder given
CONTAINER = re.compile(r"(?i)^(?:backups?|bak|bkp|copies|snapshots?|copy(?:[ _-]?\d+)?|backup[ _-]\d[\w.-]*)$")
# an ending a copy tool adds to a folder's name; a copy only when the name without it is a sibling run folder
COPY_ENDING = re.compile(r"(?i)^(?P<base>.+?)(?:\.(?:bak|old|orig)|~| copy(?: \d+)?| - copy(?: \(\d+\))?| \(\d+\))$")
STRINGS = ("fingerprint", "policy", "agent", "reply", "findings_file", "time")
TIME_SHAPE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC$")  # no double space, no one-digit day
EXIT_CODES = """exit codes:
  0  counted: the rows were checked against the run logs and the ledger, and the new ones added as proposed
  1  refused: --status other than proposed; nothing written
  2  cannot check: no folder, no run log under it, a log or the ledger cannot be read or trusted, a row is not in
     the form below, names a run that is not a run here, has a time the log does not give, or has fewer runs than
     --threshold, the time limit passed (waiting for the ledger's lock included), or the ledger cannot be written; the
     ledger is then left as it was. Also 2 when an entry written is not found in the ledger read back after the write.

The skill reads the logs and chooses which lines are one problem (the key); this script decides everything else.
A run is one run log at [spec folder]/.run/run-log.jsonl, the one place collect_run_summary.py writes it. A log is
not counted, and is named on a not a run: line, when it is told apart as a copy by its path, never by its events:
  - it is not in a folder named .run (a log copied beside .run or into .run/backup);
  - a folder between the folder given and its spec folder has, as its whole name, one of backup, backups, bak,
    bkp, copies, snapshot, snapshots, copy, copy N or backup-[date] (never a spec folder's own name: 002-fix-copy is
    a run);
  - its spec folder's name is a sibling run folder's name plus a copy ending (.bak, .old, .orig, ~, " copy",
    " copy N", " - Copy", " - Copy (N)" or " (N)"): 001-a.bak beside 001-a is a copy, 020-tests.bak alone is a run;
  - its spec folder is inside another counted run's spec folder;
  - it is the same file as a log counted before it (a hard link).
Two runs whose logs hold the same events are two runs. A line whose time is not in the writer's form is unread. A log
over 2 MB or not a regular file cannot be checked: nothing is written. Each counted run is printed as a run: line
with its latest event time.

The rows file is a JSON list of {"key": text, "runs": {run id: that run's latest event time}}: a key of 1 to 200
printable characters, once, not holding "(ledger:"; run ids as the run: lines print them, none holding a comma;
times written like 2026-12-01 10:00 UTC (year-month-day hour:minute, two digits each, then UTC) that the log gives.
A row needs --threshold distinct runs (default 3, at least 1). A ledger date is UTC: YYYY-MM-DD means the end of that
day, or give YYYY-MM-DD HH:MM UTC. A rejected row is printed again only for a run with an event strictly later than
the rejection. A person edits the ledger, then runs `retro_counts.py accept-ledger LEDGER` in their own
terminal."""



def clean(text):
    """Return text with every character that is not printable (a newline, ESC, NUL, U+202E) and the backslash escaped,
    so a value from a log or a path stays on one line and prints nothing but itself."""
    return "".join("\\\\" if char == "\\" else char if char.isprintable()
                   else char.encode("unicode_escape").decode("ascii") for char in str(text))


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


def folder_id(folder, path):
    """Return a log's place: its spec folder (the folder holding .run) relative to the folder given, escaped."""
    parent = os.path.dirname(path)
    if os.path.basename(parent) == ".run":
        parent = os.path.dirname(parent)
    relative = os.path.relpath(parent, folder).replace(os.sep, "/")
    return clean(relative if relative != "." else os.path.basename(os.path.abspath(folder)) or ".")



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
    lines = data.split(b"\n")
    for number, raw in enumerate(lines, 1):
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
        if number == len(lines):
            why += "; the last line has no line end: the writer may have stopped mid-line"
        if len(unread) < SHOWN_UNREAD:
            unread.append((number, why))
    return events, unread, total


def copy_by_name(folder, spec):
    """Return why a spec folder is a copy by its path's names (the rules in the usage text), or ''."""
    names = os.path.relpath(spec, folder).replace(os.sep, "/").split("/")
    held = [name for name in names[:-1] if CONTAINER.match(name)]
    if held:
        return f"inside a folder of copies, {clean(held[0])!r}"
    ending = COPY_ENDING.match(names[-1])
    if ending and os.path.isfile(os.path.join(os.path.dirname(spec), ending.group("base"), ".run", LOG_NAME)):
        return f"a copy of the run folder beside it, {clean(ending.group('base'))!r}, by its name {clean(names[-1])!r}"
    return ""


def copy_reasons(folder, paths):
    """Return {path: why it is a copy, not a run} for the logs the path rules (in the usage text) set aside."""
    why, specs, files = {}, {}, {}
    for path in paths:
        parent = os.path.dirname(path)
        if os.path.basename(parent) != ".run":
            why[path] = "not in a .run folder, where the writer keeps a live run's log"
            continue
        spec = os.path.dirname(parent)
        named = copy_by_name(folder, spec)
        if named:
            why[path] = named
        else:
            specs[path] = os.path.normcase(os.path.abspath(spec))
    for path, spec in specs.items():
        inside = [other for other in specs.values() if spec.startswith(other + os.sep)]
        if inside:
            why[path] = f"inside the run folder {folder_id(folder, os.path.join(min(inside), '.run', LOG_NAME))}"
            continue
        with contextlib.suppress(OSError):
            node = os.lstat(path)
            if node.st_ino == 0:
                continue  # a file system with no inode numbers: no hard link can be told
            first = files.setdefault((node.st_dev, node.st_ino), path)
            if first != path:
                why[path] = f"the same file as {folder_id(folder, first)} (a hard link)"
    return why


def count(folder, deadline):
    """Read the run logs under the folder; return what was read, what was not, and each run's latest event time."""
    seen = {"logs": find_logs(folder, deadline), "failed": [], "unread": [], "unread_total": 0, "copies": [],
            "runs": {}}
    copies = copy_reasons(folder, seen["logs"])
    for path in seen["logs"]:
        place = folder_id(folder, path)
        if path in copies:
            seen["copies"].append((place, copies[path]))
            continue
        data, why = read_log(path)
        if data is None:
            seen["failed"].append((place, why))
            continue
        events, unread, total = parse_log(data, deadline)
        seen["unread"].append((place, unread, total))
        seen["unread_total"] += total
        if events:
            seen["runs"][place] = max((event["time"] for event in events), key=when)
    return seen


def check_ledger_path(path):
    """Stop when the ledger's path goes through a linked folder, or the ledger has another name (a hard link)."""
    folder = os.path.dirname(os.path.abspath(path))
    while True:
        if os.path.islink(folder):
            stop(f"cannot check {clean(path)}: its folder {clean(folder)} is a link; give the real path")
        upper = os.path.dirname(folder)
        if upper == folder:
            break
        folder = upper
    with contextlib.suppress(FileNotFoundError):
        if os.lstat(path).st_nlink > 1:
            stop(f"cannot check {clean(path)}: the ledger has another name (a hard link); give it one name only")


def entries_digest(entries):
    """Return the sha256 of a list of entries as JSON with sorted keys."""
    return hashlib.sha256(json.dumps(entries, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def known_path():
    """Return the file in the loop's home that keeps what each ledger held when this script last wrote it."""
    return os.path.join(loop_paths.home(), KNOWN_NAME)


def known_ledgers():
    """Return the record of known ledgers, {}; stop when the record cannot be read: it is not guessed."""
    try:
        with open(known_path(), encoding="utf-8") as handle:
            found = json.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as error:
        stop(f"cannot check the ledger: its record {KNOWN_NAME} in the loop's home cannot be read ({error}); "
             "a person fixes or removes it")
    return found if isinstance(found, dict) else stop(f"cannot check the ledger: {KNOWN_NAME} is not an object")


def remember(path, entries, confirmed=False):
    """Record the ledger's entry count and digest, the state the next run checks against. The whole read, change and
    replace of the record is under one lock, so two ledgers cannot lose an entry. Unless a person confirmed it
    (accept_ledger, at a terminal), the entries must be what the record already allows: a shorter or changed
    ledger stops here. This is a guard against a slip, not a wall against code run in this process."""
    where = known_path()
    os.makedirs(os.path.dirname(where), exist_ok=True)
    with ledger_lock(where, time.monotonic() + LOCK_SECONDS):
        if not confirmed:
            check_append_only(path, entries)
        held = known_ledgers()
        held[os.path.realpath(path)] = {"entries": len(entries), "digest": entries_digest(entries)}
        handle, temporary = tempfile.mkstemp(dir=os.path.dirname(where), prefix=".write-", suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
                json.dump(held, out, indent=1, sort_keys=True)
            os.replace(temporary, where)
        except BaseException:
            with contextlib.suppress(OSError):
                os.remove(temporary)
            raise


def check_append_only(path, entries):
    """Stop when the ledger is not what this script last wrote and a person last accepted: fewer entries, or the
    old entries changed. A ledger the record has not seen passes (the first write records it). A ledger is only
    added to; a person who edited it runs `retro_counts.py accept-ledger <ledger>` in their own terminal."""
    held = known_ledgers().get(os.path.realpath(path))
    if not isinstance(held, dict):
        return
    count = held.get("entries")
    if not isinstance(count, int) or isinstance(count, bool) or count < 0 or not isinstance(held.get("digest"), str):
        stop(f"cannot check {clean(path)}: its record in {KNOWN_NAME} is not readable; a person fixes or removes it")
    if len(entries) < count:
        stop(f"cannot check {clean(path)}: ledger shortened: it holds {len(entries)} entr"
             f"{'y' if len(entries) == 1 else 'ies'}, and {count} were last written or accepted; the ledger is only "
             "added to. A person restores it, or accepts the edit: retro_counts.py accept-ledger <ledger>")
    if entries_digest(entries[:count]) != held["digest"]:
        stop(f"cannot check {clean(path)}: ledger changed: an entry written earlier differs from what was last "
             "written or accepted; the ledger is only added to. A person restores it, or accepts the edit: "
             "retro_counts.py accept-ledger <ledger>")


def at_terminal(prompt):
    """Return what a person types at the controlling terminal after the prompt, or None when there is no terminal.
    The answer is read from the terminal itself, never from stdin or an environment variable."""
    try:
        descriptor = os.open(TERMINAL, os.O_RDWR)
    except OSError:
        return None
    try:
        os.write(descriptor, prompt.encode("utf-8"))
        typed = b""
        while not typed.endswith(b"\n"):
            more = os.read(descriptor, 256)
            if not more or len(typed) > 4096:
                break
            typed += more
        return typed.decode("utf-8", "replace").strip()
    except OSError:
        return None
    finally:
        os.close(descriptor)


def accept_ledger(argv):
    """A person's step: record the ledger as it is now, after their edit; return the exit code.

    It needs a person in the code itself: the ledger's entry count is typed at the terminal, and with no terminal or
    another number it refuses (exit 2) and the record is left as it was. The gate's person-step prompt is a second
    layer, not the only one."""
    import check_backlog
    if len(argv) != 2:
        print("usage: retro_counts.py accept-ledger LEDGER")
        return 2
    signal = check_backlog.agent_signal()
    if signal:
        why = person_step.use_grant("retro_counts.py", argv)
        if why:
            print(person_step.refusal("accept-ledger", signal, why))
            return 1
    check_ledger_path(argv[1])
    data = ledger_bytes(argv[1])
    if data is None:
        stop(f"cannot check {clean(argv[1])}: there is no ledger to accept")
    entries = parse_ledger(argv[1], data)[1]
    answer = at_terminal(f"accept-ledger: {clean(argv[1])} holds {len(entries)} entries. A person accepts it by "
                         f"typing that number: ")
    if answer is None:
        print("accept-ledger: REFUSED, nothing recorded: it needs a person at a terminal to type the entry count, "
              "and this process has none")
        return 2
    if answer != str(len(entries)):
        print("accept-ledger: REFUSED, nothing recorded: that is not the ledger's entry count")
        return 2
    remember(argv[1], entries, confirmed=True)
    print(f"accept-ledger: recorded {clean(argv[1])} as it is now")
    return 0


def snapshot(path):
    """Return what tells a save of the file apart: (size, mtime_ns, inode, device), or None when there is none."""
    try:
        node = os.lstat(path)
    except FileNotFoundError:
        return None
    return node.st_size, node.st_mtime_ns, node.st_ino, node.st_dev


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
    """Return (note, show, add) for a row (runs: run id -> time of its latest event): what the ledger says, whether to
    print the row, whether to propose it.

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
        newer = sorted(run for run, moment in runs.items() if when(moment) > latest)
        if not newer:
            return "", False, False
        covered = any(set(newer) <= set(entry.get("runs") or ()) for entry in proposed)
        return f"ledger: rejected, raised again: run(s) newer than the rejection: {', '.join(newer)}", True, not covered
    if proposed:
        return f"ledger: proposed {clean(proposed[-1].get('date', ''))}".rstrip(), True, False
    return "ledger: new, proposed", True, True


def try_lock(descriptor):
    """Take an exclusive lock on the open file without waiting; the system drops it when the holder's process ends."""
    try:
        if fcntl:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        return True
    except OSError:
        return False


@contextlib.contextmanager
def ledger_lock(path, deadline):
    """Hold the lock on the file beside the ledger until the deadline at most. A live holder is waited for; a holder
    that died left no lock, as the system drops it, so a lock file left behind does not block the next run."""
    lock = path + ".lock"
    while True:
        try:
            descriptor = os.open(lock, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
        except OSError as error:
            stop(f"cannot write {clean(path)}: its lock {clean(lock)} cannot be opened ({error.strerror}); "
                 "nothing written")
        if try_lock(descriptor):
            try:
                held, there = os.fstat(descriptor), os.lstat(lock)
                if (held.st_dev, held.st_ino) == (there.st_dev, there.st_ino):
                    break  # the file locked is still the one at the path, not one an earlier holder removed
            except OSError:
                pass
        os.close(descriptor)
        if time.monotonic() > deadline:
            stop(f"cannot write {clean(path)}: another run held {clean(lock)} until the time limit; nothing written")
        time.sleep(0.05)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            os.remove(lock)
        os.close(descriptor)


def decide(rows, entries):
    """Return [(row line, show)] and the entries to add, from the ledger's entries as they are now."""
    lines, added = [], []
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    for key, runs in rows:
        note, show, add = ledger_state(entries, key, runs)
        line = f"- {clean(key)}: {len(runs)} runs: {', '.join(clean(run) for run in sorted(runs))}"
        lines.append((line + (f" ({note})" if note else ""), show))
        if add:
            added.append({"key": key, "proposal": line[2:], "runs": sorted(runs), "status": "proposed", "date": today})
    return lines, added


def replace_if_unchanged(path, text, seen):
    """Write the text to a file beside the ledger, then put it in the ledger's place only if the ledger is still the
    file read (size, mtime_ns, inode): return whether it was put there. The window left is that check and the rename."""
    handle, temporary = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), prefix=".write-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
            out.write(text)
        os.chmod(temporary, stat.S_IMODE(os.lstat(path).st_mode) if seen else 0o600)  # new: owner only
        if snapshot(path) != seen:
            os.remove(temporary)
            return False
        os.replace(temporary, path)
        return True
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(temporary)
        raise


def write_ledger(path, rows, deadline):
    """Under the lock, re-read the ledger, add the new proposed entries, and change no entry already there.

    Return (row lines, entries meant, entries found in the file after the write); stop when it cannot be written or
    keeps changing under us."""
    with ledger_lock(path, deadline):
        for _ in range(WRITE_TRIES):
            seen = snapshot(path)  # a save after this, while reading included, fails the check before the rename
            before = ledger_bytes(path)
            top, entries = parse_ledger(path, before)
            check_append_only(path, entries)
            lines, added = decide(rows, entries)
            if not added:
                return lines, [], []
            text = json.dumps({**top, "entries": entries + added}, indent=2, sort_keys=True) + "\n"
            if len(text.encode("utf-8")) > MAX_BYTES:
                stop(f"cannot write {clean(path)}: with the new entries it would be over "
                     f"{MAX_BYTES // 1024 // 1024} MB, more than this script reads back; nothing written")
            try:
                if not replace_if_unchanged(path, text, seen):
                    continue  # a person saved it meanwhile: read it again and add to what they saved
            except OSError as error:
                stop(f"cannot write {clean(path)}: {error.strerror}; nothing written")
            _, written = parse_ledger(path, ledger_bytes(path))
            remember(path, written)
            return lines, added, [entry for entry in added if entry in written]
    stop(f"cannot write {clean(path)}: it changed during each of {WRITE_TRIES} tries; nothing written")


def printable(text, separators=False):
    """Return whether a value is a string of 1 to MAX_TEXT printable characters (and, for a run id, with no comma)."""
    return isinstance(text, str) and 0 < len(text) <= MAX_TEXT and text.isprintable() and not (
        separators and "," in text)


def load_rows(path):
    """Return [(key, {run id: time})] from the skill's rows file, largest first; stop (cannot check) when any part of
    it is not in the form the usage text gives. Which lines are one problem is the skill's choice; the form is not."""
    data, why = read_log(path)
    if data is None:
        stop(f"cannot check {clean(path)}: {why}")
    try:
        rows = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        stop(f"cannot check {clean(path)}: not JSON in UTF-8")
    if not isinstance(rows, list):
        stop(f"cannot check {clean(path)}: not a list of rows")
    found = {}
    for number, row in enumerate(rows, 1):
        where = f"cannot check {clean(path)}: row {number}"
        if not isinstance(row, dict) or set(row) != {"key", "runs"}:
            stop(f"{where} is not an object with key and runs")
        if not printable(row["key"]) or "(ledger:" in row["key"]:
            stop(f"{where}: key is not 1 to {MAX_TEXT} printable characters, or it holds \"(ledger:\"")
        if row["key"] in found:
            stop(f"{where}: key {clean(row['key'])!r} is listed twice")
        runs = row["runs"]
        if not isinstance(runs, dict) or not runs:
            stop(f"{where}: runs is not a non-empty object of run id and time")
        for run, moment in runs.items():
            if not printable(run, separators=True):
                stop(f"{where}: a run id is not 1 to {MAX_TEXT} printable characters without a comma")
            if not isinstance(moment, str) or not TIME_SHAPE.match(moment) or when(moment) is None:
                stop(f"{where}: the time of run {clean(run)!r} is not written like 2026-12-01 10:00 UTC "
                     "(year-month-day hour:minute, two digits each, then UTC)")
        found[row["key"]] = runs
    return sorted(found.items(), key=lambda row: (-len(row[1]), row[0]))


def check_rows(path, rows, seen, threshold):
    """Stop unless every row has threshold distinct runs, each a counted run here, with the time its log gives."""
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    aside = dict(seen["copies"])
    for key, runs in rows:
        where = f"cannot check {clean(path)}: row {clean(key)!r}"
        if len(runs) < threshold:
            stop(f"{where} has {len(runs)} run(s), fewer than --threshold {threshold}")
        for run, moment in runs.items():
            if run in aside:
                stop(f"{where}: {clean(run)!r} is not a run: {aside[run]}")
            if run not in seen["runs"]:
                stop(f"{where}: {clean(run)!r} is not a run with a log read here")
            if moment != seen["runs"][run]:
                stop(f"{where}: the time of run {clean(run)!r} is {clean(moment)}, but its log's latest event is "
                     f"{seen['runs'][run]}")
            if when(moment) > now:
                stop(f"{where}: the time of run {clean(run)!r} is in the future")


def report(seen, threshold):
    """Print what was read, what was not, the copies, the unread lines and each run with its latest event time."""
    print(f"retro counts: {len(seen['logs']) - len(seen['failed']) - len(seen['copies'])} run log(s) read, "
          f"{len(seen['copies'])} log(s) set aside as copies by their path, {seen['unread_total']} unread line(s), "
          f"a row needs {threshold} run(s) or more")
    for place, why in seen["failed"]:
        print(f"cannot check: {place}: {why}")
    for place, why in seen["copies"]:
        print(f"not a run: {place}: {why}")
    for place, unread, total in seen["unread"]:
        for number, why in unread:
            print(f"unread: {place} line {number}: {why}")
        if total > len(unread):
            print(f"unread: {place}: {total - len(unread)} more unread line(s), not shown")
    for place, moment in sorted(seen["runs"].items()):
        print(f"run: {place} {moment}")


def parser_for():
    """Return the command line's parser."""
    parser = argparse.ArgumentParser(description=__doc__, epilog=EXIT_CODES,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    ledger = sub.add_parser("ledger", help="check rows against the run logs; add the new ones as proposed",
                            epilog=EXIT_CODES, formatter_class=argparse.RawDescriptionHelpFormatter)
    ledger.add_argument("ledger", help="a JSON ledger file (a regular file, not a link)")
    ledger.add_argument("--rows", required=True, help="the rows file the skill wrote ([] lists the runs only)")
    ledger.add_argument("--logs", required=True, help="the folder to search for run logs (run-log.jsonl), any depth")
    ledger.add_argument("--threshold", type=int, default=3, help="the fewest runs a row needs (default 3)")
    ledger.add_argument("--status", default="proposed",
                        help="the status of the entries added: only proposed; a person writes applied and rejected")
    ledger.add_argument("--seconds", type=float, default=60, help="the time limit for the whole run (default 60)")
    accept = sub.add_parser("accept-ledger", help="a person's step, at their own terminal: record the ledger as it is "
                                                   "now, after their edit; it asks for the entry count")
    accept.add_argument("ledger", help="the ledger a person edited")
    return parser


def main(argv=None):
    """Read the run logs, check the rows against them, add the rows the ledger lacks as proposed, print each row."""
    console_replace()
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["accept-ledger"] and not {"-h", "--help"} & set(argv):
        return accept_ledger(argv)
    args = parser_for().parse_args(argv)
    if args.status != "proposed":
        print(f"retro counts: REFUSED, nothing written (status {clean(args.status)!r}: the script adds proposed "
              "entries only; a person writes applied, with the commit, and rejected, with the date and the reason)")
        return 1
    if args.threshold < 1 or not math.isfinite(args.seconds) or args.seconds < 0:
        stop("--threshold is at least 1 and --seconds a finite number, 0 or more")
    if not os.path.isdir(args.logs):
        stop(f"cannot check: {clean(args.logs)} is not a folder")
    deadline = time.monotonic() + args.seconds
    check_ledger_path(args.ledger)
    parse_ledger(args.ledger, ledger_bytes(args.ledger))  # an untrusted ledger stops before anything is written
    rows = load_rows(args.rows)
    try:
        seen = count(args.logs, deadline)
    except OutOfTime:
        stop(f"cannot check {clean(args.logs)}: over the time limit of {args.seconds:g} s; nothing counted or written")
    if not seen["logs"]:
        stop(f"cannot check {clean(args.logs)}: no {LOG_NAME} under it, so there is nothing to count")
    report(seen, args.threshold)
    if seen["failed"]:
        with ledger_lock(args.ledger, deadline):  # the ledger is checked wherever it is read
            check_append_only(args.ledger, parse_ledger(args.ledger, ledger_bytes(args.ledger))[1])
        print(f"retro counts: {len(seen['failed'])} run log(s) could not be checked; nothing is written")
        return 2
    check_rows(args.rows, rows, seen, args.threshold)
    lines, added, confirmed = write_ledger(args.ledger, rows, deadline)
    for line, show in lines:
        if show:
            print(line)
    if not rows:
        print(f"no row: nothing repeated in {args.threshold} or more runs")
    print(NOT_COUNTED)
    held = sum(1 for _, show in lines if not show)
    if held:
        print(f"ledger: {held} row(s) not printed: rejected, and no run newer than the rejection")
    print(f"ledger: {len(confirmed)} proposed entr{'y' if len(confirmed) == 1 else 'ies'} added to "
          f"{clean(args.ledger)}")
    if len(confirmed) < len(added):
        print(f"ledger: {len(added) - len(confirmed)} entr{'y' if len(added) - len(confirmed) == 1 else 'ies'} "
              "written but not found in the file after the write; check it")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
