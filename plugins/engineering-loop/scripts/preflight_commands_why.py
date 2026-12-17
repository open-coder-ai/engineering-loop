"""Check 6's failure text: the plain cause of a failed command and a bounded tail of what it printed."""
import re

import project_run_text
import toolchain
import verify_box
from preflight_base import run

TAIL, WIDTH = 8, 160  # lines and characters of a failed command's output that the console and the saved file show
MISSING = re.compile(r"No module named '?([A-Za-z_][\w.]*)")
NETWORK = re.compile(r"name resolution|resolve|connection (?:refused|reset|error|aborted)|network is unreachable|"
                     r"timed out|max retries|no matching distribution|could not find a version", re.IGNORECASE)
NO_START = re.compile(r"failed to import the site module|init_import_site|pyvenv\.cfg", re.IGNORECASE)


def tail(output):
    """Return the last few lines a command printed, the verify box's own status line left out, each cut to a width."""
    lines = [line.rstrip() for line in (output or "").splitlines()
             if line.strip() and not line.startswith(verify_box.PREFIX)]
    return [line[:WIDTH] for line in lines[-TAIL:]]


def interpreter(command, env):
    """Return the python a command runs under: the one it names, else python3, found on the command's PATH."""
    word = command.split(" ")[0] if command.strip() else ""
    return toolchain.resolve(word if project_run_text.PYTHON.match(word) else "python3", env)


def user_site_only(command, module, env, tree):
    """Say whether `module` imports once the user site is back on: then only the user site holds it."""
    on = {name: value for name, value in env.items() if name != "PYTHONNOUSERSITE"}
    code, _ = run([interpreter(command, env), "-c", f"import {module}"], tree, 60, env=on)
    return code == 0


def cause(command, output, env, tree):
    """Return the plain cause of a failed command, or "" when the output does not say."""
    text = output or ""
    if NO_START.search(text) and "ermission denied" in text:
        return "python could not start inside the verify box: it cannot read its own environment"
    found = MISSING.search(text)
    if found:
        module = found.group(1)
        if user_site_only(command, module.split(".")[0], env, tree):
            return (f"`{module}` is installed only in the user site (pip install --user), which the loop switches off "
                    "(PYTHONNOUSERSITE=1) when it runs the tests; make Install build a venv and install it there "
                    "(python3 -m venv .venv, then .venv/bin/python -m pip install ...), or install it system-wide")
        return f"`{module}` is not installed for the python this command runs; make the Install command install it"
    if NETWORK.search(text):
        return ("the command needs the network, which the box cuts off while it runs (Install included, as the driver "
                "runs it); put what it downloads in requirements.txt or pyproject.toml, which the loop installs "
                "before the box")
    return ""
