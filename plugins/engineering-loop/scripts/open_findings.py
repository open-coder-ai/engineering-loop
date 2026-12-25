"""Blocking findings of the task, branch and security reviewers that are still open.

A row is open while the latest round of its findings file holds it, until its reviewer withdraws it (`recheck`) or a
person accepts it for the current head (`close_review.py accept-finding`). The close review's rows are close_review's.
"""
import os
import re

import close_review
import collect_run_summary as crs
from collect_run_summary_findings import round_family
from collect_run_summary_log import load, log_path
from gate_base import CannotCheck
from loop_md import read, read_text, shown

REVIEWERS = ("reviewer-agent", "security-reviewer-agent")


def latest_returns(events):
    """Return the return that stands for each findings file (its latest round), and each return with no file that
    counted blocking rows and has no later return of the same reviewer and task."""
    files, loose = {}, {}
    for position, event in enumerate(events):
        if event["kind"] != "agent" or event.get("agent") not in REVIEWERS:
            continue
        who = (event.get("agent"), event.get("task"))
        read = event.get("read")
        if not read:
            if event.get("blocking"):
                loose[who] = event
            else:
                loose.pop(who, None)
            continue
        loose.pop(who, None)
        if "-recheck" in os.path.basename(read):
            continue  # a reply about rows already raised, not a review
        key = (event.get("agent"), round_family(read))
        if key not in files or (crs.round_number(read), position) >= files[key][0]:
            files[key] = ((crs.round_number(read), position), event)
    return [event for _, event in sorted(files.values(), key=lambda item: item[0][1])], list(loose.values())


def rows(spec_dir):
    """Return ([(id, row, file)] for every standing blocking row, [why a file cannot be trusted]); accepts not applied.
    SystemExit when the log or a findings file cannot be read."""
    if not os.path.exists(log_path(spec_dir)) or not os.path.getsize(log_path(spec_dir)):
        return [], []
    events = load(spec_dir)
    withdrawn = {line for event in events if event["kind"] == "recheck" for line in event.get("withdrawn_lines", [])}
    returns, loose = latest_returns(events)
    found, broken = {}, []
    for event in returns:
        path = crs.findings_target(spec_dir, os.path.join(spec_dir, event["read"]))
        text = read_text(path)
        counts, message = crs.check_findings(crs.plain_count_line(text), path)
        if counts != (event.get("blocking"), event.get("non_blocking")):
            broken.append(f"{event['read']} no longer matches the count recorded at its return; a person reads it")
            continue
        general = os.path.basename(path).startswith("findings-review")
        for ident, row in close_review.row_ids(crs.blocking_lines(text)):
            if not (general and crs.digest(row) in withdrawn):
                found.setdefault(ident, (row, event["read"]))
    for event in loose:
        row = (f"blocking: {event['agent']} {event.get('task') or ''} returned {event['blocking']} blocking finding(s) "
               "and no findings file was saved")
        found.setdefault(crs.digest(row), (row, "the run log"))
    return [(ident, row, file) for ident, (row, file) in found.items()], broken


def split_rows(spec_dir, head):
    """Return (open rows, rows a person accepted for head, why a file cannot be trusted); head is a full commit id or
    None, when no accept counts."""
    found, broken = rows(spec_dir)
    taken = close_review.accepted_rows(spec_dir)
    accepted = {ident for (given, ident) in taken if head and len(given or "") >= 7 and head.startswith(given)}
    return ([item for item in found if item[0] not in accepted],
            [item for item in found if item[0] in accepted], broken)


def pr_findings(spec_dir, head):
    """Return the gate's findings for the open blocking rows of the full commit id head."""
    try:
        left, _, broken = split_rows(spec_dir, head)
    except (OSError, ValueError, TypeError, KeyError, SystemExit) as error:
        raise CannotCheck("the reviewers' findings could not be read (run log, findings or accept record)") from error
    found = [f"review: {why}." for why in broken]
    for ident, row, file in left:
        found.append(
            f"review: open blocking finding {ident} in {file}: {shown(row)[:200]}. Fix it and have the same reviewer "
            "look again, saving the next round's file (-round2, -round3), or a person runs "
            f"{close_review.accept_step()} {shown(spec_dir)} --head {head} --row {ident} --reason <why>")
    return found


def head_of(repo):
    """Return the full commit id the repository is at, or None when git cannot say."""
    try:
        done = read(repo, "rev-parse", "HEAD")
    except SystemExit:
        return None
    found = done.stdout.decode("utf-8", "replace").strip()
    return found if done.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", found) else None


def without_summary_lines(lines):
    """Return a summary's lines without the ones an earlier write added here."""
    kept, inside = [], False
    for line in lines:
        head = line.startswith(("- Open blocking findings", "- Blocking findings a person accepted"))
        inside = head or inside and line.startswith("  - ")
        if not inside:
            kept.append(line)
    return kept


def summary_lines(spec_dir, repo):
    """Return (the run summary's lines on the reviewers' blocking rows, how many are open or unreadable)."""
    try:
        left, taken, broken = split_rows(spec_dir, head_of(repo))
    except (OSError, ValueError, TypeError, KeyError, SystemExit):
        return ["- Open blocking findings: unknown (the findings could not be read)"], 1
    lines = []
    if left or broken:
        lines.append("- Open blocking findings (not fixed and not accepted by a person):")
        lines += [f"  - {ident} {file}: {shown(row)[:200]}" for ident, row, file in left]
        lines += [f"  - {why}" for why in broken]
    if taken:
        lines.append("- Blocking findings a person accepted:")
        lines += [f"  - {ident} {file}: {shown(row)[:200]}" for ident, row, file in taken]
    return lines, len(left) + len(broken)
