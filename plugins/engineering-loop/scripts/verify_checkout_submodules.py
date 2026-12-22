"""Check a repository's submodules out in a verify checkout as plain files, and say what a run changed in them.

The files are written from the objects git holds (cat-file), with no .git beside them: no hook, filter or setting of
a submodule runs, and the checkout's own git, which refuses a repository inside a checkout, stays as strict as before.
"""
import os
import tempfile

from loop_md import stop
from verify_checkout_fetch import address, fetch, git, holds, out

DEPTH = 8
LINK, FILE_MODE, PROGRAM, GITLINK = "120000", "100644", "100755", "160000"
def declared(store, commit):
    """Return {path: (name, url)} of the .gitmodules a commit records; {} when it has none."""
    listed = out(store, "config", "--blob", f"{commit}:.gitmodules", "--null", "--list")
    found = {}
    for entry in (listed or b"").split(b"\0"):
        key, _, value = os.fsdecode(entry).partition("\n")
        section, _, rest = key.partition(".")
        name, _, field = rest.rpartition(".")
        if section == "submodule" and field in ("path", "url"):
            found.setdefault(name, {})[field] = value
    return {entry["path"]: (name, entry.get("url", "")) for name, entry in found.items() if "path" in entry}


def git_folder(folder):
    """Return a repository's own git folder (the common one of a linked work tree), or None."""
    found = out(folder, "rev-parse", "--git-common-dir")
    return os.path.normpath(os.path.join(folder, os.fsdecode(found).strip())) if found else None


def local_copy(parent, name, path, sha):
    """Return the folder of this machine that has a submodule's commit, or None: its work tree, else the copy git
    keeps under the parent's modules folder."""
    candidates = []
    if parent["tree"] and os.path.exists(os.path.join(parent["tree"], path, ".git")):
        candidates.append(os.path.join(parent["tree"], path))
    if parent["modules"] and name and safe_path(name):
        candidates.append(os.path.join(parent["modules"], name))
    return next((folder for folder in candidates if holds(folder, sha)), None)


def safe_path(path):
    """Say whether a tree path stays below its folder and names no .git entry, in any spelling a disk reads as one."""
    return "\\" not in path and all(
        part not in ("", ".", "..") and part.rstrip(". ").lower() not in ("", ".git", "git~1") and part.isprintable()
        for part in path.split("/"))


def entries(store, commit):
    """Return [(mode, object, path)] of a commit's tree."""
    listed = out(store, "ls-tree", "-r", "-z", "--full-tree", commit)
    if listed is None:
        stop(f"the files of submodule commit {commit[:12]} cannot be listed")
    found = []
    for entry in listed.split(b"\0"):
        head, _, path = entry.partition(b"\t")
        if path:
            mode, _, sha = head.decode("ascii").split()
            found.append((mode, sha, os.fsdecode(path)))
    return found


def blobs(store, shas):
    """Yield the bytes of each blob, as stored: no filter and no line-ending change."""
    for start in range(0, len(shas), 200):
        chunk = shas[start:start + 200]
        done = git(store, ["cat-file", "--batch"], data="".join(sha + "\n" for sha in chunk).encode("ascii"))
        if done is None or done.returncode != 0:
            stop("the files of a submodule cannot be read")
        data, at = done.stdout, 0
        for _ in chunk:
            line = data.index(b"\n", at)
            head = data[at:line].split()
            if len(head) != 3 or head[1] != b"blob":
                stop("a file of a submodule is missing from its repository")
            size = int(head[2])
            yield data[line + 1:line + 1 + size]
            at = line + size + 2


def place_for(target, path):
    """Return where a path goes, or stop when a folder above it is a link: nothing is written through one."""
    place = os.path.join(target, path)
    if os.path.realpath(os.path.dirname(place)) != os.path.dirname(os.path.join(os.path.realpath(target), path)):
        stop(f"{path} would be written through a link")
    return place


