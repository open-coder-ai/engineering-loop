"""Add, list, show, move and drop the features of a specs repo laid out as [project]/[split]/[feature]/."""
import argparse
import json
import os
import re
import sys
import uuid

import loop_paths
from loop_md import clean_text as shown, console_replace, write_atomic
from loop_paths import Failed, NotSet, git, run_git

FINAL = ("merged", "failed", "parked")
LEGACY = re.compile(r"^[ \t]*-[ \t]*Legacy:[ \t]*(W\d+)[ \t]*$", re.MULTILINE | re.IGNORECASE)
DROPPED = re.compile(r"^[ \t]*dropped:[ \t]*yes[ \t]*$", re.MULTILINE | re.IGNORECASE)
RELEASE = re.compile(r"^release-(\d+)$")
APPROVAL_LABELS = {"yes": "approved", "stale": "stale", "no": "no", "n/a": "-"}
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


def in_git(paths):
    """Say whether the specs folder is a git repository."""
    return run_git(paths["specs"], "rev-parse", "--git-dir")[0] == 0


def has_upstream(paths):
    """Say whether the specs repo's branch tracks a remote branch."""
    return run_git(paths["specs"], "rev-parse", "--abbrev-ref", "@{u}")[0] == 0


def project_rel(paths):
    """Return the project folder as a path inside the specs repo, with forward slashes."""
    return os.path.relpath(paths["folder"], paths["specs"]).replace(os.sep, "/")


def rel(paths, *parts):
    """Return a path under the project folder as git names it, relative to the specs repo."""
    return "/".join([project_rel(paths), *parts])


def read_json(path):
    """Return the JSON object in a file, {} when it is not there; a file that is no object raises NotSet."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as error:
        raise NotSet(f"cannot read {path}: {error}") from error
    if not isinstance(data, dict):
        raise NotSet(f"{path} holds no object")
    return data


def read_text(path):
    """Return a file's text, or '' when it is not there."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except FileNotFoundError:
        return ""


def prepare_paths(args):
    """Return the paths for the repo, refusing a project folder still in layout 1."""
    paths = loop_paths.locate(args.repo, args.specs)
    if paths["layout"] == 1:
        raise NotSet(f"{paths['folder']} is laid out as layout 1 (a project/ or NNN-* folder, no {loop_paths.LAYOUT}); "
                     "run loop_features.py migrate first, which never guesses which layout is meant")
    names = [name for name, _, _ in loop_paths.feature_dirs(paths)]
    for name in sorted({name for name in names if names.count(name) > 1}):
        loop_paths.feature_dir(paths, name)
    return paths


def lock_folder(paths):
    """Take the project folder's reservation lock; return its path."""
    os.makedirs(paths["folder"], exist_ok=True)
    return loop_paths.locked(paths["folder"])


def settle(paths, files, message):
    """Commit exactly these files in the specs repo, when it is a git repository."""
    if in_git(paths):
        loop_paths.must(paths, "stage the files", "add", "--", *files)
        loop_paths.must(paths, "commit the files", "commit", "-q", "-m", message, "--", *files)


def prepare(paths):
    """Write and commit the project-level files layout 2 needs (the marker, the claim, .run/ ignored) when new."""
    os.makedirs(paths["folder"], exist_ok=True)
    marker = os.path.join(paths["folder"], loop_paths.LAYOUT)
    if not os.path.exists(marker):
        write_atomic(marker, loop_paths.LAYOUT_LINE + "\n")
    loop_paths.claim_folder(paths)
    loop_paths.keep_working_files_out(paths["specs"])
    files = [marker, os.path.join(paths["folder"], loop_paths.CLAIM), os.path.join(paths["specs"], loop_paths.IGNORE)]
    new = [path for path in files if os.path.exists(path) and in_git(paths) and loop_paths.untracked_file(
        paths["specs"], path)]
    if new:
        settle(paths, new, loop_paths.subject("layout2", project=paths["project"]))


def fetch(paths):
    """Fetch the specs repo's upstream, when it has one; a failed fetch stops the caller (fail closed)."""
    if in_git(paths) and has_upstream(paths):
        loop_paths.must(paths, "fetch the specs repo", "fetch", "-q")


def upstream_files(paths):
    """Return every file path of this project the upstream branch holds, relative to the project folder."""
    if not (in_git(paths) and has_upstream(paths)):
        return []
    code, out, error = run_git(paths["specs"], "ls-tree", "-r", "-z", "--name-only", "@{u}", "--",
                              project_rel(paths) + "/")
    if code != 0:
        raise Failed(f"cannot read the upstream of {paths['specs']}: {error}")
    return [line[len(project_rel(paths)) + 1:] for line in out.split("\0") if line]


