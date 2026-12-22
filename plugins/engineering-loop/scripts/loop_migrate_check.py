"""What `loop_migrate.py --apply` needs that a plan alone does not show, so the dry run refuses it too."""
import os

import interpreter
import loop_features
import loop_paths
from loop_paths import Failed

SINGLE = "single"  # the split the single runs go to


def check_free(paths, names, split):
    """Refuse a name that is a split's or that a pushed loop/ branch already uses."""
    for name in names:
        if name == split:
            raise Failed(f"{name} is the name of the split; a feature and a split never share a name")
        if loop_features.pushed_branch(paths, name):
            raise Failed(f"the branch loop/{name} exists on origin from an earlier run; choose another name")


def check_apply(paths, plan, project):
    """Refuse (Failed), or mark a row's problem, for what --apply would stop at part-way: the split named like the
    folder the single runs go to, and a feature or spec folder named like a file or folder project/ already holds."""
    held = set(os.listdir(project)) if os.path.isdir(project) else set()
    if plan["singles"] and plan["split"] == SINGLE:
        raise Failed(f"the project branch is project/{SINGLE}, but the single runs ({', '.join(plan['singles'])}) go "
                     f"to a split named {SINGLE}; rename the project branch in preflight.md and brief.md, then migrate")
    if plan["kind"] == "finished" and "project-verify.md" in held:
        raise Failed(f"{project} holds a project-verify.md of its own; it would be overwritten by the record that "
                     "moves in beside it")
    for row in plan["items"]:
        if row["problem"] is None and row["name"] in held:
            row["problem"] = f"{row['name']} is also a file or folder of project/"
    for name, _ in plan["legacy"]:
        if name in held:
            raise Failed(f"the spec folder {name} would move into a split that holds a {name} already (from project/)")


def refuse_half_migrated(paths):
    """Refuse a folder an earlier migration left half done: no marker, but a split (split.md) is already there."""
    folder = paths["folder"]
    splits = sorted(loop_paths.child_dirs(folder, loop_paths.SPLIT_FILE))
    if os.path.exists(os.path.join(folder, loop_paths.LAYOUT)) or not splits:
        return
    where = f"git -C {interpreter.path_word(paths['specs'])}"
    moved = interpreter.path_word(folder)
    raise Failed(
        f"{folder} is half migrated: it has {', '.join(splits)} (split.md) but no {loop_paths.LAYOUT}; an earlier "
        "migration stopped part-way. Nothing is guessed. To go back to before it: "
        f"1. {where} status --short -- {moved}   (what a failed step left: staged moves `R`, new files `??`); "
        f"2. {where} restore --staged --worktree --source=HEAD -- {moved}   (unstages the moves and puts each tracked "
        "file back as the last commit has it; it drops every change there not committed, so read step 1 first), then "
        "remove what is still untracked there by hand, keeping nothing of the migration; "
        f"3. {where} log --oneline --grep 'specs layout 2' -- {moved}   (the migration's commits, newest first; "
        f"none when it stopped before its first); 4. {where} revert --no-edit <newest>^..<oldest>   (one new commit "
        "that undoes them; no reset); then migrate again. Or finish it by hand and write the marker "
        f"({loop_paths.LAYOUT_LINE!r} in {loop_paths.LAYOUT}).")
