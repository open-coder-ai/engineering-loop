"""Folder mode's project bodies (FM-4e): the project branch is a snapshot chain, its tip the newest entry.

Git mode keeps the driver's own functions. A folder-mode project (a plain folder recorded with
loop_paths.py set --folder) reaches these bodies instead. Each body imports project_run lazily, as folder_specs does.
Outside edits (FM-4f2): a parked delivery names the staging paths in status["outside"]; a person's accept snapshots
staging (accept_outside); a cut-off delivery is settled by its delivering marker (reconcile_delivery).
"""
import argparse
import contextlib
import io
import json
import os
import re
import shutil
import tempfile

import folder_backend
import loop_paths
import project_folder
import verify_folder

TREE = re.compile(r"^checkout: (.+)$", re.MULTILINE)
SNAPSHOT_HEX = re.compile(r"^[0-9a-f]{64}$")
WORK_STATE = "work-state"  # the snapshot stores of the feature work folders: <loop home>/work-state/<project>/<feature>
DELIVERY = "delivery"  # the label of a delivery's snapshot, in a work store and in the staging chain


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
    state = state_of(ctx)
    if os.path.exists(os.path.join(state, "log.jsonl")):
        raise run.Refused(f"a snapshot chain exists for {ctx['production']}: use resume, or move its state folder away")
    run.refuse_without_agent(ctx)
    with contextlib.suppress(OSError, KeyError):
        os.remove(ctx["state"])  # a record left by an earlier project of this name does not judge the new one
    run.record_lock(ctx)
    try:
        approval = run.check_project(ctx, None)
        run.run_preflight(ctx)
    except run.Stopped as stop:
        raise run.Refused(f"{stop.reason}; {stop.needs}")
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
    """Copy the feature's base snapshot (its recorded base, else the tip) into its work folder, and record that folder
    with its own snapshot store (the verify stamp and the delivery read it); return the folder."""
    import project_step_work as work
    with refusing():
        state = state_of(ctx)
        base = status["items"][feature].get("base") or project_folder.tip_of(state)[0]
        folder = work.work_folder(ctx, feature)
        work.clear_path(folder)
        work.settle_left(folder, ctx["production"])
        copy = project_folder.work_copy(state, base, folder)
        record_work(ctx, feature, folder)
        return copy


def work_state_of(ctx, feature):
    """Return the snapshot store of a feature's work folder."""
    return os.path.join(loop_paths.home(), WORK_STATE, ctx["project"], feature)


def record_work(ctx, feature, folder):
    """Record a work folder in folder mode with its own snapshot store, emptied first; its notice is not printed."""
    specs = loop_paths.folder_records()[os.path.realpath(ctx["production"])]["specs"]
    store = work_state_of(ctx, feature)
    loop_paths.rmtree(store, ignore_errors=True)
    with contextlib.redirect_stdout(io.StringIO()):
        loop_paths.save_folder(argparse.Namespace(folder=folder, state=store, specs_folder=specs))


def forget_work(ctx, feature):
    """Remove a delivered feature's work folder, its folder-mode record and its snapshot store."""
    import project_step_work as work
    folder = work.work_folder(ctx, feature)
    real = os.path.realpath(folder)
    work.remove_work(folder)
    saved = loop_paths.folder_records()
    if saved.pop(real, None) is not None:
        loop_paths.write_atomic(os.path.join(loop_paths.home(), loop_paths.FOLDER_MODE),
                                json.dumps(saved, indent=2, sort_keys=True) + "\n")
    loop_paths.rmtree(work_state_of(ctx, feature), ignore_errors=True)


