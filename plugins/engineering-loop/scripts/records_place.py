"""Where a project's records lie: `.engineering-loop/` in the project's main checkout, or a folder outside it.

The folder inside belongs to one clone, so its link is saved under that clone's own path and never under its origin:
a linked worktree uses its main checkout's, a second clone never the first one's."""
import os
import re

import loop_paths_files as files

FOLDER = ".engineering-loop"
LINE = f"/{FOLDER}/"  # the line in .git/info/exclude
REFUSED = (f"inside the project folder {{root}}: it must be outside the production repo, or be the folder {FOLDER} at "
           "its top")
CLAIM = ".production-key"  # as loop_paths_records.CLAIM: the mark of a project folder the loop made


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
    """Return the main checkout of a linked worktree, else the root itself. No git is started."""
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
    own = projects.get(main) or {}
    if own_place(os.path.realpath(os.path.expanduser(str(own.get("specs") or ""))), main):
        return own
    for entry in (projects.get(key), next((one for one in projects.values() if one.get("root") == root), None)):
        if entry and not another_clones(entry, main):
            return entry
    return {}


def with_link(projects, key, root, path, name):
    """Return the saved links with this project's one put in: under the clone's own path for the folder inside."""
    main = main_root(root)
    own = own_place(path, main)
    under = main if own else key
    kept = {one: entry for one, entry in projects.items()
            if entry.get("root") not in (root, main) or one == under and not own}
    return {**kept, under: {"specs": path, "name": name, "root": main if own else root}}


def ours(folder):
    """Say whether a folder is a records repository of the loop: its own .git folder, and a project folder in it that
    the loop claimed, or nothing in it yet."""
    if os.path.islink(folder) or not os.path.isdir(os.path.join(folder, ".git")):
        return False
    names = [name for name in os.listdir(folder) if name not in (".git", ".gitignore")]
    return not names or any(os.path.isfile(os.path.join(folder, name, CLAIM)) for name in names)


def default(root, home, tracked=False):
    """Return (folder, why it is not the one inside): why is '' (it is), 'home' or 'taken'. `tracked`: the project's
    own commits hold something of that name."""
    main = main_root(root)
    place = os.path.join(main, FOLDER)
    beside = os.path.join(os.path.dirname(main), os.path.basename(main) + "-specs")
    home, person = os.path.realpath(home), os.path.realpath(os.path.expanduser("~"))
    if same(main, person) or same(place, home) or inside(home, place):
        return beside, "home"
    if tracked or os.path.lexists(place) and not ours(place):
        return beside, "taken"
    return place, ""


def chosen(root, specs, loop, github=False):
    """Return (the records folder of a setup as a real path, why it is not the one inside: '', 'home', 'taken',
    'named' or 'github'). `loop`: the loop_paths module, whose git says what the project tracks."""
    main = main_root(root)
    if specs:
        return os.path.realpath(os.path.expanduser(specs)), "named"
    if github:  # a clone of a repository on GitHub lies beside the project
        return os.path.join(os.path.dirname(main), os.path.basename(main) + "-specs"), "github"
    tracked = os.path.lexists(os.path.join(main, FOLDER)) and bool(loop.git(main, "ls-files", "--", FOLDER))
    return default(root, loop.home(), tracked)


def unfit(folder):
    """Return why an existing folder cannot become the records repository, or ''."""
    if not os.path.lexists(folder) or os.path.isdir(os.path.join(folder, ".git")):
        return ""
    if os.path.isdir(folder) and not os.listdir(folder):
        return ""
    return (f"{folder} exists, is not {'empty' if os.path.isdir(folder) else 'a folder'} and is not a git repository: "
            "choose another with --specs, or move it away")


def outside_projects(specs):
    """Return the records folder, or raise NotSet when it is the one inside a project."""
    if os.path.basename(specs) == FOLDER and os.path.lexists(os.path.join(os.path.dirname(specs), ".git")):
        raise files.NotSet(f"{specs} lies in a project")
    return specs


def exclude_file(root):
    """Return the exclude file git reads for this project and its worktrees, in no commit."""
    return os.path.join(files.git_dirs(main_root(root), contained=False)[-1], "info", "exclude")


def keep_out(root):
    """Have git leave the folder inside out of this project's status and commits; return the file when it was
    written, else None."""
    path = exclude_file(root)
    try:
        with open(path, "rb") as handle:
            held = handle.read()
    except FileNotFoundError:
        held = b""
    if LINE.encode() in (line.strip() for line in held.splitlines()):
        return None
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "ab") as handle:
        handle.write((b"" if not held or held.endswith(b"\n") else b"\n") + LINE.encode() + b"\n")
    return path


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


def git_leaves_out(path, root):
    """Write the exclude line when these records lie inside the project."""
    if own_place(path, main_root(root)):
        keep_out(root)


def shown(path, root):
    """Return the records folder as a person reads it: `.engineering-loop/` in this project, else its full path."""
    return f"`{FOLDER}/`" if own_place(os.path.realpath(path), main_root(root)) else \
        "`" + re.sub(r"[`\x00-\x1f]", "?", path.replace("\\", "/")) + "`"
