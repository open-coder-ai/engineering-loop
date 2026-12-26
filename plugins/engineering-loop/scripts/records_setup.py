"""Which folder a setup takes for a project's records, how it is made, and how git leaves the one inside out."""
import contextlib
import os
import shutil
import tempfile

import interpreter
import loop_paths_files as files
from loop_paths_say import own_command
from records_place import (
    COPY, DOUBT, FOLDER, TAKEN, held_here, id_of, inside, main_root, own_place, refused, same, standing, stranger,
    write_id,
)

SEVERAL = (f"This project's notes lie in `{FOLDER}/`, and this step is for notes in a folder beside the project, where "
           "a project of several features keeps them: nothing was started. To give this project that folder, once no "
           "run is open (the notes in the project stay where they are): {command}")
GONE = ("this project's notes lay in {specs}, which is not there now, and the loop's home holds no copy of them: "
        "nothing was started. `onboard.py status` says how to set the project up again")
LINE = f"/{FOLDER}/"  # the line in .git/info/exclude


def default(root, home, projects, tracked=False, shown=False):
    """Return (folder, why it is not the one inside): why is '' (it is), 'home', 'taken', 'copy' or 'shown'. `tracked`:
    the project's own commits hold something of that name; `shown`: its .gitignore has git see the folder anyway."""
    main = main_root(root)
    place = os.path.join(main, FOLDER)
    beside = os.path.join(os.path.dirname(main), os.path.basename(main) + "-specs")
    home, person = os.path.realpath(home), os.path.realpath(os.path.expanduser("~"))
    if same(main, person) or same(place, home) or inside(home, place):
        return beside, "home"
    state = standing(projects, main)[0]
    if tracked or state in (TAKEN, COPY, DOUBT):
        return beside, "copy" if state != TAKEN and not tracked else "taken"
    return (beside, "shown") if shown else (place, "")


def for_several(paths):
    """Return the paths a project of several features is to write to; NotSet, with the command that gives it a folder of
    its own, when the records lie in the project, whether the folder is there now or not."""
    main = main_root(paths.get("production"))
    if paths.get("folder_mode") or not own_place(paths["specs"], main):
        return paths
    beside = interpreter.path_word(main.replace("\\", "/") + "-specs")
    raise files.NotSet(SEVERAL.format(command=own_command("set --init --specs", beside)))


def there(paths, loop):
    """Refuse (NotSet) a full run whose records folder inside the project is gone and could not be put back: a step
    would make one that the loop's home does not know."""
    main = main_root(paths.get("production"))
    if not paths.get("folder_mode") and own_place(paths["specs"], main) and not held_here(loop, main):
        raise files.NotSet(GONE.format(specs=paths["specs"]))


def chosen(root, specs, loop, github=False):
    """Return (the records folder of a setup as a real path, why it is not the one inside: as `default` says, or 'named'
    or 'github'). `loop`: the loop_paths module, whose git says what the project tracks and shows."""
    main = main_root(root)
    if specs:
        return os.path.realpath(os.path.expanduser(specs)), "named"
    if github:  # a clone of a repository on GitHub lies beside the project
        return os.path.join(os.path.dirname(main), os.path.basename(main) + "-specs"), "github"
    in_git = os.path.lexists(os.path.join(main, ".git"))
    return default(root, loop.home(), loop.load()["projects"], in_git and tracked(loop, main),
                   in_git and not left_out(loop, main))


def tracked(loop, main):
    """Say whether the project's own git holds something of that name, on the disk or not (a sparse checkout)."""
    return bool(loop.git(main, "ls-files", "--", f":(icase){FOLDER}"))


