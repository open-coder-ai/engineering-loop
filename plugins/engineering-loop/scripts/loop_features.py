"""Add, list, show, move and drop the features of a specs repo laid out as [project]/[split]/[feature]/."""
import argparse
import json
import os
import sys

import loop_paths
from loop_features_git import (
    carried,
    conflict,
    fetch,
    has_upstream,
    in_git,
    lock_folder,
    noted,
    prepare,
    prepare_paths,
    push,
    pushed_branch,
    read_json,
    read_text,
    revert,
    run_git,
    settle,
    sync_down,
    upstream_where,
)
from loop_features_reserve import (
    TEMPLATE,
    make_split,
    move_refusal,
    publish,
    recover,
    recover_command,
    reserve,
    ship,
)
from loop_features_state import (
    APPROVAL_LABELS,
    FINAL,
    is_dropped,
    live_claim,
    new_release,
    reservations,
    rows,
    show,
    state_of,
    status_of,
)
from loop_md import clean_text as shown
from loop_md import console_replace, write_atomic
from loop_paths import Failed, NotSet

# Other scripts and tests read these names from here; they moved to the loop_features_* modules.
__all__ = ["FINAL", "TEMPLATE", "publish", "pushed_branch", "read_json", "reservations", "state_of", "upstream_where"]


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
        loop_paths.unlock(lock)
    noted(args, paths)
    print(f"split: {shown(name)}")
    print(f"split folder: {shown(folder)}")
    print(f"kind: {kind}")
    return 0


def add(args):
    """Reserve a feature name in a split and write its feature.md; the name is refused when taken, never suffixed."""
    paths = prepare_paths(args)
    for note in recover(paths):
        print(note)
    split, folder = reserve(paths, args.name, args.split)
    noted(args, paths)
    print(f"feature: {shown(args.name)}")
    print(f"split: {shown(split)}")
    print(f"feature folder: {shown(folder)}")
    print(f"branch: loop/{shown(args.name)}")
    return 0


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
            carried(paths, folder, target)
            subject = loop_paths.subject("moved", project=paths["project"], name=shown(args.name), source=shown(source),
                                         target=shown(args.to))
            loop_paths.must(paths, "commit the move", "commit", "-q", "-m", subject, "--", folder, target)
            if has_upstream(paths):
                push(paths, f"the move of {args.name}")
        else:
            os.rename(folder, target)
    finally:
        loop_paths.unlock(lock)
    noted(args, paths)
    print(f"moved: {shown(args.name)} from {shown(source)} to {shown(args.to)}")
    print(f"feature folder: {shown(target)}")
    print("its approval no longer matches the new split: a person approves it again")
    return 0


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
        loop_paths.unlock(lock)
    noted(args, paths)
    print(f"dropped: {shown(split)}/{shown(args.name)} (the folder and the name stay reserved)")
    return 0


def main(argv=None, light=False):
    """Run a features command; exit 0 when done, 2 when it was refused or could not be done. `light`: called by a small
    run's own step, whose records may lie in the project; no command line says so."""
    console_replace()
    try:
        return run(argv, light)
    except (NotSet, Failed) as error:
        print(f"error: {shown(error)}", file=sys.stderr)
        return 2


def run(argv=None, light=False):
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
    args.words, args.light = list(given), light
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
