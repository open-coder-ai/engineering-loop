"""Run one command the preflight allows in the item session's own work checkout, in the verify box."""
import argparse
import gate_has_project
import json
import os
import sys

import gate_unread
import loop_paths
import run_in_checkout
import verify_checkout
from loop_md import console_replace, stop

on_verify_folder = gate_has_project.Part("verify_folder")

FEATURE = "ENGINEERING_LOOP_FEATURE"  # the feature an item session is run for (set with CLAUDE_PROJECT_DIR in layout 2)


def recorded_work_checkouts(feature):
    """Return the real paths the driver recorded as this feature's work checkout, read from the hash records in the
    loop's home (the driver writes them, the gate refuses a session's write to them); empty when none names one."""
    import project_step_clone
    run = os.path.join(loop_paths.home(), "project-run")
    found = set()
    for name in sorted(os.listdir(run)) if os.path.isdir(run) else []:
        if not name.endswith(".state.json"):
            continue
        try:
            with open(os.path.join(run, name), encoding="utf-8") as handle:
                record = json.load(handle)
        except (OSError, ValueError):
            continue
        work = record.get(project_step_clone.WORK) if isinstance(record, dict) else None
        place = work.get(feature) if isinstance(work, dict) else None
        if isinstance(place, str) and place:
            found.add(os.path.realpath(place))
    return found


def session_folder():
    """Return the realpath of the work checkout an item session runs in, or stop when this is not such a session.

    The folder is the one the driver recorded for the session's feature, never the environment's own word: a symlink
    is accepted when it resolves to that recorded folder, and any other folder is refused.
    """
    if not gate_unread.item_session():
        stop("this is not an item session: run the command yourself, outside the loop")
    folder, feature = os.environ.get("CLAUDE_PROJECT_DIR") or "", os.environ.get(FEATURE) or ""
    if not (folder and feature):
        stop("no work checkout for this session (layout 1, or the session has no feature): run the command yourself")
    if not os.path.isdir(folder):
        stop(f"the work checkout {folder} is not a folder")
    recorded = recorded_work_checkouts(feature)
    if not recorded:
        stop(f"no recorded work checkout for {feature}")
    real = os.path.realpath(folder)
    if len(recorded) == 1 and real in recorded:
        return real
    named = ", ".join(sorted(recorded))
    stop(f"CLAUDE_PROJECT_DIR {real} is not the recorded work checkout for {feature}: {named}")


def main(argv=None):
    """Check the session, the folder and the command, then run it in the work checkout; exit with its exit code."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", metavar="FILE", help="write the command's whole output to FILE, in the spec folder's "
                        ".run/handoff, and print only its last lines")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="the command and its arguments, run without a shell")
    args = parser.parse_args(argv)
    checkout, words = session_folder(), args.command
    if not verify_checkout.inside(os.getcwd(), checkout):
        stop(f"the working folder {os.getcwd()} is not the session's work checkout {checkout}")
    if os.path.isfile(verify_checkout.marker_path(checkout)):
        stop(f"{checkout} is a recorded verify checkout: run its commands through run_in_checkout.py")
    if on_verify_folder.registered(checkout):
        stop(f"{checkout} is a folder-mode verify copy: run its commands through run_in_checkout.py")
    if not words:
        parser.error("name the command to run")
    if not run_in_checkout.allows(run_in_checkout.allowed_commands(), words):
        stop(f"{' '.join(words)!r} is not a command the preflight allows without a prompt")
    if run_in_checkout.VENV.match(words[0]):
        words = [os.path.join(checkout, words[0]), *words[1:]]  # the work checkout's own interpreter
    import project_run
    return run_in_checkout.run_bounded(words, checkout, project_run.COMMAND_SECONDS, args.log)


if __name__ == "__main__":
    sys.exit(main())
