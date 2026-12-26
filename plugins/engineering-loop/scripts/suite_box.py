"""Run an approved test command in the verify box, and say so when the box is not there (W2-04).

The driver's suite (project_run.run_suite) and preflight's check 6 run the commands a person approved. Where Linux has
Landlock each runs through verify_box.py; elsewhere it runs as it did and one line says so, once per run. A box that
would not start is not a failing suite: the command did not run, and that is reported. ctx["suite_box"] holds the
state for the run record: the box's own line when it is on, "not available (<reason>)", or "would not start".
"""
import contextlib
import os
import subprocess
import sys

import suite_clone
import verify_box

TAIL = 10  # lines of a failing command's output kept for the report of a red tip
NO_START = "error: cannot check: the verify box"  # the launcher's exit-2 line when it will not start the command


def box_argv(ctx, argv, tree):
    """Return argv run in the box (the launcher replaces itself with the command); where the box is not available,
    say so once per run on stderr and return argv as it was."""
    ready, reason = verify_box.available()
    if ready:
        keep = [word for name in ctx.get("keep", ()) for word in ("--keep", name)]
        return [sys.executable, verify_box.__file__, "--checkout", tree, *keep, "--", *argv]
    unboxed(ctx, reason)
    return argv


def unboxed(ctx, reason):
    """Record that the suite ran without the box, and print the one line saying so the first time in a run."""
    state = f"not available ({reason})"
    if ctx.get("suite_box") != state:
        print(f"{verify_box.PREFIX}{state}; the command ran without it", file=sys.stderr, flush=True)
    ctx["suite_box"] = state


def box_failure(ctx, code, text, boxed):
    """Read the launcher's status line and record the box's state; return the line saying it would not start (the
    command did not run), else None. Only the FIRST line of the error text counts, and only when the command was
    boxed: the launcher always writes one status line before it execs or exits, so nothing the command prints
    afterwards (its code is the code under test) can be first. A box that ran the command unboxed after all (its own
    check found it unsafe here) is recorded and said once, as an unavailable box is."""
    lines = text.splitlines()
    line = lines[0] if boxed and lines else ""
    if code == 2 and line.startswith(NO_START):
        ctx["suite_box"] = "would not start"
        return line
    if line.startswith(f"{verify_box.PREFIX}not available ("):
        unboxed(ctx, line[len(verify_box.PREFIX) + len("not available ("):].split("); the command ran")[0])
    elif line.startswith(verify_box.PREFIX):
        ctx["suite_box"] = line
    return None


def passes(ctx, command, env, tree, seconds):
    """Run one suite command in tree; return whether it exited 0 (False: it failed, timed out or could not start).

    Raise project_run.Refused when no shell can run it or the box would not start: that is no failing suite.
    """
    import project_run
    import project_run_job  # like project_run, the project add-on's
    try:
        argv = suite_clone.command_argv(command, env)
    except suite_clone.NoShell as error:
        raise project_run.Refused(f"{error}; that is not a failing suite, and nothing was recorded against the code")
    flags = {"start_new_session": True} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    launched = box_argv(ctx, argv, tree)
    try:
        process = project_run_job.start_in_job(launched, project_run.join_job, cwd=tree, stdin=subprocess.DEVNULL,
                                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                               encoding="utf-8", errors="replace", env=env, **flags)
    except OSError as error:
        ctx["suite_cause"] = {"command": command, "what": f"could not start ({error.strerror})", "tail": []}
        return False
    try:
        printed, said = project_run.communicate(process, seconds)
    except subprocess.TimeoutExpired:
        project_run.end_group(process)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.communicate(timeout=project_run.GRACE)
        ctx["suite_cause"] = {"command": command, "what": f"did not finish in {seconds:g} seconds", "tail": []}
        return False
    except BaseException:
        project_run.end_group(process)
        raise
    project_run.end_group(process, grace=False)
    failure = box_failure(ctx, process.returncode, said or "", launched is not argv)
    if failure:
        raise project_run.Refused(f"{failure}; that is not a failing suite, and nothing was recorded against the code")
    if process.returncode:  # kept for the step that reports the red: the command, its exit and the last lines it said
        lines = [line.rstrip() for line in f"{printed or ''}\n{said or ''}".splitlines() if line.strip()]
        ctx["suite_cause"] = {"command": command, "what": f"exited {process.returncode}", "tail": lines[-TAIL:]}
    return process.returncode == 0


def boxed_run(ctx, command, env, tree, run, timeout):
    """Run one command of preflight's check 6 in the box through `run`; return its (exit code, output), or (None, the
    reason) when no shell can run it or the box would not start."""
    try:
        argv = suite_clone.command_argv(command, env)
    except suite_clone.NoShell as error:
        return None, str(error)
    launched = box_argv(ctx, argv, tree)
    code, why = run(launched, tree, timeout, env=env)
    failure = box_failure(ctx, code, why or "", launched is not argv) if code is not None else None
    return (None, f"did not run: {failure}; a person must check the verify box here") if failure else (code, why)