def stamped(spec, manifest):
    """Say whether the spec's verify.md 'Snapshot verified:' line stamps the manifest."""
    try:
        with open(os.path.join(spec, "verify.md"), encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return False
    line = next((row for row in text.splitlines() if "Snapshot verified:" in row), "")
    found = verify_folder.SNAPSHOT_LINE.search(line)
    return bool(found and found.group(2) == manifest)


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


def deliver(ctx, status, item, result, spec):
    """Deliver a merged folder-mode result: snapshot the work folder, check it against result.json and verify.md, build
    the project tip plus the work's change, run the suite on a copy, then snapshot the staging folder into the chain.

    The change is taken from a checkout of the work snapshot the checks judged, never from the live work folder.
    Return None when delivered, else (state, reason), as project_run.deliver does. Git's own steps do not run here:
    loop_gate.py check merge, the tests-lock checks and the tool-config and package facts (they read commits).
    """
    import project_run as run
    import project_run_outside
    import project_step_work as work
    name = os.path.basename(spec)
    manifest = str(result.get("snapshot") or "").lower()
    if not SNAPSHOT_HEX.match(manifest):
        return "failed", "result.json names no 64-hex snapshot"
    if not ctx["cfg"]["suite"] and not ctx["cfg"].get("later"):
        raise run.Refused("preflight.md names no test command, so an item cannot be delivered without running a suite")
    if not stamped(spec, manifest):
        return "failed", "verify.md does not stamp the snapshot result.json names"
    holder = next((other for other, entry in status["items"].items() if other != item and entry["state"] == "merged"
                   and entry.get("commit") == manifest), None)
    if holder:
        return "failed", f"snapshot {manifest[:12]} is already held by {holder}"
    with refusing():
        state = state_of(ctx)
        folder = work.work_folder(ctx, item)
        project_folder.quietly(folder_backend.do_snapshot, state=work_state_of(ctx, item), root=folder,
                               label=DELIVERY, max_file_bytes=folder_backend.MAX_FILE_BYTES,
                               max_entries=folder_backend.MAX_ENTRIES)
        judged, snapshot = project_folder.tip_of(work_state_of(ctx, item))
        if snapshot["manifest"] != manifest:
            return "failed", "the work copy changed after verify"
        base = status["items"][item].get("base")
        if base not in {known for known, _ in project_folder.entries_of(state)}:
            return "failed", "the item's base snapshot is not in the staging chain"
        parent = os.path.join(loop_paths.home(), "work", ctx["project"])
        os.makedirs(parent, exist_ok=True)
        copy = tempfile.mkdtemp(prefix=f"{item}-checked-", dir=parent)  # the snapshot the checks judged, as a folder
        try:
            checked = project_folder.work_copy(work_state_of(ctx, item), judged, os.path.join(copy, "work"))
            changes = project_folder.change_set(state, base, checked)
            tip = run.project_tip(ctx, status)
            tree = tempfile.mkdtemp(prefix=f"{item}-tree-", dir=parent)
            try:
                built = project_folder.apply(state, tip, changes, tree)
                if built["result"] == "moved":
                    return "parked", "project branch moved"
                check = tree + "-check"  # the suite runs on a copy: the tree it judged is the one delivered
                shutil.copytree(tree, check)
                try:
                    run.check_plugin(status, ctx)
                    cut_origin(check)
                    commands = run.suite_of(ctx, status)
                    failing = run.run_suite(ctx, check, commands) if commands else None
                    run.check_orphans(status)
                finally:
                    loop_paths.rmtree(check, ignore_errors=True)
                if failing:
                    return "failed", f"the suite fails on the item tip: {failing}"
                entry = status["items"][item]
                entry.update(delivering=manifest, spec=name)
                if ctx.get("status"):
                    run.save(ctx, status)
                try:
                    made = project_folder.delivery_snapshot(state, ctx["production"], tree, expect_tip=tip,
                                                            label=DELIVERY)
                except project_folder.Refused as error:  # staging was edited outside the driver: parked for a person
                    entry.pop("delivering")
                    project_run_outside.record_outside(ctx, status, tip)
                    return "parked", str(error)
            finally:
                loop_paths.rmtree(tree, ignore_errors=True)
        finally:
            loop_paths.rmtree(copy, ignore_errors=True)
        entry.pop("delivering")
        entry["commit"] = manifest  # the item's identity, as git mode keeps its commit
        status["delivered_tip"] = made["hash"]
        forget_work(ctx, item)
        return None
