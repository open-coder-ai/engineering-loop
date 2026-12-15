"""The loop's toolchains: a project's language, where its venv lives, and the environment an item session gets."""
import fnmatch
import hashlib
import json
import os
import re
import shutil

import loop_paths

HERE = os.path.dirname(os.path.abspath(__file__))
TABLE = os.path.join(HERE, "toolchains.json")


class Unreadable(Exception):
    """The toolchain table could not be read."""


def table():
    """Return the language table from toolchains.json (one entry per language); raise Unreadable when it is bad."""
    try:
        with open(TABLE, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as error:
        raise Unreadable(f"cannot read the toolchain table {TABLE}: {error}") from error
    return {name: entry for name, entry in data.items() if isinstance(entry, dict) and "markers" in entry}


def detect(root):
    """Return the languages whose marker files sit at the top of `root`, in the table's order."""
    try:
        names = os.listdir(root)
    except OSError:
        return []
    return [language for language, entry in table().items()
            if any(fnmatch.fnmatch(name, marker) for marker in entry["markers"] for name in names)]


def venv_dir(root):
    """Return the venv's folder for the project at `root`: <loop home>/venvs/<name>-<hash>, outside every repo."""
    real = os.path.realpath(root)
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", os.path.basename(real.rstrip("/\\")) or "project").strip("-.") or "project"
    tag = hashlib.sha256(os.path.normcase(real).encode()).hexdigest()[:8]
    return os.path.join(loop_paths.home(), "venvs", f"{name}-{tag}")


def is_windows(windows=None):
    """Return whether paths follow Windows: `windows` when given, else the running system."""
    return os.name == "nt" if windows is None else windows


def bin_dir(venv, windows=None):
    """Return the venv's folder of programs: Scripts on Windows, bin elsewhere."""
    return os.path.join(venv, "Scripts" if is_windows(windows) else "bin")


def python_in(venv, windows=None):
    """Return the venv's interpreter path (it may not exist)."""
    return os.path.join(bin_dir(venv, windows), "python.exe" if is_windows(windows) else "python")


def overlay(env, root, windows=None):
    """Return the variables that put the project's venv first for a session: PATH and VIRTUAL_ENV, or {} with no venv.

    The venv is never activated through a script (a PowerShell policy may block one): its program folder is put
    first on PATH and VIRTUAL_ENV names it, which is all an activation sets that a session needs.
    """
    if not root:
        return {}
    venv = venv_dir(root)
    if not os.path.isfile(python_in(venv, windows)):
        return {}
    key = next((name for name in env if name.upper() == "PATH"), "PATH")
    parts = [bin_dir(venv, windows)] + ([env[key]] if env.get(key) else [])
    return {key: (";" if is_windows(windows) else ":").join(parts), "VIRTUAL_ENV": venv}


def with_venv(env, root, windows=None):
    """Return a copy of `env` with the project's venv first on PATH."""
    return {**env, **overlay(env, root, windows)}


def resolve(program, env):
    """Return `program` as found on env's PATH (the venv first), or unchanged when it is not found there."""
    return shutil.which(program, path=next((v for k, v in env.items() if k.upper() == "PATH"), None)) or program


def missing(entry, root, env=None):
    """Return what a not-provisioned language lacks: its tools off PATH, its variables unset, no wrapper in the repo."""
    env = os.environ if env is None else env
    found = [tool for tool in entry.get("tools", []) if shutil.which(tool, path=env.get("PATH"))]
    wrappers = [name for name in entry.get("wrappers", []) if os.path.exists(os.path.join(root, name))]
    lacks = [f"`{tool}` is not on PATH" for tool in entry.get("tools", []) if tool not in found]
    lacks += [f"{name} is not set" for name in entry.get("env", []) if not env.get(name)]
    if entry.get("wrappers") and not wrappers:
        lacks.append("the repo has no " + " or ".join(entry["wrappers"]))
    return lacks


def not_provisioned(language, root, env=None):
    """Return one line saying a language is detected but not provisioned, what is missing, and the no-admin fix."""
    entry = table()[language]
    lacks = missing(entry, root, env)
    what = "; ".join(lacks) if lacks else "present, but the loop does not install or check it"
    return f"{language}: not provisioned ({what}); no-admin fix: {entry['fix']}"


def other_lines(root, found, env=None):
    """Return the not-provisioned line of each detected language the loop does not provision."""
    return [not_provisioned(language, root, env) for language in found if not table()[language].get("provisioned")]
