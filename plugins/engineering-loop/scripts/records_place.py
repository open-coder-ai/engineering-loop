"""Where a project's records lie: `.engineering-loop/` in the project's main checkout, or a folder outside it.

The folder inside belongs to one clone, so its link is saved under that clone's own path and never under its origin:
a linked worktree uses its main checkout's, a second clone never the first one's. It is the loop's only when it holds
the id that setup wrote there and in the loop's home: a name, a git folder or a claim in it proves nothing, since a
stranger's archive can hold them all."""
import os
import re
import secrets

import loop_paths_files as files

FOLDER = ".engineering-loop"
REFUSED = (f"inside the project folder {{root}}: it must be outside the production repo, or be the folder {FOLDER} at "
           "its top")
ID_FILE = os.path.join(".git", "engineering-loop-id")  # in no commit, and no session writes there
ID = re.compile(rb"[0-9a-f]{32}\n?\Z")
FREE, OURS, MOVED, COPY, DOUBT, TAKEN = "free", "ours", "moved", "copy", "doubt", "taken"  # what stands at the place


def same(one, other, paths=os.path):
    """Say whether two resolved paths are one place (`paths`: the path rules, for Windows paths read elsewhere)."""
    return paths.normcase(paths.normpath(one)) == paths.normcase(paths.normpath(other))


def own_place(path, root, paths=os.path):
    """Say whether a resolved path is the one folder inside a project its records may lie in."""
    return bool(root) and same(path, paths.join(root, FOLDER), paths)


def inside(path, root, paths=os.path):
    """Say whether a resolved path is the project or in it, its own records folder left out."""
    if not root or own_place(path, root, paths):
        return False
    top = paths.normcase(paths.normpath(root))
    path = paths.normcase(paths.normpath(path))
    return path == top or path.startswith(top.rstrip(paths.sep) + paths.sep)


def main_root(root):
    """Return the main checkout of a linked worktree, else the root itself, spelled as the saved links have it (git
    prints forward slashes on Windows). No git is started."""
    root = os.path.realpath(root) if root else root
    if not root or not os.path.isfile(os.path.join(root, ".git")):
        return root
    try:
        common = files.git_dirs(root, contained=False)[-1]
    except files.NotSet:
        return root
    main = os.path.dirname(common)
    return main if os.path.basename(common) == ".git" and os.path.isdir(common) else root


def another_clones(entry, main):
    """Say whether a saved link names the folder inside another clone."""
    holder = os.path.dirname(os.path.realpath(os.path.expanduser(str(entry.get("specs") or ""))))
    return bool(entry.get("specs")) and os.path.basename(str(entry["specs"]).rstrip("/\\")) == FOLDER \
        and bool(entry.get("root")) and same(holder, entry["root"]) and not same(holder, main)


def entry_of(saved, key, root):
    """Return the saved link of a project: the one of its own folder inside first, then one saved for its origin or
    its path; never one that names the folder inside another clone. {} when there is none."""
    main, projects = main_root(root), saved["projects"]
    state, own = standing(projects, main)
    if own.get("id") and state not in (COPY, DOUBT, TAKEN):
        return own
    for entry in (projects.get(key), next((one for one in projects.values() if one.get("root") == root), None)):
        if entry and not entry.get("id") and not another_clones(entry, main):
            return entry
    return {}


def id_of(folder):
    """Return the id a records folder holds, or ''. Nothing else of the folder is read."""
    git = os.path.join(folder, ".git")
    if os.path.islink(folder) or os.path.islink(git) or not os.path.isdir(git):
        return ""
    try:
        held = files.regular_bytes(os.path.join(folder, ID_FILE), folder) or b""
    except files.NotSet:
        return ""
    return held.strip().decode("ascii") if ID.match(held) else ""


def mark_of(folder):
    """Return what tells this very folder from a copy of it: a move leaves the id's file as it is, a copy makes a new
    one. None when there is none."""
    try:
        found = os.stat(os.path.join(folder, ID_FILE))
    except OSError:
        return None
    return [found.st_ino, found.st_mtime_ns]


def write_id(folder, ident=None):
    """Give a records repository that was just made its id; `ident`: the one it had, for a folder made again."""
    with open(os.path.join(folder, ID_FILE), "x", encoding="ascii", newline="\n") as handle:
        handle.write((ident or secrets.token_hex(16)) + "\n")


