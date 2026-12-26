"""The person's own agent settings, which can switch hooks and plugins off: no agent writes them, removes the folder
that holds them, or copies a file or a tree over them."""
import fnmatch
import os
import re

import gate_folders
from gate_base import WRITE_VALUES
from gate_once import once

FILES = (".claude/settings.json", ".claude/settings.local.json", ".claude.json")
CONFIG_FILES = ("settings.json", "settings.local.json", ".claude.json")  # below the folder CLAUDE_CONFIG_DIR names
REFUSAL = ("{name} is not changed by an agent ({how}): the person's own agent settings can switch hooks and plugins "
           "off; a person changes them. To only read it, use cat, jq or the Read tool.")
COPIES = re.compile(r"\b(?:copytree|unpack_archive)\s*\([^,]*,(?P<into>.*)|\bextractall\s*\((?P<all>.*)", re.S)
QUOTED = re.compile(r"""['"]([^'"\n]+)['"]""")  # a copy's destination is read from these, never the source
REMOVES = re.compile(r"rmtree|remove_tree|rm_r|\b(?:rename|move|replace|rm|rmdir)(?:Sync)?\s*\(|Deno\.remove")
RUNS = ("-exec", "-execdir", "-ok", "-okdir")
# A line that is one cp or mv of plain paths and nothing else: nothing on it can make a source that is not there yet,
# and each source is where python looks for it. So no host:, no ~+ or ~name, no absolute path (/proc, /dev, a Git Bash
# mount), no quote or glob; ln and rsync read a source that need not be a file here.
_PLAIN = r"(?:~(?:/[\w./-]*)?|(?![~/])[\w./-]+)"
ONE_COPY = re.compile(rf"[ \t]*(?:cp|mv)(?:[ \t]+{_PLAIN})+[ \t]*")
NAMES, PATHS = ("-name", "-iname"), ("-path", "-ipath", "-wholename", "-iwholename")


def files():
    """Return the paths of these files as they are named, the folder in front made real; asked once in a hook call,
    since a command may name thousands of paths."""
    return once(("settings files", os.environ.get("HOME"), os.environ.get("CLAUDE_CONFIG_DIR")), listed)


def listed():
    """Return files()' answer, looked up afresh."""
    named = [os.path.expanduser("~/" + name) for name in FILES]
    moved = os.environ.get("CLAUDE_CONFIG_DIR")
    named += [os.path.join(os.path.expanduser(moved), name) for name in CONFIG_FILES] if moved else []
    return [os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path)) for path in named]


def real_files(folded):
    """Return each of these files by its real path, folded; asked once for the files a hook call names."""
    named = tuple(files())
    return once(("real settings files", named), lambda: {folded(os.path.realpath(name)) for name in named})


def refusal(path, folded, how, here, known):
    """Return the refusal for a write to one of them from a repository the loop judges, else []."""
    if folded(path) in real_files(folded) and any(known(root) for root in here):
        return [REFUSAL.format(name=path, how=how)]
    return []


def written(paths, folder, how, start):
    """Return the refusal for a write to one of them from the session's own folder, wherever the line went by cd."""
    from gate_trust import folded
    held = real_files(folded)
    reached = [os.path.realpath(os.path.join(folder, os.path.expanduser(str(path)))) for path in paths]
    return next((said(path, how, folder, start) for path in reached if folded(path) in held), [])


def said(name, how, *folders, text=REFUSAL):
    """Return the refusal that names one of the files, where one of the folders is in a repository the loop judges."""
    from gate_gitrepo import known  # here: both import what imports this module
    from gate_trust import roots_of
    return [text.format(name=name, how=how)] if any(
        known(root) for folder in dict.fromkeys(folders) if folder for root in roots_of(folder)) else []


def below(folder, name):
    """Return a file's path from a folder that holds it, else ''."""
    from gate_trust import folded
    held = folded(folder).rstrip(os.sep) + os.sep
    return os.sep.join(name.split(os.sep)[held.count(os.sep):]) if folded(name).startswith(held) else ""


def lands(program, args, target, sources, name, may_appear=True):
    """Say whether a copy, link or move of one of the sources into a target folder would put something at a settings
    file. The command's own words are read once, however many sources there are. A source that is not there may hold
    anything where the line could still make it (may_appear); else the command fails on it and puts nothing."""
    rest = below(os.path.realpath(target), name)
    if not rest or not sources:
        return False
    flags = "".join(word[1:] for word in args if re.fullmatch(r"-[A-Za-z]+", word))
    alone = program != "rsync" and "T" in flags or "--no-target-directory" in args
    followed = "n" not in flags and "--no-dereference" not in args and not alone
    if program == "ln" and not followed and os.path.islink(target.rstrip("/" + os.sep)):
        return True
    held, deletes = os.path.isdir(target), program == "rsync" and any(word.startswith("--del") for word in args)
    first, _, more = rest.partition(os.sep)
    for source in sources:
        unknown = may_appear and not os.path.lexists(source)
        if alone or not held or os.path.basename(source) in (".", "..") \
                or program == "rsync" and source.endswith(("/", os.sep)):
            # what the source holds lands in the target itself
            if unknown or os.path.lexists(os.path.join(source, rest)) or deletes:
                return True
        elif first.casefold() == os.path.basename(source.rstrip("/" + os.sep)).casefold() and (
                not more or unknown or os.path.lexists(os.path.join(source, more))):
            return True
    return False


