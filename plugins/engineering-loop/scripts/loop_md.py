"""Markdown helpers shared by the engineering-loop check scripts."""
import contextlib
import fnmatch
import json
import os
import re
import select
import shlex
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata

WINDOWS = os.name == "nt"
REQUIREMENT_ID = re.compile(r"^R\d+$")
ID_LIKE = re.compile(r"^(?:REQ|R)[-_.\s]?\d[\w.-]*$", re.IGNORECASE)
MAX_BYTES = 2 * 1024 * 1024
MAX_GIT_BYTES = 256 * 1024 * 1024
GIT_SECONDS = 120
# a repo's core.fsmonitor names a command git would run on a read, and so does a hook under core.hooksPath (status
# runs post-index-change); an empty folder that is no repo has no hook
READ = ["git", "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}"]
# what git prints when an object a read needs is missing (the first when GIT_NO_LAZY_FETCH stops a fetch; the others
# are what gits that do not say so print)
MISSING_SIGNS = ("lazy fetching disabled", "bad object", "not a tree object", "unable to read tree", "could not read",
                 "unable to parse commit", "could not fetch", "missing blob", "missing tree", "is a promisor object",
                 "bad tree object", "unable to read", "transport '")  # the last: a git that ignores GIT_NO_LAZY_FETCH
# where the repo is: kept from the caller, unless GIT_DIR names another repo than the folder's own
KEPT_LOCATION = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                 "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES",
                 "GIT_DISCOVERY_ACROSS_FILESYSTEM")
# how git is configured and reads paths (GIT_CONFIG_KEY_n and GIT_CONFIG_VALUE_n too); git -c and the variables
# read_env sets override what these configure
KEPT_SETTINGS = ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_COUNT",
                 "GIT_CONFIG_PARAMETERS", "GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS",
                 "GIT_ICASE_PATHSPECS", "GIT_TEST_ASSUME_DIFFERENT_OWNER")
READ_SECONDS = 5
BUILD_OUTPUT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build_output.json")
_CELL_SPLIT = re.compile(r"(?<!\\)\|")
_DASH_CELL = re.compile(r":?-+:?")
BLOCK_START = re.compile(r"^(?: {0,3}(?:#{1,6}(?:[ \t]|$)|>|[-+*](?:[ \t]|$)|\d{1,9}[.)](?:[ \t]|$)|`{3,}|~{3,}"
                         r"|<[A-Za-z/!?]|(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$)| {4}|\t)")


def stop(message):
    """Exit 2 with a message: the input could not be read, so nothing was checked."""
    print(f"error: {message}", file=sys.stderr)
    sys.exit(2)


NO_GIT = "git is not installed or not on PATH, so nothing was checked; install git or put it on PATH, then run it again"


class GitMissing(FileNotFoundError):
    """No git binary is on PATH. A FileNotFoundError, so a caller that handled the crash handles this the same."""


def _say_git_missing(kind, value, trace, _previous=sys.excepthook):
    """Top-level handler: an uncaught GitMissing is one line and exit 2 (cannot check); anything else as before."""
    if not issubclass(kind, GitMissing):
        return _previous(kind, value, trace)
    sys.stdout.flush()
    print(f"error: {value}", file=sys.stderr)
    sys.stderr.flush()
    os._exit(2)


sys.excepthook = _say_git_missing  # chains to the hook already set (a distro's crash reporter, say)


def console_replace():
    """Make stdout and stderr print a character the console cannot encode as `?`, not crash on it."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, OSError, ValueError):
            pass


def stdin_text():
    """Return stdin decoded as UTF-8, a BOM dropped and a bad byte made U+FFFD, whatever the console's code page."""
    raw = getattr(sys.stdin, "buffer", None)
    return raw.read().decode("utf-8-sig", errors="replace") if raw else sys.stdin.read()


def split_command(text, windows=None):
    """Split a command line into words; on Windows a backslash stays in the word, and outer quotes are dropped."""
    if not (WINDOWS if windows is None else windows):
        return shlex.split(text)
    words = shlex.split(text, posix=False)
    return [word[1:-1] if len(word) > 1 and word[0] == word[-1] and word[0] in "\"'" else word for word in words]


def command_value(argv, windows=None):
    """Return argv as a value that split_command reads back as argv: single quotes on Windows, shlex.quote elsewhere."""
    if not (WINDOWS if windows is None else windows):
        return " ".join(shlex.quote(part) for part in argv)
    # single quotes: Windows PowerShell 5.1 strips double quotes from a native command's argument
    return " ".join((("'" if "'" not in part else '"') + part + ("'" if "'" not in part else '"'))
                    if re.search(r"\s", part) else part for part in argv)


