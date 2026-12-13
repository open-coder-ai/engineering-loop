"""Folder mode's outside edits (FM-4f2): a parked delivery names the staging paths edited outside the driver in
status["outside"]; a person's accept snapshots staging into the chain; a cut-off delivery is settled by its marker.

project_run_folder's deliver calls record_outside when a delivery parks. project_run's accept and reconcile_delivery
reach accept_outside and reconcile_delivery through one switch line each. Each body imports project_run lazily.
"""
import json
import os

import folder_backend
import loop_paths
import project_folder
from project_run_folder import DELIVERY, forget_work, refusing, state_of, work_state_of

OUTSIDE_PATHS = 50  # the most staging paths one outside record names
ACCEPTED = "accepted outside change"  # the label of accept_outside's snapshot, in the staging chain


def foreign_since(state, status, start, tip):
    """Return the first staging chain entry after start, up to tip, that the driver did not write, else "live" when a
    staging edit no person has accepted is in status["outside"], else None. A start or tip the chain does not hold is
    not provably the driver's, so tip is returned, as the git reading returns. The driver writes the start entry, the
    deliveries and the accepted edits; a hand edit is caught before the chain and named in status["outside"] instead.
    """
    with refusing():
        found = project_folder.entries_of(state)
    names = [name for name, _ in found]
    if start not in names or tip not in names:
        return tip
    own = {loop_paths.subject("status", what="started"), DELIVERY, ACCEPTED}
    for name, entry in found[names.index(start) + 1:names.index(tip) + 1]:
        if entry.get("label") not in own:
            return name
    if any(isinstance(one, dict) and one.get("to") == "live" for one in status.get("outside") or []):
        return "live"
    return None


def record_outside(ctx, status, tip):
    """Name, in status["outside"], the staging paths edited outside the driver since the tip a delivery parked on: from
    the delivered tip, to the live folder. Nothing is named when the chain moved instead; the same record is not added
    twice in a row."""
    state = state_of(ctx)
    if project_folder.tip_of(state)[0] != tip:
        return
    found = project_folder.outside(state, ctx["production"], tip)
    paths = sorted({*found["added"], *found["removed"], *found["modified"], *found["unreadable"]})
    if not paths:
        return
    one = {"from": status["delivered_tip"], "to": "live", "paths": paths[:OUTSIDE_PATHS]}
    if not status.get("outside") or status["outside"][-1] != one:
        status.setdefault("outside", []).append(one)


def accept_outside(ctx, status):
    """A person's accept of the staging edits a folder-mode delivery parked on: snapshot staging into the chain under
    the chain lock, make that snapshot the project tip, and clear the outside record. Only this does it: never a resume
    or a rerun. Without an outside record there is nothing to accept, and nothing changes."""
    import project_run as run
    if not status.get("outside"):
        return
    with refusing():
        state = state_of(ctx)
        with project_folder.locked(state):
            project_folder.recover(state, ctx["production"])
            project_folder.quietly(folder_backend.do_snapshot, state=state, root=ctx["production"],
                                   label=ACCEPTED, max_file_bytes=folder_backend.MAX_FILE_BYTES,
                                   max_entries=folder_backend.MAX_ENTRIES)
            status["delivered_tip"] = project_folder.tip_of(state)[0]
    status["outside"] = []
    run.write_atomic(ctx["status"], json.dumps(status, indent=2) + "\n")  # accept records these hashes after this
    run.write_atomic(ctx["status_md"], run.render(status))


def built_here(ctx, status, item, manifest):
    """Say whether the chain's newest entry is the item's delivery of manifest: it holds the item's base plus the work
    the work store's delivery entry records, and the staging folder matches it. A chain with no such entry is False."""
    state = state_of(ctx)
    found = project_folder.entries_of(state)
    work_store = work_state_of(ctx, item)
    if len(found) < 2 or not os.path.isdir(work_store):
        return False
    try:
        _, delivered = project_folder.tip_of(work_store)
        _, base = project_folder.base_of(state, status["items"][item].get("base"))
    except project_folder.Refused:
        return False
    if delivered["manifest"] != manifest:
        return False
    base_files, work_files = project_folder.files_of(state, base), project_folder.files_of(work_store, delivered)
    added, removed, modified = folder_backend.compare(base_files, work_files)
    expected = {rel: info for rel, info in project_folder.files_of(state, found[-2][1]).items() if rel not in removed}
    expected.update({rel: work_files[rel] for rel in [*added, *modified]})
    tip_files = project_folder.files_of(state, found[-1][1])
    return expected == tip_files and project_folder.folder_files(state, ctx["production"])[0] == tip_files


def reconcile_delivery(ctx, status):
    """Settle a folder-mode item whose delivery was cut off: its delivering marker names the manifest it delivered.
    When the chain's newest entry is that delivery, the item is merged and its work folder goes. Otherwise the marker
    goes and the item is delivered again on the next pass. Staging is made to match the tip first, under the lock."""
    import project_run as run
    changed, recovered = False, []
    with refusing():
        state = state_of(ctx)
        with project_folder.locked(state):
            project_folder.recover(state, ctx["production"])
            for item, entry in status["items"].items():
                manifest = entry.pop("delivering", None)
                if not manifest:
                    continue
                changed = True
                if built_here(ctx, status, item, manifest):
                    status["delivered_tip"] = project_folder.tip_of(state)[0]
                    entry.update(state="merged", commit=manifest)
                    forget_work(ctx, item)
                    recovered.append((item, entry))
    for item, entry in recovered:
        finish_recovered(ctx, status, item, entry)
    if changed and ctx.get("status"):
        run.save(ctx, status)


def finish_recovered(ctx, status, item, entry):
    """End a recovered item as a normal delivery ends, as git mode's reconcile does: end_item with its spec folder when
    one is recorded, else record_end and settle. Folder mode has no project tests lock, so no lock_pending is set."""
    import project_run as run
    name = entry.get("spec")
    spec = run.spec_dir(ctx, name) if name else None
    if spec and os.path.isdir(spec):
        run.end_item(ctx, status, item, entry, spec)
        return
    run.record_end(ctx, status, item, "merged")
    run.settle(status, ctx["backlog"])
