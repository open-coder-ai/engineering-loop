"""Gate layout 2: the verify checkouts the driver keeps, and what unpacks or removes them (H5b split)."""
import os
import re

import gate_option_words
import loop_paths
from gate_base_clock import check_clock

from gate_layout2_base import inside, program_of

from gate_layout2_specs import GIT_FOLDER, reads_only


VERIFY_MARKER = ".git/engineering-loop-verify-checkout"  # what verify_checkout.py prepare writes in a checkout
VERIFY_INTO = ("verify checkout: {word} is, or holds, a git repository, and {program} would put it in {place}, where "
               "the driver keeps the verify checkouts it made; the driver's git runs there as the person, with the "
               "config that repository carries, so no session copies, moves or unpacks one in ({how}). "
               "`verify_checkout.py prepare` makes a checkout.")
VERIFY_EXTRACT = ("verify checkout: {program} unpacks into {place}, where the driver keeps the verify checkouts it "
                  "made, and what it unpacks may hold a git repository whose config the driver's git would run as "
                  "the person; no session unpacks there ({how}).")
VERIFY_REMOVE = ("verify checkout: {word} is a verify checkout the driver made (or a folder that holds them) and "
                 "{program} would remove or move it, so a copy could take its place; `verify_checkout.py clean` "
                 "removes one ({how}).")
COPIERS = frozenset({"cp", "mv", "rsync", "install", "scp"})
UNPACKERS = frozenset({"tar", "bsdtar", "gtar", "unzip", "pax", "cpio", "7z", "7za", "7zr"})
UNPACK_FLAG = re.compile(r"^-[A-Za-z]*x[A-Za-z]*$|^--(?:extract|get)$")
TARGET_FLAGS = ("-C", "--directory", "-d", "-D", "-o")  # where an unpacker writes: tar -C, unzip -d, cpio -D, 7z -o
REMOVERS = frozenset({"rm", "unlink", "rmdir", "mv", "shred"})
TREE_LIMIT = 5000  # folders looked through for a .git in a source; a bigger tree counts as holding one


def verify_places(specs):
    """Return the resolved `.run/verify` folders of the specs repos, where the driver makes its checkouts by default."""
    return [os.path.realpath(os.path.join(top, ".run", "verify")) for top in specs]


def recorded_checkouts(specs):
    """Return the resolved verify checkouts the loop home's record lists, and any folder under a specs repo's
    `.run/verify` that carries the marker `verify_checkout.py prepare` writes."""
    found = set(loop_paths.driver_checkouts())
    for place in verify_places(specs):
        try:
            names = os.listdir(place)
        except OSError:
            continue
        found |= {os.path.realpath(os.path.join(place, name)) for name in names
                  if os.path.isfile(os.path.join(place, name, *VERIFY_MARKER.split("/")))}
    return found


def holds_repo(path):
    """Say whether a resolved path is a .git folder, or a folder with a .git entry at or below it (a tree too big to
    look through counts as holding one)."""
    if GIT_FOLDER.match(os.path.basename(path.rstrip(os.sep)).rstrip(" .")):
        return True
    seen = 0
    for _, names, files in os.walk(path):
        check_clock()  # a tree too big for the hook's time is a failed judging, never one with no repository
        if any(GIT_FOLDER.match(name.rstrip(" .")) for name in [*names, *files]):
            return True
        seen += 1
        if seen > TREE_LIMIT:
            return True
    return False


def unpacks(program, args):
    """Say whether a simple command of an unpacking program unpacks (rather than lists, tests or makes an archive)."""
    if program in ("unzip",):
        return not any(re.match(r"^-[A-Za-z]*[lptvz]", word) for word in args if word.startswith("-"))
    if program in ("7z", "7za", "7zr"):
        return args[:1] in (["x"], ["e"])
    if program == "cpio":
        return any(re.match(r"^-[A-Za-z]*i|^--extract$", word) for word in args)
    if program == "pax":
        return any(re.match(r"^-[A-Za-z]*r", word) for word in args)
    return any(UNPACK_FLAG.match(word) for word in args) or bool(args and re.match(r"^[A-Za-z]*x[A-Za-z]*$", args[0]))


def unpack_target(args, program=""):
    """Return the folder an unpacker is told to write in (-C, --directory, -d, -D, -o), or None for the current one.

    Read as the program reads it, so `unzip -od dir`, `unzip -qd dir`, `tar -xvC dir`, `tar xvCf dir a.tar` and
    `tar -x --direc=dir` name their folder; an unknown program is read by the plain forms below."""
    if program in gate_option_words.TAR_PROGRAMS:
        old = gate_option_words.tar_old_style_value(args, "C")
        return old or gate_option_words.value_of(args, "C", "directory", gate_option_words.TAR_VALUED, 3)
    if program == "unzip":
        return gate_option_words.value_of(args, "d", None, "P")
    if program == "cpio":
        return gate_option_words.value_of(args, "D", "directory", "IOEFHR", 3)
    for index, word in enumerate(args):
        if word in TARGET_FLAGS[:4] and index + 1 < len(args):
            return args[index + 1]
        if word.startswith("--directory="):
            return word.split("=", 1)[1]
        if word.startswith(("-C", "-d", "-D", "-o")) and not word.startswith("--") and len(word) > 2:
            return word[2:]
    return None


def find_reaches_git(tokens, folder, specs):
    """Return the root of a find that acts (not only reads) when it is, holds or sits in a specs repo's .git folder."""
    if program_of(tokens) != "find" or reads_only(tokens):
        return ""
    for root in find_roots(tokens) or ["."]:
        place = os.path.realpath(os.path.join(folder, os.path.expanduser(root)))
        if any(inside(place, os.path.join(top, ".git")) or inside(os.path.join(top, ".git"), place) for top in specs):
            return root
    return ""


def find_roots(tokens):
    """Return the folders a find command searches: its words before the first option, test or parenthesis."""
    roots = []
    for token in tokens[1:]:
        if token.startswith("-") or token in ("(", "!", ")", ","):
            break
        roots.append(token)
    return roots
