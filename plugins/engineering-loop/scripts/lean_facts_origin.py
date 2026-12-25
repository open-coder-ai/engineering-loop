"""What a clean copy takes from the repository's folder: links to dependencies, copies of ignored settings files."""
import os
import re

import suite_clone
import loop_paths
import records_place
from loop_md import is_build_output

DEPENDENCIES = ("node_modules", ".venv", "venv", "vendor")  # installed, never committed: a copy links to them
MANIFESTS = ("go.mod", "go.work", "Cargo.toml")
# .env and its kinds, and a person's local settings: what tests read and git ignores
SETTINGS = re.compile(r"^(\.env(\..+)?|.+\.env|\.envrc|.+\.local(\.\w+)?|local\.(json|ya?ml|toml|ini|properties)|"
                      r"local_settings\.py|settings_local\.py)$")
SMALL, MOST = 256 * 1024, 50  # of a linked file in bytes, and how many are linked
NOISE = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".cache", "coverage", "htmlcov", ".coverage",
         ".DS_Store", ".idea", ".vscode", ".git", "target"}
PATHS = {"go.mod": re.compile(r"(=>\s*)([^\s\"]+)()"), "go.work": re.compile(r"(=>\s*|^\s*(?:use\s+)?)(/[^\s\"]+)()"),
         "Cargo.toml": re.compile(r"""(\bpath\s*=\s*["'])([^"']+)(["'])""")}


def join(source, target):
    """Link a folder or a file: a symbolic link, or a junction on Windows for a folder."""
    try:
        os.symlink(source, target, target_is_directory=os.path.isdir(source))
    except OSError:
        if os.name == "nt" and os.path.isdir(source):
            import _winapi

            _winapi.CreateJunction(source, target)


def own_code(path, repo):
    """Return the path inside the repository a link leads to, when it is the project's code; else None."""
    real, top = os.path.realpath(path), os.path.realpath(repo)
    if os.path.normcase(real) == os.path.normcase(os.path.abspath(path)):
        return None
    try:
        inside = os.path.relpath(real, top)
    except ValueError:
        return None
    parts = inside.split(os.sep)
    return None if parts[0] == ".." or set(parts) & set(DEPENDENCIES) else inside


def entries(folder):
    """Return the entries of an installed folder, a scope's (@name) own entries in its place."""
    found = []
    for name in os.listdir(folder):
        if name.startswith("@") and os.path.isdir(os.path.join(folder, name)):
            found += [os.path.join(name, each) for each in os.listdir(os.path.join(folder, name))]
        else:
            found.append(name)
    return found


def link(source, target, repo, tree):
    """Link one dependency folder; where it links back into the project, link entry by entry, into the copy."""
    back = {name: inside for name in entries(source) if (inside := own_code(os.path.join(source, name), repo))}
    if not back:
        join(source, target)
        return
    os.makedirs(target)
    for name in entries(source):
        place = os.path.join(target, name)
        os.makedirs(os.path.dirname(place), exist_ok=True)
        join(os.path.join(tree, back[name]) if name in back else os.path.join(source, name), place)


def link_dependencies(repo, tree):
    """Link the installed, uncommitted dependency folders of the repository into the copy, to three levels."""
    for folder, subfolders, _ in os.walk(repo):
        relative = os.path.relpath(folder, repo)
        for name in [name for name in subfolders if name in DEPENDENCIES]:
            source, target = os.path.join(folder, name), os.path.join(tree, relative, name)
            if not os.path.lexists(target) and os.path.isdir(os.path.dirname(target)):
                link(source, target, repo, tree)
        deep = relative != "." and relative.count(os.sep) >= 2
        subfolders[:] = [] if deep else [name for name in subfolders if name not in (*DEPENDENCIES, ".git")]


