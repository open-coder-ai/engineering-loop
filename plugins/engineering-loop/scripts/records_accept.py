"""A person's step: take a project's notes as they are as the copy the loop's home keeps (records_witness).

`accept-notes --repo DIR` is for a copy that cannot vouch for the notes: it is gone, older than they are or damaged, or
it holds a log line that is no event. It shows each approval and tests lock, keeps the old copy aside and makes a new
one. In an agent's shell it runs only on a grant from the app's permission prompt (person_step)."""
import argparse
import hashlib
import json
import os
import sys
import time

import check_backlog
import loop_paths
import person_step
import records_place
import records_witness as witness
import records_witness_files as notes
from collect_run_summary_log import parse_event
from loop_md import clean_text, console_replace
from records_witness_store import HINT, RECORDS, Unvouched

NONE = ("accept-notes: nothing to take in {top}: the loop's home has a good copy of these notes, or there is nothing "
        "in them to vouch for. What was changed by hand is put back at the next step")
NOT_HERE = "accept-notes: {repo} has no notes of the loop's inside it, so there is nothing to take"
KEPT = " The old copy is kept in {folder}."


class Fresh(witness.Turn):
    """The first look of a new copy: it takes what is there."""

    def opened(self):
        """Make the copy, whatever lies in the notes."""
        self.store.make()
        return {}


def place_for(repo):
    """Return the place of the notes inside a project, named by the project or by the notes' own folder, else None."""
    top = os.path.abspath(os.path.expanduser(repo))
    if os.path.basename(top) == records_place.FOLDER:
        top = os.path.dirname(top)
    root = loop_paths.production_root(top)
    if not root:
        return None
    return notes.place_of(loop_paths.home(), os.path.join(records_place.main_root(root), records_place.FOLDER))


def split(data):
    """Return (the lines of a run log that are events, [(number, line) of those that are not])."""
    good, bad = [], []
    for number, line in enumerate(data.split(b"\n"), 1):
        if not line.strip():
            continue
        try:
            event = parse_event(line.decode("utf-8"))
        except UnicodeDecodeError:
            event = None
        good.append(line.rstrip(b"\r") + b"\n") if event else bad.append((number, line))
    return good, bad


def said_of(base, data):
    """Return what the step says of one approval, tests lock or run log, '' for a log with nothing to say."""
    if base == notes.LOG:
        count = len(split(data)[1])
        return f"{count} line(s) that are no event, dropped and kept aside" if count else ""
    try:
        record = json.loads(data.decode("utf-8"))
        if base == "approval.json":
            files = len(record["files"])
            who = record.get("by") or record.get("approved_by") or "nobody named"
            return f"by {who}, {record.get('at') or record.get('approved_at') or 'no date'}, {files} file(s)"
        tasks = {task: ", ".join(sorted(one["files"])) for task, one in record["tasks"].items()}
        return "tasks " + ("; ".join(f"{task} ({files})" for task, files in sorted(tasks.items())) or "none")
    except (ValueError, KeyError, TypeError, AttributeError):
        return "not readable as written by the loop"


def listing(top):
    """Return a line for each approval, tests lock and damaged run log in the notes."""
    lines = []
    for name, data in sorted(notes.on_disk(top).items()):
        base = name.split("/")[-1]
        if base not in ("approval.json", "tests-lock.json", notes.LOG):
            continue
        if said := said_of(base, data) if data is not None else "not a plain file, not taken":
            lines.append(clean_text(f"{name}: {said}")[:400])
    return lines


def shown(repo):
    """Return the lines the permission prompt adds for a project named by its full path."""
    place = place_for(repo) if os.path.isabs(os.path.expanduser(repo)) else None
    return listing(place.top) if place else []


def trouble(place):
    """Return why the copy cannot vouch for the notes, or ''."""
    store = place.store
    try:
        refs = store.refs() if store.there() else {}
        if RECORDS not in refs:
            return "no copy" if notes.unknown(notes.on_disk(place.top)) else ""
        store.contents(store.listed().values())
    except Unvouched:
        return "damaged copy"
    noted = (notes.bytes_of(os.path.join(place.top, ".git", HINT)) or b"").decode("ascii", "replace").strip()
    return "older copy" if store.newer(noted, refs[RECORDS]) else ""


def bad_logs(place):
    """Return the run logs in the notes that hold a line that is no event."""
    return [name for name, data in sorted(notes.on_disk(place.top).items())
            if name.split("/")[-1] == notes.LOG and data and split(data)[1]]


def take(place):
    """Keep the old copy aside and make a new one of what is there; return the folder it is kept in, or ''."""
    old = ""
    if place.store.there():
        old = f"{place.store.path}-before-{time.strftime('%Y-%m-%d-%H%M%S')}-{os.getpid()}"
        os.rename(place.store.path, old)
    turn = Fresh(place, "accept-notes")
    turn.taken()
    turn.noted()
    return old


def mend(name):
    """Return the change that drops the lines of a log that are no event and records each drop."""
    def edit(turn, _, __):
        """Keep the log as it was, then write it without those lines."""
        data = turn.disk.get(name) or b""
        good, bad = split(data)
        if not bad:
            return {}
        notes.put_file(turn.store.new_found(), name, data)
        rows = [json.dumps({"kind": "repair", "time": loop_paths.utc_now(), "line": number, "dropped_bytes": len(line),
                            "dropped_sha256": hashlib.sha256(line).hexdigest()}, sort_keys=True) + "\n"
                for number, line in bad]
        return {name: b"".join(good) + "".join(rows).encode("utf-8")}
    return edit


def accept(repo, argv):
    """Show what lies in the notes and take it as the copy; return the exit code."""
    place = place_for(repo)
    if place is None:
        print(NOT_HERE.format(repo=repo))
        return 2
    with place.store.turn():
        why = trouble(place)
    if not why and not bad_logs(place):
        print(NONE.format(top=place.top))
        return 1
    signal = check_backlog.agent_signal()  # the grant is spent only once there is something to take
    if signal:
        refused = person_step.use_grant("records_accept.py", argv)
        if refused:
            print(person_step.refusal("accept-notes", signal, refused))
            return 1
    for line in listing(place.top):
        print(line)
    old = ""
    if why:
        with place.store.turn():
            old = take(place)
    for name in bad_logs(place):
        witness.looked(loop_paths.home(), os.path.join(place.top, name), "accept-notes", mend(name))
    print(f"accept-notes: the notes in {place.top} are now the loop's copy. Run the step you were on again."
          + (KEPT.format(folder=old) if old else ""))
    return 0


def main(argv=None):
    """Run accept-notes."""
    console_replace()
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    step = commands.add_parser("accept-notes", help="a person's step: take the notes as they are as the loop's copy")
    step.add_argument("--repo", default=".", help="the project (default: current directory)")
    args = parser.parse_args(argv)
    try:
        return accept(args.repo, argv)
    except (loop_paths.NotSet, OSError) as error:
        print(f"error: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
