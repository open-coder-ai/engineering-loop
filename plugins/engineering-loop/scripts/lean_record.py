"""The lean run's record, kept in the loop's home where the gate refuses every session a write; one a spec folder.

The loop's own steps call `start`, `put`, `get` and `is_lean`; the gate reads it (gate_rules_lean). It has one command,
`accept-row SPEC --row ID --reason TEXT`, a person's step (person_step) that accepts one blocking row of the reader for
the tree the facts are of. Nothing else writes it from a command line.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time

import check_backlog_scope
import close_witness
import gate_records
import loop_paths
import person_step
from gate_base import git
from loop_paths_records import sandbox_held
from loop_md import console_replace, stop

KEY = "lean"  # a key of close_witness.path()
NAMES = ("points", "choice", "flags", "facts", "reader", "tries", "step", "pr", "seen_red", "modules",
         "settings", "told")  # not `wishes`
BUILDING = ("build", "fix", "reader", "end")  # the steps a commit is allowed in
END = "end"  # the only step of a push and a pull request
NOT_READ = {"level": "BLOCK", "file": "", "line": 0, "says": "no reader has read the change", "input": ""}
OTHER = ("spec.md", "plan.md", "approval.json", "item.json")  # any of these makes the folder another kind of run
QUICK_KEYS = ("quick_started", "quick_approved", "quick_trigger")


def points_path(spec_dir):
    """Return the run's points.md."""
    return os.path.join(spec_dir, ".run", "points.md")


def points_digest(spec_dir):
    """Return the sha256 of points.md (line ends made plain), or None when it cannot be read."""
    try:
        with open(points_path(spec_dir), "rb") as handle:
            return hashlib.sha256(handle.read().replace(b"\r\n", b"\n")).hexdigest()
    except OSError:
        return None


def entry(spec_dir):
    """Return the folder's record, or None; stop (exit 2) when the record is unreadable."""
    try:
        found = close_witness.held().get(KEY, {}).get(os.path.realpath(spec_dir))
        if found is None and loop_paths.SANDBOX_LINKS:  # a dry run driven by hand records in its own loop home
            found = sandbox_held(loop_paths.home(), gate_records.ACCEPT_RECORD, KEY, spec_dir)
    except (ValueError, TypeError, AttributeError) as error:
        stop(f"cannot read the lean run's record in the loop's home ({error}); a person fixes or removes it")
    if found is not None and not (isinstance(found, dict) and isinstance(found.get("base"), str)):
        stop("the lean run's record in the loop's home is not one; a person fixes or removes it")
    return found


def is_lean(spec_dir):
    """Say whether the spec folder is a lean run; an unreadable record stops, it is never "no"."""
    return entry(spec_dir) is not None


def mixed(spec_dir):
    """Return what says the folder is also another kind of run, or []."""
    found = [name for name in OTHER if os.path.exists(os.path.join(spec_dir, name))]
    if os.path.exists(os.path.join(spec_dir, ".run", "critic-review.json")):
        found.append(".run/critic-review.json")
    real = os.path.realpath(spec_dir)
    held = close_witness.held()
    return found + [key for key in QUICK_KEYS if held.get(key, {}).get(real)]


def change(spec_dir, edit, create=False):
    """Change the folder's record under the lock; every other key is written back as it was read."""
    with loop_paths.exclusive(loop_paths.home(), "the accept record"):
        entry(spec_dir)  # stops on an unreadable record, which is never overwritten
        held = close_witness.held()
        records, real = held.setdefault(KEY, {}), os.path.realpath(spec_dir)
        if real not in records and not create:
            stop(f"{spec_dir} is not a lean run; nothing is recorded")
        edit(records.setdefault(real, {}))
        person_step.write_file(close_witness.path(), held, gate_records.ACCEPT_RECORD)


def start(spec_dir, repo, base):
    """Record that the folder is a lean run from base; a second start keeps the first base and returns it."""
    if not os.path.isdir(spec_dir):
        stop(f"{spec_dir} is not a folder; reserve the feature before the run starts")
    held = entry(spec_dir)
    if held:
        return held["base"]
    other = mixed(spec_dir)
    if other:
        stop(f"{spec_dir} holds another run ({', '.join(other)}): finish it with version 0.3.154, or start again "
             "under another name; the branch stays")
    base = git(repo, "rev-parse", "--verify", base + "^{commit}").strip().lower()
    change(spec_dir, lambda record: record.update(base=base, at=time.time()), create=True)
    return base


def get(spec_dir, name, default=None):
    """Return one value of the run's record."""
    return (entry(spec_dir) or {}).get(name, default)


