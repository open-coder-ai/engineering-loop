"""Provision the project's python venv outside the repo: create it, install the runner and dependencies, reuse it."""
import hashlib
import json
import os
import re

import toolchain

MODULE = "-m"  # the python flag that runs a module
STAMP = ".loop-toolchain.json"
REQUIREMENTS = ("requirements.txt", "requirements-dev.txt", "requirements-test.txt",
                os.path.join("requirements", "test.txt"), os.path.join("requirements", "dev.txt"))
NETWORK = re.compile(r"connection|name or service|temporary failure|timed out|network is unreachable|proxy|ssl|"
                     r"max retries|getaddrinfo", re.IGNORECASE)
NOT_FOUND = re.compile(r"no matching distribution|could not find a version", re.IGNORECASE)
PIP_ENV = {"PIP_DISABLE_PIP_VERSION_CHECK": "1", "PIP_NO_INPUT": "1", "PYTHONNOUSERSITE": "1",
           "PYTHONDONTWRITEBYTECODE": "1"}


def requirement_files(root):
    """Return the requirements files the project has, as paths."""
    return [os.path.join(root, name) for name in REQUIREMENTS if os.path.isfile(os.path.join(root, name))]


def pyproject_dependencies(root, extras):
    """Return the dependency strings of pyproject.toml: [project] dependencies plus the test-like extras and groups."""
    path = os.path.join(root, "pyproject.toml")
    try:
        import tomllib
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
    except (ImportError, OSError, ValueError):
        return []
    project = data.get("project") or {}
    found = list(project.get("dependencies") or [])
    for name in extras:
        found += list((project.get("optional-dependencies") or {}).get(name) or [])
        found += [item for item in (data.get("dependency-groups") or {}).get(name) or [] if isinstance(item, str)]
    return [item for item in found if isinstance(item, str) and item.strip()]


def wanted(root, runners, entry):
    """Return (requirements files, dependency strings, runner names) to install: the project's own, else pytest."""
    files, deps = requirement_files(root), pyproject_dependencies(root, entry.get("extras", []))
    named = [name for name in runners if name == entry["runner"]]
    own = " ".join(deps).lower()
    for path in included_files(root, files):  # the lines as pip reads them: a comment that names the runner is not it
        try:
            own += " " + " ".join(word for _, word in logical_lines(path)).lower()
        except OSError:
            continue
    has = re.search(r"(^|[^a-z0-9_-])" + entry["runner"] + r"\b", own)
    return files, deps, [] if has else named or [entry["runner"]]


LOCAL = re.compile(r"^(\.\.?([/\\]|$)|[/\\~]|[A-Za-z]:[/\\]|file:)|@\s*file:", re.IGNORECASE)


def logical_lines(path):
    """Return [(first physical line number, text)] for a requirements file, as pip reads it.

    A line that ends in a backslash continues on the next one (pip-compile writes `--hash` that way); a comment is
    cut off after the lines are joined.
    """
    with open(path, encoding="utf-8", errors="replace") as handle:
        physical = handle.read().splitlines()
    found, start, text = [], 0, ""
    for number, line in enumerate(physical, 1):
        start = start or number
        if line.endswith("\\"):
            text += line[:-1] + " "
            continue
        found.append((start, (text + line).split("#")[0].strip()))
        start, text = 0, ""
    if start:
        found.append((start, text.split("#")[0].strip()))
    return found


def nested_file(root, path, word):
    """Return the in-repo file that a `-r` line names, or "" when the line is not `-r` or names no such file."""
    words = word.split()
    option, _, joined = words[0].partition("=")
    target = (joined or (words[1] if len(words) > 1 else "")) if option in ("-r", "--requirement") else ""
    nested = os.path.join(os.path.dirname(path), target) if target else ""
    inside = nested and os.path.isfile(nested) and os.path.realpath(nested).startswith(os.path.realpath(root) + os.sep)
    return nested if inside else ""


def included_files(root, files):
    """Return `files` and every in-repo file they name with `-r`, each once, so an edit to any of them shows."""
    found, queue = [], list(files)
    while queue:
        path = queue.pop(0)
        if path in found:
            continue
        found.append(path)
        try:
            lines = logical_lines(path)
        except OSError:
            continue
        queue += [nested for _, word in lines if word.startswith("-") and (nested := nested_file(root, path, word))]
    return found


