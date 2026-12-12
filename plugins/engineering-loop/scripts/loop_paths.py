"""Say where a production repo's specs live: the specs repo the person chose, outside the production repo."""
import argparse
import atexit
import contextlib
import datetime
try:
    import fcntl
except ImportError:  # Windows: no cross-process lock; the snapshot's own checks still refuse a lost update
    fcntl = None
import json
import os
import hashlib
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time
import unicodedata
import uuid

import folder_context
import loop_md
from loop_md import console_replace, stop, write_atomic

ENV_HOME = "ENGINEERING_LOOP_HOME"
TIME_FORM = "%Y-%m-%dT%H:%M:%SZ"
ENV_SPECS = "ENGINEERING_LOOP_SPECS"
SETTINGS = "engineering-loop.md"
SPEC_FOLDER = re.compile(r"^(\d+)-")
SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*\Z")
OWNER = re.compile(r"^\s*-\s*Production repo:\s*(.+?)\s*$", re.MULTILINE)
LOCK = ".reserve.lock"
RECORD_LOCK = ".record.lock"
RECORD_LOCK_TRIES = 1200
CLAIM = ".production-key"
RESERVATION = "claim"
ITEM = "item.json"
# \Z, not $: "$" also matches before a trailing newline, so "W1\n" would pass these three
ITEM_ID = re.compile(r"^[WR]\d+\Z")
PROJECT_BRANCH = re.compile(r"^project/[a-z0-9]+(-[a-z0-9]+)*\Z")

SUBJECTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "commit_subjects.json")


def subject(key, **values):
    """Return the Conventional Commit subject the data file (commit_subjects.json) gives for key."""
    with open(SUBJECTS, encoding="utf-8") as handle:
        table = json.load(handle)
    return table["prefix"] + table["text"][key].format(**values)


def utc_now(fraction=False):
    """Return the time as RFC 3339 UTC, 2026-12-11T02:20:00Z (to the microsecond with fraction, so it sorts as text)."""
    now = datetime.datetime.now(datetime.timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.%fZ" if fraction else TIME_FORM)


def parse_utc(text):
    """Return an RFC 3339 time as an aware datetime (Python 3.9's fromisoformat reads no Z)."""
    return datetime.datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
APPROVAL = re.compile(r"^[0-9a-f]{64}\Z")
IGNORE = ".gitignore"
WORKING = ".run/"
RETRIES, RETRY_WAIT = 4, 0.3
TOKEN = re.compile(r"^Reservation: (\S+)$", re.MULTILINE)
ATTEMPTS = 5
LAYOUT, LAYOUT_LINE = ".layout", "specs-layout: 2"
SPLIT_FILE, FEATURE_FILE, APPROVAL_FILE = "split.md", "feature.md", "approval.json"
FEATURE_NAME = re.compile(r"^(?=.{3,48}\Z)[a-z0-9]+(-[a-z0-9]+)*\Z")
FEATURE_BRANCH = re.compile(r"^loop/([a-z0-9]+(-[a-z0-9]+)*)\Z")  # no length cap: legacy branches stay valid
SPLIT_NAME = re.compile(r"^(?=.{1,40}\Z)[a-z0-9]+(-[a-z0-9]+)*\Z")
SPLIT_KIND = re.compile(r"^kind:[ \t]*(project|single)[ \t]*$", re.MULTILINE)
RESERVED = frozenset({"checks", "design", "ref", "project", "features", "shared", "con", "prn", "aux", "nul",
                      *(f"com{n}" for n in range(1, 10)), *(f"lpt{n}" for n in range(1, 10))})


class NotSet(Exception):
    """No specs repo has been named for this production repo."""


class Unreadable(NotSet, ValueError):
    """The person's saved links (repos.json) cannot be read, or are not the shape the loop writes."""


REPAIR = ("a person repairs it: loop_paths.py set --specs <folder of the specs repo> moves the file aside and writes "
          "it afresh")


def _writable(path):
    """Give the owner write access to path, and rwx when it is a folder; never follow a symlink."""
    mode = os.lstat(path).st_mode
    if stat.S_ISLNK(mode):
        return
    if os.name == "nt":
        os.chmod(path, stat.S_IWRITE)
    else:
        os.chmod(path, mode | (0o700 if stat.S_ISDIR(mode) else 0o600))


def _open_up(path):
    """Make every real folder under path enterable and listable, without following symlinks."""
    try:
        if not stat.S_ISDIR(os.lstat(path).st_mode):
            return
        _writable(path)
        with os.scandir(path) as entries:
            children = [entry.path for entry in entries]
    except OSError:
        return
    for child in children:
        _open_up(child)


REMOVE_PASSES, REMOVE_SECONDS = 5, 2.0  # how hard the loop tries to delete a private folder a writer keeps filling


def remove_private(path):
    """Delete a private folder of the loop: up to REMOVE_PASSES passes, each listing the folder again, within
    REMOVE_SECONDS in all (a process writing into it can make one pass lose); say once on stderr, with the path, if
    something is still there."""
    until = time.monotonic() + REMOVE_SECONDS
    for _ in range(REMOVE_PASSES):
        shutil.rmtree(path, ignore_errors=True)
        if not os.path.lexists(path) or time.monotonic() > until:
            break
        time.sleep(0.02)
    if os.path.lexists(path):
        sys.stderr.write(f"loop: the private folder {path} could not be removed (a process is writing into it)\n")
        sys.stderr.flush()


def rmtree(path, ignore_errors=False):
    """Remove a folder tree, clearing the read-only bit git puts on its object files (Windows refuses otherwise)."""
    def retry(function, failed, _error):
        """Make the failed path and its parent folder writable and retry the removal, a locked file for ~1 second."""
        for attempt in range(RETRIES):
            try:
                _writable(os.path.dirname(failed))
                _writable(failed)
                return function(failed)
            except FileNotFoundError:
                return
            except OSError:
                if attempt + 1 < RETRIES:
                    time.sleep(RETRY_WAIT)
                elif not ignore_errors:
                    raise

    _open_up(path)
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=retry)
    else:
        shutil.rmtree(path, onerror=retry)


def home():
    """Return the folder that holds the person's own loop settings, outside every repo."""
    return os.environ.get(ENV_HOME) or os.path.join(os.path.expanduser("~"), ".engineering-loop")


def is_home_or_records(path):
    """Say whether a real path is the loop's home, or its project-run folder (the driver's records) or inside that."""
    top = os.path.normcase(os.path.realpath(home()))
    run, path = os.path.join(top, "project-run"), os.path.normcase(path)
    return path == top or path == run or path.startswith(run + os.sep)


RAW_RUN = subprocess.run  # the process runner as imported: the gate swaps subprocess.run for its bounded one
REMOTE_VERBS = ("push", "fetch", "pull")  # what asked_git runs with its transport: they exist to reach the remote
HOOK_VERBS = ("commit", "merge")  # these keep the transport too: the specs repo's own hooks run beneath them
GIT_CACHE = None  # a dict while one gate hook call runs: git's answers do not change within it


ANCHORS = {}  # specs repo -> hash of its .git/config and .git/hooks, taken at the process's first git command there
CHANGED = ("specs repo: .git/config or .git/hooks of {top} changed after this step began, so no git runs in it. "
           "Something wrote a hook or a setting there (git runs them as you). To restore: look at `git -C {top} config "
           "--local --list` and `ls -la {top}/.git/hooks`, remove what you did not put there, then run the step again. "
           "Nothing is restored for you.")


