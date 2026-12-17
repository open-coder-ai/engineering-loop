"""Folder mode's finish (FM-4g2): the last step of a folder-mode project whose production folder is plain (no git).

project_run.finish is git mode's; its one switch line sends a folder-mode project here. The steps are git's, except the
ones that read git: no branch to leave, no ancestor check, no note of a range. The project tip is the staging chain's
newest snapshot, the suite runs on a copy of it, and the record stamps it. When the record stands and nothing stopped,
the run's handoff folder is written under the check folder: the change from the started snapshot (chain entry 1) to the
tip, with the final record. Nothing here opens a pull request. Each body imports project_run lazily, as
project_run_folder does.
"""
import os
import re
import tempfile

import project_close
import project_folder
import project_run_folder
import project_run_outside
import project_verify
import ship_folder
import verify_sweep
from loop_md import write_atomic

FULL = re.compile(r"^[0-9a-f]{64}$")
EDITED = "staging was changed outside the driver"


def finish(ctx, status, checked=False):
    """Prepare the final record of a folder-mode project and print the next steps; open nothing.

    Return 0 when the project is complete and the record stands, 1 otherwise (the reason is in the status).
    """
    import project_run as run
    run.check_plugin(status, ctx)  # the record is built and judged by the plugin's scripts
    status["incomplete"] = any(item["state"] != "merged" for item in status["items"].values())
    tip = run.project_tip(ctx, status)
    for name, item in status["items"].items():
        if item["state"] == "merged" and not FULL.match(str(item.get("commit"))):
            raise run.Refused(f"status.json says {name} is merged, but its commit is not a 64-character snapshot hash")
    edited = staging_edits(ctx, status, tip)
    tested = ctx.get("suite_tip") in (None, tip)  # a green run of the loop on an earlier tip is run again
    failing = None if edited or (checked and tested) else suite_on_tip(ctx, status, tip)
    check = run.check_folder(ctx)
    try:
        blocked = project_close.refusal(check, tip)  # a blocking close finding open for this head
    except project_close.CannotRead as error:
        raise run.Refused(str(error))
    record = os.path.join(check, project_verify.RECORD)
    commands = [(command, f"exit 0 on {tip[:12]}") for command in run.suite_of(ctx, status)]
    clean = not edited and failing is None and not blocked and bool(commands)
    if clean and not run.record_stands(ctx, status):
        try:
            write_atomic(record, project_verify.build(check, ctx["production"], commands))
        except project_verify.CannotCheck as error:
            raise run.Refused(f"the final record could not be built: {error}")
    if clean and run.layout2(ctx):
        run.close_split(status, tip)
    if edited:
        status["stopped"] = {"reason": EDITED, "needs": "a person to read the staging edits, then run "
                             "project_run.py accept --repo PATH, which snapshots staging into the chain"}
    elif blocked:
        status["stopped"] = {"reason": blocked, "needs": "the finding fixed and the close review run again, or a "
                             "person's close_review.py accept-finding for the row"}
    elif failing:
        status["stopped"] = {"reason": f"the project branch is red ({failing})", "needs": "a person to fix it"}
    elif not commands:
        status["incomplete"] = True
        status["stopped"] = {"reason": "the project is not green: every test command is deferred until an item "
                                       "merges, and none was run", "needs": "a person to run the tests before "
                                                                            "closing the project"}
    elif status["incomplete"]:
        status["stopped"] = {"reason": "the project is incomplete: items are failed, parked or blocked",
                             "needs": "a person to read the status and the record before closing the project"}
    found = handoff(ctx) if not status["stopped"] and run.record_stands(ctx, status) else None
    status["verify_checkouts_left"] = verify_sweep.run(ctx)
    run.save(ctx, status)
    run.publish(ctx, "final record", (record,) if clean else ())
    if blocked:
        print(f"finish: refused, {blocked}")
    if found:
        print(f"handoff: {found[0]}")
        for line in found[1]:
            print(line)
    print(f"finish: exit {1 if status['stopped'] else 0}; the record is {record}; local run, not CI: no forge "
          "checked this record")
    return 1 if status["stopped"] else 0


def staging_edits(ctx, status, tip):
    """Return the staging paths edited outside the driver since the last delivery; record them in status["outside"]."""
    with project_run_folder.refusing():
        found = project_folder.outside(project_run_folder.state_of(ctx), ctx["production"],
                                       status.get("delivered_tip") or tip)
    paths = sorted({*found["added"], *found["removed"], *found["modified"], *found["unreadable"]})
    if paths:
        project_run_outside.record_outside(ctx, status, tip)
    return paths


def suite_on_tip(ctx, status, tip):
    """Run the approved test commands on a copy of the chain tip; return the first that fails, else None."""
    import project_run as run
    commands = run.suite_of(ctx, status)
    if not commands:
        if not ctx["cfg"].get("later"):
            raise run.Refused("preflight.md names no test command to run on the project branch")
        return None  # every command is marked 'after the skeleton item' and no item has merged
    with tempfile.TemporaryDirectory() as folder:
        tree = run.suite_checkout(ctx, folder, tip)
        failing = run.run_suite(ctx, tree, commands)
    if failing is None:
        ctx["suite_tip"] = tip
    return failing


def handoff(ctx):
    """Write the run's handoff folder under the check folder, from chain entry 1 to the tip, with the final record.

    Return (the folder's path, the notes ship_folder prints). Its diff and secret checks are ship_folder's own; the
    folder is written all or nothing, so a second finish on the same tip rewrites it identically.
    """
    import project_run as run
    check, real = run.check_folder(ctx), os.path.realpath(ctx["production"])
    where = ship_folder.spec_rel(check, real)
    if where == ".":
        raise run.Refused("cannot hand over: the check folder is the project folder itself, which folder mode does not "
                          "support")
    with project_run_folder.refusing():
        found = project_folder.entries_of(project_run_folder.state_of(ctx))
        ship_folder.clean(check)
        diff, pairs, notes, before, copies = ship_folder.diff_of(real, str(found[0][1]["n"]), found[-1][1]["n"])
        with open(os.path.join(check, project_verify.RECORD), "rb") as handle:
            copied = {project_verify.RECORD: handle.read()}
        first, last = str(found[0][1]["n"]), found[-1][1]["n"]
        ship_folder.scrub(pairs, copied, before, where, ship_folder.baseline_reader(real, first, last, before))
        path = ship_folder.write(check, diff, copied, copies)
    return path, notes