def shell_command(argv, windows=None):
    """Return argv as one line that runs as printed: POSIX quoting, or on Windows a PowerShell call with `&`."""
    if not (WINDOWS if windows is None else windows):
        return " ".join(shlex.quote(part) for part in argv)
    quoted = [part if re.fullmatch(r"[\w./:\\=+-]+", part) else "'" + part.replace("'", "''") + "'" for part in argv]
    return "& " + " ".join(quoted)


def read_bounded(descriptor):
    """Return up to MAX_BYTES + 1 bytes from an open descriptor, or None when no data comes within READ_SECONDS.

    The descriptor is non-blocking: a pipe or device whose writer stalls is waited for with select, never blocked on.
    """
    chunks, size, deadline = [], 0, time.monotonic() + READ_SECONDS
    while size <= MAX_BYTES:
        try:
            chunk = os.read(descriptor, min(1 << 20, MAX_BYTES + 1 - size))
        except BlockingIOError:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([descriptor], [], [], left)[0]:
                return None
            continue
        if not chunk:
            break
        chunks.append(chunk)
        size += len(chunk)
        if time.monotonic() > deadline and size <= MAX_BYTES:
            return None
    return b"".join(chunks)


def read_text(path):
    """Return the file's text; stop (cannot check) naming it when it is a directory, over 2 MB or gives no data in 5 s.

    Every caller needs the file for its verdict, so none skips an unreadable one. Any type but a directory is read, as
    before (a pipe, a device, /dev/stdin, a process substitution), but never past 2 MB and never waiting on a stalled
    writer: the descriptor is non-blocking and the whole read has a 5 s deadline. A FIFO nobody writes to reads as
    empty. CRLF and CR read as LF, as a text-mode open does; bytes that are not UTF-8 raise UnicodeDecodeError.
    """
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as error:
        stop(f"cannot read {shown(path)}: {error.strerror}")
    try:
        if stat.S_ISDIR(os.fstat(descriptor).st_mode):
            stop(f"cannot check {shown(path)}: it is a directory")
        data = read_bounded(descriptor)
    except OSError as error:
        stop(f"cannot read {shown(path)}: {error.strerror}")
    finally:
        os.close(descriptor)
    if data is None:
        stop(f"cannot check {shown(path)}: no data within {READ_SECONDS} s")
    if len(data) > MAX_BYTES:
        stop(f"cannot check {shown(path)}: it is over {MAX_BYTES // 1024 // 1024} MB")
    return data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


def read_env(repo):
    """Return the environment for a git read in a folder: the caller's own environment, lazy fetch and transports off.

    In a partial clone a missing object makes git fetch it from the promisor remote, and the repo's own config names
    the command that fetch runs (remote.<name>.uploadpack, an ext:: URL), so a read would run it. GIT_NO_LAZY_FETCH=1
    stops the fetch on a git that knows it (upstream 2.45.0 on); an empty GIT_ALLOW_PROTOCOL allows no transport, which
    older gits honour too. Of the caller's GIT_* only where the repo is (KEPT_LOCATION) and how git is configured or
    reads paths (KEPT_SETTINGS) are kept, never one that names a program; a GIT_DIR that names another repo than the
    one the folder holds is dropped with the other location variables, as is a GIT_INDEX_FILE outside that repo's git
    folder (another repo's index would list its files); a GIT_CEILING_DIRECTORIES that hides the folder's own repo is
    dropped alone.
    """
    own = {name: value for name, value in os.environ.items()
           if not name.startswith("GIT_") or name in KEPT_LOCATION or kept_setting(name)}
    safe = {**own, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}
    if not any(name in own for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_CEILING_DIRECTORIES")):
        return safe
    bare = {name: value for name, value in safe.items() if name not in KEPT_LOCATION}
    try:
        found = subprocess.run([*READ, "-C", repo, "rev-parse", "--absolute-git-dir"], capture_output=True, check=False,
                               timeout=GIT_SECONDS, env=bare)
    except FileNotFoundError:
        raise GitMissing(NO_GIT) from None
    held = os.path.realpath(found.stdout.decode("utf-8", "surrogateescape").strip()) if found.returncode == 0 else None
    if not held:
        return safe
    if "GIT_DIR" in own and os.path.normcase(held) != os.path.normcase(
            os.path.realpath(os.path.join(repo, own["GIT_DIR"]))):
        return bare
    if "GIT_INDEX_FILE" in own and not inside(held, os.path.realpath(os.path.join(repo, own["GIT_INDEX_FILE"]))):
        return bare
    if "GIT_CEILING_DIRECTORIES" in own and subprocess.run(
            [*READ, "-C", repo, "rev-parse", "--absolute-git-dir"], capture_output=True, check=False,
            timeout=GIT_SECONDS, env={**bare, "GIT_CEILING_DIRECTORIES": own["GIT_CEILING_DIRECTORIES"]}).returncode:
        return {name: value for name, value in safe.items() if name != "GIT_CEILING_DIRECTORIES"}
    return safe


def inside(folder, path):
    """Say whether a path lies in a folder (both real paths)."""
    folder, path = os.path.normcase(folder), os.path.normcase(path)
    return path.startswith(folder.rstrip(os.sep) + os.sep)


def kept_setting(name):
    """Say whether a caller's GIT_* variable only configures git or how it reads paths (kept), naming no program."""
    return name in KEPT_SETTINGS or name.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))