def upstream_where(paths, files=None):
    """Return {feature name: [split]} for the features and {split name: True} the upstream holds."""
    features, splits = {}, set()
    for path in upstream_files(paths) if files is None else files:
        parts = path.split("/")
        if len(parts) == 3 and parts[2] == loop_paths.FEATURE_FILE:
            features.setdefault(parts[1], []).append(parts[0])
        if len(parts) == 2 and parts[1] == loop_paths.SPLIT_FILE:
            splits.add(parts[0])
    return features, splits


def upstream_token(paths, split, name):
    """Return the reservation token of a feature's claim file in the upstream branch, or None."""
    shown = git(paths["specs"], "show", f"@{{u}}:{rel(paths, split, name, loop_paths.RESERVATION)}")
    found = loop_paths.TOKEN.search(shown or "")
    return found.group(1) if found else None


def pushed_branch(paths, name):
    """Say whether loop/[name] exists on the production repo's origin; no origin says no, a failed ask stops."""
    if run_git(paths["production"], "remote", "get-url", "origin")[0] != 0:
        return False
    code, out, error = run_git(paths["production"], "ls-remote", "--heads", "origin", f"refs/heads/loop/{name}")
    if code != 0:
        raise Failed(f"cannot ask the production repo's origin whether loop/{name} exists: {error}")
    return bool(out)


def status_of(split_folder):
    """Return the split's status.json as a dict, {} when the split has none."""
    return read_json(os.path.join(split_folder, "status.json"))


def live_claim(status, name):
    """Say whether the feature has a run claim whose process, or its session's, is still alive."""
    import project_run
    import project_trust
    one = (status.get("runs") or {}).get(name)
    one = one if isinstance(one, dict) else {}
    return any(project_trust.same_process(proc.get("pid"), proc.get("start"), project_run.alive)
               for proc in (one, one.get("session") or {}) if isinstance(proc, dict))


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
            loop_paths.rmtree(folder, ignore_errors=True)
            notes.append(f"removed {shown(split)}/{shown(name)}: a crash left it uncommitted")
    return notes


def revert(paths, sha, why):
    """Undo a reservation commit with a new commit (never a reset); raise Failed when git cannot."""
    try:
        code, _, error = run_git(paths["specs"], "revert", "--no-edit", sha)
    except NotSet as refused:  # a revert that stopped on a conflict was aborted in the private copy
        raise Failed(f"could not revert {sha[:10]} ({why}): {refused}") from refused
    if code != 0:
        run_git(paths["specs"], "revert", "--abort")
        raise Failed(f"could not revert {sha[:10]} ({why}): {error}")


def sync_down(paths):
    """Merge the upstream into the branch (never a rebase); a merge that fails is aborted and stops the caller."""
    try:
        code, _, why = run_git(paths["specs"], "pull", "-q", "--no-rebase", "--no-edit")
    except NotSet as error:  # a merge that stopped on a conflict was aborted in the private copy: nothing was applied
        raise Failed(f"pulling {paths['specs']} did not merge: {error}") from error
    if code != 0:
        run_git(paths["specs"], "merge", "--abort")
        raise Failed(f"pulling {paths['specs']} did not merge: {why}")


def push(paths, what, check=None):
    """Push the branch; if the remote moved, fetch, run check (it may refuse), merge, retry (5 tries)."""
    error = ""
    for _ in range(loop_paths.ATTEMPTS):
        code, _, error = run_git(paths["specs"], "push", "-q")
        if code == 0:
            return
        loop_paths.must(paths, "fetch the specs repo after a refused push", "fetch", "-q")
        refusal = check() if check else None
        if refusal:
            raise Failed(refusal)
        sync_down(paths)
    raise Failed(f"the push of {what} was refused {loop_paths.ATTEMPTS} times; it is committed locally only: {error}")


def conflict(paths, split, name, token):
    """Return why a new split (split None) or a reservation lost the name upstream, or None."""
    features, splits = upstream_where(paths)
    held = features.get(name)
    if held and any(upstream_token(paths, other, name) != token for other in held):
        return f"taken: {shown(held[0])}/{shown(name)} was reserved first by another session"
    if name in splits:
        return f"taken: {shown(name)} is a split upstream; a split and a feature never share a name"
    return None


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
            os.remove(lock)
        return notes
    except (NotSet, Failed) as error:
        if strict:
            raise
        print(f"warning: recover did not finish: {shown(error)}", file=sys.stderr)
        return []


def clear_untracked_candidates(paths):
    """Return the feature folders that hold only claim and feature.md and are not tracked by git."""
    return [folder for _, _, folder in loop_paths.feature_dirs(paths)
            if sorted(os.listdir(folder)) == sorted([loop_paths.RESERVATION, loop_paths.FEATURE_FILE])
            and loop_paths.untracked_file(paths["specs"], os.path.join(folder, loop_paths.RESERVATION))]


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


