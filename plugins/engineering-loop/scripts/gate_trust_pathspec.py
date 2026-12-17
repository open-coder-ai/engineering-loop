"""Where a git command's pathspecs land, magic forms and --pathspec-from-file included (for gate_trust)."""
import os
import re

SHORT_MAGIC = re.compile(r"^:([!^/]*)(?::)?")
LONG_MAGIC = re.compile(r"^:\(([^)]*)\)")


def one_spec(spec, where, top):
    """Return the real path one pathspec selects from, "exclude" for one that only removes, or None for one that
    cannot be placed (a path with a glob is cut to its folder, a top-relative one starts at the repo top)."""
    base, rest = where, spec
    if spec.startswith(":"):
        found = LONG_MAGIC.match(spec)
        if found:
            magic, rest = found.group(1).split(","), spec[found.end():]
        else:
            found = SHORT_MAGIC.match(spec)
            magic, rest = list(found.group(1)), spec[found.end():]
        if "exclude" in magic or "!" in magic or "^" in magic:
            return "exclude"
        if "top" in magic or "/" in magic:
            base = top
    cut = re.search(r"[*?\[]", rest)
    rest = os.path.dirname(rest[:cut.start()]) or "." if cut else rest
    return os.path.realpath(os.path.join(base, rest))


def spec_words(args, where):
    """Return the pathspec words of a git command's args: those after -- or the non-option ones, and those a
    --pathspec-from-file names (None when that file cannot be read here: stdin, a NUL list, a quoted line)."""
    words, nul, source = [], False, None
    for at, token in enumerate(args):
        if token == "--pathspec-file-nul":
            nul = True
        elif token.startswith("--pathspec-from-file"):
            source = token.partition("=")[2] or (args[at + 1] if at + 1 < len(args) else "")
    after = args[args.index("--") + 1:] if "--" in args else None
    if after is not None:
        words = after
    else:
        skip = {at + 1 for at, token in enumerate(args) if token == "--pathspec-from-file"}
        words = [token for at, token in enumerate(args) if not token.startswith("-") and at not in skip]
    if source is None:
        return words
    try:
        with open(os.path.join(where, source), encoding="utf-8") as handle:
            lines = handle.read().split("\0" if nul else "\n")
    except (OSError, UnicodeDecodeError):
        return None
    if source == "-" or any(line.startswith('"') for line in lines):
        return None
    return words + [line.rstrip("\r") for line in lines if line.strip()]


def landings(args, where, top):
    """Return the real paths a git command's pathspecs select from, the repo top for one that selects all (only
    excludes, or no path), or None when they cannot be read (so the caller refuses)."""
    words = spec_words(args, where)
    if words is None:
        return None
    paths = [one_spec(word, where, top) for word in words]
    chosen = [path for path in paths if path not in ("exclude", None)]
    return chosen or [top]