def specs_roots():
    """Return the real paths of the specs repos the environment and the person's settings name."""
    values = [os.environ.get(ENV_SPECS)]
    try:
        saved = load()
        values += [entry.get("specs") for entry in saved["projects"].values() if isinstance(entry, dict)]
        values.append(saved.get("default"))
    except (NotSet, OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return sorted({os.path.realpath(os.path.expanduser(str(value))) for value in values if value})


OUTSIDE = ("specs repo: the git folder of {top} is {where}, outside the specs repo, so no git runs in it. To restore: "
           "put the repository's own .git folder back in {top} (a person repairs it), then run the step again.")


SPECIAL = ("specs repo: {path}, part of the git folder of {top}, is {what}; the git folder must be a folder and its "
           "config files regular files inside the repository (never a link, a pipe, a socket or a device), so no git "
           "runs in it. To restore: look at it (`ls -la {path}`), put back what git itself wrote there (a person "
           "repairs it), then run the step again. Nothing is removed for you.")
# open for reading without blocking on a pipe and without following a link (the two flags do not exist on Windows)
READ_FLAGS = os.O_RDONLY | (0 if os.name == "nt" else os.O_NONBLOCK | os.O_NOFOLLOW)
READ_LIMIT = 1 << 20  # a config file or a gitfile
COPY_LIMIT = 64 << 20  # a file of the git folder the snapshot copies (a 100,000-file index is ~10 MB)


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
    if named is not None and named.endswith("\n"):
        named = named[:-1]
    if (named is None or not named or named != named.strip()
            or any(unicodedata.category(char) == "Cc" for char in named)):
        raise NotSet(SPECIAL.format(path=path, top=top, what="not a single plain line naming a folder (no extra line, "
                                    "blank at either end, control character or byte git and the loop could read "
                                    "differently)"))
    return named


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
        if contained and place != top and not place.startswith(top + os.sep):
            raise NotSet(OUTSIDE.format(top=top, where=place))
    if info is not None and not stat.S_ISDIR(info.st_mode) and not stat.S_ISREG(info.st_mode):
        raise NotSet(SPECIAL.format(path=dot, top=top, what=_kind(info.st_mode)))
    for place in found:
        must_be_folder(place, top)
    return list(dict.fromkeys(found))


NESTED_NAME = re.compile(r"^(?:\.git|git~\d+)$", re.IGNORECASE)
NESTED = ("specs repo: {place} is a git repository (or a .git entry) inside {top}, whose config could run a program "
          "(a filter, a hook, an fsmonitor) for git there, so no git runs in the specs repo. To restore: look at it "
          "(`ls -la {place}`), remove it if you did not put it there (`rm -r {place}` when it is a folder), then run "
          "the step again. Nothing is removed for you.")


CHECKOUT_RECORD = "verify-checkouts.json"  # in the loop's home: the verify checkouts the driver made (verify_checkout)
TRUSTED_CHECKOUTS = set()  # real paths of checkouts this process made itself, before they reach the record


def trust_checkout(path):
    """Say that this process made a verify checkout at a path, a clone in a folder it created; return the path."""
    TRUSTED_CHECKOUTS.add(os.path.realpath(path))
    return path


def driver_checkouts():
    """Return the real paths of the verify checkouts the driver made: this process's own and the loop home's record
    (the gate refuses a session's write to it), empty when the record is absent or unreadable.

    The record is a list of places to look at, never a grant: git in any of them runs only after `guard` has read its
    config against ALLOWED_KEYS and taken its hooks anchor, so a place a session listed by hand runs nothing."""
    try:
        with open(os.path.join(home(), CHECKOUT_RECORD), encoding="utf-8") as handle:
            found = json.load(handle)["checkouts"]
    except (OSError, ValueError, KeyError, TypeError):
        found = {}
    recorded = {os.path.realpath(path) for path in found} if isinstance(found, dict) else set()
    return TRUSTED_CHECKOUTS | recorded


def driver_checkout(folder):
    """Return the driver's verify checkout a folder is, or is in, else None."""
    real = os.path.realpath(folder)
    return next((place for place in sorted(driver_checkouts()) if real == place or real.startswith(place + os.sep)),
                None)


def nested_repo(top):
    """Return the path of a .git entry anywhere under a specs repo other than its own .git, or None. The driver's own
    verify checkouts (made under the specs repo's .run/verify) are repositories on purpose and are not looked into,
    but only while their config holds nothing outside ALLOWED_KEYS: a recorded repository that does is a nested one."""
    checkouts = {place for place in driver_checkouts() if place.startswith(top + os.sep) and not config_refusal(place)}
    for folder, names, files in os.walk(top):
        if folder == top and ".git" in names:
            names.remove(".git")  # the specs repo's own git folder (a gitfile is in files, and is its own)
        names[:] = [name for name in names if os.path.realpath(os.path.join(folder, name)) not in checkouts]
        for name in sorted([*names, *files]):
            if NESTED_NAME.match(name) and not (folder == top and name == ".git"):
                return os.path.join(folder, name)
    return None


def pinned(top):
    """Return the leading git options that tie git to the specs repo's own git folder and work tree, so that it never
    discovers a repository nested in the specs repo (whose config the loop does not check)."""
    return [f"--git-dir={git_dirs(top)[0]}", f"--work-tree={top}"]


def pinned_in(folder):
    """Return the options that tie git to one repository: the driver's verify checkout the folder is in (its own .git,
    which git would find anyway but is named here), else the specs repo."""
    place = driver_checkout(folder)
    if place is None:
        return pinned(specs_top(folder))
    return [f"--git-dir={os.path.join(place, '.git')}", f"--work-tree={place}"]


def anchor_of(specs):
    """Return a hash of a specs repo's config files and its whole hooks tree (in its git folders, a gitfile's target
    and commondir included): names, types, modes and contents."""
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


# The settings the loop itself writes or git writes by itself (init, clone, remote add, push -u, the person's setup of
# user.name and user.email). Everything else in a specs repo's config is refused, by name, with the steps to restore.
ALLOWED_KEYS = re.compile(
    r"^(?:core\.(?:repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode|symlinks"
    r"|autocrlf|eol|safecrlf|longpaths|sparsecheckout|sparsecheckoutcone)"  # the two flags `git sparse-checkout` writes
    r"|remote\..+\.(?:url|fetch|pushurl|tagopt|prune|promisor|partialclonefilter)"
    r"|branch\..+\.(?:remote|merge|pushremote|rebase|description)"
    r"|user\.(?:name|email|signingkey|useconfigonly)|commit\.gpgsign|tag\.gpgsign|gpg\.format|extensions\..+"
    r"|engineeringloop\..+)$",  # the loop's own marks of a dry run (dry_run.py): a flag and a sandbox path
    re.IGNORECASE)
LOCATES = re.compile(r"^(?:remote\..+\.(?:url|pushurl)|branch\..+\.(?:remote|pushremote))$", re.IGNORECASE)
HELPER = re.compile(r"(?:^|[\s'\"])[A-Za-z0-9+._-]+::")  # `ext::sh -c ...` or any `<helper>::` address
CONFIG_FILES = ("config", "config.worktree")
CLEARED = ("GIT_ATTR_SOURCE", "GIT_CONFIG", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_GLOBAL",
           "GIT_CONFIG_SYSTEM",
           "GIT_EXEC_PATH", "GIT_PAGER", "GIT_EDITOR", "GIT_ASKPASS", "SSH_ASKPASS", "GIT_PROXY_COMMAND",
           "GIT_EXTERNAL_DIFF", "GIT_SEQUENCE_EDITOR", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
           "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE", "EDITOR",
           "VISUAL", "PAGER", "GIT_CONFIG_NOSYSTEM")
CLEARED_PREFIXES = ("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_", "GIT_SSH")
PLANTED = ("specs repo: {config} of {top} sets {key}, which the loop does not write and git does not write by itself "
           "(a setting can make git run a program or read another file), so no git command runs in it. To restore: "
           "remove that setting (`git config --file {config} --unset {key}`, or edit the file), look at `ls -la "
           "{hooks}`, then run the step again. If you need this setting, say so to whoever maintains the loop; "
           "nothing is restored for you.")


def specs_env(source=None):
    """Return the environment (the process's, or `source`) for git in a specs repo: no config, program, pager, editor,
    askpass, ssh or repository redirection from it, no system config, and no account config (GIT_CONFIG_GLOBAL is
    the null device; specs_git passes the account's identity as -c options instead)."""
    env = {name: value for name, value in (os.environ if source is None else source).items()
           if name not in CLEARED and not name.startswith(CLEARED_PREFIXES)}
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull  # the person's ~/.gitconfig and ~/.config/git/config are never read by git
    return env


def parsed_config(data, name="config"):
    """Return [(key, value)] of the config bytes given (git lists them from a private copy, so nothing in them runs and
    git reads exactly these bytes), None when git cannot read them."""
    with tempfile.TemporaryDirectory() as scratch:
        copy = os.path.join(scratch, name)
        with open(copy, "wb") as handle:
            handle.write(data)
        done = RAW_RUN(["git", "-c", "core.fsmonitor=false", "config", "--file", copy, "--list", "-z"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, timeout=30,
                       env=specs_env())
    if done.returncode != 0:
        return None
    return [tuple(entry.partition("\n")[::2]) for entry in done.stdout.split("\0") if entry.partition("\n")[0]]


def bytes_refusal(data, path, top, base):
    """Return the refusal text for config bytes (a key outside ALLOWED_KEYS, a helper address, unreadable), or None."""
    pairs = parsed_config(data)
    if pairs is None:
        return PLANTED.format(config=path, top=top, key="(a setting it cannot read)", hooks=f"{base}/hooks")
    for key, value in pairs:
        if not ALLOWED_KEYS.match(key) or (LOCATES.match(key) and HELPER.search(value)):
            return PLANTED.format(config=path, top=top, key=key, hooks=f"{base}/hooks")
    return None


def config_entries(top):
    """Return ([(config file, its git folder, key, value)] of the specs repo's config and config.worktree in its git
    folder and its commondir, the (file, folder) that could not be read or None). Each file is read on its own, with
    no repo context, so nothing in it runs."""
    found = []
    for base in git_dirs(top):
        for name in CONFIG_FILES:
            path = os.path.join(base, name)
            data = regular_bytes(path, top)  # a link, pipe or other special file is refused here, never read
            if data is None:
                continue
            pairs = parsed_config(data, name)
            if pairs is None:
                return found, (path, base)
            found.extend((path, base, key, value) for key, value in pairs)
    return found, None


def config_refusal(top):
    """Return the refusal text for a specs repo's config (and config.worktree, in its git folder and its commondir)
    that holds a setting outside ALLOWED_KEYS, or an address that runs a helper, or None."""
    try:
        entries, unreadable = config_entries(top)
    except NotSet as error:
        return str(error)
    for path, base, key, value in entries:
        if not ALLOWED_KEYS.match(key) or (LOCATES.match(key) and HELPER.search(value)):
            return PLANTED.format(config=path, top=top, key=key, hooks=f"{base}/hooks")
    if unreadable:
        return PLANTED.format(config=unreadable[0], top=top, key="(a setting it cannot read)",
                              hooks=f"{unreadable[1]}/hooks")
    return None


# What of the person's account config a specs repo's git is given, as -c options: the settings of ALLOWED_KEYS that
# name the person or how their line ends are kept. Never how commits are signed: a specs commit is made unsigned,
# because the signing program is the account's own and is not passed, so signing would fail. Left out: what belongs
# to one repository (remote.*, branch.*, extensions.*, core.bare and the like) and the loop's own marks
# (engineeringloop.*), which an account file must never set.
ACCOUNT_KEYS = re.compile(
    r"^(?:core\.(?:filemode|ignorecase|precomposeunicode|symlinks|autocrlf|eol|safecrlf|longpaths)"
    r"|user\.(?:name|email|useconfigonly))$", re.IGNORECASE)
# never passed, and not reported: a specs commit is unsigned
SIGNING = re.compile(r"^(?:user\.signingkey|commit\.gpgsign|tag\.gpgsign|gpg\..+)$", re.IGNORECASE)
UNSIGNED = ["-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"]  # a specs commit or tag is never signed
ACCOUNT = {}  # (top, HOME, XDG_CONFIG_HOME) -> the -c options of the account's identity, one process's answer
REPORTED = set()  # the names of the account's settings reported as not passed, once for the process
CREDENTIAL_KEY = re.compile(r"^credential\.(?:.+\.)?helper$", re.IGNORECASE)
CREDENTIAL_HELPERS = frozenset({"store", "cache", "osxkeychain", "manager", "manager-core", "libsecret", ""})
GH_HELPERS = ("!gh auth git-credential", "!gh auth git-credential ")  # what `gh auth setup-git` writes
NOT_PASSED = ("loop: the account's git setting {name} is not passed to git in the specs repo (a credential helper is "
              "passed by the name of a built-in one or as `gh auth git-credential`; url.*, http.* and the rest are not "
              "passed): use ssh or a built-in helper for the specs repo's remote.")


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


def account_args(top):
    """Return the leading git arguments (-c key=value pairs) that carry the account's identity, ACCOUNT_KEYS settings
    and credential helpers into git in a specs repo, whose GIT_CONFIG_GLOBAL is the null device.

    The account's global files (and only those: never the specs repo's config) are listed by git itself
    (`config --global --list --includes`, so an includeIf for the clone counts, as it does for any repo) and nothing
    else of them is read. A key outside ACCOUNT_KEYS, or one the specs repo's own config sets (that config wins in git
    too), is dropped. A credential helper (`credential.helper`, `credential.<url>.helper`) is passed in the order the
    account gives them, an empty reset included, only as the bare name of a built-in helper or as one of GH_HELPERS;
    a path, a program or arguments are dropped. Each dropped key is named once on stderr, never its value. Listing runs
    nothing."""
    key = (top, os.environ.get("HOME"), os.environ.get("XDG_CONFIG_HOME"))
    if key not in ACCOUNT:
        account_files_regular(top)
        env = {name: value for name, value in specs_env().items() if name != "GIT_CONFIG_GLOBAL"}
        try:
            done = RAW_RUN(["git", "-C", top, "-c", "core.fsmonitor=false", "config", "--global", "--includes",
                            "--list", "-z"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           check=False, timeout=10, env=env)
        except subprocess.TimeoutExpired as error:  # a pipe reached through an include.path of the account's config
            raise NotSet(SPECIAL.format(path="the account's git config", top=top,
                                        what="not readable in 10 seconds (a pipe in an include?)")) from error
        local = {entry[2].lower() for entry in config_entries(top)[0]}
        values, helpers, dropped = {}, [], []
        for entry in done.stdout.split("\0") if done.returncode == 0 else []:
            name, _, value = entry.partition("\n")
            if not name:
                continue
            if CREDENTIAL_KEY.match(name):
                if value in CREDENTIAL_HELPERS or value in GH_HELPERS:
                    helpers.append(("-c", f"{name}={value}"))
                else:
                    dropped.append(name)
            elif ACCOUNT_KEYS.match(name) and name.lower() not in local:
                values[name.lower()] = value  # the last one wins, as in git
            elif not ACCOUNT_KEYS.match(name) and not SIGNING.match(name):
                dropped.append(name)
        for name in dict.fromkeys(dropped):
            if name.lower() not in REPORTED:
                REPORTED.add(name.lower())
                print(NOT_PASSED.format(name=name), file=sys.stderr)
        ACCOUNT[key] = [word for name, value in values.items() for word in ("-c", f"{name}={value}")] \
            + [word for pair in helpers for word in pair]
    return ACCOUNT[key]


def specs_top(repo):
    """Return the real path of the specs repo a folder is in (or is), None when it is in none."""
    real = os.path.realpath(repo)
    return next((place for place in specs_roots() if real == place or real.startswith(place + os.sep)), None)


HARDENED = ["-c", "loop.hardened=1"]  # git ignores it; it marks an argv that was hardened already
FSMONITOR_OFF = [*HARDENED, "-c", "core.fsmonitor=false"]
VALUE_OPTIONS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env", "--exec-path",
                 "--attr-source")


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
            kind = os.lstat(path).st_mode
            if not (stat.S_ISREG(kind) or stat.S_ISDIR(kind)):
                raise NotSet(SPECIAL.format(path=path, top=top, what=_kind(kind)))


def guard(top, nested=True):
    """Refuse (NotSet) a repo whose config holds a setting outside ALLOWED_KEYS. A specs repo (nested) is refused at the
    process's first look at it for a nested repo too, and for a config or hooks that changed since: its config is not
    written by the loop after the first command. A driver verify checkout (not nested) is read again at every command,
    because the loop itself writes allow-listed keys there (a branch's upstream, a remote) and a session's tests run in
    it: what is refused is a key outside the list, whenever it was written, never a change as such."""
    if top in QUARANTINED:
        raise NotSet(f"{top}: {CHANGED_WHILE} Remove it and run the step again (the driver clones it afresh).")
    check_git_file_types(top)
    if not nested:
        planted = config_refusal(top)
        if planted:
            raise NotSet(planted)
        place = nested_repo(top)  # a repository inside the checkout has a config git reads for status, diff and add
        if place:
            raise NotSet(NESTED.format(place=place, top=top))
        return
    first = anchor_of(top)
    if top not in ANCHORS:
        planted = config_refusal(top)
        if planted:
            raise NotSet(planted)
        place = nested_repo(top)
        if place:
            raise NotSet(NESTED.format(place=place, top=top))
        if anchor_of(top) != first:
            raise NotSet(CHANGED.format(top=top))
    if ANCHORS.setdefault(top, first) != first:
        raise NotSet(CHANGED.format(top=top))


def specs_git(repo, hooks=True, fresh=False):
    """Return (leading git arguments, environment) for a command in a repo: hooks and fsmonitor off and a cleaned
    environment in a specs repo or a driver verify checkout, ([], None) elsewhere.

    The first command of the process in one reads its config as a file and refuses (NotSet) when it holds a setting the
    loop does not write; it also takes the hash of the config and the hooks and a later command that finds either
    changed raises NotSet (never restored for the person). A verify checkout is guarded as itself, wherever it is (under
    the specs repo, in `--into`, in the temp dir). A feature's own checkout is no specs repo. With hooks False the hooks
    path is left as configured (for `git config`, which asks what it is). With fresh, the folder is a checkout being
    cloned into: it has no config yet, so nothing is read.
    """
    place = driver_checkout(repo)
    top = place or specs_top(repo)
    if top is None:
        return [], None
    if fresh:
        QUARANTINED.discard(top)  # cloned afresh: what was refused is gone
    else:
        guard(top, nested=place is None)
    lead = [*FSMONITOR_OFF, *UNSIGNED, *account_args(top),
            *(["-c", f"core.hooksPath={os.devnull}"] if hooks else [])]
    return lead, {**specs_env(), "XDG_CONFIG_HOME": os.devnull}


CLONE_VALUES = ("-b", "--branch", "--depth", "-o", "--origin", "--reference", "--reference-if-able", "--template",
                "--config", "-c", "--filter", "-j", "--jobs", "--separate-git-dir", "--shallow-since",
                "--shallow-exclude", "-u", "--upload-pack", "--server-option", "--bundle-uri", "--ref-format")


def clone_destination(argv, folder):
    """Return the folder a `git clone` argv writes into (made absolute from `folder`), or None."""
    at = 1
    while at < len(argv) and str(argv[at]).startswith("-"):
        word = str(argv[at])
        at += 2 if word == "-C" or word == "-c" or word in ("--git-dir", "--work-tree") else 1
    if at >= len(argv) or argv[at] != "clone":
        return None
    rest, positional, skip = argv[at + 1:], [], False
    for word in rest:
        word = str(word)
        if skip:
            skip = False
        elif word.startswith("-"):
            skip = word in CLONE_VALUES
        else:
            positional.append(word)
    return os.path.join(folder, positional[-1]) if len(positional) >= 2 else None


def git_target(argv, cwd):
    """Return (folder git acts in, the subcommand) for a git argv."""
    folder, at = os.path.abspath(cwd or os.getcwd()), 1
    while at < len(argv) and str(argv[at]).startswith("-"):
        word = str(argv[at])
        if word == "-C" and at + 1 < len(argv):
            folder = os.path.join(folder, str(argv[at + 1]))
        at += 2 if word in VALUE_OPTIONS else 1
    return folder, (str(argv[at]) if at < len(argv) else "")


LOCAL_REMOTES = "local-remotes.json"  # in the loop's home: the local paths git may use as a remote (driver-written)
TRANSPORTS = "https:ssh"  # GIT_ALLOW_PROTOCOL of the loop's git: no local or file:// remote (its hooks run here)
# a missing object is never fetched from the remote the repo's config names; git's messages are English, so a caller
# that reads them (loop_md.cannot_check_missing) is not fooled by a translation
NO_LAZY_FETCH = {"GIT_NO_LAZY_FETCH": "1", "LC_ALL": "C", "LANGUAGE": "C"}
# archive contacts a remote only with --remote (git_transports)
CONTACTS = ("clone", "fetch", "pull", "push", "ls-remote", "remote", "submodule", "archive", "fetch-pack", "send-pack")
LOCAL_ONLY = {**NO_LAZY_FETCH, "GIT_ALLOW_PROTOCOL": ""}  # and no transport at all: git before 2.45 ignores the first
TRUSTED_LOCAL = set()  # real paths this process itself chose to fetch or clone from (a production repo, a checkout)
REMOTE_VALUES = re.compile(r"^(?:remote\..+\.(?:url|pushurl)|branch\..+\.(?:remote|pushremote)|remote\.pushdefault)$",
                           re.IGNORECASE)
ERE_REMOTE_VALUES = r"^(remote\..+\.(url|pushurl)|branch\..+\.(remote|pushremote)|remote\.pushdefault)$"
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
SCP = re.compile(r"^[^/\\:]+:")


def trust_local(path):
    """Say that this process itself fetches or clones from a local path (a repo or checkout it chose); return it."""
    TRUSTED_LOCAL.add(os.path.realpath(path))
    return path


def local_remote_record():
    """Return the set of real paths in the loop home's record of local remotes (empty when absent or unreadable)."""
    try:
        with open(os.path.join(home(), LOCAL_REMOTES), encoding="utf-8") as handle:
            found = json.load(handle)
    except (OSError, ValueError):
        return set()
    return {item for item in found if isinstance(item, str)} if isinstance(found, list) else set()


def allow_local_remote(path):
    """Record a local path as a remote git may use (for a test or a dry run that needs a local bare remote); return it.

    Only the driver and the tests call this. The file is in the loop home and the gate refuses a session's write to
    it; repo config never grants it."""
    real = os.path.realpath(path)
    os.makedirs(home(), exist_ok=True)
    with exclusive(home(), "the local remote record"):
        found = local_remote_record()
        if real not in found:
            replace_record(os.path.join(home(), LOCAL_REMOTES), json.dumps(sorted(found | {real}), indent=1) + "\n")
    return path


def forget_local_remote(path):
    """Take a path out of the loop home's record of local remotes (a dry run's sandbox is gone)."""
    real = os.path.realpath(path)
    if real not in local_remote_record():
        return
    with exclusive(home(), "the local remote record"):
        found = local_remote_record()
        replace_record(os.path.join(home(), LOCAL_REMOTES), json.dumps(sorted(found - {real}), indent=1) + "\n")


def local_path(word, base):
    """Return the real path a remote address names when it is a local path or file:// URL, else None."""
    if word.startswith("file://"):
        word = word[len("file://"):].split("?", 1)[0]
        word = word[word.index("/"):] if "/" in word else word
        return os.path.realpath(os.path.join(base, word))
    if SCHEME.match(word) or (SCP.match(word) and not re.match(r"^[A-Za-z]:[\\/]", word)):
        return None
    if os.sep not in word and "/" not in word and not word.startswith("."):
        return None  # a remote's name
    return os.path.realpath(os.path.join(base, word))


def is_empty_folder(path):
    """Say whether a path is an existing folder with nothing in it."""
    try:
        return os.path.isdir(path) and not os.listdir(path)
    except OSError:
        return False


def remote_settings(folder):
    """Return the real local paths the repo's own remote settings name (asked once in one gate hook call)."""
    key = ("remote settings", folder)
    if GIT_CACHE is not None and key in GIT_CACHE:
        return GIT_CACHE[key]
    argv = ["git", "-C", folder, "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}",
            "--no-replace-objects", "config", "--local", "-z", "--get-regexp", ERE_REMOTE_VALUES]
    done = RAW_RUN(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, timeout=30,
                   stdin=subprocess.DEVNULL,  # --local reads this repo's file only
                   env={name: value for name, value in os.environ.items() if not name.upper().startswith("GIT_")})
    found = set()
    for entry in done.stdout.split("\0") if done.returncode == 0 else []:
        key_, _, value = entry.partition("\n")
        if key_ and REMOTE_VALUES.match(key_):
            found.add(local_path(value, folder))
    if GIT_CACHE is not None:
        GIT_CACHE[key] = found
    return found


def transport_list(argv, cwd):
    """Return GIT_ALLOW_PROTOCOL for a git argv: https and ssh, plus file only when every local path the command or
    the repo's remote settings name is one this process trusts or the loop home's record lists."""
    folder, at = os.path.abspath(cwd or os.getcwd()), 1
    while at < len(argv) and str(argv[at]).startswith("-"):
        word = str(argv[at])
        if word == "-C" and at + 1 < len(argv):
            folder = os.path.join(folder, str(argv[at + 1]))
        at += 2 if word in VALUE_OPTIONS else 1
    words = [str(word) for word in argv[at + 1:] if not str(word).startswith("-")]
    if argv[at:at + 1] == ["clone"]:  # the empty folder a clone writes into is its destination, not a remote
        words = [word for word in words if not is_empty_folder(os.path.join(folder, word))]
    places = {local_path(word, folder) for word in words if os.path.exists(os.path.join(folder, word))
              or word.startswith("file://")}
    places |= remote_settings(folder)
    places.discard(None)
    if places and all(place in TRUSTED_LOCAL or place in local_remote_record() for place in places):
        return TRANSPORTS + ":file"
    return TRANSPORTS


def git_transports(argv, cwd):
    """Return the variables that bound what a git argv may fetch: no lazy fetch, and the transports of transport_list
    for a command that contacts a remote (CONTACTS), none for any other (a git that does not know GIT_NO_LAZY_FETCH
    cannot reach a remote then either)."""
    word = git_target(argv, cwd)[1]
    if word in CONTACTS and (word != "archive" or any(str(a).startswith("--remote") for a in argv)):
        return {"GIT_ALLOW_PROTOCOL": transport_list(argv, cwd), **NO_LAZY_FETCH}
    return dict(LOCAL_ONLY)


def plain_env(env, extra, argv=None, cwd=None):
    """Return the environment to pass when nothing is hardened: what the caller gave and added, plus the transports
    and no lazy fetch for a git argv; None for the process's own when there is nothing to add."""
    if argv is None and env is None and not extra:
        return None
    full = {**(os.environ if env is None else env), **(extra or {})}
    if argv is not None:
        full.update(git_transports(argv, cwd))
    return full


def is_git_entry(path):
    """Return whether a `.git` entry is a gitfile or a git folder, a folder holding anything named HEAD (a pipe there is
    refused when the snapshot is taken, not passed over): an empty `.git` is passed over, as git does (and says
    "not a git repository")."""
    return os.path.islink(path) or os.path.isfile(path) or os.path.lexists(os.path.join(path, "HEAD"))


def work_top(folder):
    """Return the real top of the work tree a folder is in (the nearest parent holding a .git entry), None when none."""
    here = os.path.realpath(folder)
    while True:
        if is_git_entry(os.path.join(here, ".git")):
            return here
        parent = os.path.dirname(here)
        if parent == here:
            return None
        here = parent


NEUTRAL_DIFF_OPTIONS = ("--no-ext-diff", "--no-textconv", "--no-color")  # the loop's own, ahead of any other option
HEX_ID = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
# Every option a diff may carry for the exemption below, none of which takes its value as the next argument: any other
# option (`--src-prefix <id>`, `-U <id>`) could swallow a full id, which is then no revision.
KNOWN_DIFF_OPTIONS = frozenset({"--stat", "--name-only", "--name-status", "--numstat", "--shortstat", "--summary",
                                "--raw", "-p", "-u", "--patch", "--no-patch", "--quiet", "--exit-code", "--check",
                                "--binary", "--full-index", "--no-abbrev", "--no-renames", "-M", "-C", "-z", "--cached",
                                "--staged"})
KNOWN_DIFF_JOINED = re.compile(r"^(?:--(?:src-prefix|dst-prefix|diff-filter|abbrev|line-prefix|unified)=.*|-U\d+)$")


def reads_no_work_tree(argv, word):
    """Return whether a `git diff` provably never looks into a work tree, so a gitlink in the index cannot make it run
    `git status` in a nested repository: `--cached` or `--staged`, or exactly two full commit ids, in an argv whose
    every option is a known one that takes no separate value (a `--` pathspec may follow). `--raw` is no proof:
    `diff --raw` and `diff --raw HEAD` compare against the work tree."""
    if word != "diff" or word not in argv:
        return False
    rest = [str(item) for item in argv[argv.index(word) + 1:] if str(item) not in NEUTRAL_DIFF_OPTIONS]
    before = rest[:rest.index("--")] if "--" in rest else rest  # what follows `--` is a pathspec, never an option
    options = [item for item in before if item.startswith("-")]
    if any(item not in KNOWN_DIFF_OPTIONS and not KNOWN_DIFF_JOINED.match(item) for item in options):
        return False
    if any(item in ("--cached", "--staged") for item in options):
        return True
    revisions = [item for item in before if not item.startswith("-")]
    return len(revisions) == 2 and all(HEX_ID.match(item) for item in revisions)


def harden(argv, cwd=None, env=None, extra=None, snapshot=False, programs=None):
    """Return (argv, env) to start a process with. Git run in a specs repo (and a program run in one, which may run
    git, such as gh) gets hooks and fsmonitor off, the config checked and the environment cleaned: `env` (else the
    process's) filtered, then `extra`, which the caller sets on purpose. Every git, in a specs repo or not, runs with
    GIT_ALLOW_PROTOCOL at https and ssh (file only for a path in TRUSTED_LOCAL or the loop home's record), so a remote
    that is a local path, whose hooks would run here, is refused, and with GIT_NO_LAZY_FETCH, so an object missing from
    a partial clone is never fetched through the remote its config names (the read fails instead); a git command that
    does not contact a remote gets no transport at all (git_transports). Anything else comes back as it was given.
    With programs=(repo, args), the git argv also runs none of the programs the repository's config names: the `-c`
    pairs of loop_md.filters_off, read through the hardened prefix and environment (so from the private copy of the
    config when there is one), go before its `-C repo`; `args` are the git arguments after it, already through
    loop_md.no_programs.
    Raises NotSet when the specs repo's config or hooks are refused; a snapshot made before a refusal is dropped."""
    made = set(SNAPSHOTS)
    try:
        argv, full = hardened(argv, cwd, env, extra, snapshot)
        if argv and os.path.basename(str(argv[0])).lower() in ("git", "git.exe"):  # real history, never a swapped one
            at = len(HARDENED) + 1 if argv[1:3] == HARDENED else 1  # the marker of a hardened argv stays first
            argv = argv if NO_REPLACE[0] in argv[:at + 3] else [*argv[:at], *NO_REPLACE, *argv[at:]]
            full = {**full, **NO_GRAFTS}
        if programs is not None and argv and os.path.basename(str(argv[0])).lower() in ("git", "git.exe"):
            repo, args = programs
            place = next(index for index in range(len(argv) - 1) if argv[index] == "-C" and argv[index + 1] == repo)
            argv = [*argv[:place], *loop_md.filters_off(repo, full, args, argv[:place]), *argv[place:]]
    except BaseException:  # a stop (cannot check) or a failed config read: the snapshot made here is dropped, not kept
        ender(made)(False)
        raise
    return argv, full


def hardened(argv, cwd=None, env=None, extra=None, snapshot=False):
    """Return (argv, env) as harden describes, without the programs switches."""
    argv = list(argv)
    named = os.path.basename(str(argv[0])).lower() if argv else ""
    if named in ("git", "git.exe"):
        folder, word = git_target(argv, cwd)
        if argv[1:3] == HARDENED:  # run_in did it already
            return argv, plain_env(env, extra, argv, cwd)
        lead, cleaned = specs_git(folder, hooks=word != "config")
        into = clone_destination(argv, folder) if word == "clone" else None
        if cleaned is None and into is not None and driver_checkout(into) is not None:
            lead, cleaned = specs_git(into, fresh=True)  # a verify checkout being cloned: hardened from its first git
        if cleaned is None and snapshot == "lenient" and word not in ("init", "clone", *UNSUPPORTED):
            top = work_top(folder)  # a work checkout a session can write, read for a question: config not trusted
            if top is not None:
                snap = Snapshot(top, word, strict=False, raw=reads_no_work_tree(argv, word),
                                read_only=is_read_form(word, argv),
                                writes=writes_index(word, argv))
                SNAPSHOTS[snap.folder] = snap
                lead = [*FSMONITOR_OFF, *UNSIGNED, "-c", f"core.hooksPath={os.devnull}"]
                return [argv[0], *lead, *argv[1:]], {**specs_env(env), "XDG_CONFIG_HOME": os.devnull,
                                                      **(extra or {}), **snap.env(),
                                                      **git_transports(argv, cwd)}
        if cleaned is None:
            return argv, plain_env(env, extra, argv, cwd)
        top = driver_checkout(folder) or specs_top(folder)
        snap = None
        made_here = top is not None and is_git_entry(os.path.join(top, ".git"))
        if snapshot and word not in ("init", "clone") and made_here:
            if word in UNSUPPORTED:
                raise NotSet(f"git {word} is not run in {top} (a specs repo or a verify checkout): it keeps state in "
                             "the git folder that the loop's private copy of it cannot carry back. Run it yourself.")
            snap = Snapshot(top, word, raw=reads_no_work_tree(argv, word), read_only=is_read_form(word, argv),
                            writes=writes_index(word, argv))
            SNAPSHOTS[snap.folder] = snap
        pin = pinned_in(folder) if word not in ("init", "clone") and snap is None else []
        return [argv[0], *lead, *pin, *argv[1:]], {**specs_env(env), "XDG_CONFIG_HOME": os.devnull,
                                             **(extra or {}), **(snap.env() if snap else {}),
                                             **git_transports(argv, cwd)}
    where = os.path.abspath(cwd or os.getcwd())
    if argv and specs_top(where):
        lead, _ = specs_git(where)
        settings = (("core.fsmonitor", "false"), ("core.hooksPath", lead[-1].split("=", 1)[1]))
        top = specs_top(where)
        values = {"GIT_CONFIG_COUNT": str(len(settings)), "GIT_DIR": git_dirs(top)[0], "GIT_WORK_TREE": top}
        for number, (key, value) in enumerate(settings):
            values[f"GIT_CONFIG_KEY_{number}"], values[f"GIT_CONFIG_VALUE_{number}"] = key, value
        if snapshot:  # a program that runs git there (gh) is given the private copy, not the repository's own folder
            snap = Snapshot(top, "gh")
            SNAPSHOTS[snap.folder] = snap
            values = snap.env()
            for number, (key, value) in enumerate(settings, start=int(values["GIT_CONFIG_COUNT"])):
                values[f"GIT_CONFIG_KEY_{number}"], values[f"GIT_CONFIG_VALUE_{number}"] = key, value
            values["GIT_CONFIG_COUNT"] = str(int(values["GIT_CONFIG_COUNT"]) + len(settings))
        return argv, {**specs_env(env), **values, **(extra or {}), **NO_LAZY_FETCH}
    return argv, plain_env(env, extra)


GIT_LIMIT = 900  # seconds a driver git command may run when its caller sets no timeout
CHANGED_WHILE = ("a config of the repository was replaced while git ran in it; the repository is refused until the "
                 "driver clones it again (a program may have run if the replacement held a setting).")
QUARANTINED = set()  # repositories whose config was replaced during a command: refused until cloned again
SNAPSHOTS = {}  # private git folder -> the Snapshot a hardened command runs on, until finish or discard
GITLINK_WORDS = frozenset({"status", "diff", "add", "commit", "stash", "reset", "checkout", "switch", "restore", "rm",
                           "mv", "merge", "pull"})
CONFIG_FILE_WORDS = frozenset({"remote", "config", "gh"})  # commands that need the settings as the repo's own file
UNSUPPORTED = frozenset({"worktree", "submodule", "gc", "maintenance", "repack", "prune", "stash", "bisect", "replace",
                         "filter-branch"})
IN_PROGRESS = ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG",
               "sequencer")
LOOSE = re.compile(r"^[0-9a-f]{2}/[0-9a-f]{38,62}$")
PACKED = re.compile(r"^pack/pack-[0-9a-f]{40,64}\.(?:pack|idx|rev|bitmap|mtimes|promisor)$")
SNAP_FILES = ("HEAD", "packed-refs", "index", "shallow")
SHARED = re.compile(r"^sharedindex\.(?:[0-9a-f]{40}|[0-9a-f]{64})$")  # the base a split index names, in the git folder
SHARED_LIMIT = 16  # the shared indexes the snapshot carries (git keeps a few until they expire); more is refused


def in_git_folder(rel):
    """Return whether a file of the snapshot belongs to the worktree's own git folder (HEAD, the index and the shared
    indexes of a split index), not to the common one."""
    return rel in ("HEAD", "index") or bool(SHARED.match(rel))


def shared_names(folder, shown):
    """Return the names of the shared indexes in an open git folder, refusing (NotSet) more than SHARED_LIMIT."""
    names = sorted(name for name in os.listdir(folder) if SHARED.match(name))
    if len(names) > SHARED_LIMIT:
        raise NotSet(f"{shown} holds {len(names)} shared indexes (the loop carries {SHARED_LIMIT}); no git runs on it.")
    return names


REF_FORBIDDEN = re.compile(r"[\x00-\x20\x7f~^:?*\[\\]")


class Part:
    """One folder or file name of a ref (git's own rules, `git check-ref-format`: no control character, space, ~ ^ : ?
    * [ or backslash, no `..` or `@{`, nothing that starts with a dot or ends with `.lock`) or of a git folder file."""

    @staticmethod
    def match(name):
        """Return whether a name is one the loop carries; every traversal form (`.`, `..`, a slash) is excluded."""
        return (bool(name) and not name.startswith(".") and not name.endswith(".lock") and "/" not in name
                and ".." not in name and "@{" not in name and REF_FORBIDDEN.search(name) is None)


PART = Part()


def ref_ok(name):
    """Return whether a full ref name (`refs/heads/x`) is valid as `git check-ref-format` has it: every component passes
    PART, no trailing dot, not the single `@`, at least two components."""
    parts = name.split("/")
    return len(parts) > 1 and name != "@" and not name.endswith(".") and all(PART.match(part) for part in parts)


HEAD_TEXT = re.compile(r"^(?:ref: (refs/(?:heads|remotes|tags)/[^\0\n]+)|([0-9a-f]{40}|[0-9a-f]{64}))\n?$")
OPEN_DIR = os.O_RDONLY | (0 if os.name == "nt" else os.O_DIRECTORY | os.O_NOFOLLOW)


DEADLINE = []  # monotonic times by which the driver git command being run must be over (the whole call)


@contextlib.contextmanager
def within_deadline(seconds):
    """For the length of a with block, every wait the loop makes for a driver git command (the lock, the snapshot, the
    sync-back) counts against the caller's own time limit."""
    DEADLINE.append(float("inf") if seconds is None else time.monotonic() + seconds)  # None: no limit
    try:
        yield
    finally:
        DEADLINE.pop()


def time_left(default):
    """Return the seconds left of the innermost deadline (at least a millisecond), or `default` when none is set."""
    return default if not DEADLINE else max(DEADLINE[-1] - time.monotonic(), 0.001)


ON_EXPIRY = []  # callables told the deadline that ran out, before the TimeoutExpired is raised (the gate's clock)


def check_deadline():
    """Raise subprocess.TimeoutExpired when the call being run has used all its time (snapshot, git and sync-back); the
    earliest of the nested deadlines counts, and whoever set it is told first (a caller that swallows the exception
    still knows its own time is spent)."""
    if DEADLINE and time.monotonic() > min(DEADLINE):
        for hook in list(ON_EXPIRY):
            hook(min(DEADLINE))
        raise subprocess.TimeoutExpired("git", 0)


def open_below(parent, name):
    """Open a folder by name below an open folder, never following a link; NotSet when it is one (or not a folder)."""
    try:
        return os.open(name, OPEN_DIR, dir_fd=parent)
    except OSError as error:
        raise NotSet(f"{name} in the git folder is a link or not a folder ({error.strerror}); the loop carries only "
                     "plain folders and files of a git folder, so no git runs in it.") from error


def read_below(parent, name, shown):
    """Return the bytes of a regular file below an open folder (bounded, no link, no pipe), None when missing."""
    try:
        descriptor = os.open(name, READ_FLAGS, dir_fd=parent)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise NotSet(f"{shown} is a link or not a regular file ({error.strerror}); no git runs on it.") from error
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise NotSet(f"{shown} is not a regular file; no git runs on it.")
        data = os.read(descriptor, COPY_LIMIT + 1)
        if len(data) > COPY_LIMIT:
            raise NotSet(f"{shown} is larger than {COPY_LIMIT} bytes; no git runs on it.")
        return data
    finally:
        os.close(descriptor)


def walk_below(parent, shown, rel="", skip=False):
    """Yield (relative name, bytes) of every file below an open folder; a link, a pipe or a name outside PART at any
    level is refused (NotSet) naming it."""
    if rel.count("/") > 64:
        raise NotSet(f"{shown} is nested deeper than the loop carries; no git runs on it.")
    for name in sorted(os.listdir(parent)):
        check_deadline()
        where = f"{shown}/{name}"
        if name.endswith(".lock"):
            continue  # another git command's lock: it is gone in a moment and is no ref
        if not PART.match(name):
            if skip:
                continue
            raise NotSet(f"{where} has a name the loop does not carry; no git runs on it.")
        try:
            info = os.lstat(name, dir_fd=parent)
        except FileNotFoundError:
            continue  # removed since the listing (a branch deleted by a command running beside this one)
        if stat.S_ISDIR(info.st_mode):
            child = open_below(parent, name)
            try:
                yield from walk_below(child, where, f"{rel}{name}/", skip)
            finally:
                os.close(child)
        elif stat.S_ISREG(info.st_mode):
            if rel.startswith("refs/") and not ref_ok(f"{rel}{name}"):
                raise NotSet(f"{where} has a name the loop does not carry; no git runs on it.")
            data = read_below(parent, name, where)
            if data is not None:
                yield f"{rel}{name}", data
        else:
            raise NotSet(f"{where} is {_kind(info.st_mode)}; no git runs on it.")


def write_below(root, rel, data, shown):
    """Write a file (or delete it with data None) at a relative path below an open folder, through the folder
    descriptors one component at a time, never following a link."""
    names = rel.split("/")
    if rel.startswith("refs/") and not ref_ok(rel) or any(name in ("", ".", "..") for name in names):
        raise NotSet(f"{shown}/{rel} has a name the loop does not carry; nothing was written there.")
    chain = [root]
    try:
        for name in names[:-1]:
            if not PART.match(name):
                raise NotSet(f"{shown}/{rel} has a name the loop does not carry; nothing was written there.")
            try:
                os.mkdir(name, 0o755, dir_fd=chain[-1])
            except FileExistsError:
                pass
            chain.append(open_below(chain[-1], name))
        if not PART.match(names[-1]):
            raise NotSet(f"{shown}/{rel} has a name the loop does not carry; nothing was written there.")
        if data is None:
            try:
                os.unlink(names[-1], dir_fd=chain[-1])
            except FileNotFoundError:
                pass
            for depth in range(len(names) - 2, 1, -1):  # a folder the removal emptied goes too (refs/<kind> stays)
                try:
                    os.rmdir(names[depth], dir_fd=chain[depth])
                except OSError:
                    break
            return
        temporary = f".loop-{uuid.uuid4().hex[:10]}"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=chain[-1])
        try:
            os.write(descriptor, data)
        finally:
            os.close(descriptor)
        os.rename(temporary, names[-1], src_dir_fd=chain[-1], dst_dir_fd=chain[-1])
    finally:
        for descriptor in chain[1:]:
            os.close(descriptor)


