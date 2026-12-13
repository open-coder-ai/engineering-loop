"""Folder mode's project bodies (FM-4e): the project branch is a snapshot chain, its tip the newest entry.

Git mode keeps the driver's own functions. A folder-mode project (a plain folder recorded with
loop_paths.py set --folder) reaches these bodies instead. Each body imports project_run lazily, as folder_specs does.
"""
import contextlib
import io
import os
import re

import folder_backend
import loop_paths
import project_folder
import verify_folder

TREE = re.compile(r"^checkout: (.+)$", re.MULTILINE)


@contextlib.contextmanager
def refusing():
    """Turn a chain, store or checkout refusal into the driver's own."""
    import project_run as run  # lazy: the driver imports this module first
    try:
        yield
    except (project_folder.Refused, verify_folder.Cannot, loop_paths.CannotCheck, folder_backend.Stop) as error:
        raise run.Refused(str(error)) from error


def state_of(ctx):
    """Return the snapshot store of the project's folder (the staging chain's state folder)."""
    with refusing():
        return loop_paths.folder_state(ctx["production"])[1]


def project_tip(ctx, status):
    """Return the project tip in folder mode: the hash of the chain's newest entry."""
    with refusing():
        return project_folder.tip_of(state_of(ctx))[0]


def open_project(ctx, backlog):
    """Pin, check and preflight as open_project does, then create the staging chain at the folder's current snapshot."""
    import project_run as run
    ctx["plugin_files"] = run.plugin_files_now()
    pinned = ctx["plugin_sha256"] = run.project_trust.plugin_digest(hashes=ctx["plugin_files"])
    if os.path.exists(ctx["status"]):
        raise run.Refused("a status file exists: use resume, not start (resume also retries a project branch "
                          "that was created but not yet pushed)")
    run.refuse_without_agent(ctx)
    with contextlib.suppress(OSError, KeyError):
        os.remove(ctx["state"])  # a record left by an earlier project of this name does not judge the new one
    run.record_lock(ctx)
    try:
        approval = run.check_project(ctx, None)
        run.run_preflight(ctx)
    except run.Stopped as stop:
        raise run.Refused(f"{stop.reason}; {stop.needs}")
    state = state_of(ctx)
    with refusing(), project_folder.locked(state):
        project_folder.quietly(folder_backend.do_snapshot, state=state, root=ctx["production"],
                               label=loop_paths.subject("status", what="started"),
                               max_file_bytes=folder_backend.MAX_FILE_BYTES, max_entries=folder_backend.MAX_ENTRIES)
        tip = project_folder.tip_of(state)[0]
    status = {"project": ctx["project"], "branch": ctx["cfg"]["branch"], "approval": approval,
              "items": {item["id"]: run.new_item() for item in backlog},
              "totals": {"agent_runs": 0, "tokens": None, "cache_read_tokens": 0, "sessions": 0,
                         "sessions_measured": 0, "sessions_costed": 0, "usd": 0.0, "started_at": run.now()},
              "stopped": None, "streak": 0, "repair": None, "session": None, "incomplete": False, "final_pr": None,
              "delivered_tip": tip, "plugin_sha256": pinned,
              **({"ended": [], "approvals": run.first_approval(ctx, approval)} if run.layout2(ctx) else {})}
    run.count_probes(ctx, status)
    run.save(ctx, status)
    run.publish(ctx, "started")
    return status


def make_work(ctx, status, feature):
    """Copy the feature's base snapshot (its recorded base, else the tip) into its work folder; return the folder."""
    import project_step_work as work
    with refusing():
        state = state_of(ctx)
        base = status["items"][feature].get("base") or project_folder.tip_of(state)[0]
        folder = work.work_folder(ctx, feature)
        work.clear_path(folder)
        work.settle_left(folder, ctx["production"])
        return project_folder.work_copy(state, base, folder)


def suite_checkout(ctx, folder, commit, steps=None):
    """Copy the snapshot a folder-mode tip names into a checkout under folder, with verify_folder.prepare."""
    import project_run as run
    if steps:
        raise run.Refused("a delivery's git steps do not run in folder mode (its delivery is not built yet)")
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            verify_folder.prepare(ctx["production"], "latest", folder, anchor=commit)
    except verify_folder.Cannot as error:
        raise run.Refused(str(error))
    return TREE.search(out.getvalue()).group(1)


def cut_origin(tree):
    """A folder-mode copy has no remote to cut: nothing is pointed away, and the copy holds no git folder."""
