"""Run one command the preflight allows in the item session's own work checkout, in the verify box."""
import argparse
import os
import sys

import gate_unread
import run_in_checkout
import verify_checkout
import verify_folder
from loop_md import console_replace, stop

FEATURE = "ENGINEERING_LOOP_FEATURE"  # the feature an item session is run for (set with CLAUDE_PROJECT_DIR in layout 2)


def session_folder():
    """Return the realpath of the work checkout an item session runs in, or stop when this is not such a session."""
    if not gate_unread.item_session():
        stop("this is not an item session: run the command yourself, outside the loop")
    folder = os.environ.get("CLAUDE_PROJECT_DIR") or ""
    if not (folder and os.environ.get(FEATURE)):
        stop("no work checkout for this session (layout 1, or the session has no feature): run the command yourself")
    if not os.path.isdir(folder):
        stop(f"the work checkout {folder} is not a folder")
    return os.path.realpath(folder)


def main(argv=None):
    """Check the session, the folder and the command, then run it in the work checkout; exit with its exit code."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs=argparse.REMAINDER, help="the command and its arguments, run without a shell")
    args = parser.parse_args(argv)
    checkout, words = session_folder(), args.command
    if not verify_checkout.inside(os.getcwd(), checkout):
        stop(f"the working folder {os.getcwd()} is not the session's work checkout {checkout}")
    if os.path.isfile(verify_checkout.marker_path(checkout)):
        stop(f"{checkout} is a recorded verify checkout: run its commands through run_in_checkout.py")
    if verify_folder.registered(checkout):
        stop(f"{checkout} is a folder-mode verify copy: run its commands through run_in_checkout.py")
    if not words:
        parser.error("name the command to run")
    if not run_in_checkout.allows(run_in_checkout.allowed_commands(), words):
        stop(f"{' '.join(words)!r} is not a command the preflight allows without a prompt")
    if run_in_checkout.VENV.match(words[0]):
        words = [os.path.join(checkout, words[0]), *words[1:]]  # the work checkout's own interpreter
    import project_run
    return run_in_checkout.run_bounded(words, checkout, project_run.COMMAND_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