def write_files(target, prefix, store, found):
    """Write a commit's regular files below target/prefix, never through a link; return the links left to make."""
    wanted = [(mode, sha, path) for mode, sha, path in found if mode in (FILE_MODE, PROGRAM, LINK)]
    links = []
    for (mode, _, path), data in zip(wanted, blobs(store, [sha for _, sha, _ in wanted])):
        name = f"{prefix}/{path}"
        if mode == LINK:
            links.append((name, data))
            continue
        place = place_for(target, name)
        try:
            os.makedirs(os.path.dirname(place), exist_ok=True)
            with open(place, "xb") as handle:
                handle.write(data)
            if mode == PROGRAM:
                os.chmod(place, os.stat(place).st_mode | 0o111)
        except OSError as error:
            stop(f"submodule file {name} cannot be written: {error.strerror}")
    return links


def make_links(target, links):
    """Make the links last, so no file is written through one; where links cannot be made, write as git does."""
    for name, data in links:
        place = place_for(target, name)
        try:
            os.makedirs(os.path.dirname(place), exist_ok=True)
            try:
                os.symlink(os.fsdecode(data), place)
            except (OSError, NotImplementedError):
                with open(place, "xb") as handle:
                    handle.write(data)
        except OSError as error:
            stop(f"submodule link {name} cannot be written: {error.strerror}")


def store_for(parent, names, sha, path, full, scratch):
    """Return the next level of one submodule: where its objects are (fetched when this machine has no copy)."""
    name, url = names.get(path, ("", ""))
    url = address(url, parent["url"])
    store = local_copy(parent, name, path, sha)
    tree = store if store and os.path.exists(os.path.join(store, ".git")) else None
    modules = os.path.join(store, "modules") if store and tree is None else None
    if store is None and url:
        folder = tempfile.mkdtemp(dir=scratch)
        store = folder if fetch(url, sha, folder) else None
    if store is None or parent["depth"] >= DEPTH:
        stop(f"submodule {full} cannot be fetched at {sha[:12]} without a password; run `git submodule update "
             "--init --recursive` in your repository, then verify again")
    return {"store": store, "tree": tree, "modules": modules, "commit": sha, "prefix": full, "url": url or "",
            "depth": parent["depth"] + 1}


def populate(top, target, commit, scratch):
    """Write every submodule of a commit, at any depth, below target; return {"folders": [...], "files": {...}}."""
    origin = out(top, "config", "--get", "remote.origin.url")
    root = {"store": top, "tree": top, "modules": None, "commit": commit, "prefix": "",
            "url": os.fsdecode(origin or b"").strip(), "depth": 0}
    record = {"folders": [], "files": {}}
    links, waiting = [], [root]
    while waiting:
        parent = waiting.pop()
        found = entries(parent["store"], parent["commit"])
        gitlinks = [(sha, path) for mode, sha, path in found if mode == GITLINK]
        if parent["prefix"]:
            if not all(safe_path(path) for _, _, path in found):
                stop(f"submodule {parent['prefix']} has a file name that would leave its folder or make a .git entry")
            links += write_files(target, parent["prefix"], parent["store"], found)
            record["files"].update({f"{parent['prefix']}/{path}": [mode, sha]
                                    for mode, sha, path in found if mode != GITLINK})
        if not gitlinks:
            continue
        if parent["modules"] is None:
            common = git_folder(parent["store"])
            parent["modules"] = os.path.join(common, "modules") if common else None
        names = declared(parent["store"], parent["commit"])
        for sha, path in gitlinks:
            full = f"{parent['prefix']}/{path}" if parent["prefix"] else path
            child = store_for(parent, names, sha, path, full, scratch)
            place = place_for(target, full)
            os.makedirs(place, exist_ok=True)
            if os.path.islink(place) or os.listdir(place):
                stop(f"submodule {full} has no empty folder to go in")
            record["folders"].append(full)
            waiting.append(child)
    make_links(target, links)
    return record
