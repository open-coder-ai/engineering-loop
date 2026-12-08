"""Run one command the project's preflight allows in a recorded verify checkout, with a clean environment."""
import argparse
import json
import os
import re
import signal
import subprocess
import sys

import suite_clone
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


VENV = re.compile(r"^\.venv[/\\](?:bin[/\\]python(?:3(?:\.\d+)?)?|Scripts[/\\]python(?:\.exe)?)$")


def allows(commands, words):
    """Say whether the words, joined, are an allowed command or begin with one followed by a space.

    The checkout's own .venv interpreter, written as a relative path, stands for an allowed python or python3 command.
    """
    lines = [" ".join(words)]
    if VENV.match(words[0]):
        lines += [" ".join([name, *words[1:]]) for name in ("python", "python3")]
    return any(line == prefix or line.startswith(prefix + " ") for line in lines for prefix in commands)


def clean_env(checkout):
    """Return the environment without PYTHONPATH, PYTHONHOME, NODE_PATH or any GIT_* variable of the session's, and
    with the credential drop and git config reset the driver's suites get (suite_clone.environment)."""
    own = {name: value for name, value in os.environ.items() if name not in DROPPED and not name.startswith("GIT_")}
    return suite_clone.environment(own, checkout)


def run_bounded(words, checkout, seconds):
    """Run the command in its own process group, for at most seconds; return its exit code.

    The output and the error stream are the caller's own. A run past the limit has its whole group ended and stops
    (cannot check). After a normal exit the group is swept too: a child that outlived the command held the caller's
    pipe open, and the caller waits for it to close.
    """
    import project_run  # here, not at the top: project_run imports this module
    flags = {"start_new_session": True} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    try:
        process = subprocess.Popen(words, cwd=checkout, env=clean_env(checkout), stdin=subprocess.DEVNULL, **flags)
    except OSError as error:
        stop(f"{words[0]} could not start: {error.strerror}")
    project_run.join_job(process)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(128 + signal.SIGTERM))  # so the cleanup below runs
    try:
        project_run.wait_leader(process, seconds)
    except subprocess.TimeoutExpired:
        project_run.end_group(process)
        stop(f"cannot check {' '.join(words)!r}: it did not finish in {seconds} s")
    except BaseException:  # an interrupt or a terminate of this helper ends the command too, as subprocess.run did
        project_run.end_group(process)
        raise
    project_run.end_group(process, grace=False)
    return process.returncode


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
    recorded, _ = verify_checkout.recorded_commit(checkout)  # stops when the folder has no marker
    head = verify_checkout.run_git(checkout, "rev-parse", "HEAD").strip()
    if head != recorded:
        stop(f"{checkout} is at {head}, not at the commit prepare recorded ({recorded}): it is not what was verified")
    if os.path.realpath(checkout) not in verify_checkout.read_record():
        stop(f"{checkout} is not a checkout verify_checkout.py prepare recorded")
    commands = allowed_commands()
    if not allows(commands, words):
        stop(f"{' '.join(words)!r} is not a command the preflight allows without a prompt")
    if VENV.match(words[0]):
        words = [os.path.join(os.path.abspath(checkout), words[0]), *words[1:]]  # the checkout's own, on any system
    import project_run
    return run_bounded(words, checkout, project_run.COMMAND_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
