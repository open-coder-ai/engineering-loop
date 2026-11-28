"""The files a folder-level write reaches (a copy into a folder, a removal of one), and the loop's own file names."""
import os
import re

PROTECTED = ("engineering-loop.md", ".production-key", "status.json", "status.md", "approval.json",
             "tests-lock.json", "item.json", "run-log.jsonl")
WALK_LIMIT = 5000
UNDER = r"(?:(?:.*/)?specs/(?:[^/]+/)*)?"  # where the loop writes: the repo root, or under a specs folder at any depth
LOOP_FILE = re.compile(
    rf"{UNDER}(?:\.?engineering-loop\.md|\.production-key|tests-lock\.json|run-summary\.md)$"
    rf"|{UNDER}\d+-[^/]+/(?:spec\.md|plan\.md|verify\.md|run-summary\.md|tests-lock\.json|claim|item\.json|\.run/.*)$"
    rf"|{UNDER}project/(?:approval\.json|status\.json|status\.md)$"
    rf"|{UNDER}\.run/(?:progress\.md|run-log\.jsonl|handoff/.*)$"
    r"|specs/\d+-[^/]+/.*", re.IGNORECASE)


def loop_file(name):
    """Say whether a repo path is one of the loop's own files, by case and with trailing dots and spaces dropped."""
    plain = "/".join(part.rstrip(" .") or part for part in name.replace("\\", "/").split("/"))
    return LOOP_FILE.fullmatch(plain) is not None


def protected_below(folder):
    """Return the paths under a folder whose names are the loop's own files; at most WALK_LIMIT entries are read."""
    found, seen = [], 0
    for top, folders, names in os.walk(folder):
        seen += len(folders) + len(names)
        found += [os.path.join(top, name) for name in names if name.rstrip(" .").casefold() in PROTECTED
                  or name.rstrip(" .").casefold().endswith(".state.json")]
        if seen > WALK_LIMIT:
            break
    return found


def reached(program, sources, destination, folder, targeted):
    """Return the paths a cp, mv, ln, install or rsync writes in a folder destination, and those a mv or rm takes away.

    A destination that is a folder (it exists, ends in a slash, or came from -t) gets dir/basename(source); a folder
    copied, moved or rsynced brings the loop's files it holds; rsync of source/ copies what is inside the source.
    """
    paths = []
    into = targeted or destination.endswith(("/", "\\")) or os.path.isdir(os.path.join(folder, destination))
    for source in sources:
        real = os.path.join(folder, os.path.expanduser(source))
        inside = program == "rsync" and source.endswith(("/", "\\"))
        target = destination if inside or not into else os.path.join(destination, os.path.basename(
            source.rstrip("/\\")))
        paths.append(target)
        if os.path.isdir(real) and not os.path.islink(real):
            paths += [os.path.join(target, os.path.relpath(path, real)) for path in protected_below(real)]
            if program == "mv":
                paths += protected_below(real)
    return paths


def removed(program, operands, folder, recursive):
    """Return the loop's files under each folder a recursive rm, or any mv, takes away."""
    if program == "rm" and not recursive:
        return []
    found = []
    for token in operands:
        real = os.path.join(folder, os.path.expanduser(token))
        if os.path.isdir(real) and not os.path.islink(real):
            found += protected_below(real)
    return found
