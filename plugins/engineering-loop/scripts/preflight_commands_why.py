"""Check 6's failure text: the plain cause of a failed command and a bounded tail of what it printed."""
import re
import tempfile

import toolchain
import verify_box
from preflight_base import run

TAIL, WIDTH = 8, 160  # lines and characters of a failed command's output that the console and the saved file show
MISSING = re.compile(r"No module named '?([A-Za-z_][\w.]*)")
NETWORK = re.compile(r"name resolution|resolve|connection (?:refused|reset|error|aborted)|network is unreachable|"
                     r"timed out|max retries|no matching distribution|could not find a version", re.IGNORECASE)
WRITE = re.compile(r"Errno 13\]? Permission denied.*site-packages|PermissionError.*site-packages|"
                   r"could not install packages due to an oserror.*permission denied", re.IGNORECASE | re.DOTALL)
NODE_INSTALL = re.compile(r"(?:^|[\s;&|(])(?:npm|yarn|pnpm)\s+(?:install|i|ci|add)\b")
SYSTEM_WRITE = re.compile(r"\b(?:EACCES|EPERM)\b[^\n]*permission denied[^\n]*?"
                          r"'(/(?:usr|opt|lib|etc|bin|sbin)/[^'\n]*)'", re.IGNORECASE)
NODE_FAIL = re.compile(r"exit handler never called|\b(?:ENOTFOUND|EAI_AGAIN|ECONNREFUSED|ECONNRESET|ETIMEDOUT|"
                       r"ENETUNREACH|EHOSTUNREACH)\b|npm (?:error|ERR!) network", re.IGNORECASE)
NOT_FOUND = re.compile(r"(?:^|\n)(?:[\w./-]+: )?(?:line \d+: |\d+: )?([\w.@/+-]+): (?:command )?not found",
                       re.IGNORECASE)
NO_START = re.compile(r"failed to import the site module|init_import_site|pyvenv\.cfg", re.IGNORECASE)


def tail(output):
    """Return the last few lines a command printed, the verify box's own status line left out, each cut to a width."""
    lines = [line.rstrip() for line in (output or "").splitlines()
             if line.strip() and not line.startswith(verify_box.PREFIX)]
    return [line[:WIDTH] for line in lines[-TAIL:]]


FIND = ("import importlib.util, sys\nsys.path.append(sys.argv[2])\n"
        "sys.exit(0 if importlib.util.find_spec(sys.argv[1]) else 1)")


def user_site_only(module, env):
    """Say whether the user site holds `module` (a top-level name, found and never imported: no project code runs).

    The module name comes from a project's output, so nothing here imports it, runs from the project's clone, or runs
    a program the project names: python3 as the person's PATH finds it, isolated (-I), in an empty folder.
    """
    if not module.isidentifier():
        return False
    python = toolchain.resolve("python3", env)
    with tempfile.TemporaryDirectory() as empty:
        code, site = run([python, "-I", "-c", "import site; print(site.getusersitepackages())"], empty, 60, env=env)
        site = (site or "").strip().splitlines()[-1:]
        if code != 0 or not site:
            return False
        code, _ = run([python, "-I", "-c", FIND, module, site[0]], empty, 60, env=env)
    return code == 0


def inside(path, tree):
    """Say whether the path is the clone `tree` or under it (a clone may live in /usr/src/app or /opt/work)."""
    root = str(tree or "").replace("\\", "/").rstrip("/")
    return bool(root) and (path == root or path.startswith(root + "/"))


def cause(command, output, env, tree, code=None):
    """Return the plain cause of a failed command, or "" when the output does not say."""
    text = output or ""
    missing = NOT_FOUND.search(text) if code == 127 else None
    if missing:
        return (f"`{missing.group(1)}` was not found in the box: it is not installed in a fresh clone (node_modules "
                "and venvs are not part of one), so make Install put it there; if Install failed, that is the cause")
    if NO_START.search(text) and "ermission denied" in text:
        return "python could not start inside the verify box: it cannot read its own environment"
    if WRITE.search(text):
        return ("the command writes into the loop's python environment, which the box only reads (it writes in the "
                "clone and the temp folder alone), so a cached install fails there as a downloading one does; put "
                "what it installs in requirements.txt or pyproject.toml, which the loop installs before the box")
    system = SYSTEM_WRITE.search(text) if NODE_INSTALL.search(command) else None
    if system and inside(system.group(1), tree):
        system = None
    if system:
        return (f"the install writes to `{system.group(1)}`, outside the clone, which the box only reads (it writes "
                "in the clone and the temp folder alone), so a global install (npm install -g) or a system folder "
                "fails there; install into the project (npm ci or npm install without -g, into node_modules) and "
                "run it from there")
    if NODE_INSTALL.search(command) and NODE_FAIL.search(text):
        return ("the install needs the network, which the box cuts off while it runs (Install included, as the driver "
                "runs it), so it passes only when package-lock.json and the npm cache already hold every package; "
                "the loop installs no node packages, so run `npm ci` where the loop runs, or name a command that "
                "needs none. A warning that extra certs failed to load (Permission denied) is the box hiding the CA "
                "file: with no network it changes nothing")
    found = MISSING.search(text)
    if found:
        module = found.group(1)
        if user_site_only(module.split(".")[0], env):
            return (f"`{module}` is installed only in the user site (pip install --user), which the loop switches off "
                    "(PYTHONNOUSERSITE=1) when it runs the tests; make Install build a venv and install it there "
                    "(python3 -m venv .venv, then .venv/bin/python -m pip install ...), or install it system-wide")
        return f"`{module}` is not installed for the python this command runs; make the Install command install it"
    if NETWORK.search(text):
        return ("the command needs the network, which the box cuts off while it runs (Install included, as the driver "
                "runs it); put what it downloads in requirements.txt or pyproject.toml, which the loop installs "
                "before the box")
    return ""