def ignored(repo, built=False):
    """Return the files and folders git ignores in the repository, dependencies and caches left out; build output too
    unless `built`."""
    listed = loop_paths.run_in(repo, ["ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
                               timeout=600, env=suite_clone.git_environment(("ls-files",)))
    found = []
    for name in filter(None, listed.stdout.split("\0") if listed.returncode == 0 else []):
        parts = name.rstrip("/").split("/")
        if parts == [records_place.FOLDER] and records_place.ours(os.path.join(repo, parts[0])):
            continue  # the loop's own notes: no test needs them
        if set(parts) & (NOISE | set(DEPENDENCIES)) or parts[-1].endswith((".pyc", ".log")) \
                or not built and is_build_output(name):
            continue
        found.append(name)
    return found


def copy_settings(repo, tree):
    """Copy the small ignored settings files into the copy, for this user only: a test writes its own, never the
    person's. The copy lies in the check's private folder and goes with it."""
    linked = 0
    for name in ignored(repo):
        source, target = os.path.join(repo, name), os.path.join(tree, name)
        if linked >= MOST or name.endswith("/") or not SETTINGS.match(name.rsplit("/", 1)[-1]) \
                or any(part.startswith(".") for part in name.split("/")[:-1]):
            continue
        if not os.path.islink(source) and os.path.isfile(source) and os.path.getsize(source) <= SMALL \
                and os.path.isdir(os.path.dirname(target)) and not os.path.lexists(target):
            linked += private_copy(source, target)


def private_copy(source, target):
    """Write the file's bytes to a new file only this user may read; the source is opened for reading alone.

    Return whether that was done: one that cannot be read, or a target that is there meanwhile, is left out (and
    so counted as missing)."""
    try:
        with open(source, "rb") as handle:
            data = handle.read(SMALL + 1)
        with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
            handle.write(data)
    except OSError:
        return False
    return True


def missing(repo, tree):
    """Return how many files and folders git ignores that the copy does not have."""
    return sum(not os.path.lexists(os.path.join(tree, name.rstrip("/"))) for name in ignored(repo))


def is_link(path):
    """Say whether a path is a symbolic link or a junction."""
    where = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    return os.path.islink(path) or os.path.normcase(os.path.realpath(path)) != os.path.normcase(where)


def unlink(path):
    """Remove a link alone, never what it leads to."""
    try:
        os.unlink(path)
    except OSError:
        os.rmdir(path)  # a junction


def unlink_dependencies(folder):
    """Remove every link below a folder that the copies were given, so removing it never reaches the real thing."""
    for where, subfolders, names in os.walk(folder):
        for name in names:
            if os.path.islink(os.path.join(where, name)):
                os.unlink(os.path.join(where, name))
        for name in [name for name in subfolders if name in DEPENDENCIES]:
            path = os.path.join(where, name)
            if is_link(path):
                unlink(path)
            else:
                for each in entries(path):
                    if is_link(os.path.join(path, each)):
                        unlink(os.path.join(path, each))
        subfolders[:] = [name for name in subfolders if name not in DEPENDENCIES]


def redirect(repo, tree):
    """Point the absolute path entries of go's and cargo's manifests that lead into the repository at the copy."""
    top = os.path.realpath(repo)

    def moved(found):
        path = found.group(2)
        if not os.path.isabs(path):
            return found.group(0)
        real = os.path.realpath(path)
        if real != top and not real.startswith(top + os.sep):
            return found.group(0)
        inside = os.path.join(tree, os.path.relpath(real, top)).replace("\\", "/")
        return found.group(1) + inside + found.group(3)

    for where, subfolders, names in os.walk(tree):
        subfolders[:] = [name for name in subfolders if name not in (*DEPENDENCIES, ".git", "target")]
        for name in [name for name in names if name in MANIFESTS]:
            path = os.path.join(where, name)
            try:
                with open(path, encoding="utf-8", newline="") as handle:
                    text = handle.read()
                changed = PATHS[name].sub(moved, text)
                if changed != text:
                    with open(path, "w", encoding="utf-8", newline="") as handle:
                        handle.write(changed)
            except (OSError, UnicodeDecodeError):
                continue
