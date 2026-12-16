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
    for name, argv in runners.items():
        program = argv[0]
        if ("/" in program or os.sep in program) and not os.path.exists(os.path.join(ctx["root"], program)):
            return "skipped", f"runner `{name}` not probed: {program} does not exist yet (the Install command makes it)"
        code, out = run([toolchain.resolve(program, env), *argv[1:]], ctx["root"], min(ctx["timeout"], 120), env=env)
        if code != 0:
            last = [line for line in (out or "").splitlines() if line.strip()][-1:] or ["no output"]
            return "fail", (f"`{name}` does not run under PYTHONNOUSERSITE=1, the environment every item session gets "
                            f"({last[0].strip()[:100]}); install {name} in the interpreter's own site-packages or "
                            "the project's venv (the Install command), not the user site, then run preflight again")
    return "pass", f"{', '.join(runners)} imported under PYTHONNOUSERSITE=1, as in an item session"
