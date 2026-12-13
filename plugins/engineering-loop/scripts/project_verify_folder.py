"""Folder mode's record check (FM-4g1): the final record of a project whose production folder is plain, with no git.

The staging chain (project_folder) replaces the project branch: the record stamps the chain's newest entry, each merged
item names the manifest it delivered, and staging must match the last delivery. project_verify's git functions reach
these bodies through one switch line each, when folder_mode says the production folder is recorded in folder mode.
project_verify and project_verify_sections import this module, so each body here imports them lazily.
"""
import os
import re

import loop_paths
import project_folder
import project_trust
from project_verify_base import CannotCheck, approved_of, folders, git_out, lock_hash, read_status

HASH = re.compile(r"^[0-9a-f]{64}$")
SNAPSHOT = re.compile(r"Snapshot verified:\s*(\S+)")
LOCAL_RUN = "- Local run, not CI: no forge checked this record."
LOCAL = re.compile(r"^- Local run, not CI: no forge checked this record\.$", re.MULTILINE)
ACCEPT = "project_run.py accept --repo PATH"
NAMED = 10  # the most staging paths one finding names


def chain_tip(repo):
    """Return the hash of the staging chain's newest entry, the snapshot the project is at; CannotCheck otherwise."""
    try:
        return project_folder.tip_of(loop_paths.folder_state(repo)[1])[0]
    except (project_folder.Refused, loop_paths.CannotCheck) as error:
        raise CannotCheck(str(error)) from error


def in_git(folder):
    """Say whether a specs folder is inside a git repository, so the git checks of its committed files can run."""
    return git_out(folder, "rev-parse", "--is-inside-work-tree") == "true"


def stamp_lines(path, repo):
    """Return the header lines a folder project's record must carry: the staging snapshot, the counts, the approvals,
    and the line that says no forge checked the record."""
    import project_verify_sections as sections
    folder, inner = folders(path)
    status = read_status(folder)
    approval = approved_of(inner)
    if approval is None:
        raise CannotCheck(f"{os.path.join(inner, 'approval.json')} is missing: the project is not approved")
    stamp = (f"- Snapshot verified: {chain_tip(repo)} · Approval: sha256 {approval} · "
             f"Project lock: sha256 {lock_hash(inner)}")
    return "\n".join([stamp, sections.counts_line(status), *sections.approvals_of(status), LOCAL_RUN])


def header_problems(text, status, repo, inner, head=None):
    """Return what is wrong with a folder record's stamp: the snapshot against the chain and the last delivery, the
    local-run line, and the approval, lock, approvals and counts the git record checks as well."""
    import project_verify
    found, head = [], head or chain_tip(repo)
    match = SNAPSHOT.search(text)
    stamped = match.group(1).lower() if match else ""
    if not HASH.match(stamped):
        found.append("'Snapshot verified:' must be followed by the 64-character hash of the staging snapshot the "
                     "project is at.")
    else:
        if stamped != head:
            found.append(f"the record verified {stamped[:12]}, but the staging chain is at {head[:12]}. Verify again.")
        if stamped != status.get("delivered_tip"):
            found.append(f"the record verified {stamped[:12]}, but the last delivery is "
                         f"{str(status.get('delivered_tip') or '')[:12]}. Verify again.")
    if not LOCAL.search(text):
        found.append("the 'Local run, not CI: no forge checked this record.' line is missing.")
    return found + project_verify.stamp_problems(text, status, inner)


def staging_problems(status, repo):
    """Return the finding for the staging edits no item delivered, naming up to NAMED paths; none when staging is as
    the last delivery left it."""
    try:
        found = project_folder.outside(loop_paths.folder_state(repo)[1], repo, status.get("delivered_tip") or "")
    except project_folder.Refused as error:
        return [f"staging cannot be compared with the last delivery ({error}): a person checks the chain and staging."]
    paths = sorted({*found["added"], *found["removed"], *found["modified"], *found["unreadable"]})
    if not paths:
        return []
    named = ", ".join(paths[:NAMED]) + (f" and {len(paths) - NAMED} more" if len(paths) > NAMED else "")
    return [f"staging holds edits no item delivered ({named}): none of the driver's checks ran on them. A person reads "
            f"them, then runs {ACCEPT}, which snapshots staging into the chain."]


def delivery_problems(status, repo):
    """Return what is wrong with a folder project's deliveries: one snapshot per merged item, the chain at the last
    delivery, staging as that delivery left it, and the orphan processes the driver recorded."""
    found, kept = [], {}
    for name, item in status["items"].items():
        commit = str(item.get("commit") or "")
        if item["state"] != "merged":
            continue
        if not HASH.match(commit):
            found.append(f"item table: {name} says merged, but its commit is not a 64-character snapshot hash.")
        elif commit in kept.values():
            holder = next(other for other, held in kept.items() if held == commit)
            found.append(f"item table: {name} and {holder} name the same snapshot {commit[:12]}; each item is "
                         "delivered at a snapshot of its own.")
        else:
            kept[name] = commit
    tip, delivered = chain_tip(repo), status.get("delivered_tip") or ""
    if tip != delivered:
        found.append(f"a snapshot no item delivered is in the staging chain (it is at {tip[:12]}, the last delivery "
                     f"is {delivered[:12]}). A person reads it, then runs {ACCEPT}.")
    # a parked staging edit is named once, by the outside record (project_trust); the staging check adds it only then
    live = any(one.get("to") == "live" for one in status.get("outside") or [])
    staging = [] if live else staging_problems(status, repo)
    return found + staging + project_trust.outside_problems(status, ACCEPT) + [
        f"processes kept starting under the driver after a step ({one.get('at')}: {one.get('what')}); a person checks "
        f"they are gone, then removes the entry from \"orphans\" in status.json and runs {ACCEPT}."
        for one in status.get("orphans") or []]
