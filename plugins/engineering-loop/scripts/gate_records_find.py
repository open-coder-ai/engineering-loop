"""The gate's rule for a find that changes what it finds, from above records that lie inside the project.

One that sweeps over the whole tree passes: what a small run believes lies in the loop's home. One that names the folder
is aimed at it."""
import fnmatch
import os
import re

from gate_layout2_specs import reads_only
from gate_layout2_verify import find_roots
from gate_records_inside import below, places
from records_place import FOLDER, inside, same

AIMED = ("specs repo: this find is aimed at {folder}/, the loop's own notes, and changes what it finds; only the "
         "loop's scripts write there.")
SAYS = re.compile(r"^\.\[?[a-z]|^\[|[a-z-]{3}")
PATTERNS = ("-path", "-name", "-ipath", "-iname", "-wholename", "-iwholename")
ACTS = ("-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls")


def spells(word):
    """Say whether a path or a pattern has a part that is the folder's name, or matches it and says enough of it: a
    leading dot with a letter, or three letters. `*` and `.*` sweep."""
    return any(fnmatch.fnmatch(FOLDER, part) and SAYS.search(part) for part in re.split(r"[/\\]", word))


ANY_CASE = ("-iname", "-ipath", "-iwholename")


def aimed(tokens):
    """Say whether a find names the records folder, other than to leave it out."""
    for index, token in enumerate(tokens[1:], 1):
        before = tokens[max(index - 2, 0):index]
        token = token.lower() if before[-1:] and before[-1] in ANY_CASE else token
        left_out = before[-1:] and before[-1] in PATTERNS and (
            before[0] in ("!", "-not", "\\!") or tokens[index + 1:index + 2] == ["-prune"])
        if (FOLDER in token or not token.startswith("-") and spells(token)) and not left_out:
            return True
    return False


def after_find(tokens, folder, specs):
    """Return (the refusals, the specs repos still to be judged) of a find that acts on a tree the records lie in."""
    if reads_only(tokens) or not any(token in ACTS for token in tokens[1:]):
        return [], specs
    roots = find_roots(tokens) or ["."]
    found, left = [], list(specs)
    if any(re.search(r"[*?[]", root) and spells(root) for root in roots) and any(
            below(place, folder) for place in places(specs)):
        return [AIMED.format(folder=FOLDER)], specs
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
