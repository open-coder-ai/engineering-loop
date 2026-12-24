"""Say where a specs repo's git files are read: the file-type checks and the folder anchor."""
import hashlib
import os
import stat
import unicodedata


class NotSet(Exception):
    """No specs repo has been named for this production repo."""


class Moved(NotSet):
    """Another command changed or held a git file, and nothing this one did was applied: it may be run again."""


def answered(attempt):
    """Return attempt()'s (exit code, what git said); a command that applied nothing (Moved) answers 128 and why."""
    try:
        return attempt()
    except Moved as error:
        return 128, str(error)


class NoSpecs(NotSet):
    """No specs repo is named for this production repo."""


class Unreadable(NotSet, ValueError):
    """The person's saved links (repos.json) cannot be read, or are not the shape the loop writes."""

OUTSIDE = ("specs repo: the git folder of {top} is {where}, outside the specs repo, so no git runs in it. To restore: "
           "put the repository's own .git folder back in {top} (a person repairs it), then run the step again.")

SPECIAL = ("specs repo: {path}, part of the git folder of {top}, is {what}; the git folder must be a folder and its "
           "config files regular files inside the repository (never a link, a pipe, a socket or a device), so no git "
           "runs in it. To restore: look at it (`ls -la {path}`), put back what git itself wrote there (a person "
           "repairs it), then run the step again. Nothing is removed for you.")

# open for reading without blocking on a pipe and without following a link (the two flags do not exist on Windows)
READ_FLAGS = os.O_RDONLY | (0 if os.name == "nt" else os.O_NONBLOCK | os.O_NOFOLLOW)

READ_LIMIT = 1 << 20  # a config file or a gitfile


def _kind(mode):
    """Return a few words naming the file type of a stat mode."""
    for test, name in ((stat.S_ISLNK, "a symbolic link"), (stat.S_ISFIFO, "a named pipe"), (stat.S_ISSOCK, "a socket"),
                       (stat.S_ISBLK, "a block device"), (stat.S_ISCHR, "a character device"),
                       (stat.S_ISDIR, "a folder"), (stat.S_ISREG, "a regular file")):
        if test(mode):
            return name
    return "a special file"


def regular_bytes(path, top):
    """Return the contents of a regular file inside a repository (at most READ_LIMIT bytes), None when it is missing.

    The file is checked with lstat and opened with O_NOFOLLOW and O_NONBLOCK, then checked again on the open handle, so
    a link, a named pipe, a socket or a device (which git would read live, or hang on) is refused (NotSet) naming the
    path, and a pipe swapped in after the check can never block the loop."""
    try:
        info = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as error:
        raise NotSet(SPECIAL.format(path=path, top=top, what=f"unreadable ({error.strerror})")) from error
    if not stat.S_ISREG(info.st_mode):
        raise NotSet(SPECIAL.format(path=path, top=top, what=_kind(info.st_mode)))
    try:
        descriptor = os.open(path, READ_FLAGS)
    except OSError as error:
        what = f"changed while it was read ({error.strerror})"
        raise NotSet(SPECIAL.format(path=path, top=top, what=what)) from error
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode):
            what = f"{_kind(opened.st_mode)} (swapped in after the check)"
            raise NotSet(SPECIAL.format(path=path, top=top, what=what))
        data = os.read(descriptor, READ_LIMIT + 1)
        while 0 < len(data) <= READ_LIMIT:
            more = os.read(descriptor, READ_LIMIT + 1 - len(data))
            if not more:
                break
            data += more
    except OSError as error:
        raise NotSet(SPECIAL.format(path=path, top=top, what=f"unreadable ({error.strerror})")) from error
    finally:
        os.close(descriptor)
    if len(data) > READ_LIMIT:
        raise NotSet(SPECIAL.format(path=path, top=top, what=f"larger than {READ_LIMIT} bytes"))
    return data


def must_be_folder(path, top):
    """Refuse (NotSet) a path that exists and is not a folder (lstat: a link to one is refused too); missing is fine."""
    try:
        info = os.lstat(path)
    except OSError:
        return
    if not stat.S_ISDIR(info.st_mode):
        raise NotSet(SPECIAL.format(path=path, top=top, what=_kind(info.st_mode)))