# git verbs that print refs, names or a tree listing and never read a blob's content: they need no switches
NO_CONTENT = ("ls-tree", "rev-parse", "symbolic-ref", "show-ref", "merge-base")
# what verifies a signature (log --show-signature, a %G format code) or opens an editor; no read needs one
NO_SIGNING = ("gpg.program=", "gpg.openpgp.program=", "gpg.x509.program=", "gpg.ssh.program=",
              "gpg.ssh.defaultKeyCommand=", "gpg.ssh.allowedSignersFile=", "log.showSignature=false",
              "core.editor=", "sequence.editor=")
PROGRAM_KEY = re.compile(r"^(?:(filter)\.(.+)\.(?:clean|smudge|process|required)|(diff)\.(.+)\.(?:textconv|command))$",
                         re.IGNORECASE | re.DOTALL)


def filters_off(repo, env, args, prefix=READ):
    """Return the `-c` pairs that stop every program the repo's config names from running on a blob, for one git call.

    `filter.<name>.clean`, `.smudge` and `.process` run on a file git compares or prints (diff, status, add,
    cat-file --filters), and `diff.<name>.textconv` and `.command` on a diff or a log -p, show, grep --textconv, so a
    read would run what a hostile repo's config says. Each name a config read finds gets its filter emptied (and
    required off) and its textconv and command emptied; diff.external is emptied too, and NO_SIGNING empties the
    programs that verify a signature or open an editor (log.showSignature off). Only a call whose first word is
    a verb of NO_CONTENT gets none; any other first word, an option as well, takes the config read. `prefix` is the git
    command and options the call itself uses. A name holding `=` cannot be given to `-c`, so it stops (cannot check).
    Failing to read the config stops too, never a read with the programs on.
    """
    if args and args[0] in NO_CONTENT:
        return []
    if args and args[0] == "config" and any(word in ("-e", "--edit") for word in args):
        stop(f"cannot check git {shown(' '.join(args))}: an editor is a program the repository's config names")
    try:
        done = subprocess.run([*prefix, "-C", repo, "config", "-z", "--name-only", "--list"], capture_output=True,
                              check=False, timeout=GIT_SECONDS, env=env)
    except subprocess.TimeoutExpired:
        stop(f"cannot check {shown('git ' + ' '.join(args))}: it took over {GIT_SECONDS} s")
    if done.returncode != 0:
        git_failed("git config --list", done.stderr.decode("utf-8", errors="replace"))
    pairs = ["diff.external=", *NO_SIGNING]
    for key in done.stdout.decode("utf-8", "surrogateescape").split("\0"):
        found = PROGRAM_KEY.match(key)
        if not found:
            continue
        section, name = (found.group(1), found.group(2)) if found.group(1) else (found.group(3), found.group(4))
        if "=" in name:
            stop(f"cannot check git {shown(' '.join(args))}: the repository names a {section} with `=` in its name "
                 f"({shown(name)}), which cannot be switched off for a read")
        if section.lower() == "filter":
            pairs += [f"filter.{name}.clean=", f"filter.{name}.smudge=", f"filter.{name}.process=",
                      f"filter.{name}.required=false"]
        else:
            pairs += [f"diff.{name}.textconv=", f"diff.{name}.command="]
    return [word for pair in dict.fromkeys(pairs) for word in ("-c", pair)]


