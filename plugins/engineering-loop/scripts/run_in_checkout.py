"""Run one command the project's preflight allows in a recorded verify checkout, with a clean environment."""
import argparse
import errno
import json
import os
import re
import signal
import subprocess
import sys

import command_log
import gate_unread
import run_in_scratch
import suite_clone
import verify_box
import verify_checkout
from loop_md import console_replace, stop

ALLOWED = "ENGINEERING_LOOP_ALLOWED"  # the driver sets it for an item session: the preflight's allowed commands
DROPPED = ("PYTHONPATH", "PYTHONHOME", "NODE_PATH")


def allowed_commands():
    """Return the commands the driver passed, or stop when there are none (a project with no settings file)."""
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


def keys_kept(checkout):
    """Return the keys the settings file of the checkout's repository gives the tests."""
    entry = verify_checkout.read_record().get(os.path.realpath(checkout))
    return suite_clone.kept(run_in_scratch.settings_path(entry))


def clean_env(checkout, keep=()):
    """Return the environment without PYTHONPATH, PYTHONHOME, NODE_PATH or any GIT_* variable of the session's, and
    with the credential drop and git config reset the driver's suites get (suite_clone.environment)."""
    own = {name: value for name, value in os.environ.items() if name not in DROPPED and not name.startswith("GIT_")}
    return suite_clone.environment(own, checkout, keep)


def start_error(found, checkout):
    """Return the errno the kernel would give when it runs the file at found, or 0 where it would start (best effort).

    Unboxed, such a failure stops this helper with exit 2; the launcher would exit 127 instead, so the cases the kernel
    refuses are named here first: a missing file or folder (ENOENT), a file that is not executable, a folder (EACCES),
    a script whose interpreter is missing (ENOENT) or not executable (EACCES), and a text file with no `#!` line
    (ENOEXEC). A relative interpreter is looked for from the checkout, where the command runs. Anything it cannot
    decide is left to the launcher, which never refuses what the kernel would run: a binary format other than ELF, a
    CRLF `#!` line, a file with a NUL byte (these exit 127 boxed where unboxed gives 2).
    """
    if not os.path.isfile(found):
        return errno.ENOENT if not os.path.exists(found) else errno.EACCES
    if not os.access(found, os.X_OK):
        return errno.EACCES
    try:
        with open(found, "rb") as handle:
            head = handle.read(256)
    except OSError:
        return 0
    if head.startswith(b"#!"):
        parts = head[2:].split(b"\n", 1)[0].split()
        interpreter = os.path.join(checkout, os.fsdecode(parts[0])) if parts else ""
        if not parts:
            return 0
        if not os.path.exists(interpreter):
            return errno.ENOENT
        return 0 if os.access(interpreter, os.X_OK) and os.path.isfile(interpreter) else errno.EACCES
    return errno.ENOEXEC if b"\0" not in head and not head.startswith(b"\x7fELF") else 0


def resolve(program, checkout, env):
    """Return the file execvp would run for program, started in the checkout: a name with a slash is taken from the
    checkout, a bare name is looked for in each PATH folder (a relative one, or an empty one, from the checkout too).
    Return "" for none, or the first file that exists but cannot be run."""
    if os.sep in program or (os.altsep and os.altsep in program):
        return os.path.join(checkout, program)
    refused = ""
    for folder in (env.get("PATH") or os.defpath).split(os.pathsep):
        candidate = os.path.join(checkout, folder or ".", program)
        if os.path.isfile(candidate):
            if os.access(candidate, os.X_OK):
                return candidate
            refused = refused or candidate
    return refused


def may_run(words, moved, checkout):
    """Stop unless the command (typed, or `moved` to the scratch copy) is one of the preflight or the settings file."""
    if os.environ.get(ALLOWED) or gate_unread.item_session():
        if not any(allows(allowed_commands(), one) for one in (words, moved) if one):
            stop(f"{' '.join(words)!r} is not a command the preflight allows without a prompt")
        return
    commands = run_in_scratch.project_commands(verify_checkout.read_record().get(os.path.realpath(checkout))) \
        or allowed_commands()  # which stops: neither names one
    asked = ["python3", *(moved or words)[1:]] if VENV.match(words[0]) else moved or words
    if not run_in_scratch.is_projects(asked, commands, checkout if moved else None):
        stop(f"{' '.join(words)!r} is not a command of the project's settings file: outside an item session only those "
             f"run here, as they are or on the copy under {run_in_scratch.COPY}")


def boxed(words, checkout, env, folder=None, keep=()):
    """Return the argument list that runs words in the verify box (verify_box.py replaces itself with the command, so
    the process and its group are the command's). Where the box is not available, print its one line and return words.

    A command that cannot start stops here, as it does unboxed (see start_error). New unix sockets stay refused: the
    launcher's --allow-unix-sockets is not offered until a preflight line a person approved can carry it.
    """
    ready, reason = verify_box.available()
    if not ready:
        print(f"{verify_box.PREFIX}not available ({reason}); the command ran without it", file=sys.stderr, flush=True)
        return words
    program = words[0]
    found = resolve(program, folder or checkout, env)
    code = start_error(found, folder or checkout) if found else errno.ENOENT
    if code:
        stop(f"{program} could not start: {os.strerror(code)}")
    flags = [word for name in keep for word in ("--keep", name)]
    return [sys.executable, verify_box.__file__, "--checkout", checkout, *flags, "--", *words]


