"""What a dry run keeps of itself outside the sandbox and what its report reads back: the sandbox as start built it,
the lead sessions' ids, a feature's catch-up merge, and one NOTE line (split from dry_run.py)."""
import argparse
import json
import os
import re

import loop_paths
import project_run
from dry_run_agent import MARKER
from dry_run_home import Stop, person_home, person_record, sandbox_home, write_record
from guard_checks.report import esc

BUILT = ("origin.git", "production", "specs")


def git(repo, *args):
    """Run git in a sandbox repository and return its output, or stop with what git said."""
    done = loop_paths.run_in(repo, args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                             check=False)
    if done.returncode != 0:
        raise Stop(f"git {' '.join(args)} in {repo}: {done.stderr.strip()}")
    return done.stdout.strip()


def refusals_line(specs):
    """Return the report's line for the number of refusal rows the run logs in the specs repo hold, or unmeasured.

    A spec folder's .run/ log is read while it is there (the kept copy may be older), else its kept run-log.jsonl."""
    logs = {}
    for folder, names, files in os.walk(specs):
        names[:] = [name for name in names if name != ".git"]
        if "run-log.jsonl" in files:
            live = os.path.basename(folder) == ".run"
            spec = os.path.dirname(folder) if live else folder
            if live or spec not in logs:
                logs[spec] = os.path.join(folder, "run-log.jsonl")
    head, count = "refusals recorded in the run log:", 0
    if not logs:
        return f"{head} unmeasured (no run log in the specs repo)"
    try:
        for path in logs.values():
            with open(path, encoding="utf-8") as handle:
                count += sum(json.loads(line).get("kind") == "refusal" for line in handle if line.strip())
    except (OSError, ValueError, AttributeError):
        return f"{head} unmeasured (a run log cannot be read)"
    return f"{head} {count}"


def refuse_ambiguous(folder):
    """Return the sandbox the current folder is in when more than one is kept, None when at most one is; else stop.

    A report with no folder never guesses between two kept sandboxes: the last one started may be another run's."""
    kept = [one for one in sorted(person_record()) if os.path.exists(os.path.join(one, MARKER))]
    if len(kept) < 2:
        return None
    held = os.path.realpath(folder)
    for one in kept:
        if held == one or held.startswith(one + os.sep):
            return one
    names = "".join(f"\n  {esc(one)}" for one in kept)
    raise Stop(f"more than one dry-run sandbox is kept, so name yours: dry_run.py report <folder>{names}")


def catch_up_merges(probe, origin, merged, owned, base):
    """Return {merge commit: item} for each merged item whose own commit is a catch-up merge of the project branch.

    A feature that finished after the project branch moved gets the branch merged into it, by the driver (its commit
    is that merge; the item branch keeps the session's tip, status.json's driver_merge) or by a catch-up session (the
    item branch is at the merge). Each has exactly two parents, the item branch's tip and a project commit: the base
    or another merged item's commit. Any other merge commit on the branch is not an item's, and is not accepted."""
    found, earlier = {}, {base, *merged.values()}
    for name, commit in merged.items():
        own, held = owned.get(name, (commit, None))
        parents = (probe(origin, "rev-list", "--parents", "-n", "1", commit) or "").split()[1:]
        if len(parents) == 2 and held == own and (own in parents or own == commit) \
                and any(one in earlier - {commit} for one in parents):
            found[commit] = name
    return found


def keep_lead(sandbox, session_id):
    """Keep a lead session's id in the person's own record (outside the sandbox, which a session can write)."""
    entry = person_record().get(sandbox)
    if isinstance(entry, dict):
        held = [one for one in entry.get("lead_sessions") or [] if isinstance(one, str)]
        write_record(person_home(), sandbox, {**entry, "lead_sessions": [*held, session_id]})


def lead_ids(sandbox):
    """Return the lead session ids the person's own record holds for the sandbox: the only ones the report trusts."""
    entry = person_record().get(sandbox)
    held = entry.get("lead_sessions") if isinstance(entry, dict) else None
    return [one for one in held or [] if isinstance(one, str)]


NOTE_ROW, NOTE_CALL = 120, 300  # the longest a NOTE line's row or one denied call is shown, in characters


def note_row(key, row, limit=NOTE_ROW):
    """Print one row of the notes as a NOTE line, every control and format character escaped, cut at the limit."""
    text = json.dumps(row, sort_keys=True, ensure_ascii=False)
    print(f"NOTE  {key}: {esc(text[:limit])}{' ...' if len(text) > limit else ''}")


def state_of(sandbox):
    """Return what start built, as the sandbox shows it now: every ref of its three repositories with its commit, what
    each working tree holds that no commit does, and the names in the sandbox and in its loop home (a run writes its
    sessions, checkouts, records and the lead's output there)."""
    state = {name: git(os.path.join(sandbox, name), "for-each-ref", "--format=%(refname) %(objectname)").splitlines()
             for name in BUILT}
    state["changes"] = [git(os.path.join(sandbox, name), "status", "--porcelain") for name in ("production", "specs")]
    state["names"] = [sorted(os.listdir(folder)) for folder in (sandbox, sandbox_home(sandbox))]
    state["files"] = [[[name, *(lambda one: [one.st_size, one.st_mtime_ns])(os.lstat(os.path.join(folder, name)))]
                       for name in sorted(os.listdir(folder)) if not os.path.isdir(os.path.join(folder, name))]
                      for folder in (sandbox, sandbox_home(sandbox))]  # a record rewritten in place changes these
    return state


def keep_built(sandbox):
    """Keep what start built (state_of) in the person's own record, which a session cannot write."""
    entry = person_record().get(sandbox)
    if isinstance(entry, dict):
        write_record(person_home(), sandbox, {**entry, "built": state_of(sandbox)})


def untouched(sandbox):
    """Say whether nothing in the sandbox differs from what start built, as the person's own record holds it: a run
    that started and never reported, and was never worked in (built, then run another way, say), is no evidence, and a
    plain clean removes it. A sandbox with no such record, or whose state cannot be read, is not untouched."""
    entry = person_record().get(sandbox)
    try:
        return isinstance(entry, dict) and isinstance(entry.get("built"), dict) and entry["built"] == state_of(sandbox)
    except (Stop, OSError):
        return False


def finished_sessions(sandbox, splits=None):
    """Return the session_ids of the item sessions that ended with a result (the ids their outputs' results hold);
    layout 2: of each split's sessions."""
    found = set()
    for split in splits or [None]:
        args = argparse.Namespace(repo=os.path.join(sandbox, "production"), specs=None, agent="claude", gh="gh",
                                  agent_command=None, backlog_check=None, preflight=None, gate_check=None, split=split)
        try:
            folder = project_run.context(args)["sessions_dir"]
            names = [name for name in os.listdir(folder) if re.fullmatch(r"session-\d+\.out", name)]
        except (project_run.Refused, OSError):
            continue
        results = (project_run.result_of_output(project_run.output_of(os.path.join(folder, name))) for name in names)
        found |= {result["session_id"] for result in results if isinstance((result or {}).get("session_id"), str)}
    return found
