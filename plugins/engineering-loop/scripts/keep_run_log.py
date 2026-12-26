"""Write the kept run log: only fixed fields with strict values from .run/run-log.jsonl, never free text."""
import argparse
import json
import os
import re
import sys
import tempfile

from collect_run_summary import MODEL_GROUPS, REQUIRED, STAGES  # read only: the shipped names the recorder knows
import loop_git
import records_looked
import records_step
from loop_md import console_replace, stop

TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
OLD_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2} UTC\Z")  # the form before RFC 3339
TASK = re.compile(r"T[0-9]{1,6}\Z")
COUNT = re.compile(r"(?:0|[1-9][0-9]{0,11})\Z")
AGENTS = frozenset(agent for agents in MODEL_GROUPS.values() for agent in agents)  # the shipped agent names
NAMES = {"agent": AGENTS, "kind": frozenset(REQUIRED), "stage": frozenset(STAGES)}  # each a closed set
COUNTS = ("actual", "blocking", "code_added", "code_removed", "count", "declared", "non_blocking", "reproduced",
          "rounds", "security_routed", "sent_back", "stood", "test_added", "test_removed", "tokens", "total",
          "withdrawn")
OTHER = "other"  # what an agent or task name the recorder took as free text is kept as; the value is never written
FREE = ("agent", "task")
KEPT = tuple(sorted(tuple(NAMES) + COUNTS + ("task", "time", "wrong_report")))


def refused(number, field):
    """Stop with one line that names the line and the field, never the value."""
    stop(f"run-log.jsonl line {number}: field {field} is not a plain value of its kind; the log was not kept")


def fits(field, value):
    """Say whether a value is of the plain kind its field allows."""
    if field == "wrong_report":
        return value is True
    if field in COUNTS:
        return isinstance(value, int) and not isinstance(value, bool) and COUNT.match(str(value)) is not None
    if field in NAMES:
        return isinstance(value, str) and value in NAMES[field]
    return isinstance(value, str) and (TIME if field == "time" else TASK).match(value) is not None


def project(number, event):
    """Return the whitelisted fields of one event, each checked, and stop on a value that does not match."""
    if not isinstance(event, dict) or not isinstance(event.get("kind"), str):
        stop(f"run-log.jsonl line {number} is not a record with a kind; the log was not kept")
    kept = {}
    for field in KEPT:
        if field in event:
            value = event[field]
            if fits(field, value):
                kept[field] = value
            elif field in COUNTS and isinstance(value, int) and not isinstance(value, bool):
                continue  # a whole number the recorder took (negative or long): dropped, as it is not a count
            elif field in FREE:
                kept[field] = OTHER
            elif field == "time" and isinstance(value, str) and OLD_TIME.match(value):
                stop(f"run-log.jsonl line {number}: the time was written before run-log times became RFC 3339; finish "
                     "this run with the version that started it, or start a new run; the log was not kept")
            else:
                refused(number, field)
    return kept


def projected(spec_dir):
    """Return the lines (each ending in a newline) the kept log holds for .run/run-log.jsonl; stop when it cannot."""
    source = os.path.join(spec_dir, ".run", "run-log.jsonl")
    try:
        with records_looked.text(source) as handle:
            lines = [line for line in handle.read().splitlines() if line.strip()]
    except (OSError, UnicodeDecodeError):
        stop("the run log cannot be read; it was not kept")
    rows = []
    for number, line in enumerate(lines, 1):
        try:
            event = json.loads(line)
        except ValueError:
            stop(f"run-log.jsonl line {number} is not JSON; the log was not kept")
        rows.append(json.dumps(project(number, event), sort_keys=True) + "\n")
    return rows