PATCH_VERBS = ("diff", "log", "show", "diff-tree", "diff-index", "diff-files")


def no_programs(args):
    """Return the git arguments with --no-ext-diff and --no-textconv after the verb of a diff-like command.

    An empty `diff.<name>.command` or `.textconv` cannot switch a program off (git then tries to run ``), so a read
    that prints a patch says not to use them. The verb is the first word after any leading `-c key=value` pairs.
    """
    args = list(args)
    place = 0
    while place + 1 < len(args) and args[place] == "-c":
        place += 2
    if place < len(args) and args[place] in PATCH_VERBS:
        args[place + 1:place + 1] = [flag for flag in ("--no-ext-diff", "--no-textconv") if flag not in args]
    if place < len(args) and args[place] in ("log", "show") and "--no-show-signature" not in args:
        args.insert(place + 1, "--no-show-signature")
    return args


def read(repo, *args):
    """Run one git read in a folder with READ and read_env(); return the finished process (bytes).

    The call is hardened as loop_paths.harden says (hooks, programs and config of a specs repo or a driver verify
    checkout kept out, on the private copy of the git folder) and runs without the programs the repository's config
    names. A refusal stops the script (cannot check)."""
    return run_git(repo, no_programs(args), flags=READ[1:], env=read_env(repo), programs=True, capture_output=True,
                   check=False, timeout=GIT_SECONDS)


def shown(text):
    """Return text with every control character written as an escape, so a name or a message prints on one line."""
    return "".join(c if c.isprintable() else f"\\x{ord(c):02x}" if ord(c) < 256 else f"\\u{ord(c):04x}" for c in text)


def missing_object(message):
    """Say whether git's error says an object it needed is missing (or that it may not fetch one)."""
    lowered = message.lower()
    return any(sign in lowered for sign in MISSING_SIGNS)


def git_failed(command, message):
    """Stop (cannot check) for a failed git read: git's own cause, and the way out when an object is missing."""
    lines = [line for line in message.splitlines() if line.strip()]
    if missing_object(message):
        failing = [line for line in lines if line.startswith(("fatal:", "error:"))] or lines or [""]
        cause = next((line for line in failing if missing_object(line)), failing[0])
        stop(f"cannot check {shown(command)}: the repository lacks an object it needs ({shown(cause)}), and the "
             "loop's git reads never fetch one (a repo's config can make that fetch run a command); fetch the history "
             "yourself, in a partial clone git fetch --refetch --no-filter <remote>, then run it again")
    stop(f"{shown(command)}: {'; '.join(shown(line) for line in lines)}")


LAZY_MISSING = re.compile(r"lazy fetching disabled|from promisor remote|not a tree object|bad object"
                          r"|unable to read (?:tree|blob|commit)|missing (?:tree|blob|commit)", re.IGNORECASE)


def cannot_check_missing(repo, args, stderr):
    """Stop with one line when git failed for want of an object a partial clone lacks (the loop fetches none)."""
    if not LAZY_MISSING.search(stderr or ""):
        return
    held = run_git(repo, ["config", "--get-regexp", r"^(extensions\.partialclone|remote\..*\.promisor)$"],
                   capture_output=True, check=False, timeout=30)
    if held.returncode == 0 and held.stdout.strip():
        stop(f"cannot check: git {' '.join(map(str, args))} in {repo} needs an object this partial clone does not "
             "hold, and the loop fetches none")


def run_git(repo, args, **options):
    """Run git on a repo through loop_paths.run_in (hooks, programs and config of a specs repo kept out); a refusal
    stops the script with its text."""
    import loop_paths  # loop_paths imports this module
    try:
        return loop_paths.run_in(repo, args, **options)
    except loop_paths.NotSet as error:
        stop(str(error))


