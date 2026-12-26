"""The state of a feature of a specs repo laid out as [project]/[split]/[feature]/: status, claim, approval."""
import os
import re

import loop_paths
import records_step
from loop_features_git import (
    has_upstream,
    in_git,
    prepare_paths,
    project_rel,
    read_json,
    read_text,
    upstream_where,
)
from loop_md import clean_text as shown
from loop_paths import Failed, git, run_git

FINAL = ("merged", "failed", "parked")
LEGACY = re.compile(r"^[ \t]*-[ \t]*Legacy:[ \t]*(W\d+)[ \t]*$", re.MULTILINE | re.IGNORECASE)
DROPPED = re.compile(r"^[ \t]*dropped:[ \t]*yes[ \t]*$", re.MULTILINE | re.IGNORECASE)
RELEASE = re.compile(r"^release-(\d+)$")
APPROVAL_LABELS = {"yes": "approved", "stale": "stale", "no": "no", "n/a": "-"}


def status_of(split_folder):
    """Return the split's status.json as a dict, {} when the split has none."""
    return read_json(os.path.join(split_folder, "status.json"))


def live_claim(status, name):
    """Say whether the feature has a run claim whose process, or its session's, is still alive."""
    one = (status.get("runs") or {}).get(name)
    one = one if isinstance(one, dict) else {}
    held = [proc for proc in (one, one.get("session") or {}) if isinstance(proc, dict) and proc]
    if not held:
        return False
    import project_run
    import project_trust
    return any(project_trust.same_process(proc.get("pid"), proc.get("start"), project_run.alive) for proc in held)


def is_dropped(folder):
    """Say whether the feature's feature.md carries the line 'dropped: yes'."""
    return bool(DROPPED.search(read_text(os.path.join(folder, loop_paths.FEATURE_FILE))))


def reservations(paths):
    """Return [(commit, split, name)] for reservation commits in @{u}..HEAD (the claim is as it added it)."""
    if not (in_git(paths) and has_upstream(paths)):
        return []
    found = []
    code, out, _ = run_git(paths["specs"], "log", "--reverse", "--format=%H", "@{u}..HEAD")
    pattern = re.compile("^" + re.escape(project_rel(paths)) + r"/([^/]+)/([^/]+)/" + loop_paths.RESERVATION + "$")
    for sha in out.split() if code == 0 else []:
        listed = run_git(paths["specs"], "diff-tree", "-z", "--root", "--no-commit-id", "--name-status", "-r",
                          sha)[1].split("\0")
        for kind, path in zip(listed[0::2], listed[1::2]):  # -z: status NUL path NUL, a path never quoted
            hit = pattern.match(path)
            if kind == "A" and hit and os.path.isfile(os.path.join(paths["specs"], path)) \
                    and git(paths["specs"], "rev-parse", f"{sha}:{path}") == git(paths["specs"], "rev-parse",
                                                                                  f"HEAD:{path}"):
                found.append((sha, hit.group(1), hit.group(2)))
    return found


def state_of(paths, split, name, folder, unpushed=None):
    """Return the feature's state: dropped, shipped, the driver's state, unpushed or open."""
    unpushed = {found for _, _, found in reservations(paths)} if unpushed is None else unpushed
    status = status_of(split_dirs_of(paths)[split])
    items = status.get("items") or {}
    found = LEGACY.search(read_text(os.path.join(folder, loop_paths.FEATURE_FILE)))  # a migrated layout-1 item: W00N
    key = found.group(1).upper() if found and name not in items else name
    item = items.get(key)
    item = item if isinstance(item, dict) else {}
    if is_dropped(folder):
        return "dropped"
    if status.get("shipped"):
        return "shipped"
    if item.get("state") in FINAL:
        return item["state"]
    if live_claim(status, key):
        return "running"
    if name in unpushed:
        return "unpushed"
    return item.get("state") or "open"


def split_dirs_of(paths):
    """Return {split name: folder} for the splits of the project."""
    return loop_paths.split_dirs(paths)