READERS = frozenset({"status", "diff", "log", "show", "rev-parse", "rev-list", "ls-files", "ls-tree", "cat-file",
                     "diff-tree", "diff-files", "diff-index", "for-each-ref", "merge-base", "show-ref", "describe",
                     "var", "check-ignore", "check-ref-format", "hash-object", "name-rev", "blame", "grep", "shortlog",
                     "count-objects", "verify-commit", "ls-remote", "fsck"})


INDEX_WRITERS = frozenset({"add", "commit", "checkout", "switch", "restore", "reset", "rm", "mv", "merge", "pull",
                           "rebase", "cherry-pick", "revert", "stash", "apply", "am", "read-tree", "update-index"})
MOVERS = frozenset({"checkout", "switch", "restore", "reset", "merge", "pull", "rebase", "cherry-pick", "revert", "am"})
SYMBOLIC_READ_OPTIONS = ("-q", "--quiet", "--short", "--recurse", "--no-recurse")
WAIT_NOTICE, WAIT_AGAIN = 2.0, 30.0  # seconds of waiting for the lock before one line says so, then how often


RESET_MODES = ("--soft", "--mixed", "--hard", "--merge", "--keep")


def writes_index(word, argv):
    """Return whether a command may take git's `index.lock`: the index-changing ones, less `reset --soft`, which never
    writes the index. The mode is the one git takes: the last of --soft, --mixed, --hard, --merge, --keep before a `--`
    (nothing after it is an option; `--so` is `--soft`). A `merge` that turns out to change nothing is not told apart
    from one that writes, so a real lock refuses it as well (the limit is in the rules)."""
    if word not in INDEX_WRITERS:
        return False
    if word != "reset" or word not in argv:
        return True
    rest = [str(item) for item in argv[argv.index(word) + 1:]]
    options = rest[:rest.index("--")] if "--" in rest else rest
    mode = None
    for item in options:
        for name in RESET_MODES:
            if item == name or (len(item) >= 4 and name.startswith(item) and item.startswith("--")):
                mode = name
    return mode != "--soft"