def git(repo, *args):
    """Return the NUL-separated names a git command prints as a list, or stop when git fails.

    Every caller needs the whole list for its verdict, so output over 256 MB or a run over 120 s stops (cannot check),
    never a shorter list; the caller's own loop_paths.DEADLINE cuts the 120 s short. The caps are named in the message.
    The call is hardened as a specs repo or a driver verify checkout needs (loop_paths.harden) and runs without the
    programs the repository's config names.
    """
    import loop_paths  # loop_paths imports this module
    late = threading.Event()
    env, args = read_env(repo), no_programs(args)
    try:
        made = set(loop_paths.SNAPSHOTS)
        argv, env = loop_paths.harden([*READ, "-C", repo, *args], None, env, snapshot=True, programs=(repo, args))
        end = loop_paths.ender(made)
        try:
            loop_paths.check_deadline()  # the caller's own time (the gate's clock) may be spent already
            limit = min(GIT_SECONDS, loop_paths.time_left(GIT_SECONDS))
            with tempfile.TemporaryFile() as errors:
                process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=errors, env=env)

                def expire():
                    late.set()
                    process.kill()

                timer = threading.Timer(limit, expire)
                timer.start()
                try:
                    data = process.stdout.read(MAX_GIT_BYTES + 1)
                    if len(data) > MAX_GIT_BYTES:
                        process.kill()
                finally:
                    timer.cancel()
                    process.stdout.close()
                    process.wait()
                errors.seek(0)
                message = errors.read().decode("utf-8", errors="replace").strip()
        except BaseException:
            end(False)
            raise
        end(True)
    except loop_paths.NotSet as error:
        stop(str(error))
    except FileNotFoundError:
        raise GitMissing(NO_GIT) from None
    except subprocess.TimeoutExpired:
        stop(f"cannot check {shown('git ' + ' '.join(args))}: the time the caller allowed is over")
    command = shown(f"git {' '.join(args)}")
    if len(data) > MAX_GIT_BYTES:
        stop(f"cannot check {command}: its output is over {MAX_GIT_BYTES // 1024 // 1024} MB")
    if late.is_set():
        stop(f"cannot check {command}: it took over {limit:g} s")
    if process.returncode != 0:
        git_failed(command, message)
    text = data.decode("utf-8", errors="replace")
    del data
    return [item for item in text.split("\0") if item]


def fence_marker(line, open_marker):
    """Return the fence marker a line opens (or closes, when one is open), else None; ``` and ~~~ only."""
    found = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
    if not found:
        return None
    marker, rest = found.groups()
    if open_marker is None:
        return None if marker[0] == "`" and "`" in rest else marker
    return marker if marker[0] == open_marker[0] and len(marker) >= len(open_marker) and not rest.strip() else None


def section(text, heading):
    """Return the lines under a '## heading' up to the next heading of the same or higher level; fences are skipped."""
    lines, inside, fence = [], False, None
    for line in text.splitlines():
        marker = fence_marker(line, fence)
        if marker:
            fence = None if fence else marker
            if inside:
                lines.append(line)
            continue
        if fence:
            if inside:
                lines.append(line)
            continue
        if re.match(r"^#{1,2} ", line):
            inside = line.strip().lower() == f"## {heading}".lower()
            continue
        if inside:
            lines.append(line)
    return lines


def row_cells(line):
    """Return the cells of one table line, outer pipes dropped and an escaped pipe read as a pipe."""
    return [normalise(cell.replace("\\|", "|")) for cell in _CELL_SPLIT.split(line.strip().strip("|"))]


def table_rows(lines):
    """Return the cells of every table body row in the lines, skipping header and separator rows.

    As on GitHub: a separator row holds a pipe and as many cells of dashes as the line before it (the header, outer
    pipes optional); a body row needs no leading pipe, and the table runs on to a blank line or another block.
    """
    rows, seen_separator, header = [], False, None
    for line in lines:
        stripped = line.strip()
        if seen_separator and stripped and (stripped.startswith("|") or not BLOCK_START.match(line)):
            cells = row_cells(line)
            if not all(_DASH_CELL.fullmatch(cell) for cell in cells):
                rows.append(cells)
            continue
        seen_separator = False
        if header is not None and stripped and _CELL_SPLIT.search(stripped):
            cells = row_cells(line)
            if len(cells) == len(row_cells(header)) and all(_DASH_CELL.fullmatch(cell) for cell in cells):
                seen_separator, header = True, None
                continue
        # the header's cells are read only when the next line could be its separator row
        header = line if stripped and (stripped.startswith("|") or not BLOCK_START.match(line)) else None
    return rows


def normalise(cell):
    """Collapse runs of whitespace so line wrapping and padding do not count as a wording change."""
    return " ".join(cell.split())


def requirement_rows(text, heading):
    """Return (id, wording) for each requirement row of the table under the heading."""
    return [
        (cells[0], cells[1] if len(cells) > 1 else "")
        for cells in table_rows(section(text, heading))
        if REQUIREMENT_ID.match(cells[0])
    ]