def standing(projects, main):
    """Return (what stands at a project's place inside, its link or {}): FREE, OURS, MOVED (the project lay elsewhere),
    COPY (another folder holds the same notes and uses them), DOUBT (that one is not there now, and it can't be told
    whether this is it or a copy) or TAKEN. A link whose folder is gone comes with FREE."""
    place = os.path.join(main, FOLDER)
    own = projects.get(main) or next((one for one in projects.values() if one.get("root") == main), {})
    if not os.path.lexists(place) or os.path.isdir(place) and not os.path.islink(place) and not os.listdir(place):
        return FREE, own
    held = id_of(place)
    if held and held in (own.get("id"), own.get("inside")):
        return OURS, own
    for root, entry in projects.items() if held else ():
        if entry.get("id") == held:
            if id_of(os.path.join(root, FOLDER)) == held:
                return COPY, {}
            if entry.get("mark") != mark_of(place):
                return DOUBT, {}
            return MOVED, {**entry, "specs": place, "root": main, "was": [*entry.get("was", []), root]}
    return TAKEN, {}


def twin(projects, main):
    """Return the project whose saved id the folder inside this one holds, or ''."""
    held = id_of(os.path.join(main, FOLDER))
    return next((root for root, entry in projects.items() if held and entry.get("id") == held and root != main), "")


def held_here(loop, root):
    """Say whether the folder inside a project holds its own records, as the loop's home knows them."""
    try:
        return standing(loop.load()["projects"], main_root(root))[0] in (OURS, MOVED)
    except loop.NotSet:
        return False


def names_of(entry, root):
    """Return the paths a project without an origin is or was known by: its claim keeps the first."""
    return {name.rstrip("/") for name in (root, *entry.get("was", []))}


def with_link(projects, key, root, path, name):
    """Return the saved links with this project's one put in: under the clone's own path for the folder inside."""
    main = main_root(root)
    own = own_place(path, main)
    under = main if own else key
    if own and standing(projects, main)[0] == DOUBT:  # the person says it was moved: the next start takes it over
        old = twin(projects, main)
        return {**projects, old: {**projects[old], "mark": mark_of(path)}}
    more = {"id": id_of(path), "mark": mark_of(path)} if own else {}
    if not own and standing(projects, main)[0] == OURS:
        more["inside"] = id_of(os.path.join(main, FOLDER))  # another folder is taken now; the one inside stays known
    if own and (was := standing(projects, main)[1].get("was")):
        more["was"] = was
    kept = {one: entry for one, entry in projects.items()
            if entry.get("root") not in (root, main, *more.get("was", [])) or one == under and not own}
    return {**kept, under: {"specs": path, "name": name, "root": main if own else root, **more}}


def outside_projects(specs):
    """Return the records folder, or raise NotSet when it is the one inside a project."""
    if os.path.basename(specs) == FOLDER and os.path.lexists(os.path.join(os.path.dirname(specs), ".git")):
        raise files.NotSet(f"{specs} lies in a project")
    return specs


def stranger(path, root, projects):
    """Return why the folder inside is not this project's records, or ''; for any other folder ''."""
    main = main_root(root)
    if not own_place(path, main):
        return ""
    state = standing(projects, main)[0]
    if state == COPY:
        return (f"{path} holds the same notes as {twin(projects, main)}, which uses them; this project needs its own "
                "folder")
    if state == DOUBT:
        return (f"{path} holds the notes of {twin(projects, main)}, which is not there now: whether this project was "
                "moved or copied is for the person to say")
    if state == TAKEN:
        return f"{path} is there and the loop can't recognise it as its own, so nothing in it is read"
    return ""


def refused(path, root):
    """Return why a folder cannot hold this project's records, or ''."""
    main = main_root(root)
    if inside(path, main) or inside(path, root):
        return f"the specs repo {path} is " + REFUSED.format(root=root)
    holder = os.path.dirname(path)
    if os.path.basename(path) == FOLDER and os.path.lexists(os.path.join(holder, ".git")) and not same(holder, main):
        return (f"{path} is the records folder of another clone; this project's own is "
                f"{os.path.join(main, FOLDER)}, or name a folder outside every project")
    return ""