def is_read_form(word, argv):
    """Return whether this command cannot write: a reader, or the read form of `symbolic-ref` (one name and no -d or
    -m: `symbolic-ref HEAD`, `-q`, `--short`; whatever follows a `--` is a name, never an option)."""
    if word in READERS:
        return True
    if word != "symbolic-ref" or word not in argv:
        return False
    rest = [str(item) for item in argv[argv.index(word) + 1:]]
    options, names = (rest[:rest.index("--")], rest[rest.index("--") + 1:]) if "--" in rest else (rest, [])
    if any(item not in SYMBOLIC_READ_OPTIONS for item in options if item.startswith("-")):
        return False
    names = [item for item in options if not item.startswith("-")] + names
    return len(names) == 1


def take_lock(real, word, read_only=False):
    """Hold a lock, in the loop's home (never in the repository), for a command that may change the repository: two
    driver processes then write one after the other, as git's own `index.lock` makes them, instead of one finding at the
    end that the other changed what it was to write. Readers take none. Returns the open descriptor (None for a reader
    or where there is no flock); waits within the call's deadline."""
    if fcntl is None or word in READERS or read_only:
        return None
    folder = os.path.join(home(), "git-locks")
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
        name = hashlib.sha256(real.encode("utf-8", "surrogateescape")).hexdigest()[:24]
        descriptor = os.open(os.path.join(folder, name),
                             os.O_RDWR | os.O_CREAT | (0 if os.name == "nt" else os.O_NOFOLLOW), 0o600)
    except OSError as error:  # a folder or a link where the lock file should be
        raise NotSet(f"the lock file for {real} in {folder} cannot be opened ({error.strerror}); remove what is in "
                     "its place and run the step again.") from error
    began = time.monotonic()
    cap, said = began + GIT_LIMIT, 0.0  # a caller with no deadline of its own still never waits for ever
    try:
        while True:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return descriptor
            except OSError:
                check_deadline()
                waited = time.monotonic() - began
                if time.monotonic() > cap:
                    raise subprocess.TimeoutExpired("git", GIT_LIMIT)
                if waited >= WAIT_NOTICE and (not said or waited - said >= WAIT_AGAIN):
                    said = waited
                    sys.stderr.write(f"loop: git {word} waits for the lock file {os.path.join(folder, name)} (another "
                                     f"git command is changing {real}); waited {int(waited)} s\n")
                    sys.stderr.flush()
                time.sleep(0.02)
    except BaseException:
        os.close(descriptor)
        raise


def scan_index(data, hash_length=20):
    """Return (has a gitlink, has an unmerged path, read to the end) of git's index bytes (versions 2 to 4; the hash is
    20 bytes, 32 in a sha256 repository). A gitlink is a nested repository's commit: the commands that refresh the index
    would run `git status` inside it, with that repository's own config. An unmerged path (a stage over 0) is a
    conflict. An index it cannot read to the end says so: it is never taken for a conflict or for clean."""
    if data[:4] != b"DIRC" or len(data) < 12:
        return False, False, not data
    version, count = struct.unpack(">II", data[4:12])
    position, gitlink, unmerged, flag_at = 12, False, False, 40 + hash_length
    try:
        for _ in range(count):
            mode, = struct.unpack(">I", data[position + 24:position + 28])
            flags, = struct.unpack(">H", data[position + flag_at:position + flag_at + 2])
            gitlink = gitlink or mode >> 12 == 0o16
            unmerged = unmerged or bool(flags & 0x3000)
            head = position + flag_at + 2 + (2 if flags & 0x4000 else 0)
            if version == 4:
                while data[head] & 0x80:  # the offset-encoded count of bytes dropped from the previous name
                    head += 1
                position = data.index(b"\0", head + 1) + 1
            else:
                length = flags & 0xFFF
                end = head + length if length < 0xFFF else data.index(b"\0", head)
                position = position + ((end - position + 8) & ~7)
        if position + hash_length > len(data):
            return gitlink, unmerged, False
    except (struct.error, IndexError, ValueError):
        return gitlink, unmerged, False
    return gitlink, unmerged, True


