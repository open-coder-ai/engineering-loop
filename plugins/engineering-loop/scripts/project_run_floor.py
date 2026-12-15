"""The spec floor of a layout-1 item that has none yet: below its own earlier folder when that holds progress."""
import datetime
import os

import loop_paths
from project_run_base import Refused


def committed_at(ctx, name):
    """Return when the specs repo last committed the spec folder (the far future when it never did)."""
    import project_run as run
    code, said = run.run_git(ctx["specs"], "log", "-1", "--format=%cI", "--",
                             os.path.relpath(os.path.join(ctx["folder"], name), ctx["specs"]))
    if code == 0 and said.strip():
        return datetime.datetime.fromisoformat(said.strip())
    return datetime.datetime.max.replace(tzinfo=datetime.timezone.utc)


def resume_floor(ctx, status, item):
    """Return the spec floor for an item that has no floor yet (layout 1): the highest spec number, so a new session
    reserves a folder of its own, unless an earlier attempt left a committed folder that names the item and holds
    progress (a restart after the status was deleted): then the number below it, so the session resumes that folder.

    Only a folder committed before this project began counts: one a session made since is not an earlier attempt's.
    Several folders naming the item, one of them with progress, are not guessed between: the refusal names them.
    """
    import project_run as run
    top = run.highest_spec(ctx)
    if not ctx.get("folder"):
        return top  # no project folder to look in
    began = loop_paths.parse_utc(status["totals"]["started_at"])
    mine = [(number, name) for number, name in loop_paths.numbered(ctx["folder"])
            if run.committed_item(ctx, name) == item and committed_at(ctx, name) <= began]
    worked = [number for number, name in mine if run.progressed(ctx, os.path.join(ctx["folder"], name))]
    if not worked:
        return top
    if len(mine) > 1:
        raise Refused(f"{len(mine)} spec folders name {item} ({', '.join(name for _, name in mine)}) and one holds "
                      "progress: a person keeps the folder to resume and removes the others from the specs repo "
                      f"(git rm -r, commit), then runs {item} again")
    return worked[0] - 1
