"""Preflight's toolchain step: the python venv outside the repo, and the languages the loop does not provision."""
import shutil
import sys

import project_run_text
import toolchain
import toolchain_venv
from preflight_base import run
from preflight_runner import runner_of


def interpreter_of(commands):
    """Return the python the commands name (found on PATH), else the one preflight itself runs under."""
    for command in commands:
        word = command.split(" ")[0] if command.strip() else ""
        found = shutil.which(word) if word and project_run_text.PYTHON.match(word) else None
        if found and ".venv" not in word:
            return found
    return sys.executable


def prepare(ctx, commands):
    """Return (status, line): the venv's result, joined with one not-provisioned line per other language found.

    The status is fail only when python applies and its venv could not be made current (a network failure is one
    clear line, never a pass); the others are information. It returns ("skipped", "") when no language is known.
    """
    try:
        found = toolchain.detect(ctx["root"])
    except toolchain.Unreadable as error:
        return "fail", str(error)
    runners = [one[1] for one in map(runner_of, commands) if one]
    lines, status = [], "skipped"
    if "python" in found or "pytest" in runners:
        status, line = toolchain_venv.provision(ctx["root"], interpreter_of(commands), runners, run,
                                                max(ctx.get("timeout") or 0, 300))
        lines.append(line)
    lines += toolchain.other_lines(ctx["root"], found)
    return status, "; ".join(lines)