def targeted(args):
    """Return the folder a -t or --target-directory names, else None."""
    for at, word in enumerate(args):
        if word.startswith("--target-directory="):
            return word.partition("=")[2]
        if re.fullmatch(r"-[A-Za-z]*t|--target-directory", word) and at + 1 < len(args):
            return args[at + 1]
        if re.match(r"-t.", word):
            return word[2:]
    return None


def swept(args, start, name):
    """Say whether a find that deletes, or runs a program that does not only read, reaches a settings file from a start
    folder, or for a program a folder that holds it: every pattern fits it (with -o, any), and none after ! does."""
    from gate_trust import reads_only
    rest, runs = below(start, name), any(
        word in RUNS and not reads_only(os.path.basename(args[at + 1]), args[at + 2:])
        for at, word in enumerate(args[:-1]))
    kinds = [args[at + 1] for at, word in enumerate(args[:-1]) if word == "-type"]
    either = {"-o", "-or"} & set(args)
    if not rest or not runs and ("-delete" not in args or "-empty" in args and not either or "d" in kinds):
        return False
    wanted = [(word in NAMES, args[at + 1].lower(), at and args[at - 1] in ("!", "-not"))
              for at, word in enumerate(args[:-1]) if word in NAMES + PATHS]
    parts = rest.split(os.sep)
    for count in range(1 if runs else len(parts), len(parts) + 1):
        path = os.path.join(start, *parts[:count]).lower().replace(os.sep, "/")
        fits = [fnmatch.fnmatchcase(os.path.basename(path) if only else path, pattern if only or pattern.startswith("/")
                                    else "*" + pattern.lstrip(".~")) != bool(out) for only, pattern, out in wanted]
        if not fits or (any(fits) if either else all(fits)):
            return True
    return False


def starts(args):
    """Return the folders a find starts at: after -H, -L, -P, -D and -O, up to the first expression word; else "."."""
    at = 0
    while at < len(args) and re.fullmatch(r"-[HLP]|-D|-O\d*", args[at]):
        at += 2 if args[at] == "-D" else 1
    end = next((index for index in range(at, len(args)) if args[index][:1] in ("-", "!", "(")), len(args))
    return args[at:end] or ["."]


def folder_refusal(program, args, folder, start, line=""):
    """Return the refusal for a command that takes away or replaces the folder these files lie in, or lands a file or a
    copied tree on one of them; from a repository the loop judges, else []."""
    from gate_gitrepo import operands
    target = None
    if program == "find":
        given = starts(args)
    elif program == "rm":
        given = operands(args)
    else:
        given = operands(args, *({} if program == "rsync" else WRITE_VALUES[program if program != "mv" else "cp"]))
        target = targeted(args) if program != "rsync" else None
        given, target = (given, target) if target else (given[:-1], (given or [""])[-1])
    paths = [path for word in given for made in gate_folders.braces(word) for path in gate_folders.named(made, folder)]
    place = os.path.join(folder, os.path.expanduser(target)) if target else ""
    for name in files():
        gone = program in ("rm", "mv") and any(below(at, name) for path in paths
                                               for at in {os.path.realpath(path), os.path.normpath(path)})
        gone = gone or program == "find" and any(swept(args, os.path.realpath(path), name) for path in paths)
        if gone or place and lands(program, args, place, paths, name, not ONE_COPY.fullmatch(line)):
            return said(name, program, folder, start)
    return []


def code_refusal(text, literals, folder, how, start):
    """Return the refusal for an interpreter's code that writes one of them, or that removes or moves and names the very
    folder they lie in."""
    from gate_trust import folded
    copied = [found["into"] or found["all"] for found in COPIES.finditer(text)]
    if not REMOVES.search(text) and not copied:
        return written(literals, folder, how, start)
    into = literals if REMOVES.search(text) else [word for rest in copied for word in QUOTED.findall(rest)]
    home = os.path.realpath(os.path.expanduser("~"))
    held = {folded(os.path.dirname(name)): name for name in files() if os.path.dirname(name) != home}
    named = (folded(os.path.realpath(os.path.join(folder, os.path.expanduser(word)))) for word in into)
    return next((said(held[place], how, folder, start) for place in named if place in held), []) \
        or written(literals, folder, how, start)