def put(spec_dir, name, value):
    """Record one value. The first `choice` also seals points.md as it is then; no later one seals it again."""
    if name not in NAMES:
        stop(f"the lean record holds no '{name}'")

    def edit(record):
        record[name] = value
        if name == "choice" and "points_sha256" not in record:
            record["points_sha256"] = points_digest(spec_dir)
    change(spec_dir, edit)


def named(number):
    """Return the run folders whose recorded pull request has this number."""
    try:
        held = close_witness.held().get(KEY, {})
        found = {folder: record.get("pr") for folder, record in held.items()}
    except (ValueError, TypeError, AttributeError) as error:
        stop(f"cannot read the lean run's record in the loop's home ({error}); a person fixes or removes it")
    found = {folder: pr.get("number") or pr.get("url") if isinstance(pr, dict) else pr for folder, pr in found.items()}
    return [folder for folder, pr in found.items() if re.search(rf"(?:^|/){int(number)}/?$", str(pr))]


def reopen(spec_dir):
    """Open the points again for a new wish: the ones that stood are kept with their time, and what they sealed goes.

    A reader's blocking rows stay open and are looked at again, so that a new wish never clears one.
    """
    def edit(record):
        held = record["points"]
        record.setdefault("wishes", []).append(
            {"points": held["points"], "request": held["request"], "at": time.time()})
        reader = record.get("reader") or {}
        rows = [row for row in reader.get("rows", []) if str(row.get("level")).upper() != "NOTE"]
        for name in ("points_sha256", "choice", "facts", "reader", "tries"):
            record.pop(name, None)
        if rows or reader.get("repaired"):
            state, looks = ("read", 1) if rows else ("earlier", 0)  # earlier: named still, and it bars nothing
            record["reader"] = {"state": state, "why": reader.get("why", ""), "rows": rows, "looks": looks,
                                "tree": "", "repaired": reader.get("repaired", [])}
        record["step"] = "points"
    change(spec_dir, edit)


def runs():
    """Return {run folder: record} of every lean run; stop when the record cannot be read."""
    try:
        found = dict(close_witness.held().get(KEY, {}))
    except (ValueError, TypeError, AttributeError) as error:
        stop(f"cannot read the lean run's record in the loop's home ({error}); a person fixes or removes it")
    return {folder: record for folder, record in found.items() if isinstance(record, dict) and "base" in record}


def row_id(row):
    """Return the short id that names one reader row."""
    if row == NOT_READ:
        return "not-read"
    text = json.dumps([str(row.get(key, "")) for key in ("level", "file", "line", "says", "input")])
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:12]


def open_rows(spec_dir, tree, unread=False):
    """Return [(id, row)] of the reader's blocking rows not accepted for this tree; with unread (nobody has read this
    tree), that counts as one such row."""
    record = entry(spec_dir) or {}
    accepted = {one.get("row") for one in record.get("accepted", []) if one.get("tree") == tree}
    reader = record.get("reader") or {}
    blocking = [row for row in reader.get("rows", []) if str(row.get("level")).upper() != "NOTE"]
    blocking += [NOT_READ] if unread else []
    return [(row_id(row), row) for row in blocking if row_id(row) not in accepted]


def accept(args, argv):
    """A person's step: accept one open blocking row for the tree of the facts; return the exit code."""
    tree, reader = (get(args.spec_dir, "facts") or {}).get("tree"), get(args.spec_dir, "reader") or {}
    unread = reader.get("state") == "not-read" or reader.get("tree") != tree
    if not args.reason.strip():
        print("accept-row: REFUSED, nothing recorded: --reason says why a person accepts this row")
        return 1
    if not tree or args.row not in {ident for ident, _ in open_rows(args.spec_dir, tree, unread)}:
        print(f"accept-row: REFUSED, nothing recorded: {args.row[:40]!r} is not an open blocking row")
        return 1
    signal = check_backlog_scope.agent_signal()  # the grant is spent only once the row and the reason are right
    if signal:
        why = person_step.use_grant("lean_record.py", argv)
        if why:
            print(f"REFUSED: {person_step.refusal('accept-row', signal, why)}. The row is yours to accept.")
            return 1
    change(args.spec_dir, lambda record: record.setdefault("accepted", []).append(
        {"row": args.row, "tree": tree, "reason": args.reason.strip()}))
    print(f"accept-row: recorded row {args.row} for tree {tree[:12]}")
    return 0


def main(argv=None):
    """Run accept-row; exit 0 when recorded, 1 when refused, 2 when the record cannot be read."""
    console_replace()
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    accepting = commands.add_parser("accept-row", help="a person's step: accept one blocking row of the reader")
    accepting.add_argument("spec_dir")
    accepting.add_argument("--row", required=True)
    accepting.add_argument("--reason", required=True)
    return accept(parser.parse_args(argv), argv)


if __name__ == "__main__":
    sys.exit(main())
