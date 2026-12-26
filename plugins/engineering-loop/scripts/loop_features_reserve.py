"""Reserve a feature name or a split name in a specs repo, and recover what a crash left of a reservation."""
import os
import re
import sys
import uuid

import loop_paths
from loop_features_git import (
    conflict,
    fetch,
    has_upstream,
    in_git,
    lock_folder,
    prepare,
    prepare_paths,
    push,
    pushed_branch,
    read_text,
    revert,
    settle,
    several,
    sync_down,
    upstream_where,
)
from loop_features_state import (
    FINAL,
    clear_untracked,
    clear_untracked_candidates,
    live_claim,
    new_release,
    pull_hint,
    reservations,
    state_of,
    status_of,
)
from loop_md import clean_text as shown
from loop_md import write_atomic
from loop_paths import Failed, NotSet, run_git

TEMPLATE = """# Feature: {name}
<!-- One feature or bug, one run. A person writes the lines below and approves them; the run follows them. -->
- After: none
- Kind: feature
- Goal: [one or two sentences]
- Must:
  - [a statement a test in the repo can prove]
- Not doing: [what this feature leaves to another, by name]
- Goals: G1 · Rules: P1 · Decisions: D1
- Areas: [api, ui, data, security, infra, dependencies, ai, docs, or none]
- Human checks: none
- Size: about [n] tasks
"""


def suggestion(name):
    """Return the nearest valid feature name to a refused one, for the hint."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48].strip("-")


def recover(paths, strict=True):
    """Finish or undo what a crash left: an untracked folder, an unpushed reservation; return notes."""
    try:
        if not in_git(paths) or not os.path.isdir(paths["folder"]):
            return []
        if not loop_paths.split_dirs(paths) or not (reservations(paths) or clear_untracked_candidates(paths)):
            return []
        lock, notes = lock_folder(paths), []
        try:
            notes += clear_untracked(paths)
            fetch(paths)
            theirs = upstream_where(paths)[0]
            def undo_losses():
                """Revert each reservation that lost to the fetched tree and merge it in; the push goes on."""
                for sha, split, name in reservations(paths):
                    mine = loop_paths.TOKEN.search(read_text(os.path.join(paths["folder"], split, name, "claim")))
                    why = conflict(paths, split, name, mine.group(1) if mine else None)
                    if why:
                        revert(paths, sha, "the name is taken upstream")
                        sync_down(paths)
                        notes.append(f"lost {shown(name)}: {why}; your commit was reverted")
            undo_losses()
            for _, split, name in reservations(paths):
                notes.append(f"pushed the reservation of {shown(split)}/{shown(name)}")
            if reservations(paths):
                push(paths, "the reservations", undo_losses)
        finally:
            loop_paths.unlock(lock)
        return notes
    except (NotSet, Failed) as error:
        if strict:
            raise
        print(f"warning: recover did not finish: {shown(error)}", file=sys.stderr)
        return []


def check_name(paths, name):
    """Refuse a feature name that is badly formed, reserved, a split's, taken, or has a branch on origin."""
    if not loop_paths.FEATURE_NAME.match(name):
        hint = suggestion(name)
        raise Failed(f"{name!r} is not a feature name: 3 to 48 lowercase letters, digits and single hyphens"
                     + (f" (nearest valid name: {hint})" if hint and loop_paths.FEATURE_NAME.match(hint) else ""))
    if loop_paths.reserved_name(name):
        raise Failed(f"{name} is reserved by the layout; choose another name")
    if name in loop_paths.split_dirs(paths):
        raise Failed(f"{name} is the name of a split; a feature and a split never share a name")
    held = loop_paths.feature_dir(paths, name)
    if held:
        split = os.path.basename(os.path.dirname(held))
        raise Failed(f"taken: {shown(split)}/{shown(name)} ({state_of(paths, split, name, held)})")
    features, splits = upstream_where(paths)
    if name in splits:
        raise Failed(f"{name} is the name of a split upstream; a feature and a split never share a name")
    elsewhere = features.get(name)
    if elsewhere:
        raise Failed(f"taken: {shown(elsewhere[0])}/{shown(name)} (reserved upstream)")
    if pushed_branch(paths, name):
        raise Failed(f"taken: the branch loop/{name} exists on origin from an earlier run")


def make_split(paths, name, kind):
    """Create and commit a split folder (the caller holds the lock); return its folder."""
    if not loop_paths.valid_split_name(name):
        raise Failed(f"{name!r} is not a split name: up to 40 lowercase letters, digits, single hyphens; not reserved, "
                     "and not starting with digits and a hyphen (a layout-1 spec folder's name)")
    if os.path.exists(os.path.join(paths["folder"], name)):
        raise Failed(f"{os.path.join(paths['folder'], name)} exists already")
    features, splits = upstream_where(paths)
    if name in splits or name in features or any(found == name for found, _, _ in loop_paths.feature_dirs(paths)):
        why = pull_hint(paths, name, name in splits or name in features)
        raise Failed(f"taken: {name} is already a split or a feature name in this project{why}")
    folder = os.path.join(paths["folder"], name)
    os.makedirs(folder)
    write_atomic(os.path.join(folder, loop_paths.SPLIT_FILE), f"kind: {kind}\n")
    settle(paths, [os.path.join(folder, loop_paths.SPLIT_FILE)],
           loop_paths.subject("split_added", project=paths["project"], name=name))
    return folder