def pip_option(root, files, deps, seen=None):
    """Return "<file>:<line> uses pip option <opt>" (or "uses a local path") for the first such line, or None.

    An editable install can write build output into the repo and an index option can redirect downloads, so a
    requirements line that starts with "-" is never installed, whole or in part. `-r` naming a file inside `root`
    is followed; any other `-` line, `-c` included, is refused. So is a local path (".", "./x", "../x", an absolute
    path, a file: URL): pip builds it in-tree and would write build/ and *.egg-info into the repo.
    A remote URL may install.
    """
    seen = set() if seen is None else seen
    for entry in deps:
        if entry.lstrip().startswith("-"):
            return f"pyproject.toml:dependencies uses pip option {entry.split()[0]}"
        if LOCAL.search(entry.strip()):
            return f"pyproject.toml:dependencies uses a local path ({entry.strip()[:40]})"
    for path in files:
        real = os.path.realpath(path)
        if real in seen:
            continue
        seen.add(real)
        name = os.path.relpath(path, root)
        try:
            lines = logical_lines(path)
        except OSError:
            continue
        for number, word in lines:
            if LOCAL.search(word):
                return f"{name}:{number} uses a local path ({word[:40]})"
            extra = [item for item in word.split()[1:] if item.startswith("-") and not item.startswith("--hash")]
            if not word.startswith("-") and not extra:
                continue
            option = (extra[0] if extra else word.split()[0]).partition("=")[0]
            nested = nested_file(root, path, word) if not extra else ""
            if nested:
                found = pip_option(root, [nested], [], seen)
                if found:
                    return found
                continue
            return f"{name}:{number} uses pip option {option}"
    return None


def stamp_of(root, interpreter, version, files, deps, runners):
    """Return a hash of everything the venv was built from: the interpreter, the dependency lists and the files."""
    digest = hashlib.sha256(json.dumps([interpreter, version, deps, runners]).encode())
    for path in files:
        with open(path, "rb") as handle:
            digest.update(os.path.relpath(path, root).encode() + handle.read())
    return digest.hexdigest()


def read_saved(venv):
    """Return the record saved in a venv (stamp, interpreter, version), or {}."""
    try:
        with open(os.path.join(venv, STAMP), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read_stamp(venv):
    """Return the stamp saved in a venv, or None."""
    return read_saved(venv).get("stamp")


def install_failure(out):
    """Return the one-line reason a pip install failed: network, a name or version not found, or a pip refusal."""
    if NETWORK.search(out or ""):
        return "the network could not be reached, so nothing more was installed", "check the network or proxy"
    if NOT_FOUND.search(out or ""):
        return ("a package or version was not found on the index",
                "fix the package name or version in the requirements")
    return "pip refused it", "check the requirements"


def last_line(output):
    """Return the last non-empty line of an output, cut to 100 characters."""
    return ([line.strip() for line in (output or "").splitlines() if line.strip()][-1:] or ["no output"])[0][:100]


def pip(run, venv, args, seconds, where):
    """Run pip in the venv from `where` (never the repo); return (exit code, output)."""
    env = {**os.environ, **PIP_ENV}
    return run([toolchain.python_in(venv), MODULE, "pip", "install", "--quiet", *args], where, seconds, env=env)


def interpreter_version(run, interpreter, where):
    """Return the interpreter's version text, or None when it does not run."""
    code, out = run([interpreter, "-c", "import sys; print(sys.version)"], where, 60)
    return out.strip() if code == 0 else None


def provision(root, interpreter, runners, run, seconds=300):
    """Create or reuse the project's venv; return (status, one line). It writes nothing under `root`.

    The venv holds the project's dependencies (pyproject or requirements files) and its test runner, else pytest.
    A venv whose stamp still matches is reused untouched, so a second call installs nothing and needs no network.
    """
    entry, venv = toolchain.table()["python"], toolchain.venv_dir(root)
    where = os.path.dirname(venv)
    os.makedirs(where, exist_ok=True)
    version = interpreter_version(run, interpreter, where)
    if version is None:
        return "fail", f"python venv not provisioned: the interpreter `{interpreter}` does not run; name one that does"
    files, deps, add = wanted(root, runners, entry)
    refused = pip_option(root, files, deps)
    if refused:
        return "fail", f"python venv not provisioned: {refused}; install it yourself or remove it"
    stamp = stamp_of(root, interpreter, version, included_files(root, files), deps, add)
    saved, present = read_saved(venv), os.path.isfile(toolchain.python_in(venv))
    if present and saved.get("stamp") == stamp:
        return "pass", f"python venv reused at {venv} (still current)"
    # A venv keeps the interpreter that made it; a new interpreter or version needs a new venv, not new packages.
    moved = present and bool(saved) and (saved.get("interpreter"), saved.get("version")) != (interpreter, version)
    made = not present or moved
    if made:
        code, out = run([interpreter, MODULE, "venv", venv, *(["--clear"] if moved else [])], where, seconds)
        if code != 0:
            return "fail", (f"python venv not created ({last_line(out)}); install the python venv module (Debian: "
                            "python3-venv) or name a user-owned python in preflight.md")
    steps = [["-r", path] for path in files] + ([deps] if deps else []) + ([add] if add else [])
    for args in steps:
        code, out = pip(run, venv, args, seconds, where)
        if code != 0:
            why, fix = install_failure(out)
            return "fail", (f"python venv not provisioned: pip install failed ({why}: {last_line(out)}); {fix} and "
                            "run preflight again")
    with open(os.path.join(venv, STAMP), "w", encoding="utf-8") as handle:
        json.dump({"stamp": stamp, "interpreter": interpreter, "version": version}, handle)
    installed = ", ".join([*(["requirements files"] if files else []), *(["pyproject dependencies"] if deps else []),
                           *add]) or "nothing to install"
    done = "rebuilt on the new interpreter" if moved else "created" if made else "updated"
    return "pass", f"python venv {done} at {venv} ({installed})"

