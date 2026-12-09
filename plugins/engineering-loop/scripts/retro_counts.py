"""Add the retro's proposed rows to a retro ledger, keeping the ledger append-only. The skill counts; this checks."""
import argparse
import contextlib
import datetime
import hashlib
import json
import math
import os
import stat
import sys
import tempfile
import time

try:
    import fcntl
except ImportError:  # Windows: msvcrt locks a byte instead; either lock goes when its process dies
    fcntl = None
    import msvcrt

import loop_paths
import person_step
from loop_md import MAX_BYTES, READ_SECONDS, console_replace, read_bounded, stop

STATUSES = ("proposed", "applied", "rejected")
LOCK_SECONDS = 30  # how long the record of known ledgers waits for another run
TERMINAL = "CON" if os.name == "nt" else "/dev/tty"  # a person at a terminal answers accept-ledger
KNOWN_NAME = "retro-ledger-seen.json"  # in the loop's home: each ledger's entry count and digest, last written
TIME_FORMAT = "%Y-%m-%d %H:%M UTC"
WRITE_TRIES = 3
MAX_TEXT = 200  # the most characters in a row's key or a run id
EXIT_CODES = """exit codes:
  0  counted: the rows were checked against the ledger and the new ones added as proposed
  1  refused: --status other than proposed; nothing written
  2  cannot check: the rows file or the ledger cannot be read or trusted, the time limit passed (waiting for the
     ledger's lock included), or the ledger cannot be written; the ledger is then left as it was. Also 2 when an
     entry written is not found in the ledger read back after the write.

The rows file is a JSON list of {"key": text, "runs": {run id: the time of that run's latest event}}: a key of 1 to 200
printable characters, once; run ids of 1 to 200 printable characters; times written YYYY-MM-DD HH:MM UTC. The skill
counts the rows; this script adds the ones the ledger does not hold. A ledger date is UTC: YYYY-MM-DD means the end of
that day, or give YYYY-MM-DD HH:MM UTC. A rejected row is printed again only for a run with an event strictly later
than the rejection. A person edits the ledger, then runs `retro_counts.py accept-ledger LEDGER` in their own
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


def printable(text):
    """Return whether a value is a string of 1 to MAX_TEXT printable characters."""
    return isinstance(text, str) and 0 < len(text) <= MAX_TEXT and text.isprintable()


def load_rows(path):
    """Return [(key, {run id: time})] from the skill's rows file, largest first; stop (cannot check) when any part of
    it is not in the form the usage text gives. The rows are the skill's count; their form is checked here."""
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
        if not printable(row["key"]):
            stop(f"{where}: key is not 1 to {MAX_TEXT} printable characters")
        if row["key"] in found:
            stop(f"{where}: key {clean(row['key'])!r} is listed twice")
        runs = row["runs"]
        if not isinstance(runs, dict) or not runs:
            stop(f"{where}: runs is not a non-empty object of run id and time")
        for run, moment in runs.items():
            if not printable(run):
                stop(f"{where}: a run id is not 1 to {MAX_TEXT} printable characters")
            if not isinstance(moment, str) or len(moment) != 20 or when(moment) is None:
                stop(f"{where}: the time of run {clean(run)!r} is not written {TIME_FORMAT}")
        found[row["key"]] = runs
    return sorted(found.items(), key=lambda row: (-len(row[1]), row[0]))


def parser_for():
    """Return the command line's parser."""
    parser = argparse.ArgumentParser(description=__doc__, epilog=EXIT_CODES,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    ledger = sub.add_parser("ledger", help="add the rows not in a ledger as proposed", epilog=EXIT_CODES,
                            formatter_class=argparse.RawDescriptionHelpFormatter)
    ledger.add_argument("ledger", help="a JSON ledger file (a regular file, not a link)")
    ledger.add_argument("--rows", required=True, help="the rows file the skill wrote (form below)")
    ledger.add_argument("--status", default="proposed",
                        help="the status of the entries added: only proposed; a person writes applied and rejected")
    ledger.add_argument("--seconds", type=float, default=60, help="the time limit for the whole run (default 60)")
    accept = sub.add_parser("accept-ledger", help="a person's step, at their own terminal: record the ledger as it is "
                                                   "now, after their edit; it asks for the entry count")
    accept.add_argument("ledger", help="the ledger a person edited")
    return parser


def main(argv=None):
    """Check the rows file; add the rows the ledger lacks as proposed; print each row with what the ledger says."""
    console_replace()
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["accept-ledger"] and not {"-h", "--help"} & set(argv):
        return accept_ledger(argv)
    args = parser_for().parse_args(argv)
    if args.status != "proposed":
        print(f"retro counts: REFUSED, nothing written (status {clean(args.status)!r}: the script adds proposed "
              "entries only; a person writes applied, with the commit, and rejected, with the date and the reason)")
        return 1
    if not math.isfinite(args.seconds) or args.seconds < 0:
        stop("cannot check: give --seconds a finite number, 0 or more")
    deadline = time.monotonic() + args.seconds
    check_ledger_path(args.ledger)
    parse_ledger(args.ledger, ledger_bytes(args.ledger))  # an untrusted ledger stops before anything is written
    rows = load_rows(args.rows)
    lines, added, confirmed = write_ledger(args.ledger, rows, deadline)
    for line, show in lines:
        if show:
            print(line)
    if not rows:
        print("no row: the rows file holds none, nothing to add")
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