def left_out(loop, main):
    """Say whether git leaves the folder out, asked of git itself: a .gitignore of the project counts more than the
    exclude line. Before the folder is made, a small repository in the temporary folder with the same two files is
    asked; only the files at the top speak of a folder there."""
    if os.path.isdir(os.path.join(main, FOLDER)) and has_line(exclude_file(main)):
        return loop.run_git(main, "check-ignore", "-q", "--no-index", "--", FOLDER)[0] == 0
    with tempfile.TemporaryDirectory() as folder:
        folder = os.path.realpath(folder)
        os.mkdir(os.path.join(folder, FOLDER))
        if loop.run_git(folder, "init", "-q")[0] != 0:
            return False
        rules = os.path.join(main, ".gitignore")
        if os.path.isfile(rules):
            shutil.copyfile(rules, os.path.join(folder, ".gitignore"))
        with contextlib.suppress(FileNotFoundError):
            os.makedirs(os.path.dirname(exclude_file(folder)), exist_ok=True)
            shutil.copyfile(exclude_file(main), exclude_file(folder))
        keep_out(folder)
        return loop.run_git(folder, "check-ignore", "-q", "--no-index", "--", FOLDER)[0] == 0


def old_notes(root, loop):
    """Return the words on notes of an earlier setup in the project that this machine's loop home does not know (a lost
    home, a new machine), with the one command that keeps them; else ''."""
    main = main_root(root)
    place = os.path.join(main, FOLDER)
    try:
        projects = loop.load()["projects"]
    except loop.NotSet:
        return ""
    if standing(projects, main)[0] != TAKEN or not id_of(place):
        return ""
    beside = main + "-specs"
    if os.path.lexists(beside):
        beside = main + "-old-notes"
    words = [interpreter.path_word(one.replace("\\", "/")) for one in (place, beside)]
    return (f"Notes of an earlier setup lie in {place}; this machine does not know them, so they are not read. If they "
            f"are yours and you want to go on with them, run: mv {words[0]} {words[1]} && "
            + own_command("set --specs", words[1]))


def unfit(folder):
    """Return why an existing folder cannot become the records repository, or ''."""
    if not os.path.lexists(folder) or os.path.isdir(os.path.join(folder, ".git")):
        return ""
    if os.path.isdir(folder) and not os.listdir(folder):
        return ""
    return (f"{folder} exists, is not {'empty' if os.path.isdir(folder) else 'a folder'} and is not a git repository: "
            "choose another with --specs, or move it away")


def exclude_file(root):
    """Return the exclude file git reads for this project and its worktrees, in no commit."""
    return os.path.join(files.git_dirs(main_root(root), contained=False)[-1], "info", "exclude")


def has_line(path):
    """Say whether an exclude file holds the folder's line."""
    try:
        with open(path, "rb") as handle:
            return LINE.encode() in (line.strip() for line in handle.read().splitlines())
    except OSError:
        return False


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


def new_repository(loop, path, own, ident=None):
    """Make a records folder a git repository, with an id when it is the one inside; return why not, or ''."""
    os.makedirs(path, exist_ok=True)
    code, _, error = loop.run_git(path, "init", "-q")
    loop.ANCHORS.pop(os.path.realpath(path), None)  # this step made the config: take its hash anew
    if code != 0:
        return f"git init in {path} failed: {error}"
    if own:
        write_id(path, ident)
    return ""


def left_behind(path, root):
    """Return why another folder cannot be taken now: small runs are open whose notes would stay behind; else ''."""
    import lean_lost_place  # here: it loads the runs' own modules
    return lean_lost_place.left_behind(root, path)


def made_ready(loop, path, root, init):
    """Check a records folder that is to be saved and, with `init`, make it a repository when it is none; return why
    that cannot be, or ''."""
    try:
        projects = loop.read_links(loop.home())["projects"]
    except loop.Unreadable:
        projects = {}
    main = main_root(root)
    answered = own_place(path, main) and standing(projects, main)[0] == DOUBT  # the person says: it was moved here
    if why := refused(path, root) or ("" if answered else stranger(path, root, projects)) or left_behind(path, root):
        old = old_notes(root, loop) if own_place(path, main) else ""
        return f"{why}. {old}" if old else why
    if init and not os.path.isdir(os.path.join(path, ".git")):
        return new_repository(loop, path, own_place(path, main_root(root)))
    return ""


def git_leaves_out(path, root):
    """Write the exclude line when these records lie inside the project."""
    if own_place(path, main_root(root)):
        keep_out(root)
