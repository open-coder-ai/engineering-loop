"""Preflight's runner probe: the project's test runner imports under the environment the driver gives item sessions."""
import os

import project_run
import project_run_text
import toolchain
from preflight_base import run

NO_USER_SITE = {"PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"}  # as the driver sets them for its children
BARE = {"pytest": "pytest", "py.test": "pytest"}
STDLIB = ("unittest", "doctest", "compileall", "pydoc", "venv", "pip", "ensurepip")


def runner_of(command):
    """Return (argv words to probe the runner with, the runner's name) from a test command, or None for no runner."""
    words = command.split()
    if not words:
        return None
    if words[0] in BARE:
        return [words[0], "--version"], BARE[words[0]]
    if "-m" in words[:-1] and project_run_text.PYTHON.match(words[0]):
        module = words[words.index("-m") + 1]
        if module.isidentifier() and module not in STDLIB:
            return [words[0], "-c", f"import {module}"], module
    return None


def session_env(ctx, found):
    """Return the environment an item session is launched with, plus the variables the driver sets for its children."""
    named = list((found or {}).get("session_env") or [])
    env = {**project_run.session_environment(ctx.get("agent") or "claude", named), **NO_USER_SITE}
    return toolchain.with_venv(env, ctx["root"])


def made(root, program):
    """Return the program to run, or None when a path the install makes is not there yet; a bare name is as it is.

    A test command names a venv interpreter as `.venv/bin/python` on every system; where the separator is a backslash
    the same venv holds `.venv/Scripts/python.exe` (the Windows layout), so that is looked for too."""
    if "/" not in program and os.sep not in program:
        return program
    here = os.path.join(root, program)
    if os.path.exists(here):
        return program
    if os.sep == "\\":
        parts = program.replace("\\", "/").split("/")
        base = parts[-1] if parts[-1].lower().endswith(".exe") else parts[-1] + ".exe"
        tail = ["Scripts" if part == "bin" else part for part in parts[:-1]] + [base]
        for choice in (tail, parts[:-1] + [base]):
            if os.path.exists(os.path.join(root, *choice)):
                return os.path.join(root, *choice)
    return None


def probe_runner(ctx, commands):
    """Probe each distinct test runner the commands name; return (status, line) where status is pass, fail or skipped.

    It runs before the first item, however the commands are split: those run now and those that wait for the
    skeleton item alike, so a runner hidden by PYTHONNOUSERSITE=1 is found here and not at verify.
    """
    runners = {}
    for command in commands:
        found = runner_of(command)
        if found:
            runners.setdefault(found[1], found[0])
    if not runners:
        return "skipped", "no test runner to probe"
    try:
        env = session_env(ctx, project_run.read_preflight(ctx["pre"]))
    except project_run.Refused as error:
        return "fail", f"cannot build the item session's environment ({error}); a person must correct it"
    notes, passed = [], []
    for name, argv in runners.items():
        program = argv[0]
        found = made(ctx["root"], program)
        if found is None:
            notes.append(f"runner `{name}` not probed: {program} does not exist yet (the Install command makes it)")
            continue
        code, out = run([toolchain.resolve(found, env), *argv[1:]], ctx["root"], min(ctx["timeout"], 120), env=env)
        if code != 0:
            last = [line for line in (out or "").splitlines() if line.strip()][-1:] or ["no output"]
            return "fail", (f"`{name}` does not run under PYTHONNOUSERSITE=1, the environment every item session gets "
                            f"({last[0].strip()[:100]}); install {name} in the interpreter's own site-packages or "
                            "the project's venv (the Install command), not the user site, then run preflight again")
        passed.append(name)
    if not passed:
        return "skipped", notes[0]
    line = f"{', '.join(passed)} imported under PYTHONNOUSERSITE=1, as in an item session"
    return "pass", line + "".join(f"; {note}" for note in notes)
