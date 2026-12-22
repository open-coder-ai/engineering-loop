"""Git reads for the loop_md script helpers: bounded name lists, tracked paths and build-output paths."""
import fnmatch
import json
import os
import re
import subprocess
import tempfile
import threading

import interpreter
import loop_run_ended
from loop_md_base import GIT_SECONDS, NO_GIT, GitMissing, git_failed, shown, stop
from loop_md_gitenv import READ, no_programs, read_env

MAX_GIT_BYTES = 256 * 1024 * 1024
BUILD_OUTPUT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build_output.json")


def read(repo, *args):
    """Run one git read in a folder with READ and read_env(); return the finished process (bytes).

    The call is hardened as loop_paths.harden says (hooks, programs and config of a specs repo or a driver verify
    checkout kept out, on the private copy of the git folder) and runs without the programs the repository's config
    names. A refusal stops the script (cannot check)."""
    return run_git(repo, no_programs(args), flags=READ[1:], env=read_env(repo), programs=True, capture_output=True,
                   check=False, timeout=GIT_SECONDS)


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


def read_pipe(stream, cap):
    """Return up to cap + 1 bytes of a pipe (one past the cap says it was over), read 1 MB at a time.

    One `read(cap + 1)` asks for the whole size at once, and on Windows that buffer is committed whatever the pipe
    holds: 256 MB for a list of file names (a 272 MB peak measured on a hosted runner at this call)."""
    chunks, total = [], 0
    while total <= cap:
        chunk = stream.read(min(1 << 20, cap + 1 - total))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks)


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
                held = loop_run_ended.job()  # on Windows the program git.exe starts holds the pipe read below
                process = subprocess.Popen(argv, executable=interpreter.started(argv), stdout=subprocess.PIPE,
                                           stderr=errors, env=env, creationflags=held.flags)
                held.adopt(process)

                def expire():
                    late.set()
                    held.end()
                    process.kill()

                timer = threading.Timer(limit, expire)
                timer.start()
                try:
                    data = read_pipe(process.stdout, MAX_GIT_BYTES)
                    if len(data) > MAX_GIT_BYTES:
                        held.end()
                        process.kill()
                finally:
                    timer.cancel()
                    process.stdout.close()
                    process.wait()
                    held.close()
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
