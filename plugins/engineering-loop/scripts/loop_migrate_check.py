"""What `loop_migrate.py --apply` needs that a plan alone does not show, so the dry run refuses it too."""
import os

import loop_features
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