def build_output_patterns():
    """Return (segment patterns, root patterns) from build_output.json, or stop when it is not that list."""
    try:
        with open(BUILD_OUTPUT_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
        return list(data["segment_patterns"]), list(data["root_patterns"])
    except (OSError, ValueError, KeyError, TypeError):
        stop(f"{shown(BUILD_OUTPUT_FILE)} is not the build-output list")


def is_build_output(path, patterns=None, tracked=()):
    """Say whether a path is build output: a segment pattern at any depth, or a root pattern at the top only.

    A root folder pattern (build/, dist/, target/) never claims a path in `tracked`, the paths the repo already has.
    """
    segment_patterns, root_patterns = patterns if patterns is not None else build_output_patterns()
    segments = path.replace("\\", "/").split("/")
    for pattern in segment_patterns:
        candidates = segments[:-1] if pattern.endswith("/") else segments
        if any(fnmatch.fnmatchcase(segment, pattern.rstrip("/")) for segment in candidates):
            return True
    if len(segments) > 1 and path.replace("\\", "/") not in tracked:
        return any(fnmatch.fnmatchcase(segments[0], pattern.rstrip("/")) for pattern in root_patterns)
    return False


PLAIN_REVISION = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./@^~+-]*$")


def tracked_at(repo, revision="HEAD", committed=False):
    """Return the set of paths a commit has; for HEAD on a branch with no commit yet, the paths the index holds.

    With committed=True a branch with no commit yet has no paths: only a commit says a path is tracked.

    A plain revision name git does not know has no paths (an empty set). Any other failure stops (cannot check), never
    an empty set: callers read the set as the paths the repo has, and an empty one would let a tracked path under
    build/ or dist/ pass as build output (a broken config, a folder that is no repository, a missing object). A new
    project's staged files count as tracked, as they will be at the commit.
    """
    result = read(repo, "ls-tree", "-r", "--name-only", "-z", "--end-of-options", revision)
    if result.returncode == 0:
        return {name for name in result.stdout.decode("utf-8", "surrogateescape").split("\0") if name}
    staged = unborn_index(repo) if revision == "HEAD" else None
    if staged is not None:
        return set() if committed else staged
    # a ref whose object is missing is still known
    known = read(repo, "rev-parse", "--verify", "--quiet", "--end-of-options", revision)
    unknown = known.returncode == 1 and not known.stderr.strip()  # --quiet: exit 1 and no text
    if unknown and PLAIN_REVISION.match(revision):
        return set()  # a name with odd characters in it is never taken for a revision git does not know
    git_failed(f"git ls-tree {revision}", result.stderr.decode("utf-8", errors="replace"))


def unborn_index(repo):
    """Return the paths in the index when git works in the folder and HEAD is a branch with no commit, else None."""
    head = read(repo, "symbolic-ref", "--quiet", "HEAD")
    if head.returncode != 0 or not head.stdout.strip():
        return None
    branch = head.stdout.decode("utf-8", "replace").strip()
    if read(repo, "rev-parse", "--verify", "--quiet", "--end-of-options", branch).returncode == 0:  # it has a commit
        return None
    staged = read(repo, "ls-files", "-z")
    if staged.returncode != 0:
        return None
    return {name for name in staged.stdout.decode("utf-8", "surrogateescape").split("\0") if name}


def untracked(repo, build_output=False):
    """Return the files git does not track and no ignore file hides; build output only when asked for."""
    found = git(repo, "ls-files", "--others", "--exclude-standard", "-z")
    return found if build_output else [name for name in found if not is_build_output(name)]


def write_atomic(path, text):
    """Write a text file whole or not at all: a temporary file beside it, then a rename over it."""
    folder = os.path.dirname(os.path.abspath(path))
    handle, temporary = tempfile.mkstemp(dir=folder, prefix=".write-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
            out.write(text)
        os.chmod(temporary, stat.S_IMODE(os.stat(path).st_mode) if os.path.exists(path) else 0o644)
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(temporary)
        raise


def malformed_ids(text, heading):
    """Return the first-column cells under the heading that look like requirement IDs but are not R plus digits."""
    return [
        cells[0]
        for cells in table_rows(section(text, heading))
        if ID_LIKE.match(cells[0]) and not REQUIREMENT_ID.match(cells[0])
    ]


def clean_text(text):
    """Return text with control, format, surrogate, private-use and line-break characters escaped as ?."""
    escaped = ("Cc", "Cf", "Cs", "Co", "Zl", "Zp")
    return "".join("?" if unicodedata.category(char) in escaped else char for char in str(text))