class Snapshot:
    """One git command's private git folder. Git is given the checked config entries in its environment (never a config
    file: the folder's own `config` is an empty file made for the command), HEAD, refs, the index and a private object
    folder that reaches the real objects read-only through the environment. What the command changed is synced back
    through folder descriptors (no link followed at any level), never over a file that changed meanwhile.
    With `strict` False (a work checkout read only for a question) a setting outside the allow-list is dropped, not
    refused."""

    def __init__(self, top, word, strict=True, raw=False, read_only=False, writes=True):
        """Take the snapshot of the git folder of a repository (refusing any file that is not a regular file)."""
        folders = git_dirs(top, contained=strict)  # a user's own checkout (not strict) may keep its git dir elsewhere
        self.top, self.word, self.real, self.common = top, word, folders[0], folders[-1]
        if not strict:  # the user's own checkout may keep its git folder elsewhere, but never in a protected repository
            for place in folders:
                if specs_top(place) is not None or driver_checkout(place) is not None:
                    raise NotSet(OUTSIDE.format(top=top, where=place))
        self.writes = writes and word in INDEX_WRITERS  # whether a real index.lock refuses this command
        self.strict, self.raw = strict, raw  # raw: a diff that never looks into a work tree (see reads_no_work_tree)
        self.config = regular_bytes(os.path.join(self.common, "config"), top) or b""
        pairs = parsed_config(self.config)
        if pairs is None:
            raise NotSet(bytes_refusal(self.config, os.path.join(self.common, "config"), top, self.common))
        if strict:
            planted = bytes_refusal(self.config, os.path.join(self.common, "config"), top, self.common)
            if planted:
                raise NotSet(planted)
        self.entries = [(key, value) for key, value in pairs if ALLOWED_KEYS.match(key)
                        and not (LOCATES.match(key) and HELPER.search(value))]
        self.signature = config_signature(top)
        self.lock = take_lock(self.common, word, read_only)
        self.folder = tempfile.mkdtemp(prefix="loop-git-")
        self.originals, self.modes = {}, {}
        try:
            self.refuse_held_index()
            self.fill()
        except FileExistsError as error:  # another process wrote into the private folder before the loop did
            remove_private(self.folder)
            self.release()
            raise NotSet(f"git {word} in {top} is not run: something else wrote into the loop's private folder "
                         f"({error.filename}) while it was made; nothing was changed.") from error
        except BaseException:
            remove_private(self.folder)
            self.release()
            raise

    def refuse_held_index(self):
        """Refuse a command that changes the index while a real `index.lock` is there, as git itself does (the private
        copy has none, so git would not see it)."""
        lock = os.path.join(self.real, "index.lock")
        if self.writes and os.path.lexists(lock):
            raise NotSet(f"fatal: Unable to create '{lock}': File exists.\n\nAnother git process seems to be "
                         "running in this repository, e.g.\nan editor opened by 'git commit'. Please make sure all "
                         "processes\nare terminated then try again. If it still fails, a git process\nmay have crashed "
                         "in this repository earlier:\nremove the file manually to continue.")

    def remember_modes(self):
        """Note the mode of each work-tree file that is not an ordinary 0644 or 0755, for a command that may rewrite
        files, so a rollback puts it back (git writes a new file with the default mode)."""
        for folder, names, files in os.walk(self.top):
            check_deadline()
            names[:] = [name for name in names if name != ".git" and not os.path.islink(os.path.join(folder, name))]
            for name in files:
                path = os.path.join(folder, name)
                try:
                    info = os.lstat(path)
                except OSError:
                    continue
                if stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) not in (0o644, 0o755):
                    self.modes[path] = stat.S_IMODE(info.st_mode)
            if len(self.modes) > 100000:
                break

    def restore_modes(self):
        """Put back the modes noted before the command on the files that still exist."""
        for path, mode in self.modes.items():
            try:
                info = os.lstat(path)
                if stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) != mode:
                    os.chmod(path, mode)
            except OSError:
                pass

    def fill(self):
        """Copy what git needs into the private folder and remember each file as it was."""
        if self.word in MOVERS:
            self.remember_modes()
        root = os.open(self.folder, OPEN_DIR)
        real, common = os.open(self.real, OPEN_DIR), os.open(self.common, OPEN_DIR)
        try:
            # git's own config file: only the repository format (git reads that from the file alone: a sha256 repository
            # needs it); the other settings go in git's environment, so there is little to swap. The commands that need
            # the settings in the repository's own file (`git remote` ignores the others) get the checked bytes.
            self.create(root, "config", self.config if self.word in CONFIG_FILE_WORDS else self.skeleton())
            for name in SNAP_FILES:
                base = real if name in ("HEAD", "index") else common
                data = read_below(base, name, os.path.join(self.base(name), name))
                if name == "HEAD" and (data is None or not self.head_ok(data)):
                    raise NotSet(f"{os.path.join(self.real, 'HEAD')} is not `ref: refs/heads/<branch>` or a commit id "
                                 "the loop carries; no git runs in it.")
                self.originals[name] = data
                if (name == "index" and data and self.strict and self.word in GITLINK_WORDS
                        and not (self.word == "diff" and self.raw)):
                    gitlink, _, readable = scan_index(data, self.hash_length())
                    if not readable:
                        raise NotSet(f"git {self.word} in {self.top} is not run: the loop cannot read the index to the "
                                     "end (an object format or index version it does not know), so it cannot tell "
                                     "whether it holds a gitlink.")
                if (name == "index" and data and self.strict and self.word in GITLINK_WORDS
                        and not (self.word == "diff" and self.raw) and gitlink):
                    raise NotSet(f"git {self.word} in {self.top} is not run while the index holds a gitlink (a nested "
                                 "repository, a submodule): it would run `git status` inside it, with that "
                                 "repository's own config, and any answer without it would call a changed submodule "
                                 "clean.")
                if data is not None:
                    self.create(root, name, data)
                    kept = os.lstat(os.path.join(self.base(name), name))
                    os.utime(os.path.join(self.folder, name), ns=(kept.st_atime_ns, kept.st_mtime_ns))
            for name in shared_names(real, self.real):  # a split index's base (a link, pipe or big file: refused)
                data = read_below(real, name, os.path.join(self.real, name))
                self.originals[name] = data
                self.create(root, name, data)
                kept = os.lstat(os.path.join(self.real, name))
                os.utime(os.path.join(self.folder, name), ns=(kept.st_atime_ns, kept.st_mtime_ns))
            refs = open_below(common, "refs")
            try:
                for rel, data in walk_below(refs, os.path.join(self.common, "refs"), "refs/", not self.strict):
                    self.originals[rel] = data
                    self.create(root, rel, data)
            finally:
                os.close(refs)
            self.objects_info(common)
            for kind in ("heads", "tags"):
                self.mkdirs(root, f"refs/{kind}")
            self.mkdirs(root, "objects")
        finally:
            for descriptor in (root, real, common):
                os.close(descriptor)

    def objects_info(self, common):
        """Refuse a file of the real objects/info that is not a regular file (git reads `alternates` there)."""
        objects = open_below(common, "objects")
        try:
            if "info" in os.listdir(objects):
                info = open_below(objects, "info")
                try:
                    for name in os.listdir(info):
                        read_below(info, name, os.path.join(self.common, "objects", "info", name))
                finally:
                    os.close(info)
        finally:
            os.close(objects)

    def hash_length(self):
        """Return the bytes of one object name in this repository: 32 with extensions.objectformat sha256, else 20."""
        sha256 = any(key.lower() == "extensions.objectformat" and value.lower() == "sha256"
                     for key, value in self.entries)
        return 32 if sha256 else 20

    def skeleton(self):
        """Return the private config's bytes: the repository format version and the extensions, nothing else."""
        lines = ["[core]"]
        lines += [f"\trepositoryformatversion = {value}" for key, value in self.entries
                  if key.lower() == "core.repositoryformatversion"]
        lines.append("[extensions]")
        lines += [f"\t{key[len('extensions.'):]} = {value}" for key, value in self.entries
                  if key.lower().startswith("extensions.")]
        return ("\n".join(lines) + "\n").encode("utf-8")

    @staticmethod
    def head_ok(data):
        """Return whether HEAD's text is a symbolic ref the loop carries or a commit id."""
        found = HEAD_TEXT.match(data.decode("utf-8", "replace"))
        return bool(found) and (found.group(2) is not None or ref_ok(found.group(1)))

    def base(self, rel):
        """Return the real folder a file of the private folder belongs to: HEAD and the index to the git folder, the
        rest (config, refs, objects) to the common folder (the same unless a `commondir` names another)."""
        return self.real if in_git_folder(rel) else self.common

    def mkdirs(self, root, rel):
        """Make the folders of a relative path below the private folder's descriptor, one component at a time."""
        chain = [root]
        try:
            for name in rel.split("/"):
                try:
                    os.mkdir(name, 0o700, dir_fd=chain[-1])
                except FileExistsError:
                    pass
                chain.append(open_below(chain[-1], name))
        finally:
            for descriptor in chain[1:]:
                os.close(descriptor)

    def create(self, root, rel, data):
        """Create one file of the private folder (it must not exist: O_EXCL, no link followed)."""
        if "/" in rel:
            self.mkdirs(root, rel.rpartition("/")[0])
        chain = [root]
        try:
            for name in rel.split("/")[:-1]:
                chain.append(open_below(chain[-1], name))
            descriptor = os.open(rel.rsplit("/", 1)[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
                                 dir_fd=chain[-1])
            try:
                os.write(descriptor, data)
            finally:
                os.close(descriptor)
        finally:
            for descriptor in chain[1:]:
                os.close(descriptor)

    def env(self):
        """Return the environment variables that point git at the private folder, with the checked config entries."""
        exclude = os.path.join(self.common, "info", "exclude")
        entries = [*self.entries, *([("core.excludesfile", exclude)] if os.path.isfile(exclude) else [])]
        entries.extend((("gc.auto", "0"), ("maintenance.auto", "false"), ("submodule.recurse", "false")))
        found = {"GIT_DIR": self.folder, "GIT_WORK_TREE": self.top, "GIT_OBJECT_DIRECTORY":
                 os.path.join(self.folder, "objects"), "GIT_ALTERNATE_OBJECT_DIRECTORIES":
                 os.path.join(self.common, "objects"), "GIT_OPTIONAL_LOCKS": "0",
                 "GIT_CONFIG_COUNT": str(len(entries))}
        for number, (key, value) in enumerate(entries):
            found[f"GIT_CONFIG_KEY_{number}"], found[f"GIT_CONFIG_VALUE_{number}"] = key, value
        return found

    def private_now(self):
        """Return {relative name: bytes} of every file git may have changed in the private folder (config excepted)."""
        root = os.open(self.folder, OPEN_DIR)
        now = {}
        try:
            for name in shared_names(root, self.folder):  # first: a written index never names a shared index not there
                now[name] = read_below(root, name, os.path.join(self.folder, name))
            for name in SNAP_FILES:
                now[name] = read_below(root, name, os.path.join(self.folder, name))
            refs = open_below(root, "refs")
            try:
                for rel, data in walk_below(refs, os.path.join(self.folder, "refs"), "refs/"):
                    now[rel] = data
            finally:
                os.close(refs)
        finally:
            os.close(root)
        return now

    def sync(self, rel, new, descriptor, apply=True):
        """Check what the command changed in one file against the real git folder (never over a newer change) and, with
        apply, write it back; without apply only the checks run."""
        before = self.originals.get(rel)
        if new == before:
            return
        names = rel.split("/")
        current = None
        try:
            parent = descriptor
            opened = []
            try:
                for name in names[:-1]:
                    parent = open_below(parent, name)
                    opened.append(parent)
                current = read_below(parent, names[-1], os.path.join(self.base(rel), rel))
            except NotSet:
                if before is not None:
                    raise
            finally:
                for item in opened:
                    os.close(item)
        except FileNotFoundError:
            current = None
        if current != before:
            where = os.path.join(self.base(rel), rel)
            raise NotSet(f"{where} changed while git ran in {self.top}, so what the command did to it is not applied; "
                         "run the step again.")
        text = (new or b"").decode("utf-8", "replace")
        if rel.startswith("refs/") and new is not None and not (re.match(r"^[0-9a-f]{40,64}\n?$", text)
                                                                or self.head_ok(new)):
            raise NotSet(f"git wrote {rel} in a form the loop does not carry; nothing was applied.")
        if rel == "HEAD" and (new is None or not self.head_ok(new)):
            raise NotSet("git wrote a HEAD the loop does not carry; nothing was applied.")
        if apply:
            write_below(descriptor, rel, new, self.base(rel))

    def objects(self, common):
        """Copy the objects the command wrote into the real object folder through descriptors (no link followed at any
        level; names checked; an existing file kept)."""
        folder = os.open(self.folder, OPEN_DIR)
        try:
            root = open_below(folder, "objects")
        finally:
            os.close(folder)
        target = open_below(common, "objects")
        try:
            for name in sorted(os.listdir(root)):
                if name == "info" or not (name == "pack" or re.match(r"^[0-9a-f]{2}$", name)):
                    continue  # a lock or a temporary file git left (maintenance.lock) is no object
                try:
                    info = os.lstat(name, dir_fd=root)
                except FileNotFoundError:
                    continue
                if not stat.S_ISDIR(info.st_mode):
                    raise NotSet(f"{self.folder}/objects/{name} is {_kind(info.st_mode)}; nothing was applied.")
                self.copy_folder(root, target, name, PACKED if name == "pack" else LOOSE)
        finally:
            os.close(root)
            os.close(target)

    @staticmethod
    def stream(source, leaf, target, temporary, shown):
        """Copy one regular file between two open folders in chunks (an object has no size cap): no link followed, a
        pipe or other special file refused, the copy written under a temporary name."""
        try:
            reading = os.open(leaf, READ_FLAGS, dir_fd=source)
        except FileNotFoundError:
            return
        except OSError as error:
            raise NotSet(f"{shown} is a link or not a regular file ({error.strerror}); nothing was applied.") from error
        try:
            if not stat.S_ISREG(os.fstat(reading).st_mode):
                raise NotSet(f"{shown} is not a regular file; nothing was applied.")
            writing = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o444, dir_fd=target)
            try:
                while True:
                    check_deadline()
                    chunk = os.read(reading, 1 << 20)
                    if not chunk:
                        break
                    os.write(writing, chunk)
            finally:
                os.close(writing)
        finally:
            os.close(reading)

    def copy_folder(self, source, target, name, pattern):
        """Copy the regular files of one object folder whose names match the pattern; a link anywhere is refused."""
        fresh = open_below(source, name)
        try:
            try:
                os.mkdir(name, 0o755, dir_fd=target)
            except FileExistsError:
                pass
            there = open_below(target, name)
            try:
                for leaf in sorted(os.listdir(fresh), key=lambda item: item.endswith(".idx")):
                    if not pattern.match(f"{name}/{leaf}"):
                        continue
                    check_deadline()
                    temporary = f".loop-{uuid.uuid4().hex[:10]}"
                    self.stream(fresh, leaf, there, temporary, f"{self.folder}/objects/{name}/{leaf}")
                    try:
                        os.stat(leaf, dir_fd=there, follow_symlinks=False)
                        os.unlink(temporary, dir_fd=there)  # already there: keep it
                    except FileNotFoundError:
                        os.rename(temporary, leaf, src_dir_fd=there, dst_dir_fd=there)
            finally:
                os.close(there)
        finally:
            os.close(fresh)

    def abort(self, state):
        """Undo a merge, rebase, cherry-pick or revert that stopped, in the private folder."""
        word = {"MERGE_HEAD": "merge", "CHERRY_PICK_HEAD": "cherry-pick", "REVERT_HEAD": "revert"}.get(state, "rebase")
        env = {**specs_env(), "XDG_CONFIG_HOME": os.devnull, **self.env(), **LOCAL_ONLY}
        RAW_RUN(["git", "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}", "-C", self.top, word,
                 "--abort"], capture_output=True, check=False, timeout=GIT_LIMIT, env=env)
        self.restore_modes()

    def private_config(self):
        """Return what the command wrote into the private config (only the settings it changed), or None."""
        return regular_bytes(os.path.join(self.folder, "config"), self.top)

    def merged_config(self, written):
        """Return the real config's bytes with the settings the command wrote applied (a bad key is refused)."""
        planted = bytes_refusal(written, os.path.join(self.folder, "config"), self.top, self.common)
        if planted:
            raise NotSet(planted)
        with tempfile.TemporaryDirectory() as scratch:
            copy = os.path.join(scratch, "config")
            with open(copy, "wb") as handle:
                handle.write(self.config)
            seen = set()
            for key, value in parsed_config(written) or []:
                flag = "--add" if key in seen else "--replace-all"
                seen.add(key)
                done = RAW_RUN(["git", "-c", "core.fsmonitor=false", "config", "--file", copy, flag, key, value],
                               capture_output=True, check=False, timeout=30, env=specs_env())
                if done.returncode != 0:
                    raise NotSet(f"git config could not apply {key} from the command; nothing was applied.")
            with open(copy, "rb") as handle:
                return handle.read()

    def resolve(self, files):
        """Return the commit HEAD names in a {relative name: bytes} map of git's files (a branch looked up in the refs,
        then in packed-refs), None when it cannot be told."""
        head = (files.get("HEAD") or b"").decode("utf-8", "replace").strip()
        if not head.startswith("ref: "):
            return head or None
        name = head[5:]
        found = (files.get(name) or b"").decode("utf-8", "replace").strip()
        if found:
            return found
        for line in (files.get("packed-refs") or b"").decode("utf-8", "replace").splitlines():
            if line.endswith(" " + name):
                return line.split(" ", 1)[0]
        return None

    def rollback(self):
        """Undo what git did to the work tree when its result cannot be applied: where the command moved HEAD, put the
        work tree and the (private) index back to the commit HEAD was at, keeping any local change (`reset --keep`)."""
        try:
            before, after = self.resolve(self.originals), self.resolve(self.private_now())
            if before and before != after:
                env = {**specs_env(), "XDG_CONFIG_HOME": os.devnull, **self.env(), **LOCAL_ONLY}
                RAW_RUN(["git", "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}", "-C", self.top,
                         "reset", "--keep", "-q", before], capture_output=True, check=False, timeout=GIT_LIMIT, env=env)
        except (NotSet, OSError, subprocess.SubprocessError):
            pass  # nothing more can be done: the refusal that follows names what was left
        self.restore_modes()

    def undone(self):
        """Return what can be said after an undo: checked against the state before the command, never assumed."""
        folder = os.open(self.folder, OPEN_DIR)
        try:
            index = read_below(folder, "index", os.path.join(self.folder, "index")) or b""
        finally:
            os.close(folder)
        clean = scan_index(index, self.hash_length())[1:] == (False, True)
        now = self.private_now()
        same = all(now.get(name) == data for name, data in self.originals.items()
                   if name != "config" and name != "index")
        if clean and same:
            return ("no path is unmerged and HEAD and the refs are as before (checked); nothing it did is applied. The "
                    "work tree was reset by git, not compared file by file.")
        return ("the undo could not be verified (an unmerged path, a moved HEAD or a changed ref is left in the "
                "private copy); nothing it did is applied, and the work tree was not verified: look at it before "
                "you go on.")

    def undo_unmerged(self):
        """Undo a command that left unmerged paths and no state file to abort from, in the private folder."""
        env = {**specs_env(), "XDG_CONFIG_HOME": os.devnull, **self.env(), **LOCAL_ONLY}
        RAW_RUN(["git", "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}", "-C", self.top, "reset",
                 "--merge", "-q"], capture_output=True, check=False, timeout=GIT_LIMIT, env=env)
        self.restore_modes()

    def finish(self):
        """Apply what the command changed (a config only if its settings pass the allow-list), then delete the folder.
        The objects are copied first and every change is checked before one is written, so a refusal at any point leaves
        no ref, HEAD or index that names an object that is not there, and the work tree is put back by `rollback`."""
        try:
            replaced = config_signature(self.top) != self.signature
            left = [name for name in IN_PROGRESS if os.path.lexists(os.path.join(self.folder, name))]
            if left:
                self.abort(left[0])
                raise NotSet(f"git {self.word} in {self.top} stopped with {left[0]} in progress (a conflict). It was "
                             f"aborted in the loop's private copy of the git folder, which cannot carry that state "
                             f"back: {self.undone()}")
            if replaced:
                QUARANTINED.add(self.top)
                grown = [path for path in (os.path.join(base, "config") for base in {self.real, self.common})
                         if os.path.exists(path) and os.lstat(path).st_size > READ_LIMIT]
                what = (f"a config of the repository exceeds {READ_LIMIT} bytes" if grown
                        else CHANGED_WHILE)
                self.rollback()
                raise NotSet(f"{what} {self.top}")
            folder = os.open(self.folder, OPEN_DIR)
            try:
                after = read_below(folder, "index", os.path.join(self.folder, "index")) or b""
            finally:
                os.close(folder)
            if after != (self.originals.get("index") or b""):
                _, unmerged, readable = scan_index(after, self.hash_length())
                if not readable:
                    self.rollback()
                    raise NotSet(f"git {self.word} in {self.top} wrote an index the loop cannot read to the end, so "
                                 "what it did cannot be checked and nothing is applied; HEAD was put back "
                                 "where it was, the work tree was not verified: look at it "
                                 "before you run the step again.")
                if unmerged:
                    self.undo_unmerged()
                    raise NotSet(f"git {self.word} in {self.top} left unmerged paths (a conflict, `merge --squash` "
                                 f"included); `reset --merge` was run in the loop's private copy and {self.undone()}")
            real, common = os.open(self.real, OPEN_DIR), os.open(self.common, OPEN_DIR)
            try:
                try:
                    self.objects(common)
                    changes = self.changes(real, common)
                    changes.sort(key=lambda change: change[1] is not None)  # removals first (a branch becomes a folder)
                    for rel, data, descriptor in changes:
                        self.sync(rel, data, descriptor, apply=False)
                    for rel, data, descriptor in changes:
                        self.sync(rel, data, descriptor)
                except (NotSet, OSError):
                    self.rollback()
                    raise
            finally:
                os.close(real)
                os.close(common)
        finally:
            self.discard()

    def changes(self, real, common):
        """Return [(relative name, new bytes or None, real folder descriptor)] of every file the command changed, the
        config first (refused when its settings are outside the allow-list)."""
        found = []
        written = self.private_config() or b""
        base = self.config if self.word in CONFIG_FILE_WORDS else self.skeleton()
        if written.strip() and written != base:
            if self.word in CONFIG_FILE_WORDS:
                planted = bytes_refusal(written, os.path.join(self.folder, "config"), self.top, self.common)
                if planted:
                    raise NotSet(planted)
                merged = written
            else:
                merged = self.merged_config(written)
            self.originals["config"] = self.config
            found.append(("config", merged, common))
        now = self.private_now()
        for rel, data in now.items():
            found.append((rel, data, real if in_git_folder(rel) else common))
        for rel in set(self.originals) - set(now) - {"config"}:
            if not SHARED.match(rel):  # a shared index git dropped is left: the real index may still name it
                found.append((rel, None, real if in_git_folder(rel) else common))
        return found

    def release(self):
        """Let go of the command's lock."""
        if self.lock is not None:
            os.close(self.lock)  # closing drops the flock
            self.lock = None

    def discard(self):
        """Delete the private folder and let go of the lock."""
        SNAPSHOTS.pop(self.folder, None)
        remove_private(self.folder)
        self.release()