def approval_of(paths, split, folder):
    """Return yes, stale, no or n/a: the feature's approval file is there and names the split's approved content.

    Best-effort: the files the approval lists are not hashed here; check_backlog's verify-approval does that.
    """
    split_folder = split_dirs_of(paths)[split]
    if loop_paths.split_kind(split_folder) == "single":
        return "n/a"
    if not os.path.exists(os.path.join(folder, loop_paths.APPROVAL_FILE)):
        return "no"
    approved = loop_paths.approved_content(os.path.join(split_folder, loop_paths.APPROVAL_FILE))
    theirs = read_json(os.path.join(folder, loop_paths.APPROVAL_FILE)).get("split_content")
    return "yes" if approved and theirs == approved else "stale"


def clear_untracked(paths):
    """Remove a feature folder a crash left untracked (only claim and feature.md in it); return notes."""
    notes = []
    if not in_git(paths):
        return notes
    for name, split, folder in loop_paths.feature_dirs(paths):
        names = sorted(os.listdir(folder))
        claim = os.path.join(folder, loop_paths.RESERVATION)
        if names == sorted([loop_paths.RESERVATION, loop_paths.FEATURE_FILE]) and loop_paths.untracked_file(
                paths["specs"], claim):
            records_step.remove(folder, "recover")
            notes.append(f"removed {shown(split)}/{shown(name)}: a crash left it uncommitted")
    return notes


def clear_untracked_candidates(paths):
    """Return the feature folders that hold only claim and feature.md and are not tracked by git."""
    return [folder for _, _, folder in loop_paths.feature_dirs(paths)
            if sorted(os.listdir(folder)) == sorted([loop_paths.RESERVATION, loop_paths.FEATURE_FILE])
            and loop_paths.untracked_file(paths["specs"], os.path.join(folder, loop_paths.RESERVATION))]


def new_release(paths):
    """Return the next release-N name: the highest one plus one, among the splits here and those the upstream holds (a
    clone behind its upstream has not pulled the others yet)."""
    names = set(loop_paths.split_dirs(paths)) | upstream_where(paths)[1]
    taken = [int(m.group(1)) for m in (RELEASE.match(name) for name in names) if m]
    return f"release-{max(taken, default=0) + 1}"


def pull_hint(paths, name, upstream):
    """Return what to add to a "taken" refusal when the name is held only by the upstream: this clone has not pulled."""
    held = name in loop_paths.split_dirs(paths) or any(found == name for found, _, _ in loop_paths.feature_dirs(paths))
    return "" if held or not upstream else "; the upstream has it and this clone is behind: pull first"


def rows(paths, only_split=None, only_open=False):
    """Return one dict per feature: name, split, state, approved, overlaps; Ambiguous names refuse the whole list."""
    found = loop_paths.feature_dirs(paths)
    names = [name for name, _, _ in found]
    for name in sorted(set(names)):
        if names.count(name) > 1:
            loop_paths.feature_dir(paths, name)
    unpushed = {name for _, _, name in reservations(paths)}
    out = []
    for name, split, folder in sorted(found, key=lambda one: (one[1], one[0])):
        if only_split and split != only_split:
            continue
        state = state_of(paths, split, name, folder, unpushed)
        if only_open and state in ("merged", "shipped", "dropped"):
            continue
        item = (status_of(split_dirs_of(paths)[split]).get("items") or {}).get(name)
        overlaps = item.get("overlaps") if isinstance(item, dict) else None
        out.append({"feature": name, "split": split, "state": state, "approved": approval_of(paths, split, folder),
                    "overlaps": overlaps if isinstance(overlaps, list) else []})
    return out


def show(args):
    """Print one feature's folder, split, branch, state and approval check."""
    paths = prepare_paths(args)
    folder = loop_paths.feature_dir(paths, args.name)
    if not folder:
        raise Failed(f"no feature named {args.name} in {paths['folder']}")
    split = os.path.basename(os.path.dirname(folder))
    unpushed = {name for _, _, name in reservations(paths)}
    for label, value in (
        ("feature", args.name), ("split", shown(split)), ("kind", loop_paths.split_kind(os.path.dirname(folder))),
        ("feature folder", shown(folder)), ("branch", f"loop/{args.name}"),
        ("state", state_of(paths, split, args.name, folder, unpushed)),
        ("approval", APPROVAL_LABELS[approval_of(paths, split, folder)]),
    ):
        print(f"{label}: {value}")
    return 0