def open_split(paths, wanted):
    """Return the split name a new feature goes to: the named one, the only open one, or a new release-1."""
    splits = loop_paths.split_dirs(paths)
    open_ones = [name for name, folder in splits.items() if not status_of(folder).get("shipped")]
    if wanted:
        if wanted not in splits:
            raise Failed(f"there is no split {shown(wanted)} in {shown(paths['folder'])}; "
                         f"loop_features.py split add --name {shown(wanted)}")
        if wanted not in open_ones:
            raise Failed(f"the split {shown(wanted)} is shipped and takes no new feature")
        return wanted, False
    if len(open_ones) == 1:
        return open_ones[0], False
    if open_ones:
        names = ", ".join(shown(one) for one in open_ones)
        raise Failed(f"more than one split is open ({names}); name one with --split")
    return new_release(paths), True


def unstage(paths, files):
    """Take the reservation's files out of the index after a refused commit, so a later plain commit cannot publish
    the reservation that was rolled back; say on stderr what stays staged when git cannot."""
    if in_git(paths):
        code, _, err = run_git(paths["specs"], "reset", "-q", "--", *files)
        if code != 0:
            print(f"warning: the rolled-back reservation's files are still staged in {paths['specs']}: "
                  f"{', '.join(files)} ({err.strip()}); run `git reset -q -- <file>` on them", file=sys.stderr)


def reserve(paths, name, wanted):
    """Reserve the feature under the reservation lock: check, create, commit, push; return (split, folder)."""
    several(paths, open_split(paths, wanted)[1])
    lock = lock_folder(paths)
    try:
        prepare(paths)
        fetch(paths)
        split, created = open_split(paths, wanted)
        check_name(paths, name)
        if created:
            make_split(paths, split, "project")
            print(f"no split existed: created {shown(split)}")
        folder = os.path.join(paths["folder"], split, name)
        token = uuid.uuid4().hex
        os.mkdir(folder)
        files = [loop_paths.write_claim({**paths, "folder": os.path.join(paths["folder"], split)}, name, token),
                 os.path.join(folder, loop_paths.FEATURE_FILE)]
        write_atomic(files[1], TEMPLATE.format(name=name))
        try:
            settle(paths, files, loop_paths.subject("reserved", project=paths["project"],
                                                    name=f"{shown(split)}/{shown(name)}"))
        except BaseException:
            unstage(paths, files)
            loop_paths.rmtree(folder, ignore_errors=True)
            raise
        if in_git(paths) and has_upstream(paths):
            publish(paths, split, name, token)
    finally:
        loop_paths.unlock(lock)
    return split, folder


def publish(paths, split, name, token):
    """Push the reservation; if the name was won upstream, revert our commit (a new commit) and refuse."""
    mine = run_git(paths["specs"], "rev-parse", "HEAD")[1]

    def lost():
        """Return the refusal when the fetched tree took the name, after reverting our commit and merging it in."""
        why = conflict(paths, split, name, token)
        if why:
            revert(paths, mine, "the name is taken upstream")
            sync_down(paths)
        return why and f"{why}; yours is reverted"
    push(paths, f"{split}/{name}", lost)


def move_refusal(paths, name, source, dest, splits):
    """Return why a feature may not move, or None."""
    for split in (source, dest):
        status = status_of(splits[split])
        if live_claim(status, name):
            return f"it has a live run claim in {shown(split)}"
        state = ((status.get("items") or {}).get(name) or {}).get("state")
        if state in FINAL:
            return f"it is {shown(state)} in {shown(split)}'s status.json and has history there"
    if status_of(splits[dest]).get("shipped"):
        return f"{shown(dest)} is shipped"
    if loop_paths.split_kind(splits[source]) != loop_paths.split_kind(splits[dest]):
        return f"{shown(source)} and {shown(dest)} are not the same kind of split"
    if pushed_branch(paths, name):
        return f"loop/{name} is pushed, so it has begun"
    return None


def recover_command(args):
    """Finish or undo reservations a crash left behind, and say what was done."""
    paths = prepare_paths(args)
    notes = recover(paths)
    print("\n".join(notes) if notes else "nothing to recover")
    return 0


def ship(args):
    """Record, as a person, that a split's final pull request merged (the person's Allow and the lock: project_step)."""
    import argparse as _argparse
    import project_step
    named = _argparse.Namespace(repo=args.repo, specs=args.specs, split=args.split, agent="claude", gh="gh",
                                agent_command=None, backlog_check=None, preflight=None, gate_check=None,
                                words=list(args.words))
    try:
        return project_step.ship(named)
    except project_step.run.Refused as error:
        raise Failed(str(error))
