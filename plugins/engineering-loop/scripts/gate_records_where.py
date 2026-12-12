"""The loop gate's rules on where a path or a word lies: a protected file, the loop's home, a specs repo."""
import os
import re

import gate_folders
import gate_layout2
from gate_records_base import ACCEPT_RECORD, BASELINE, GIT_NAME, MARK, RECORDS, SEEN, SEEN_DIR, SPECS_NAMES, \
    plain, present


def named(word, home):
    """Say whether a word or a path may name a protected file or a folder of records, by its text alone."""
    parts = [plain(part) for part in re.split(r"[\\/]+", word.rstrip("\\/")) if part]
    name = parts[-1] if parts else ""
    return name in SPECS_NAMES or name == SEEN_DIR \
        or name.removesuffix(".lock") in (SEEN, BASELINE, ACCEPT_RECORD) \
        or name.endswith((*RECORDS, MARK, "-sessions")) \
        or name in ("project-run", plain(os.path.basename(home.rstrip("\\/")))) \
        or any(GIT_NAME.match(part) for part in parts)


def shaped(word, home):
    """Say whether a word is worth resolving: one that may name a protected file, or a glob that may match one."""
    return named(word, home) or gate_folders.GLOB.search(word) is not None


def left(words, read):
    """Return the words of the line that no program the gate reads by its own grammar takes as an operand: each
    word as often as the line holds it, less once for each time such a program is given it."""
    spare, kept = {}, []
    for word in read:
        spare[word] = spare.get(word, 0) + 1
    for word in words:
        if spare.get(word):
            spare[word] -= 1
        else:
            kept.append(word)
    return kept


def record_folder(path, home):
    """Say whether a resolved path is the loop's home, its project-run folder or a folder of session markers in
    it: a folder a remover takes the driver's records away with (a folder above the home is rm's and mv's own
    reading, not this one's)."""
    top = os.path.normcase(os.path.realpath(home))
    run = os.path.join(top, "project-run")
    path = os.path.normcase(path).rstrip(os.sep) or os.sep
    return path in (top, run) or os.path.dirname(path) == run and os.path.isdir(path)


def inside(path, home):
    """Say whether a resolved path is the loop's home or in it."""
    top = os.path.normcase(os.path.realpath(home))
    path = os.path.normcase(os.path.realpath(path))
    return path == top or path.startswith(top.rstrip(os.sep) + os.sep)


def in_specs(path, home, known):
    """Say whether a resolved path is in a specs repo kept in the loop's home: the home's own specs folder (where
    the setup skill puts one) or a specs repo the person's settings name, strictly inside the home and not the
    folder of the driver's records."""
    top = os.path.normcase(os.path.realpath(home))
    path = os.path.normcase(os.path.realpath(path))
    for specs in dict.fromkeys((os.path.join(top, "specs"), *(os.path.normcase(folder) for folder in known))):
        run = os.path.join(top, "project-run") + os.sep
        if specs.startswith(top + os.sep) and not (specs + os.sep).startswith(run) \
                and (path + os.sep).startswith(specs + os.sep):
            return True
    return False


def project_folder(path, known):
    """Say whether a resolved path is a project's folder in a specs repo the settings name (<specs>/<name>/project
    with approval.json or status.json in it), one of those two files, or a folder of that repo above them."""
    path = os.path.normcase(path)
    for specs in (os.path.normcase(folder) for folder in known):
        if not (path + os.sep).startswith(specs + os.sep):
            continue
        try:
            names = os.listdir(specs)
        except OSError:
            names = []
        for name in names:
            files = [os.path.join(specs, name, "project", last) for last in SPECS_NAMES]
            files += gate_layout2.project_files(os.path.join(specs, name))  # layout 2: [split]/approval, status
            for file in files:
                if present(file) and (file + os.sep).startswith(path + os.sep):
                    return True
    return False