def plain_path(data, prefix, path, top):
    """Return the one path a gitfile (prefix `gitdir: `) or a `commondir` file names, read as git reads the whole file.

    Only `<prefix><path>` with at most one newline after it, valid UTF-8, no control character and no space (an NBSP
    included) at either end of the path is accepted; any other form, where git and this reader could take different
    paths, is refused (NotSet), never normalised."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = None
    named = text[len(prefix):] if text is not None and text.startswith(prefix) else None
    if named is not None and named.endswith("\r\n"):  # a Windows editor's line end: git reads the path without it
        named = named[:-2]
    elif named is not None and named.endswith("\n"):
        named = named[:-1]
    if (named is None or not named or named != named.strip()
            or any(unicodedata.category(char) == "Cc" for char in named)):
        raise NotSet(SPECIAL.format(path=path, top=top, what="not a single plain line naming a folder (no extra line, "
                                    "blank at either end, control character or byte git and the loop could read "
                                    "differently)"))
    return named


def within(place, top, windows=None):
    """Say whether a resolved path is the specs repo or below it. On Windows the repo's own spelling may be an 8.3 short
    name while the path is resolved, so the repo is resolved too and case is ignored; elsewhere nothing changes."""
    if os.name == "nt" if windows is None else windows:
        top = os.path.realpath(top)
    place, top = os.path.normcase(place), os.path.normcase(top)
    below = top if top.endswith((os.sep, "/")) else top + os.sep  # a drive or filesystem root already ends in one
    return place == top or place.startswith(below)


def git_dirs(top, contained=True):
    """Return the real git folders of a specs repo: its .git (a folder, or a `gitdir:` file followed to its target) and
    that folder's `commondir`; NotSet when one of them is outside the specs repo (unless `contained` is off: a user's
    own linked worktree or `--separate-git-dir` checkout keeps its git folder elsewhere), or is not what git needs: a
    .git that
    is a link, a pipe or another special file, a gitfile or commondir that is not a regular file, a target that is not
    a folder."""
    dot, found = os.path.join(top, ".git"), []
    where = os.path.realpath(dot)
    try:
        try:
            info = os.lstat(dot)
        except OSError:
            info = None
        if info is not None and stat.S_ISREG(info.st_mode):
            raw = regular_bytes(dot, top) or b""
            if not raw.startswith(b"gitdir:"):
                raise NotSet(OUTSIDE.format(top=top, where="a file that names no git folder"))
            where = os.path.realpath(os.path.join(top, plain_path(raw, "gitdir: ", dot, top)))
        found.append(where)
        common = os.path.join(where, "commondir")
        data = regular_bytes(common, top)
        if data is not None:
            found.append(os.path.realpath(os.path.join(where, plain_path(data, "", common, top))))
    except OSError as error:
        raise NotSet(OUTSIDE.format(top=top, where=f"unreadable ({error})")) from error
    for place in found:
        if contained and not within(place, top):
            raise NotSet(OUTSIDE.format(top=top, where=place))
    if info is not None and not stat.S_ISDIR(info.st_mode) and not stat.S_ISREG(info.st_mode):
        raise NotSet(SPECIAL.format(path=dot, top=top, what=_kind(info.st_mode)))
    for place in found:
        must_be_folder(place, top)
    return list(dict.fromkeys(found))


def anchor_of(specs, settings=True):
    """Return a hash of a specs repo's config files and its whole hooks tree (in its git folders, a gitfile's target
    and commondir included): names, types, modes and contents. Without `settings` the config files are left out."""
    digest = hashlib.sha256()

    def feed(label, path):
        """Add one entry (its name, type, mode and contents, or the target of a link) to the hash."""
        try:
            info = os.lstat(path)
        except OSError:
            digest.update(f"{label}\0missing\0".encode("utf-8", "surrogateescape"))
            return
        digest.update(f"{label}\0{stat.S_IFMT(info.st_mode)}\0{stat.S_IMODE(info.st_mode)}\0".encode(
            "utf-8", "surrogateescape"))
        if stat.S_ISLNK(info.st_mode):
            digest.update(os.readlink(path).encode("utf-8", "surrogateescape"))
        elif stat.S_ISREG(info.st_mode):
            try:
                digest.update(regular_bytes(path, specs) or b"")
            except NotSet:
                digest.update(b"special")  # swapped for a pipe or a link while it was read
    feed(".git", os.path.join(specs, ".git"))
    for base in git_dirs(specs):
        if settings:
            feed(f"{base}/config", os.path.join(base, "config"))
            feed(f"{base}/config.worktree", os.path.join(base, "config.worktree"))
        feed(f"{base}/objects/info/alternates", os.path.join(base, "objects", "info", "alternates"))
        hooks = os.path.join(base, "hooks")
        feed(f"{base}/hooks", hooks)
        for folder, names, files in os.walk(hooks):
            names.sort()
            for name in sorted([*names, *files]):
                feed(os.path.relpath(os.path.join(folder, name), hooks), os.path.join(folder, name))
    return digest.hexdigest()


def account_files_regular(top):
    """Refuse (NotSet) an account git config file (~/.gitconfig, the XDG one) that is a pipe, socket or device: git
    would read live content from it. A link to a regular file (dotfiles managers make them) is fine."""
    home_dir = os.environ.get("HOME") or os.path.expanduser("~")
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home_dir, ".config")
    for path in (os.path.join(home_dir, ".gitconfig"), os.path.join(xdg, "git", "config")):
        try:
            info = os.stat(path)
        except OSError:
            continue
        if not stat.S_ISREG(info.st_mode):
            raise NotSet(SPECIAL.format(path=path, top=top, what=_kind(info.st_mode)))


def check_git_file_types(top):
    """Refuse (NotSet) a git folder whose HEAD, index, packed-refs or shallow file, or a file of its objects/info, is a
    link, a pipe or another special file, before any git runs on the repository (git would wait on a pipe)."""
    for base in git_dirs(top):
        for name in ("HEAD", "index", "packed-refs", "shallow"):
            path = os.path.join(base, name)
            try:
                info = os.lstat(path)
            except OSError:
                continue
            if not stat.S_ISREG(info.st_mode):
                raise NotSet(SPECIAL.format(path=path, top=top, what=_kind(info.st_mode)))
        info_folder = os.path.join(base, "objects", "info")
        try:
            names = os.listdir(info_folder)
        except OSError:
            continue
        for name in names:
            path = os.path.join(info_folder, name)
            try:
                kind = os.lstat(path).st_mode
            except FileNotFoundError:  # gone since the listing: nothing there to refuse
                continue
            if not (stat.S_ISREG(kind) or stat.S_ISDIR(kind)):
                raise NotSet(SPECIAL.format(path=path, top=top, what=_kind(kind)))
