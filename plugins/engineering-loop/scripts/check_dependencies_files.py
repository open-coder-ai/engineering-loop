"""Read go.mod, and a manifest's bytes at a revision or in the working tree."""
import os
import re
import stat

import loop_paths
from check_dependencies_names import (
    MAX_LINE_CHARS,
    MAX_MANIFEST_BYTES,
    CannotCheck,
    NotChecked,
    note_section,
)


def go_mod_code(line):
    """Return one go.mod line up to a comment marker outside a quoted string."""
    if len(line) > MAX_LINE_CHARS:
        raise CannotCheck(f"go.mod has a line over {MAX_LINE_CHARS} characters: {line[:60]}")
    if '"' not in line:
        return line.split("//", 1)[0].strip()
    quoted, escaped = False, False
    for index, char in enumerate(line):
        if escaped:
            escaped = False
        elif quoted and char == "\\":
            escaped = True
        elif char == '"':
            quoted = not quoted
        elif not quoted and line.startswith("//", index):
            return line[:index].strip()
    return line.strip()


def parse_go_mod(text, notes=None, path="go.mod"):
    """Return the module paths in go.mod require directives."""
    found, mode, noted = set(), None, set()

    def note_once(what):
        if what not in noted:
            noted.add(what)
            note_section(notes, path, f"section {what} not read")

    def module_name(module):
        if module.startswith('"'):
            note_once("quoted module paths")
        else:
            found.add(module)

    for raw in text.splitlines():
        line = go_mod_code(raw)
        if not line:
            continue
        if mode:
            if line == ")":
                mode = None
                continue
            if mode == "require":
                fields = line.split()
                if len(fields) < 2:
                    raise CannotCheck(f"go.mod require line is not parseable: {line[:80]}")
                module_name(fields[0])
            else:
                note_once(f"{mode} directive")
            continue
        directive = re.match(r"^([A-Za-z][A-Za-z0-9_.-]*)\b(.*)$", line)
        if not directive:
            continue
        word, rest = directive.group(1), directive.group(2).strip()
        if word in ("module", "go"):
            continue
        if word == "require" and rest == "(":
            mode = "require"
        elif word == "require":
            fields = rest.split()
            if len(fields) < 2:
                raise CannotCheck(f"go.mod require line is not parseable: {line[:80]}")
            module_name(fields[0])
        elif rest == "(":
            mode = word
            note_once(f"{word} directive")
        else:
            note_once(f"{word} directive")
    if mode:
        raise CannotCheck(f"go.mod {mode} block is not closed")
    return found


def bytes_at_revision(repo, revision, path):
    """Return a manifest's bytes at a revision, None when absent, or raise CannotCheck."""
    code, listing, error = loop_paths.run_git(repo, "ls-tree", "--long", "-z", "--end-of-options", revision, "--", path)
    if code != 0:
        raise CannotCheck(f"git cannot read {path} at {revision}: {error or 'git ls-tree failed'}")
    if not listing:
        return None
    first = listing.split("\0", 1)[0]
    match = re.match(r"100(?:644|664|755) blob ([0-9a-f]{40,64})\s+(\d+)\t", first)
    if not match:
        raise CannotCheck(f"{path} at {revision} is not a regular blob")
    if int(match.group(2)) > MAX_MANIFEST_BYTES:
        raise CannotCheck(f"{path} is over {MAX_MANIFEST_BYTES} bytes")
    code, blob, error = loop_paths.run_git(repo, "cat-file", "blob", match.group(1))
    if code != 0:
        raise CannotCheck(f"git cannot read {path} at {revision}: {error or 'git cat-file failed'}")
    return blob.encode("utf-8", errors="surrogateescape")


def bytes_in_worktree(repo, path):
    """Return a manifest's bytes in the working tree, None when absent, or raise CannotCheck."""
    full = repo
    for component in path.split("/"):
        full = os.path.join(full, component)
        try:
            mode = os.lstat(full).st_mode
        except FileNotFoundError:
            return None
        except OSError as error:
            raise CannotCheck(f"cannot read {path}: {error}") from error
        if stat.S_ISLNK(mode):
            raise CannotCheck(f"{path} has a symlink component at {component}")
    if not stat.S_ISREG(mode):
        raise NotChecked("not a regular file")
    if os.path.getsize(full) > MAX_MANIFEST_BYTES:
        raise CannotCheck(f"{path} is over {MAX_MANIFEST_BYTES} bytes")
    try:
        with open(full, "rb") as handle:
            data = handle.read(MAX_MANIFEST_BYTES + 1)
    except OSError as error:
        raise CannotCheck(f"cannot read {path}: {error}") from error
    if len(data) > MAX_MANIFEST_BYTES:
        raise CannotCheck(f"{path} is over {MAX_MANIFEST_BYTES} bytes")
    return data


def text_of(data, path):
    """Decode a manifest as UTF-8, or raise CannotCheck."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise CannotCheck(f"{path} is not valid UTF-8") from error


def python_name(name):
    """Return the PEP 503 normal form of a Python distribution name without extras."""
    return re.sub(r"[-_.]+", "-", name.split("[", 1)[0]).casefold()


def manifest_move_info(repo, base, head):
    """Return rename map plus added and deleted paths for a committed or worktree diff."""
    if head:
        code, out, error = loop_paths.run_git(
            repo, "diff", "--name-status", "-M", "-z", "--end-of-options", base, head)
        if code != 0:
            raise CannotCheck(f"git cannot list renamed files: {error or 'git diff failed'}")
        parts = [part for part in out.split("\0") if part]  # the output ends with a NUL
        renames, added, deleted = {}, set(), set()
        index = 0
        while index < len(parts):
            width = 3 if parts[index][:1] in ("R", "C") else 2
            if index + width > len(parts):
                raise CannotCheck(f"git diff --name-status output is cut short at {parts[index]}")
            status, path = parts[index], parts[index + 1]
            if status.startswith("R"):
                renames[parts[index + 2]] = path
            elif status == "A":
                added.add(path)
            elif status == "D":
                deleted.add(path)
            index += width
        return renames, added, deleted
    code, out, error = loop_paths.run_git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    if code != 0:
        raise CannotCheck(f"git cannot list renamed files: {error or 'git status failed'}")
    parts = [part for part in out.split("\0") if part]
    renames, added, deleted = {}, set(), set()
    index = 0
    while index < len(parts):
        status, path = parts[index][:2], parts[index][2:].lstrip()
        if "R" in status and index + 1 < len(parts):
            renames[path] = parts[index + 1]
            index += 2
            continue
        if "A" in status or "?" in status:
            added.add(path)
        if "D" in status:
            deleted.add(path)
        index += 1
    return renames, added, deleted
