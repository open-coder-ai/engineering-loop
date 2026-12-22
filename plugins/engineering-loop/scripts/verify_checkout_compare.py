"""Say what differs between a submodule's files on disk and the commits they were written from."""
import hashlib
import os

LINK, PROGRAM = "120000", "100755"


def differs(place, mode, sha):
    """Say whether what is on disk is no longer the file the commit records."""
    try:
        if os.path.islink(place):
            if mode != LINK:
                return True
            data = os.fsencode(os.readlink(place))
        else:
            if not os.path.isfile(place):
                return True
            if os.name != "nt" and mode != LINK and bool(os.stat(place).st_mode & 0o100) != (mode == PROGRAM):
                return True
            with open(place, "rb") as handle:
                data = handle.read()
    except OSError:
        return True
    kind = hashlib.sha256 if len(sha) == 64 else hashlib.sha1
    return kind(b"blob %d\0" % len(data) + data).hexdigest() != sha


def rows(checkout, record):
    """Return [(status code, path)] for the submodules, as git status would for tracked and untracked files."""
    files = record.get("files", {})
    found = [(" M", path) for path, (mode, sha) in sorted(files.items())
             if differs(os.path.join(checkout, path), mode, sha)]
    folders = record.get("folders", [])
    tops = [path for path in folders if not any(path.startswith(other + "/") for other in folders)]
    for top in tops:
        start = os.path.join(checkout, top)
        if os.path.islink(start) or not os.path.isdir(start):
            found.append((" M", top))
            continue
        for folder, names, held in os.walk(start):
            linked = [name for name in names if os.path.islink(os.path.join(folder, name))]
            for name in [*held, *linked, *(name for name in names if name == ".git")]:
                path = os.path.relpath(os.path.join(folder, name), checkout).replace(os.sep, "/")
                if path not in files:
                    found.append(("??", path))
    return found


def ignore_files(checkout, record):
    """Return {path: bytes} of the submodules' own .gitignore files that are still as their commits record them."""
    found = {}
    for path, (mode, sha) in record.get("files", {}).items():
        place = os.path.join(checkout, path)
        if path.rsplit("/", 1)[-1] == ".gitignore" and mode != LINK and not differs(place, mode, sha):
            with open(place, "rb") as handle:
                found[path] = handle.read()
    return found
