"""A record an earlier attempt left in a feature's folder: cleared when the specs repo holds it, else named."""
import os

import loop_paths
import project_run as run
from project_run import NotNow
from project_step_work import work_folder

LEFT = "result.json"  # what an attempt writes last: with it there, the driver would count a result nobody made now


def kept_by_specs_repo(ctx, path):
    """Say whether the specs repo's last commit holds the file exactly as it is: removing it then loses nothing."""
    rel = os.path.relpath(path, ctx["specs"])
    return (run.run_git(ctx["specs"], "ls-files", "--error-unmatch", "--", rel)[0] == 0
            and run.run_git(ctx["specs"], "diff", "--quiet", "HEAD", "--", rel)[0] == 0)


def stale_names(ctx, status, feature):
    """Return the paths an earlier attempt left in the feature's folder that this first run must not meet, else []."""
    entry = status["items"][feature]
    if (not run.layout2(ctx) or ctx.get("folder_mode") or entry.get("attempts") or entry.get("session_ids")
            or entry.get("own_spec") is not None or run.registered_repair(status, feature)):
        return []  # a layout-1 item reuses its folder; a run begun already, or a repair item, is judged elsewhere
    path = os.path.join(run.spec_dir(ctx, feature), LEFT)
    return [path] if os.path.exists(path) else []


def clear_stale(ctx, status, feature):
    """Before a feature's first session: remove the result.json an earlier attempt left when the specs repo's last
    commit holds it as it is (the removal is committed, the file stays in history); otherwise refuse and name it."""
    for path in stale_names(ctx, status, feature):
        if not kept_by_specs_repo(ctx, path):
            raise NotNow(f"{path} was left by an earlier attempt and is not committed as it is in the specs repo, so "
                         "removing it could lose work: a person reads it, commits or removes it, then runs "
                         f"{feature} again")
        os.remove(path)
        names = [os.path.relpath(path, ctx["specs"])]
        if run.stage(ctx["specs"], names, "the removal of a stale result.json"):
            code, output = run.run_git_waiting(
                ctx["specs"], "commit", "-m",
                loop_paths.subject("status", what=f"{feature} earlier attempt's result.json cleared"), "--", *names)
            if code != 0:
                raise run.Refused(f"cannot commit the removal of {path} to the specs repo: {output}")
        print(f"{feature}: cleared the result.json an earlier attempt left (the specs repo's history keeps it)")


def left_checkout(ctx, feature):
    """Return the work checkout an earlier attempt left for the feature (the next run settles it), or None."""
    folder = work_folder(ctx, feature)
    return folder if os.path.lexists(folder) else None
