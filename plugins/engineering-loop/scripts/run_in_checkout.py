"""Run one command the project's preflight allows in a recorded verify checkout, with a clean environment."""
import argparse
import json
import os
import subprocess
import sys

import verify_checkout
from loop_md import console_replace, stop

ALLOWED = "ENGINEERING_LOOP_ALLOWED"  # the driver sets it for an item session: the preflight's allowed commands
DROPPED = ("PYTHONPATH", "PYTHONHOME", "NODE_PATH")


def allowed_commands():
    """Return the commands the driver passed, or stop when there are none (outside an item session)."""
    try:
        found = json.loads(os.environ.get(ALLOWED) or "null")
    except ValueError:
        found = None
    if not isinstance(found, list) or not all(isinstance(item, str) and item for item in found):
        stop(f"{ALLOWED} is not set to the preflight's allowed commands: run the command yourself, outside an item "
             "session")
    return found


def allows(commands, words):
    """Say whether the words, joined, are an allowed command or begin with one followed by a space."""
    line = " ".join(words)
    return any(line == prefix or line.startswith(prefix + " ") for prefix in commands)


def clean_env():
    """Return the environment without PYTHONPATH, PYTHONHOME, NODE_PATH or any GIT_* variable."""
    return {name: value for name, value in os.environ.items() if name not in DROPPED and not name.startswith("GIT_")}


def main(argv=None):
    """Check the folder and the command, then run it there; exit with its exit code."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", help="a checkout verify_checkout.py prepare made and recorded")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="the command and its arguments, run without a shell")
    args = parser.parse_args(argv)
    checkout, words = args.folder, args.command
    if not words:
        parser.error("name the command to run")
    verify_checkout.recorded_commit(checkout)  # stops when the folder has no marker
    if os.path.realpath(checkout) not in verify_checkout.read_record():
        stop(f"{checkout} is not a checkout verify_checkout.py prepare recorded")
    commands = allowed_commands()
    if not allows(commands, words):
        stop(f"{' '.join(words)!r} is not a command the preflight allows without a prompt")
    try:
        return subprocess.run(words, cwd=checkout, env=clean_env(), stdin=subprocess.DEVNULL, check=False).returncode
    except OSError as error:
        stop(f"{words[0]} could not start: {error.strerror}")


if __name__ == "__main__":
    sys.exit(main())