def ender(made):
    """Return end(ok): the call that syncs back (ok) or drops the snapshots made since `made` (the SNAPSHOTS keys taken
    before harden ran), a no-op when none was made. A caller runs the process, then calls end(True) or end(False)."""
    mine = [SNAPSHOTS[key] for key in set(SNAPSHOTS) - made]

    def end(ok=True):
        """End the command: apply what it changed to the repository, or discard it."""
        for snapshot in mine:
            snapshot.finish() if ok else snapshot.discard()
    return end


atexit.register(lambda: [snapshot.discard() for snapshot in list(SNAPSHOTS.values())])


def config_signature(top):
    """Return what identifies a repository's config files on disk (inode, size, times), to compare before and after."""
    found = []
    try:
        folders = git_dirs(top)
    except NotSet:
        return None
    for base in folders:
        for name in CONFIG_FILES:
            try:
                info = os.lstat(os.path.join(base, name))
                found.append((base, name, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
            except OSError:
                found.append((base, name, None))
    return found


NO_REPLACE = ("--no-replace-objects",)  # git then reads the real objects: a replace ref swaps none
# git 2.43 still reads info/grafts, which also swaps a commit's parents; a file that cannot exist (not the null device
# itself: git then prints a deprecation hint on every call)
NO_GRAFTS = {"GIT_GRAFT_FILE": os.path.join(os.devnull, "grafts")}


def run_in(repo, args, *, flags=(), env=None, extra=None, programs=False, **options):
    """Run git (subprocess.run) on a repo with `args` after `-C repo`; in a specs repo or a driver verify checkout it is
    hardened as harden says (no hooks, no program, a cleaned environment) and runs on a private snapshot of the git
    folder, so git never re-opens the repository's own config. `flags` go before -C; `env` replaces the environment;
    `extra` is added to it after the cleaning. With `programs` the call also runs none of the programs the repository's
    config names (harden's `programs`), and `args` get --no-ext-diff and --no-textconv after a diff-like verb
    (loop_md.no_programs). A refusal raises NotSet."""
    args = loop_md.no_programs(args) if programs else list(args)
    watched = driver_checkout(repo) is not None or specs_top(repo) is not None
    if not watched:
        argv, full = harden(["git", *flags, "-C", repo, *args], None, env, extra, snapshot=True,
                            programs=(repo, args) if programs else None)
        try:
            return subprocess.run(argv, env=full, **options)
        except FileNotFoundError:
            raise loop_md.GitMissing(loop_md.NO_GIT) from None
    started = time.monotonic()
    limit = options.pop("timeout", None) or GIT_LIMIT  # the whole call: snapshot, git and sync-back
    until = min([started + limit, *DEADLINE])  # the caller's own deadline (the gate's clock) counts too
    DEADLINE.append(until)
    try:
        made = set(SNAPSHOTS)
        argv, full = harden(["git", *flags, "-C", repo, *args], None, env, extra, snapshot=True,
                            programs=(repo, args) if programs else None)
        end = ender(made)
        try:
            check_deadline()
            done = subprocess.run(argv, env=full, timeout=max(until - time.monotonic(), 0.001), **options)
        except FileNotFoundError:
            end(False)
            raise loop_md.GitMissing(loop_md.NO_GIT) from None
        except BaseException:
            end(False)
            raise
        end(True)
        return done
    finally:
        DEADLINE.pop()


def asked_git(repo, *args):
    """Run a git command and return its finished process; while the gate's hook runs, each question is asked once."""
    def ask():
        """Run git once (with hooks off in a specs repo, outside the gate's own questions)."""
        return run_in(repo, args, capture_output=True, text=True, encoding="utf-8", errors="surrogateescape",
                      check=False, timeout=120)
    if GIT_CACHE is None:
        return ask()
    key = (repo, args)
    if key not in GIT_CACHE:
        GIT_CACHE[key] = ask()
    return GIT_CACHE[key]


def git(repo, *args):
    """Return a git command's output stripped, or None when it fails."""
    result = asked_git(repo, *args)
    return result.stdout.strip() if result.returncode == 0 else None


def run_git(repo, *args):
    """Run a git command and return (exit code, output, error text), so a failure is never read as an empty answer."""
    result = asked_git(repo, *args)
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def production_root(repo):
    """Return the top folder of the production repo, or None outside a repository."""
    root = git(repo, "rev-parse", "--show-toplevel")
    return os.path.realpath(root) if root else None


def origin_key(url):
    """Return host/path for an origin URL read exactly one way, or None when it reads two ways or none."""
    url = re.sub(r"^[\w+.-]+::", "", url.strip())
    scheme = re.match(r"[A-Za-z][A-Za-z0-9+.-]*://", url)
    url = url[scheme.end():] if scheme else url
    if url[:1] in ("/", "."):
        found = url  # a local path has no userinfo to read
    else:
        host = r"[A-Za-z0-9.-]+(?::\d+)?"
        scp = "" if scheme else r"|[A-Za-z0-9.-]+:"
        bare = re.match(rf"(?:{host}(?=[/?#]|$){scp})", url) and "@" not in re.split(r"[/?#]", url, maxsplit=1)[0]
        users = [m.end() for m in re.finditer("@", url) if re.match(rf"(?:{host}/{scp})", url[m.end():])]
        if bool(bare) == bool(users):
            return None
        found = url if bare else url[users[-1]:]
        found = found.replace(":", "/", 1) if users and not scheme else found
    return re.sub(r"\.git$", "", re.sub(r"[?#].*$", "", found).strip("/")).lower()


def project_key(root):
    """Return what identifies the production repo: its origin as host/owner/name, or its path when it has none."""
    url = git(root, "remote", "get-url", "origin")
    return (origin_key(url) if url else None) or root


def load():
    """Return the person's saved links from production repos to specs repos."""
    path = os.path.join(home(), "repos.json")
    if not os.path.exists(path):
        return {"projects": {}}
    try:
        with open(path, encoding="utf-8") as handle:
            saved = json.load(handle)
    except (OSError, ValueError) as error:
        raise Unreadable(f"cannot read the saved links {path} ({error}); {REPAIR}") from error
    if not isinstance(saved, dict):
        raise Unreadable(f"the saved links {path} hold no object; {REPAIR}")
    saved.setdefault("projects", {})
    entries = saved["projects"]
    if not isinstance(entries, dict) or not all(isinstance(entry, dict) for entry in entries.values()) \
            or not isinstance(saved.get("default", ""), str):
        raise Unreadable(f"the saved links {path} are not the shape loop_paths.py writes; {REPAIR}")
    return saved


def configured(repo):
    """Say whether a specs repo is named for this production repo, whatever its project folder holds.

    The gate asks this to know a repo: a folder with two spec numbers, or a claim or settings file that names
    another repo, keeps it known (every check then refuses), and saved links that cannot be read count as set.
    """
    root = production_root(repo)
    if root is None:
        return False
    try:
        saved = load()
    except Unreadable:
        return True
    key = project_key(root)
    entry = saved["projects"].get(key) or saved_by_folder(saved, root)
    path = next((value for value in (os.environ.get(ENV_SPECS), entry.get("specs"), saved.get("default"))
                 if value), None)
    if not path:
        return False
    path = os.path.realpath(os.path.expanduser(str(path)))
    return not (path == root or path.startswith(root + os.sep))


def folder_owner(settings):
    """Return the production key the folder's settings file names; None for no line, a placeholder or plain words."""
    try:
        with open(settings, encoding="utf-8") as handle:
            found = OWNER.search(handle.read())
    except FileNotFoundError:
        return None
    except OSError as error:
        raise NotSet(f"cannot read {settings}: {error.strerror}") from error
    value = found.group(1).split("·")[0].strip().strip("`").rstrip("/") if found else ""
    return value if "/" in value and not value.startswith("[") and " " not in value else None


def folder_claim(folder):
    """Return the production key the project folder was claimed for on first use, or None when it is unclaimed."""
    try:
        with open(os.path.join(folder, CLAIM), encoding="utf-8") as handle:
            text = handle.read()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise NotSet(f"cannot read {os.path.join(folder, CLAIM)}: {error.strerror}") from error
    if text and not text.endswith("\n"):
        raise NotSet(f"{os.path.join(folder, CLAIM)} is cut short, so its owner is unknown; delete it and run again")
    return text.strip() or None


def claim_folder(paths):
    """Claim an unclaimed project folder for this production repo; return the claim file when it was written."""
    if folder_claim(paths["folder"]) is not None:
        return None
    os.makedirs(paths["folder"], exist_ok=True)
    path = os.path.join(paths["folder"], CLAIM)
    write_atomic(path, paths["key"] + "\n")
    return path


def same_repo(owner, key):
    """Say whether a settings file's production repo is this one: the key itself, or its trailing owner/name."""
    owner, key = owner.lower(), key.lower()
    return owner == key or key.endswith("/" + owner)


def saved_by_folder(saved, root):
    """Return the entry saved for this folder under an earlier key (an origin remote added since), or nothing."""
    return next((entry for entry in saved["projects"].values() if entry.get("root") == root), {})


def resolve(repo, specs=None):
    """Return the paths for the production repo: its project name, specs repo, project folder and settings file."""
    paths = locate(repo, specs)
    spec_folders(paths["folder"])
    return paths


def locate(repo, specs=None, owners=True):
    """Return the paths as resolve does, without checking the spec folders already in the project folder.

    Without owners, a claim or settings file that names another repo is not checked either.
    """
    root = production_root(repo)
    if root is None:  # a recorded folder-mode folder stands where the git repo does
        return folder_context.locate(sys.modules[__name__], repo, specs, owners)
    key, saved = project_key(root), load()
    entry = saved["projects"].get(key) or saved_by_folder(saved, root)
    choices = (
        (specs, "--specs"),
        (os.environ.get(ENV_SPECS), ENV_SPECS),
        (entry.get("specs"), "saved for this repo"),
        (saved.get("default"), "saved default"),
    )
    path, source = next(((value, where) for value, where in choices if value), (None, None))
    if path is None:
        raise NotSet(f"no specs repo is set for {key}; run: loop_paths.py set --specs <folder of the specs repo>")
    path = os.path.realpath(os.path.expanduser(path))
    if path == root or path.startswith(root + os.sep):
        raise NotSet(f"the specs repo {path} is inside the production repo {root}; specs live outside it")
    if is_home_or_records(path):
        raise NotSet(f"the specs repo {path} is the loop's own folder or its driver records ({home()}); "
                     "choose another folder")
    name = entry.get("name") or os.path.basename(key)
    folder = os.path.join(path, name)
    settings = os.path.join(folder, SETTINGS)
    for owner in (folder_claim(folder), folder_owner(settings)) if owners else ():
        if owner and not same_repo(owner, key) and owner.rstrip("/") != root.rstrip("/"):
            raise NotSet(
                f"{folder} belongs to the production repo {owner}, not {key}; choose another folder for this one: "
                f"loop_paths.py set --specs {path} --name <name>"
            )
    return {
        "production": root, "key": key, "project": name, "specs": path, "folder": folder,
        "settings": settings, "source": source, "layout": layout_of(folder),
    }


def parse_item(text, label):
    """Return the item.json in a text as a dict; raise NotSet, naming label, when it is not one."""
    try:
        item = json.loads(text)
    except ValueError as error:
        raise NotSet(f"cannot read {label}: {error}") from error
    shaped = isinstance(item, dict) and set(item) == {"item", "base", "approval"}
    if not shaped or not all(isinstance(value, str) for value in item.values()):
        raise NotSet(f"{label} must hold exactly item, base and approval, each a string")
    named = ((ITEM_ID, "item"), (PROJECT_BRANCH, "base"), (APPROVAL, "approval"))
    if not all(pattern.match(item[key]) for pattern, key in named):
        raise NotSet(f"{label} names an item like W012, a base like project/[slug] and a sha256 approval")
    return item


def read_item(folder):
    """Return the spec folder's item.json as a dict, None when it has none; a malformed one raises NotSet."""
    path = os.path.join(folder, ITEM) if folder else ""
    if not path or not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            return parse_item(handle.read(), path)
    except (OSError, ValueError) as error:
        raise NotSet(f"cannot read {path}: {error}") from error


def approval_hash(paths):
    """Return the sha256 of the project folder's project/approval.json, or None when it is not there."""
    try:
        with open(os.path.join(paths["folder"], "project", "approval.json"), "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def write_item(folder, item):
    """Write the item.json that makes a spec folder an item of a project; return its path."""
    path = os.path.join(folder, ITEM)
    write_atomic(path, json.dumps(item, indent=2, sort_keys=True) + "\n")
    return path


def numbered(folder):
    """Return (spec number, folder name) for every spec folder in the project folder, duplicates included."""
    if not os.path.isdir(folder):
        return []
    names = sorted(name for name in os.listdir(folder) if os.path.isdir(os.path.join(folder, name)))
    return [(int(SPEC_FOLDER.match(name).group(1)), name) for name in names if SPEC_FOLDER.match(name)]


def spec_folders(folder):
    """Return {spec number: folder name} for the specs in the project folder; two with one number is an error."""
    found = {}
    for number, name in numbered(folder):
        if number in found:
            raise NotSet(
                f"two spec folders in {folder} share the number {number:03d}: {found[number]} and {name}; "
                "give one of them another number"
            )
        found[number] = name
    return {SPEC_FOLDER.match(name).group(1): name for name in found.values()}


def spec_dir(paths, number):
    """Return the folder of the spec with this number, or None when there is none."""
    wanted = int(number)
    name = next((name for found, name in spec_folders(paths["folder"]).items() if int(found) == wanted), None)
    return os.path.join(paths["folder"], name) if name else None


class Ambiguous(NotSet):
    """Two folders in different splits carry one feature name; nothing may pick one."""


def valid_split_name(name):
    """Say whether a name may be a new split: the split grammar, not reserved, and not a layout-1 spec folder's."""
    return bool(SPLIT_NAME.match(name)) and not reserved_name(name) and not SPEC_FOLDER.match(name)


def reserved_name(name):
    """Say whether a split or feature name is one the layout keeps for itself (a folder it uses, or a device name)."""
    return name in RESERVED or name.startswith("repair-")


def layout_of(folder):
    """Return 2 for a project folder with the layout marker, 1 for one with a project/ or NNN-* folder, else None.

    A folder with the marker and a layout-1 folder too is mixed: it raises NotSet, never a guess.
    """
    marker = os.path.join(folder, LAYOUT)
    try:
        with open(marker, encoding="utf-8") as handle:
            text = handle.read().strip()
    except FileNotFoundError:
        text = None
    except OSError as error:
        raise NotSet(f"cannot read {marker}: {error.strerror}") from error
    names = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
    legacy = any(os.path.isdir(os.path.join(folder, name)) and (name == "project" or SPEC_FOLDER.match(name))
                 and not os.path.isfile(os.path.join(folder, name, SPLIT_FILE)) for name in names)
    if text is None:
        return 1 if legacy else None
    if text != LAYOUT_LINE:
        raise NotSet(f"{marker} says {text!r}; this loop reads only {LAYOUT_LINE!r}")
    if legacy:
        raise NotSet(f"{folder} has the layout-2 marker and also a project/ or NNN-* folder (layout 1); "
                     "it is a mixed folder and nothing guesses which layout is meant")
    return 2


def child_dirs(folder, marker):
    """Return {name: path} for the real direct child folders of folder that hold a file named marker."""
    if not os.path.isdir(folder):
        return {}
    found = {}
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if not name.startswith(".") and os.path.isdir(path) and not os.path.islink(path) \
                and os.path.isfile(os.path.join(path, marker)):
            found[name] = path
    return found


def split_dirs(paths):
    """Return {split name: folder} for every direct child of the project folder that holds split.md."""
    return child_dirs(paths["folder"], SPLIT_FILE)


def feature_dirs(paths):
    """Return [(feature name, split name, folder)] for every folder with a feature.md in a split, duplicates too."""
    return [(name, split, path) for split, folder in split_dirs(paths).items()
            for name, path in child_dirs(folder, FEATURE_FILE).items()]


def feature_dir(paths, name):
    """Return the one folder of the feature with this name, None when there is none; two of them raise Ambiguous."""
    found = [path for found_name, _, path in feature_dirs(paths) if found_name == name]
    if len(found) > 1:
        where = ", ".join(loop_md.clean_text(one) for one in found)
        raise Ambiguous(f"duplicate feature name {loop_md.clean_text(name)}: {where}; keep one of them")
    return found[0] if found else None


def split_kind(folder):
    """Return 'project' or 'single', the kind split.md in this split folder names; anything else raises NotSet."""
    path = os.path.join(folder, SPLIT_FILE)
    try:
        with open(path, encoding="utf-8") as handle:
            found = SPLIT_KIND.search(handle.read())
    except OSError as error:
        raise NotSet(f"cannot read {path}: {error.strerror}") from error
    if not found:
        raise NotSet(f"{path} must hold a line 'kind: project' or 'kind: single'")
    return found.group(1)


def run_key(paths, split):
    """Return the one name the driver's lock, hash record, session folder and stop file of a split are filed under."""
    if not SPLIT_NAME.match(split):
        raise NotSet(f"{split!r} is not a split name (lowercase letters, digits and single hyphens)")
    tag = hashlib.sha256(os.path.join(paths["folder"], split).encode("utf-8")).hexdigest()[:10]
    return f"{paths['project']}-{split}-{tag}"


def approved_content(path):
    """Return the sha256 of the files map in an approval.json (what was approved, not who or when); None if missing."""
    try:
        with open(path, encoding="utf-8") as handle:
            approval = json.load(handle)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise NotSet(f"cannot read {path}: {error}") from error
    files = approval.get("files") if isinstance(approval, dict) else None
    if not isinstance(files, dict) or not all(isinstance(key, str) and isinstance(value, str)
                                              and APPROVAL.match(value) for key, value in files.items()):
        raise NotSet(f"{path} holds no files map of file names to sha256 hashes")
    return hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def show(args):
    """Print where this production repo's specs live."""
    try:
        paths = resolve(args.repo, args.specs)
    except NotSet as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    numbers = [int(number) for number in spec_folders(paths["folder"])]
    for label, value in (
        ("production repo", paths["production"]),
        ("production key", paths["key"]),
        ("project", paths["project"]),
        ("specs repo", f"{paths['specs']} ({paths['source']})"),
        ("project folder", paths["folder"]),
        ("settings file", paths["settings"]),
        ("specs so far", str(len(numbers))),
        ("next spec number", f"{max(numbers, default=0) + 1:03d}"),
    ):
        print(f"{label}: {value}")
    return 0


def identity(args):
    """Refuse when git can name no author or committer in the production clone or the specs clone."""
    try:
        paths = resolve(args.repo, args.specs)
    except NotSet as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if paths.get("folder_mode"):  # no git: nothing to check, and it says so rather than passing
        return print(folder_context.NO_IDENTITY) or 0
    missing = [f"{label} clone {path}: git has no {role.lower()} identity ({error or 'unknown'})"
               for label, path in (("production", paths["production"]), ("specs", paths["specs"]))
               for role in ("AUTHOR", "COMMITTER") for code, _, error in [run_git(path, "var", f"GIT_{role}_IDENT")]
               if code != 0]
    if missing:
        print(f"git identity: REFUSED ({len(missing)} missing)")
        for line in missing:
            print(f"- {line}")
        print("Commit nothing as the agent. Ask the person to run in that clone: "
              'git config user.name "Their Name" && git config user.email "them@example.com"')
        return 1
    print("git identity: pass (git names an author and a committer in the production clone and the specs clone)")
    return 0


FOLDER_MODE = "folder-mode.json"
FOLDER_NOTICE = (
    "folder mode (best-effort): this folder is not under git. It does NOT refuse a change to your files when it is "
    "written: a change is found only when a snapshot is compared at a stage end, and a change made and put back in "
    "between is not seen. The session hook does refuse, as in git mode, a write to the loop's own state files "
    "(approval.json, status.json, tests-lock.json, item.json) and a delete of a folder that holds them, but only in "
    "the folder that `set --folder <folder> --specs-folder <specs>` names, and it reads no PowerShell; every guard "
    "that needs git (push, merge and commit rules, hooks) is absent.\n"
    "The snapshot store is files the writer of this folder may be able to write too, so it proves nothing until you "
    "keep the anchor.\n"
    "Keep the anchor: after each snapshot run `python3 folder_backend.py --state {state} head`, copy the hash it "
    "prints somewhere the writer of this folder cannot write (a note on paper, another machine), and pass it to "
    "`loop_paths.py folder-check --folder {folder} --anchor <hash>`. With no anchor, or a wrong one, "
    "folder-check refuses: it exits 2.\n"
    "Limit: a snapshot labelled \"tests lock\" is only a label. The tests lock cannot tell one written by "
    "`check_tests_locked.py lock` from one taken by hand with `folder_backend.py snapshot --label`, so a copied spec "
    "folder whose lock and test were edited, then snapshotted with that label, verifies ok at the copy's path. "
    "The anchor does not catch it: the log was extended, not rewritten.")


class CannotCheck(Exception):
    """Folder mode could not check: one line, exit 2."""


def folder_records():
    """Return the saved folder-mode records: {real folder path: {"state": real state path}}."""
    path = os.path.join(home(), FOLDER_MODE)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as handle:
            saved = json.load(handle)
    except (OSError, ValueError) as error:
        raise CannotCheck(f"cannot read the folder-mode record {path}: {error}") from error
    if not isinstance(saved, dict) or not all(isinstance(v, dict) and isinstance(v.get("state"), str)
                                              for v in saved.values()):
        raise CannotCheck(f"the folder-mode record {path} is not the shape loop_paths.py writes")
    return saved


def folder_state(folder):
    """Return the state folder recorded for a folder, or refuse when folder mode was not chosen for it."""
    real = os.path.realpath(os.path.expanduser(folder))
    entry = folder_records().get(real)
    if entry is None:
        raise CannotCheck(f"folder mode is not set for {real}: run loop_paths.py set --folder {real}")
    return real, entry["state"]


def inside(path, top):
    """Say whether a real path is top or below it."""
    path, top = os.path.normcase(path), os.path.normcase(top)
    return path == top or path.startswith(top + os.sep)


def save_folder(args):
    """Choose folder mode for a plain folder: record it and its state folder, and print the best-effort notice."""
    folder = os.path.realpath(os.path.expanduser(args.folder))
    if not os.path.isdir(folder):
        raise CannotCheck(f"{folder} is not a folder")
    default = os.path.join(home(), "folders", hashlib.sha256(os.path.normcase(folder).encode("utf-8")).hexdigest()[:16])
    state = os.path.realpath(os.path.expanduser(args.state or default))
    if inside(state, folder) or inside(folder, state):
        raise CannotCheck("the state folder and the project folder must not contain each other")
    entry = {"state": state}
    if args.specs_folder:
        specs = os.path.realpath(os.path.expanduser(args.specs_folder))
        if not os.path.isdir(specs) or inside(state, specs) or inside(specs, state):
            raise CannotCheck(f"{specs} is not a folder, or it and the state folder contain each other")
        entry["specs"] = specs
    saved = folder_records()
    if "specs" not in entry and isinstance(saved.get(folder, {}).get("specs"), str):
        entry["specs"] = saved[folder]["specs"]  # set again without --specs-folder keeps the one recorded
    if "specs" not in entry:  # no specs folder leaves every state file unjudged: refuse before writing anything
        raise CannotCheck("folder mode needs --specs-folder <folder>: the folder that holds the loop's state files")
    saved[folder] = entry
    os.makedirs(home(), exist_ok=True)
    write_atomic(os.path.join(home(), FOLDER_MODE), json.dumps(saved, indent=2, sort_keys=True) + "\n")
    print(f"saved: folder mode for {folder}, snapshots kept in {state}")
    print(f"specs folder (the hook refuses a write to its state files): {entry['specs']}")
    print(FOLDER_NOTICE.format(state=state, folder=folder))
    return 0


def check_folder(args):
    """Verify the folder's snapshot store against the anchor the person kept; a missing or wrong anchor refuses."""
    state = folder_state(args.folder)[1]
    if not args.anchor:
        raise CannotCheck("no anchor given: pass --anchor <hash> from `folder_backend.py head`; "
                          "without it a rewritten snapshot log cannot be told from the real one")
    import folder_backend
    try:
        folder_backend.do_verify(argparse.Namespace(state=state, anchor=args.anchor))
    except folder_backend.Stop as error:
        raise CannotCheck(str(error)) from error
    return 0


def run_folder(run, args):
    """Run a folder-mode command; a refusal is one line and exit 2."""
    try:
        return run(args)
    except (CannotCheck, OSError) as error:
        message = error.strerror if isinstance(error, OSError) and error.strerror else str(error)
        first = (message or "unknown").splitlines()[0]
        print(f"error: {first if first.startswith('cannot') else 'cannot check: ' + first}", file=sys.stderr)
        return 2


def save(args):
    """Save the specs repo for this production repo in the person's own settings."""
    if args.folder:
        if args.specs:
            print("error: set takes --specs or --folder, not both", file=sys.stderr)
            return 2
        return run_folder(save_folder, args)
    if args.state or args.specs_folder:
        print(f"error: {'--state' if args.state else '--specs-folder'} goes with --folder", file=sys.stderr)
        return 2
    if not args.specs:
        print("error: set needs --specs (a git specs repo) or --folder (a plain folder, no git)", file=sys.stderr)
        return 2
    root = production_root(args.repo)
    if root is None:
        return folder_context.set_specs(sys.modules[__name__], args)
    path = os.path.realpath(os.path.expanduser(args.specs))
    if path == root or path.startswith(root + os.sep):
        print("error: the specs repo must be outside the production repo", file=sys.stderr)
        return 2
    if is_home_or_records(path):
        print(f"error: the specs repo cannot be the loop's own folder {home()} or its project-run records folder",
              file=sys.stderr)
        return 2
    if args.init and not os.path.isdir(os.path.join(path, ".git")):
        os.makedirs(path, exist_ok=True)
        code, _, error = run_git(path, "init", "-q")
        if code != 0:
            print(f"error: git init in {path} failed: {error}", file=sys.stderr)
            return 2
    if production_root(path) is None:
        print(f"error: {path} is not a git repository (clone it first, or pass --init for a local one)",
              file=sys.stderr)
        return 2
    try:
        saved = load()
    except Unreadable:
        links = os.path.join(home(), "repos.json")
        kept = f"{links}.broken-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
        os.replace(links, kept)
        print(f"the saved links could not be read; moved them to {kept} and starting afresh", file=sys.stderr)
        saved = {"projects": {}}
    key = project_key(root)
    earlier = saved["projects"].get(key) or saved_by_folder(saved, root)
    name = args.name or earlier.get("name") or os.path.basename(key)
    saved["projects"] = {k: v for k, v in saved["projects"].items() if k == key or v.get("root") != root}
    saved["projects"][key] = {"specs": path, "name": name, "root": root}
    if args.default:
        saved["default"] = path
    os.makedirs(home(), exist_ok=True)
    write_atomic(os.path.join(home(), "repos.json"), json.dumps(saved, indent=2, sort_keys=True) + "\n")
    if args.init:
        keep_working_files_out(path)
    folder = os.path.join(path, name)
    if os.path.isdir(folder) and folder_owner(os.path.join(folder, SETTINGS)) in (None, key):
        try:
            claim_folder({"folder": folder, "key": key})
        except NotSet as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
    print(f"saved: specs for {key} go to {folder}")
    return 0


class Failed(Exception):
    """A reservation could not be completed; the message says what happened."""


def lock_busy(error):
    """True when an exclusive create met a held lock; Windows raises PermissionError for one being deleted."""
    return isinstance(error, FileExistsError) or (os.name == "nt" and isinstance(error, PermissionError))


def lock_message(path, error, held):
    """Return the held message, or, when the last try was refused permission and no lock file is there, say that."""
    if isinstance(error, PermissionError) and not os.path.lexists(path):
        return (f"{path} cannot be created: permission denied ({error.strerror}) on every try, and no lock file is "
                "there; check who may write that folder, or what holds it open")
    return held


def locked(folder):
    """Take the project folder's reservation lock, so two runs on one machine cannot pick the same number."""
    path, last = os.path.join(folder, LOCK), None
    for _ in range(1200):
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return path
        except OSError as error:
            if not lock_busy(error):
                raise
            last = error
            try:
                if time.time() - os.path.getmtime(path) > 120:
                    os.remove(path)
            except OSError:
                pass
            time.sleep(0.05)
    raise Failed(lock_message(path, last, f"another reservation holds {path}; remove it if no run is reserving a "
                                          "number"))


@contextlib.contextmanager
def exclusive(folder, what):
    """Hold a record lock in the folder; wait ~60 s, then stop (never take over); release only our own lock."""
    os.makedirs(folder, exist_ok=True)
    path, owner, last = os.path.join(folder, RECORD_LOCK), uuid.uuid4().hex, None
    for _ in range(RECORD_LOCK_TRIES):
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except OSError as error:
            if not lock_busy(error):
                raise
            last = error
            time.sleep(0.05)
            continue
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(owner)
        break
    else:
        stop(lock_message(path, last, f"{what} is locked by {path}; delete that file only if no engineering-loop run "
                                      "is active"))
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            with open(path, encoding="utf-8") as held:
                mine = held.read() == owner
            if mine:
                os.remove(path)


def replace_record(path, text):
    """Replace a record file whole or not at all; a replace refused for a moment (Windows) is retried, then stops."""
    for attempt in range(20):
        try:
            return write_atomic(path, text)
        except PermissionError as error:
            if attempt == 19:
                stop(f"{path} cannot be replaced ({error.strerror}); close whatever holds it and run again")
            time.sleep(0.1)


def taken_numbers(paths):
    """Return the spec numbers in use in the project folder."""
    return {found for found, _ in numbered(paths["folder"])}


def keep_working_files_out(specs):
    """Add .run/ to the specs repo's .gitignore once; return the file when it was written, else None."""
    path = os.path.join(specs, IGNORE)
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except FileNotFoundError:
        text = ""
    if WORKING in (line.strip() for line in text.splitlines()):
        return None
    write_atomic(path, text + ("" if not text or text.endswith("\n") else "\n") + WORKING + "\n")
    return path


def write_claim(paths, name, token):
    """Write the claim file that says whose reservation the spec folder is, with this reservation's own token."""
    path = os.path.join(paths["folder"], name, RESERVATION)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(f"Reserved: production repo {paths['key']}, branch loop/{name}\nReservation: {token}\n")
    return path


def is_mine(paths, name, token):
    """Say whether the spec folder holds this reservation's token, and not another run's."""
    try:
        with open(os.path.join(paths["folder"], name, RESERVATION), encoding="utf-8") as handle:
            found = TOKEN.search(handle.read())
    except OSError:
        return False
    return bool(found) and found.group(1) == token


def untracked_file(specs, path):
    """Say whether a file in the specs repo is one git does not yet track."""
    return run_git(specs, "ls-files", "--error-unmatch", "--", path)[0] != 0


INDEX_LOCK_TRIES, INDEX_LOCK_PAUSE = 100, 0.05  # a git step waits up to ~5 s for another process's index.lock


def waiting_out_index_lock(attempt):
    """Call attempt() -> (exit code, what git said) until it succeeds or git's error stops naming index.lock.

    Another run committing to the same repo holds index.lock for a moment; that is waited out, any other failure
    (and a lock still held after INDEX_LOCK_TRIES tries) is returned as it is, for the caller to refuse.
    """
    for tried in range(1, INDEX_LOCK_TRIES + 1):
        code, said = attempt()
        if code == 0 or "index.lock" not in said or tried == INDEX_LOCK_TRIES:
            break
        time.sleep(INDEX_LOCK_PAUSE)
    return code, said


def must(paths, what, *args):
    """Run a git command in the specs repo, waiting out another process's index lock; fail saying what git answered."""
    def attempt():
        """Run the command once; return (exit code, git's error text)."""
        code, _, error = run_git(paths["specs"], *args)
        return code, error

    code, error = waiting_out_index_lock(attempt)
    if code == 0:
        return
    hint = " (set user.name and user.email for the specs repo)" if "user." in error or "identity" in error else ""
    raise Failed(f"could not {what} in {paths['specs']}{hint}: {error}")


def commit(paths, files, message):
    """Commit the reservation's own files, and nothing else, in the specs repo."""
    must(paths, "stage the reservation", "add", "--", *files)
    must(paths, "commit the reservation", "commit", "-q", "-m", message, "--", *files)


def claim(paths, slug, token, taken=(), item=None):
    """Create and commit the next free spec folder under the reservation lock; return (number, folder name)."""
    os.makedirs(paths["folder"], exist_ok=True)
    lock = locked(paths["folder"])
    created = None
    try:
        number = max(taken_numbers(paths) | set(taken), default=0) + 1
        name = f"{number:03d}-{slug}"
        created = os.path.join(paths["folder"], name)
        os.mkdir(created)
        files = [write_claim(paths, name, token)]
        files += [write_item(created, item)] if item else []
        ignored = keep_working_files_out(paths["specs"])
        ignore_file = os.path.join(paths["specs"], IGNORE)
        files += [ignore_file] if ignored or untracked_file(paths["specs"], ignore_file) else []
        claimed = claim_folder(paths)
        key_file = os.path.join(paths["folder"], CLAIM)
        if not claimed and os.path.exists(key_file) and untracked_file(paths["specs"], key_file):
            claimed = key_file
        if run_git(paths["specs"], "rev-parse", "--git-dir")[0] == 0:
            commit(paths, files + ([claimed] if claimed else []),
                   subject("reserved", project=paths["project"], name=f"{number:03d}"))
    except BaseException:
        if created and os.path.isdir(created):
            run_git(paths["specs"], "reset", "-q", "--", created)
            rmtree(created, ignore_errors=True)
        raise
    finally:
        os.remove(lock)
    return number, name


def upstream_numbers(paths):
    """Return the spec numbers the specs repo's upstream branch already holds for this project."""
    project = os.path.relpath(paths["folder"], paths["specs"]).replace(os.sep, "/")
    code, out, _ = run_git(paths["specs"], "ls-tree", "-d", "--name-only", "@{u}", "--", project + "/")
    names = [line.rsplit("/", 1)[-1] for line in out.splitlines()] if code == 0 else []
    return {int(SPEC_FOLDER.match(name).group(1)) for name in names if SPEC_FOLDER.match(name)}


def renumber(paths, number, name, slug, token, taken, item=None):
    """Move this run's folder to a number nobody holds, in a new commit; return (number, folder name)."""
    lock = locked(paths["folder"])
    try:
        free = max(taken_numbers(paths) | set(taken)) + 1
        renamed = f"{free:03d}-{slug}"
        old, new = os.path.join(paths["folder"], name), os.path.join(paths["folder"], renamed)
        mine = is_mine(paths, name, token)
        if mine:
            must(paths, "move the reservation", "mv", old, new)
        else:
            os.mkdir(new)
        write_claim(paths, renamed, token)
        if item:
            write_item(new, item)
        must(paths, "stage the reservation", "add", "--", new)
        message = subject("reserved_again", project=paths["project"], name=f"{free:03d}", was=f"{number:03d}")
        must(paths, "commit the reservation", "commit", "-q", "-m", message, "--", *([old, new] if mine else [new]))
    finally:
        os.remove(lock)
    return free, renamed


def publish(paths, number, name, slug, token, item=None):
    """Push the reservation; when the remote moved, renumber if the number was taken there, merge it and push again."""
    error = ""
    for _ in range(ATTEMPTS):
        code, _, error = run_git(paths["specs"], "push", "-q")
        if code == 0:
            return number, name
        must(paths, "fetch the specs repo after a refused push", "fetch", "-q")
        theirs = upstream_numbers(paths)
        if number in theirs:
            number, name = renumber(paths, number, name, slug, token, theirs, item)
        code, _, why = run_git(paths["specs"], "pull", "-q", "--no-rebase", "--no-edit")
        if code != 0:
            run_git(paths["specs"], "merge", "--abort")
            raise Failed(
                f"the reservation {name} is committed locally only: pulling {paths['specs']} after a refused push "
                f"did not merge: {why}"
            )
        if not is_mine(paths, name, token):
            number, name = renumber(paths, number, name, slug, token, theirs, item)
    raise Failed(f"the push of {name} was refused {ATTEMPTS} times; the reservation is committed locally only: {error}")


def item_of(args, paths):
    """Return the item.json content for reserve's --item, --base and --approval; None for a single run."""
    if not (args.item or args.base or args.approval):
        return None
    if not (args.item and args.base):
        raise Failed("--item and --base go together: an item names the project branch it merges into")
    if not ITEM_ID.match(args.item):
        raise Failed("--item takes an item ID such as W012")
    if not PROJECT_BRANCH.match(args.base):
        raise Failed("--base takes a project branch such as project/[slug]; an item never targets the default branch")
    approval = args.approval or approval_hash(paths)
    if not approval or not APPROVAL.match(approval):
        raise Failed(f"no approval to record: {os.path.join(paths['folder'], 'project', 'approval.json')} is missing; "
                     "a person approves the project first, or pass --approval [sha256 of approval.json]")
    return {"item": args.item, "base": args.base, "approval": approval}


def reserve(args):
    """Reserve the next spec number for a run: create its folder, commit it and push it where there is a remote."""
    if not SLUG.match(args.slug):
        print("error: the slug takes lowercase letters, digits and hyphens, for example csv-export", file=sys.stderr)
        return 2
    try:
        paths = resolve(args.repo, args.specs)
        item = item_of(args, paths)
        token = uuid.uuid4().hex
        number, name = claim(paths, args.slug, token, item=item)
        if run_git(paths["specs"], "rev-parse", "--abbrev-ref", "@{u}")[0] == 0:
            number, name = publish(paths, number, name, args.slug, token, item)
    except (NotSet, Failed) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"spec number: {number:03d}")
    print(f"spec folder: {os.path.join(paths['folder'], name)}")
    print(f"branch: loop/{name}")
    if item:
        print(f"item: {item['item']}")
        print(f"base: {item['base']}")
    return 0


def main(argv=None):
    """Run show, identity, set or reserve; exit 0 when done, 2 when no specs repo is set or it could not be done."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    shw = commands.add_parser("show", help="print the specs repo, project folder, settings file and next spec number")
    shw.add_argument("--specs", help="use this specs repo for this call instead of the saved one")
    shw.set_defaults(run=show)
    ide = commands.add_parser("identity", help="check git user.name and user.email in the production and specs clones")
    ide.add_argument("--specs", help="use this specs repo for this call instead of the saved one")
    ide.set_defaults(run=identity)
    sav = commands.add_parser("set", help="save which specs repo this production repo uses")
    sav.add_argument("--specs", help="folder of the specs repo: a clone, outside the production repo")
    sav.add_argument("--folder", help="folder mode, no git: a plain folder; best-effort, see the notice it prints")
    sav.add_argument("--state", help="with --folder: where snapshots are kept (default: under the loop's own folder)")
    sav.add_argument("--specs-folder", help="with --folder, required unless one is recorded: the folder that holds "
                     "the loop's state files, which the hook then refuses to write")
    sav.add_argument("--name", help="folder name for this project in the specs repo (default: the repo's name)")
    sav.add_argument("--default", action="store_true", help="also use this specs repo for repos with none saved")
    sav.add_argument("--init", action="store_true", help="create the folder as a new local git repository if needed")
    sav.set_defaults(run=save)
    chk = commands.add_parser("folder-check", help="folder mode: check the snapshot store against the kept anchor")
    chk.add_argument("--folder", default=".", help="the plain folder (default: current directory)")
    chk.add_argument("--anchor", help="the head hash you kept, as `folder_backend.py head` printed it")
    chk.set_defaults(run=lambda args: run_folder(check_folder, args))
    res = commands.add_parser("reserve", help="take the next spec number for a run: create, commit and push its folder")
    res.add_argument("--slug", required=True, help="short name of the work: lowercase letters, digits and hyphens")
    res.add_argument("--specs", help="use this specs repo for this call instead of the saved one")
    res.add_argument("--item", help="project mode: the backlog item this run builds, for example W012")
    res.add_argument("--base", help="project mode, with --item: the project branch the item merges into")
    res.add_argument("--approval", help="project mode: sha256 of approval.json (default: hash the project folder's)")
    res.set_defaults(run=reserve)
    for sub in (shw, ide, sav, res):
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