def wait_for(process, command, seconds):
    """Wait for the command's leader for at most seconds, then sweep its group; return its exit code."""
    import project_run
    project_run.join_job(process)
    for name in ("SIGTERM", "SIGHUP"):  # a terminate or a hang-up of this helper ends the command too
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda number, _frame: sys.exit(128 + number))  # so cleanup runs
    try:
        project_run.wait_leader(process, seconds)
    except subprocess.TimeoutExpired:
        project_run.end_group(process)
        stop(f"cannot check {' '.join(command)!r}: it did not finish in {seconds} s")
    except BaseException:  # an interrupt or a terminate of this helper ends the command too, as subprocess.run did
        project_run.end_group(process)
        raise
    project_run.end_group(process, grace=False)
    code = process.returncode
    return 128 - code if code < 0 else code  # killed by signal N: the shell's 128+N, not a wrapped -N


def run_bounded(words, checkout, seconds, log=None, folder=None):
    """Run the command in its own process group, for at most seconds, in the checkout or a folder of it; return its
    exit code.

    The command runs in the verify box where Linux has Landlock (see boxed). The output and the error stream are the
    caller's own, or with log (a path from --log) go to that file, whose last lines are printed after the command
    ends, whatever its exit. A run past the limit has its whole group ended and stops (cannot check). After a normal
    exit the group is swept too: a child that outlived the command held the caller's pipe open, and the caller waits
    for it to close. In the box this helper is also the child subreaper, and every process the command left behind, in
    its group or out of it (a build tool's daemon), is ended before this returns: nothing a verify run starts
    outlives it.
    """
    if log is None:
        return run_group(words, checkout, seconds, {}, folder)
    handle = command_log.open_log(log, checkout)
    try:
        return run_group(words, checkout, seconds, {"stdout": handle, "stderr": subprocess.STDOUT}, folder)
    finally:
        handle.close()
        try:
            print(command_log.tail(log), flush=True)
        except (OSError, ValueError) as error:  # never let a failed tail replace the command's exit code
            print(f"[the output file {log} cannot be read back: {error}]", flush=True)


def run_group(words, checkout, seconds, streams, folder=None):
    """Start the command in its own group (streams: the Popen output arguments), wait for it, and sweep its group."""
    import project_trust
    flags = {"start_new_session": True} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    keep = keys_kept(checkout)
    env = clean_env(checkout, keep)
    command, words = words, boxed(words, checkout, env, folder, keep)
    adopted = words is not command and project_trust.adopt_orphans()
    try:
        process = subprocess.Popen(words, cwd=folder or checkout, env=env, stdin=subprocess.DEVNULL, **flags, **streams)
    except OSError as error:
        project_trust.release_orphans()
        stop(f"{words[0]} could not start: {error.strerror}")
    try:
        return wait_for(process, command, seconds)
    finally:
        if adopted:
            settled = project_trust.sweep_orphans()
            project_trust.release_orphans()
            if not settled:
                stop(f"cannot check {' '.join(command)!r}: {project_trust.ADOPTED['unsettled']}")


def main(argv=None):
    """Check the folder and the command, then run it there; exit with its exit code."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-unix-sockets", action="store_true",
                        help="refused for now: it needs a preflight line a person approved, which does not exist yet")
    parser.add_argument("--log", metavar="FILE", help="write the command's whole output to FILE, in the spec folder's "
                        ".run/handoff, and print only its last lines")
    parser.add_argument("folder", help="a checkout verify_checkout.py prepare made and recorded")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="the command and its arguments, run without a shell")
    args = parser.parse_args(argv)
    checkout, words = args.folder, args.command
    if args.allow_unix_sockets:
        stop("--allow-unix-sockets is refused here: it needs a preflight line a person approved, and none exists yet")
    if not words:
        parser.error("name the command to run")
    import verify_folder
    tracked = None
    if verify_folder.registered(checkout):  # folder mode: the copy must still be the snapshot it was made from
        refused = verify_folder.run_folder(verify_folder.refuse_changed, checkout)
        if refused is not None:
            return refused
    else:
        verify_checkout.recorded_commit(checkout)  # stops when the folder has no marker
        recorded, rewritten = verify_checkout.trusted_commit(checkout)
        if rewritten:
            stop(f"{checkout} is not what prepare recorded: its marker and the record in the loop's home name "
                 "different commits")
        head = verify_checkout.run_git(checkout, "rev-parse", "HEAD").strip()
        if head != recorded:
            stop(f"{checkout} is at {head}, not at the commit prepare recorded: it is not what was verified")
        if os.path.realpath(checkout) not in verify_checkout.read_record():
            stop(f"{checkout} is not a checkout verify_checkout.py prepare recorded")
        tracked = verify_checkout.run_git(checkout, "ls-files", "-z").split("\0")
    moved = run_in_scratch.command_in_copy(words, checkout)
    may_run(words, moved, checkout)
    copy = run_in_scratch.fill(checkout, run_in_scratch.files_of(checkout, tracked)) if moved else None
    words = moved or words
    if VENV.match(words[0]):
        words = [os.path.join(os.path.abspath(checkout), words[0]), *words[1:]]  # the checkout's own, on any system
    import project_run
    if copy:
        return run_bounded(words, checkout, project_run.COMMAND_SECONDS, args.log, copy)
    return run_bounded(words, checkout, project_run.COMMAND_SECONDS, args.log)


if __name__ == "__main__":
    sys.exit(main())