def new_release(paths):
    """Return the next release-N name: the highest existing one plus one."""
    taken = [int(m.group(1)) for m in (RELEASE.match(name) for name in loop_paths.split_dirs(paths)) if m]
    return f"release-{max(taken, default=0) + 1}"


def make_split(paths, name, kind):
    """Create and commit a split folder (the caller holds the lock); return its folder."""
    if not loop_paths.valid_split_name(name):
        raise Failed(f"{name!r} is not a split name: up to 40 lowercase letters, digits, single hyphens; not reserved, "
                     "and not starting with digits and a hyphen (a layout-1 spec folder's name)")
    if os.path.exists(os.path.join(paths["folder"], name)):
        raise Failed(f"{os.path.join(paths['folder'], name)} exists already")
    features, splits = upstream_where(paths)
    if name in splits or name in features or any(found == name for found, _, _ in loop_paths.feature_dirs(paths)):
        raise Failed(f"taken: {name} is already a split or a feature name in this project")
    folder = os.path.join(paths["folder"], name)
    os.makedirs(folder)
    write_atomic(os.path.join(folder, loop_paths.SPLIT_FILE), f"kind: {kind}\n")
    settle(paths, [os.path.join(folder, loop_paths.SPLIT_FILE)],
           loop_paths.subject("split_added", project=paths["project"], name=name))
    return folder


def split_add(args):
    """Create a split folder with its split.md, and the marker of layout 2 when the project has none yet."""
    paths = prepare_paths(args)
    lock = lock_folder(paths)
    try:
        prepare(paths)
        fetch(paths)
        kind = "single" if args.single else "project"
        name = args.name or ("single" if args.single else new_release(paths))
        folder = make_split(paths, name, kind)
        if in_git(paths) and has_upstream(paths):
            mine = run_git(paths["specs"], "rev-parse", "HEAD")[1]

            def lost():
                """Return the refusal when a split or a feature of this name is now upstream; our commit is reverted."""
                why = conflict(paths, None, name, None)
                if why:
                    revert(paths, mine, "the name is taken upstream")
                    sync_down(paths)
                return why and f"{why}; the split was reverted"
            push(paths, f"split {name}", lost)
    finally:
        os.remove(lock)
    print(f"split: {shown(name)}")
    print(f"split folder: {shown(folder)}")
    print(f"kind: {kind}")
    return 0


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


def reserve(paths, name, wanted):
    """Reserve the feature under the reservation lock: check, create, commit, push; return (split, folder)."""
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
            loop_paths.rmtree(folder, ignore_errors=True)
            raise
        if in_git(paths) and has_upstream(paths):
            publish(paths, split, name, token)
    finally:
        os.remove(lock)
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


def add(args):
    """Reserve a feature name in a split and write its feature.md; the name is refused when taken, never suffixed."""
    paths = prepare_paths(args)
    for note in recover(paths):
        print(note)
    split, folder = reserve(paths, args.name, args.split)
    print(f"feature: {shown(args.name)}")
    print(f"split: {shown(split)}")
    print(f"feature folder: {shown(folder)}")
    print(f"branch: loop/{shown(args.name)}")
    return 0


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


def list_features(args):
    """Print every feature of the project with its split, state, approval and overlaps."""
    paths = prepare_paths(args)
    recover(paths, strict=False)
    table = rows(paths, args.split, args.open)
    if args.json:
        print(json.dumps(table, indent=2, sort_keys=True))
        return 0
    if not table:
        print("no features")
        return 0
    header = ("feature", "split", "state", "approved", "overlaps")
    cells = [header] + [(shown(row["feature"]), shown(row["split"]), row["state"], APPROVAL_LABELS[row["approved"]],
                         ", ".join(row["overlaps"]) or "-") for row in table]
    widths = [max(len(line[column]) for line in cells) for column in range(len(header))]
    for line in cells:
        print("  ".join(cell.ljust(width) for cell, width in zip(line, widths)).rstrip())
    return 0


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


def move(args):
    """Move a feature that has not run to another split of the same kind, keeping its name and branch."""
    paths = prepare_paths(args)
    for note in recover(paths):
        print(note)
    lock = lock_folder(paths)
    try:
        fetch(paths)
        folder = loop_paths.feature_dir(paths, args.name)
        if not folder:
            raise Failed(f"no feature named {args.name} in {paths['folder']}")
        source, splits = os.path.basename(os.path.dirname(folder)), loop_paths.split_dirs(paths)
        if args.to not in splits:
            raise Failed(f"there is no split {shown(args.to)}; loop_features.py split add --name {shown(args.to)}")
        if args.to == source:
            raise Failed(f"{shown(args.name)} is in {shown(source)} already")
        refusal = move_refusal(paths, args.name, source, args.to, splits)
        if refusal:
            raise Failed(f"{args.name} cannot move: {refusal}")
        target = os.path.join(splits[args.to], args.name)
        if in_git(paths):
            loop_paths.must(paths, "move the feature", "mv", folder, target)
            subject = loop_paths.subject("moved", project=paths["project"], name=shown(args.name), source=shown(source),
                                         target=shown(args.to))
            loop_paths.must(paths, "commit the move", "commit", "-q", "-m", subject, "--", folder, target)
            if has_upstream(paths):
                push(paths, f"the move of {args.name}")
        else:
            os.rename(folder, target)
    finally:
        os.remove(lock)
    print(f"moved: {shown(args.name)} from {shown(source)} to {shown(args.to)}")
    print(f"feature folder: {shown(target)}")
    print("its approval no longer matches the new split: a person approves it again")
    return 0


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


