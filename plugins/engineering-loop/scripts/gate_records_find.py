"""The gate's rule for a find that changes what it finds, from above records that lie inside the project.

One that sweeps over the whole tree passes: what a small run believes lies in the loop's home. One that names the folder
is aimed at it."""
import fnmatch
import os

from gate_layout2_specs import reads_only
from gate_layout2_verify import find_roots
from gate_records_inside import below, places
from records_place import FOLDER, inside, same

AIMED = ("specs repo: this find is aimed at {folder}/, the loop's own notes, and changes what it finds; only the "
         "loop's scripts write there.")
ACTS = ("-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls")


def aimed(tokens):
    """Say whether a find names the records folder, other than to leave it out."""
    for index, token in enumerate(tokens[1:], 1):
        before = tokens[max(index - 2, 0):index]
        if token in (".*", "*", "./.*", "*/.*"):
            continue
        shown = FOLDER in token or before[-1:] in (["-name"], ["-iname"]) and token.startswith((".", "[")) \
            and fnmatch.fnmatch(FOLDER, token)
        left_out = before[-1:] in (["-path"], ["-name"], ["-ipath"], ["-iname"], ["-wholename"]) and (
            before[0] in ("!", "-not", "\\!") or tokens[index + 1:index + 2] == ["-prune"])
        if shown and not left_out:
            return True
    return False


def after_find(tokens, folder, specs):
    """Return (the refusals, the specs repos still to be judged) of a find that acts on a tree the records lie in."""
    if reads_only(tokens) or not any(token in ACTS for token in tokens[1:]):
        return [], specs
    roots = find_roots(tokens) or ["."]
    found, left = [], list(specs)
    for place in places(specs):
        above = [root for root in roots if below(place, os.path.join(folder, os.path.expanduser(root)))]
        within = [root for root in roots if root not in above and (
            inside(os.path.realpath(os.path.join(folder, root)), place)
            or same(os.path.realpath(os.path.join(folder, root)), place))]
        if within or not above:
            continue
        left.remove(place)
        found += [AIMED.format(folder=FOLDER)] if aimed(tokens) and not found else []
    return found, left
