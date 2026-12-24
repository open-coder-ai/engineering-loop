"""Show as text what git calls binary but is text, and name each real binary file with its size, for loop_git.py."""
import os
import re
import stat

from loop_md import git_failed, read, shown, stop

DIFF = ("diff", "--no-ext-diff", "--no-textconv", "--no-color", "--ignore-submodules=dirty", "--submodule=short",
        "--src-prefix=a/", "--dst-prefix=b/")
CONTROLS = bytes(set(range(32)) - {9, 10, 13}) + b"\x7f"  # the control characters text holds few of
MAX_SHOWN_BYTES = 32 * 1024 * 1024
PATHS_AT_ONCE = 20000  # characters of path names on one command line
SOURCE = tuple(f".{end}" for end in re.findall(r"\w+",
    "py pyi js jsx mjs cjs ts tsx mts cts java kt kts scala groovy go rs rb php pl pm lua r jl c h cc cpp cxx hpp m mm "
    "cs fs swift dart ex exs erl clj hs ml sh bash zsh fish ps1 psm1 bat cmd sql vue svelte astro html htm xhtml tf "
    "hcl gradle cmake mk proto graphql yml yaml"))  # a NUL byte does not make one of these a binary file


def reads_as_text(data):
    """Say whether bytes are UTF-8 with under one control character, NUL included, in a hundred characters."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return (len(data) - len(data.translate(None, CONTROLS))) * 100 < len(text)


def options(limit=MAX_SHOWN_BYTES):
    """Return git's -c words: names in other scripts as written, and no file over the limit diffed in memory."""
    return "-c", "core.quotepath=off", "-c", f"core.bigFileThreshold={limit}"


def side(repo, name, mode, sha, limit):
    """Return (size, the bytes up to the size limit) of one side of a change; (None, None) when it has none."""
    if mode == "000000":
        return None, None
    if sha.strip("0"):
        size = read(repo, "cat-file", "-s", sha).stdout.strip()
        if not size.isdigit():
            stop(f"git cannot read {shown(name)}")
        return int(size), read(repo, "cat-file", "blob", sha).stdout if int(size) <= limit else None
    full = os.path.join(repo, name)  # the work tree side: git gives no object name for it
    try:
        found = os.lstat(full)
        if stat.S_ISLNK(found.st_mode):
            data = os.fsencode(os.readlink(full))
            return len(data), data
        if not stat.S_ISREG(found.st_mode) or found.st_size > limit:
            return found.st_size, None
        with open(full, "rb") as handle:
            return found.st_size, handle.read(limit)
    except OSError as error:
        stop(f"cannot read {shown(name)}: {error.strerror}")


def printed_binary(repo, revisions, *flags, limit=MAX_SHOWN_BYTES):
    """Return (the paths of files git prints as binary though they are text, one line naming each other such file)."""
    done = read(repo, *options(limit), *DIFF, *flags, "--raw", "--numstat", "-z", "--no-abbrev", *revisions, "--")
    if done.returncode != 0:
        git_failed("git diff", done.stderr.decode("utf-8", "replace"))
    parts = iter(done.stdout.decode("utf-8", "surrogateescape").split("\0"))
    entries, hidden, named = {}, [], []
    for part in parts:
        if part.startswith(":"):
            old_mode, new_mode, old_sha, new_sha, status = part[1:].split(" ")
            old = next(parts)
            new = next(parts) if status[:1] in "RC" else old
            entries[new] = (old, old_mode, new_mode, old_sha, new_sha)
            continue
        if not part:
            continue
        added, removed, name = part.split("\t", 2)
        if not name:  # a rename: the two names follow
            next(parts)
            name = next(parts)
        if (added, removed) != ("-", "-"):
            continue
        old, old_mode, new_mode, old_sha, new_sha = entries[name]
        sides = [side(repo, old, old_mode, old_sha, limit), side(repo, name, new_mode, new_sha, limit)]
        sizes = " -> ".join("none" if size is None else f"{size} bytes" for size, _ in sides)
        label = name if old == name else f"{old} -> {name}"
        if any(size is not None and size > limit for size, _ in sides):
            named.append(shown(f"file too large to show, read it: {label} ({sizes})"))
        elif not name.lower().endswith(SOURCE) and any(data and b"\0" in data and not reads_as_text(data)
                                                       for _, data in sides):
            named.append(shown(f"binary file: {label} ({sizes})"))
        else:
            hidden += dict.fromkeys((old, name))
    return hidden, named


def as_text(repo, revisions, paths, *flags):
    """Return the diff of these paths as text, whatever an attribute or a setting says about them."""
    found, batch = [], []
    for place, path in enumerate(paths):
        batch.append(f":(literal){path}")
        if place + 1 < len(paths) and sum(map(len, batch)) < PATHS_AT_ONCE:
            continue
        done = read(repo, *options(), *DIFF, *flags, "--text", *revisions, "--", *batch)
        if done.returncode != 0:
            git_failed("git diff", done.stderr.decode("utf-8", "replace"))
        found.append(done.stdout.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n"))
        batch = []
    return "".join(found)


def numstat_rows(repo, commit):
    """Return a commit's numstat rows, or None when git cannot say.

    A file git calls binary though it is text is counted from its diff: git's numstat heeds no --text.
    """
    try:
        done = read(repo, "show", "--numstat", "--format=", commit)
    except SystemExit:
        return None
    if done.returncode:
        return None
    rows = done.stdout.decode("utf-8", "replace").splitlines()
    if not any(row.startswith("-\t-\t") for row in rows):
        return rows
    revisions = [f"{commit}^", commit]
    for path in printed_binary(repo, revisions, "--no-renames")[0]:
        body = as_text(repo, revisions, [path], "-U0", "--no-renames").partition("\n@@")[2].split("\n")[1:]
        added, removed = (sum(line.startswith(sign) for line in body) for sign in "+-")
        rows.append(f"{added}\t{removed}\t{path}")
    return rows


def one_line_names(diff):
    """Return a diff with each header line's unseen characters written out: one name, one line."""
    lines, header = diff.split("\n"), False
    for place, line in enumerate(lines):
        if line.startswith("diff --git "):
            header = True
        elif line.startswith("@@"):
            header = False
        if header:
            lines[place] = shown(line.rstrip("\t"))
    return "\n".join(lines)


def extra(repo, revisions):
    """Return what follows git's own diff: hidden text files as text, and each binary file with its size."""
    hidden, named = printed_binary(repo, revisions, "-M")
    parts = []
    if hidden:
        parts += ["Shown as text, though .gitattributes or a setting calls these binary:\n",
                  one_line_names(as_text(repo, revisions, hidden, "-M"))]
    parts += [line + "\n" for line in named]
    return "".join(parts)