def drop(args):
    """Mark a feature dropped (dropped: yes in feature.md); its folder and its name stay."""
    paths = prepare_paths(args)
    for note in recover(paths):
        print(note)
    lock = lock_folder(paths)
    try:
        fetch(paths)
        folder = loop_paths.feature_dir(paths, args.name)
        if not folder:
            raise Failed(f"no feature named {args.name} in {paths['folder']}")
        split = os.path.basename(os.path.dirname(folder))
        status = status_of(os.path.dirname(folder))
        if live_claim(status, args.name):
            raise Failed(f"{args.name} has a live run claim in {shown(split)}; stop the run first")
        if is_dropped(folder):
            print(f"{shown(args.name)} is dropped already")
            return 0
        path = os.path.join(folder, loop_paths.FEATURE_FILE)
        text = read_text(path)
        write_atomic(path, text + ("" if not text or text.endswith("\n") else "\n") + "dropped: yes\n")
        settle(paths, [path], loop_paths.subject("dropped", project=paths["project"],
                                                      name=f"{shown(split)}/{shown(args.name)}"))
        if in_git(paths) and has_upstream(paths):
            push(paths, f"the drop of {args.name}")
    finally:
        os.remove(lock)
    print(f"dropped: {shown(split)}/{shown(args.name)} (the folder and the name stay reserved)")
    return 0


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


def main(argv=None):
    """Run a features command; exit 0 when done, 2 when it was refused or could not be done."""
    console_replace()
    try:
        return run(argv)
    except (NotSet, Failed) as error:
        print(f"error: {shown(error)}", file=sys.stderr)
        return 2


def run(argv=None):
    """Run a features command; a refusal is raised (NotSet or Failed), its text not yet escaped."""
    given = sys.argv[1:] if argv is None else list(argv)
    if given[:1] == ["migrate"]:
        import loop_migrate
        return loop_migrate.main(given[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    common.add_argument("--specs", help="use this specs repo for this call instead of the saved one")
    commands = parser.add_subparsers(dest="command", required=True)
    split = commands.add_parser("split", help="split commands")
    sub = split.add_subparsers(dest="split_command", required=True)
    sadd = sub.add_parser("add", parents=[common], help="create a split folder")
    sadd.add_argument("--name", help="the split's name (default: release-N, or single with --single)")
    sadd.add_argument("--single", action="store_true", help="a split of single runs, with no project branch")
    sadd.set_defaults(run=split_add)
    fadd = commands.add_parser("add", parents=[common], help="reserve a feature name and write its feature.md")
    fadd.add_argument("--name", required=True, help="the feature's name: lowercase letters, digits and hyphens")
    fadd.add_argument("--split", help="the split to add it to (default: the only open one)")
    fadd.set_defaults(run=add)
    lst = commands.add_parser("list", parents=[common], help="every feature, its split, state and approval")
    lst.add_argument("--open", action="store_true", help="hide delivered, shipped and dropped features")
    lst.add_argument("--split", help="only this split")
    lst.add_argument("--json", action="store_true", help="print JSON")
    lst.set_defaults(run=list_features)
    shw = commands.add_parser("show", parents=[common], help="one feature: folder, split, branch, state, approval")
    shw.add_argument("name")
    shw.set_defaults(run=show)
    mov = commands.add_parser("move", parents=[common], help="move a feature that has not run to another split")
    mov.add_argument("name")
    mov.add_argument("--to", required=True, help="the split to move it to")
    mov.set_defaults(run=move)
    drp = commands.add_parser("drop", parents=[common], help="mark a feature dropped; its name stays reserved")
    drp.add_argument("name")
    drp.set_defaults(run=drop)
    rec = commands.add_parser("recover", parents=[common], help="finish or undo reservations a crash left")
    rec.set_defaults(run=recover_command)
    shp = commands.add_parser("ship", parents=[common], help="a person's step: the split's final pull request merged")
    shp.add_argument("split")
    shp.set_defaults(run=ship)
    args = parser.parse_args(argv)
    args.words = list(given)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