def keep(spec_dir):
    """Write [spec-folder]/run-log.jsonl from .run/run-log.jsonl, all or nothing, and return the record count."""
    rows = projected(spec_dir)
    if records_step.own(spec_dir):
        records_step.log_write(os.path.join(spec_dir, "run-log.jsonl"), "".join(rows))
        return len(rows)
    temporary = None
    try:
        handle, temporary = tempfile.mkstemp(dir=spec_dir, prefix=".tmp-keep-")
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
            out.write("".join(rows))
            out.flush()
            os.fsync(out.fileno())  # on disk before it replaces the old copy
        os.replace(temporary, os.path.join(spec_dir, "run-log.jsonl"))
    except OSError:
        if temporary and os.path.exists(temporary):
            os.remove(temporary)
        stop("the kept log cannot be written; it was not kept")
    return len(rows)


def committed(spec_dir):
    """Say whether the kept log is saved: a specs repo holds it unchanged, or the folder is not in a git repo."""
    kept = os.path.join(spec_dir, "run-log.jsonl")
    # loop_git.git is hardened: a repo whose config names a program stops the call
    inside = loop_git.git(spec_dir, "rev-parse", "--is-inside-work-tree")
    if inside.returncode != 0:
        return os.path.isfile(kept)  # not a git work tree (folder mode)
    changed = loop_git.git(spec_dir, "status", "--porcelain", "--", "run-log.jsonl")
    tracked = loop_git.git(spec_dir, "ls-files", "--error-unmatch", "--", "run-log.jsonl")
    return tracked.returncode == 0 and changed.returncode == 0 and not changed.stdout.strip()


def remove_run(spec_dir):
    """Delete [spec-folder]/.run/ once the kept log is saved; the gate refuses `rm -rf .run`, this script is allowed."""
    run = os.path.join(spec_dir, ".run")
    if not os.path.isfile(os.path.join(spec_dir, "run-log.jsonl")):
        stop("there is no kept run-log.jsonl beside the spec; .run/ was not removed. Run keep_run_log.py first")
    if not committed(spec_dir):
        stop("run-log.jsonl is not committed in the specs repo; .run/ was not removed. Commit the kept log first")
    if os.path.islink(run) or not os.path.isdir(run):
        stop(".run/ is not a folder of this spec (absent or a link); nothing was removed")
    if os.path.lexists(os.path.join(run, "run-log.jsonl")):
        try:
            with open(os.path.join(spec_dir, "run-log.jsonl"), encoding="utf-8", newline="") as handle:
                held = handle.read()
        except (OSError, UnicodeDecodeError):
            stop("the kept run-log.jsonl cannot be read; .run/ was not removed")
        if held != "".join(projected(spec_dir)):
            stop("the kept run-log.jsonl does not hold every row of .run/run-log.jsonl (rows were added after it was "
                 "kept, or it was written by hand); .run/ was not removed. Run keep_run_log.py again and commit it")
    records_step.remove(run, "the end of the run")
    return run


def main(argv):
    """Keep the log of the spec folder named on the command line."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec_dir", help="the spec folder whose .run/run-log.jsonl is kept as run-log.jsonl")
    parser.add_argument("--folder", help="folder mode (no git): also write the handoff folder for this project folder")
    parser.add_argument("--anchor", help="with --folder: the head hash you kept (folder_backend.py head)")
    parser.add_argument("--base", help="with --folder: the baseline snapshot number the handoff diff starts from")
    parser.add_argument("--remove-run", action="store_true",
                        help="only after the kept log is committed: delete the spec folder's .run/ (keeps nothing)")
    args = parser.parse_args(argv)
    if args.remove_run and (args.folder or args.anchor or args.base):
        parser.error("--remove-run stands alone")
    records_step.before(args.spec_dir)
    if args.remove_run:
        remove_run(args.spec_dir)
        print(f"removed: {os.path.join(args.spec_dir, '.run')}")
        return 0
    if args.folder and not (args.anchor and args.base):
        parser.error("--folder needs --anchor and --base")
    if not args.folder and (args.anchor or args.base):
        parser.error("--anchor and --base need --folder")
    print(f"kept: {keep(args.spec_dir)} record(s) in {os.path.join(args.spec_dir, 'run-log.jsonl')}")
    if args.folder:
        import ship_folder
        return ship_folder.run(args.spec_dir, args.folder, args.anchor, args.base)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
