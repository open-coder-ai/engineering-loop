"""The spec floor of a layout-1 item that has none yet: below its own earlier folder when that holds progress."""
import os

import loop_paths
from project_run_base import Refused


def resume_floor(ctx, item):
    """Return the spec floor for an item that has no floor yet (layout 1): the highest spec number, so a new session
    reserves a folder of its own, unless an earlier attempt left a committed folder that names the item and holds
    progress (a restart after the status was deleted): then the number below it, so the session resumes that folder.

    Several folders naming the item, one of them with progress, are not guessed between: the refusal names them.
    """
    import project_run as run
    top = run.highest_spec(ctx)
    if not ctx.get("folder"):
        return top  # no project folder to look in
    mine = [(number, name) for number, name in loop_paths.numbered(ctx["folder"])
            if run.committed_item(ctx, name) == item]
    worked = [number for number, name in mine if run.progressed(ctx, os.path.join(ctx["folder"], name))]
    if not worked:
        return top
    if len(mine) > 1:
        raise Refused(f"{len(mine)} spec folders name {item} ({', '.join(name for _, name in mine)}) and one holds "
                      "progress: a person keeps the folder to resume and removes the others from the specs repo "
                      f"(git rm -r, commit), then runs {item} again")
    return worked[0] - 1
