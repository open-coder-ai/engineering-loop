"""What a tree-wide write carries into records that lie inside the project: a patch, a copied folder, an archive."""
import os
import re
import tarfile
import zipfile

import gate_records_inside as records
import loop_paths
from gate_layout2_base import program_of
from records_place import FOLDER, inside, same

READ, MEMBERS = 8 << 20, 50000  # bytes of a patch, members of an archive; what is larger is not looked through
CARRIED = ("specs repo: {program} would write into {folder}/, the loop's own notes: {source} holds a file of that "
           "folder. Leave it out of what is {done}.")
COPIERS = {"cp": "copied", "rsync": "copied", "ditto": "copied"}
UNPACKERS = {"tar": "unpacked", "bsdtar": "unpacked", "gtar": "unpacked", "unzip": "unpacked"}
FED = re.compile(r"(?<!<)<\s*([^\s<>|;&()]+)")
NAMED = re.compile(rb"(?m)^(?:---|\+\+\+|diff --git|rename to|copy to) .*\.engineering-loop/")
MOVES = ("mv", "worktree", "submodule")


def patch_names(path):
    """Say whether a patch names a file of the records."""
    try:
        with open(path, "rb") as handle:
            return NAMED.search(handle.read(READ)) is not None
    except (OSError, ValueError):
        return False


def archive_names(path):
    """Say whether an archive has a member of the records folder at its top."""
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as held:
                listed = held.namelist()[:MEMBERS]
        else:
            with tarfile.open(path) as held:
                listed = [member.name for _, member in zip(range(MEMBERS), held)]
    except (OSError, ValueError, EOFError, tarfile.TarError, zipfile.BadZipFile):
        return False
    return any(os.path.normpath(name).replace("\\", "/").split("/")[0] == FOLDER for name in listed)


def folder_holds(path):
    """Say whether a copied folder is, or has at its top, a folder of the records' name."""
    return os.path.basename(path.rstrip("/\\")) == FOLDER or os.path.isdir(os.path.join(path, FOLDER))


def carried(tokens, folder, line=""):
    """Return the refusal, as a list, of a simple command that would carry files into the records of the project it
    runs in. `line`: the whole line, for what `<` feeds it."""
    program = program_of(tokens) if tokens else ""
    if program not in (*COPIERS, *UNPACKERS, "patch", "git"):
        return []
    here = os.path.realpath(folder)
    known = records.places()
    if not any(same(here, os.path.dirname(place)) or inside(here, os.path.dirname(place)) or records.below(place, here)
               for place in known):
        return []
    words = [word for word in tokens[1:] if not word.startswith("-")]
    paths = [os.path.join(here, os.path.expanduser(word)) for word in words if "\0" not in word]
    if program == "git" and "apply" not in words[:2] and "am" not in words[:2]:
        return []
    if program in ("git", "patch"):
        paths += [os.path.join(here, word) for word in FED.findall(line)]
        hit, done = [path for path in paths if os.path.isfile(path) and patch_names(path)], "patched"
    elif program in COPIERS:
        target = os.path.realpath(paths[-1]) if len(paths) > 1 else ""
        reached = target and any(same(target, os.path.dirname(place)) for place in known)
        hit, done = [path for path in paths[:-1] if reached and folder_holds(path)], COPIERS[program]
    else:
        hit, done = [path for path in paths if os.path.isfile(path) and archive_names(path)], UNPACKERS[program]
    return [records.said(CARRIED, program=program, source=os.path.basename(hit[0].rstrip("/")) or hit[0],
                         done=done)] if hit else []


def moved_in(word, args, target):
    """Return the refusal of a git command that would put a file, a worktree or a submodule into the records."""
    if word not in MOVES:
        return []
    root = loop_paths.production_root(target)
    place = next((one for one in records.places() if root and same(os.path.dirname(one), root)), None)
    plain = [token for token in args if not token.startswith("-")]
    hit = place and any(records.reaches(token, target, place) and not records.below(place, os.path.join(target, token))
                        for token in plain)
    return [records.said(records.ADDED, word=word)] if hit else []
