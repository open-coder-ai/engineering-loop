"""The reads of git made before a person has said yes to a command: what the project's settings name is not started."""
import hashlib
import os
import re
import subprocess

import interpreter
from loop_md_base import GIT_SECONDS, shown, stop
from loop_md_gitenv import PROGRAM_KEY, READ, filters_off, no_programs

# the scopes a repository's own files set: what the project brought (the person's are global, system and command)
PROJECT_SCOPES = ("local", "worktree")
UNASKED = ["-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}"]
HOOK_READS = ("diff", "status", "log", "show")  # what the hook reads that could start a named program
FILTERED = ("diff", "status")  # the reads that run a filter on a work tree file
POINTER = re.compile(rb"^version https://git-lfs\.github\.com/spec/v1\n(?:.*\n)*?"
                     rb"oid sha256:([0-9a-f]{64})\nsize (\d+)\n")
POINTER_BYTES = 1024


def ask(repo, *args):
    """Run one read of git that starts no program of the repository's; return the finished process, bytes."""
    argv = [*READ, "-C", repo, *args]
    return subprocess.run(argv, executable=interpreter.started(argv), capture_output=True, check=False,
                          timeout=GIT_SECONDS)


def filter_settings(repo, kept=()):
    """Return (-c pairs, filters left with no command) that stop each filter the repository's own config names, but
    those named in `kept`.

    A filter the person's own config names too keeps the person's command, so an ordinary Git LFS setup is read as
    before. A git with no --show-scope (before 2.26) gets every filter switched off.
    """
    done = ask(repo, "config", "-z", "--list", "--show-scope", "--includes")
    if done.returncode != 0:
        return filters_off(repo, None, ["diff"]), ()
    fields = done.stdout.decode("utf-8", "surrogateescape").split("\0")
    theirs, own = {}, {}
    for scope, entry in zip(fields[0::2], fields[1::2]):
        key, _, value = entry.partition("\n")
        found = PROGRAM_KEY.match(key)
        if found and found.group(1):  # a filter; --no-textconv and --no-ext-diff stop the diff programs
            (theirs if scope in PROJECT_SCOPES else own)[key] = value
    pairs, bare = [], []
    for key in theirs:
        name, leaf = key[len("filter."):].rsplit(".", 1)
        if name in kept:
            continue
        if "=" in name:
            stop(f"cannot check git: the repository names a filter with `=` in its name ({shown(name)}), which cannot "
                 "be switched off for a read")
        value = own.get(key, "false" if leaf.lower() == "required" else "")
        pairs += ["-c", f"{key}={value}"]
        if key not in own and leaf.lower() != "required":
            bare.append(name)
    return pairs, tuple(dict.fromkeys(bare))


def trusted(repo):
    """Say which filters of the repository's own config the hook runs, as the person's git does (git-crypt writes its
    filter there): True for all of them, in the folder recorded for a set-up project or a worktree of it; else the
    names. An origin address can be claimed, so another folder under it keeps only a filter worded as in the recorded
    folder's own config whose command names no file of this one. None is kept in a project not set up."""
    import loop_paths  # it imports this module
    import records_place
    try:
        paths = loop_paths.locate(repo, owners=False)
        if not os.path.isfile(paths["settings"]):
            return ()
        saved, top = loop_paths.load()["projects"], paths["production"]
        root = records_place.entry_of({"projects": saved}, paths["key"], top).get("root")
    except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError, AttributeError):
        return ()
    shared = common(root) if root else None
    if any(entry.get("root") == top for entry in saved.values()) or shared and shared == common(top):
        return True
    recorded = own_filters(root) if root else {}
    return tuple(name for name, lines in own_filters(top).items()
                 if recorded.get(name) == lines and not any(names_file(top, value) for value in lines.values()))


def common(folder):
    """Return the real path of the git folder a work tree shares with its worktrees, or None when git does not say. No
    --path-format: a git before 2.31 echoes it and exits 0, which would make any two folders answer alike."""
    done = ask(folder, "rev-parse", "--git-common-dir")
    found = done.stdout.decode("utf-8", "surrogateescape").rstrip("\r\n")
    if done.returncode != 0 or not found or "\n" in found:
        return None
    return os.path.realpath(os.path.join(folder, found))


def own_filters(folder):
    """Return {filter name: {key: value}} of the config of a repository itself, with what it includes."""
    done, found = ask(folder, "config", "--local", "--includes", "--list", "-z"), {}
    for entry in done.stdout.decode("utf-8", "surrogateescape").split("\0"):
        key, _, value = entry.partition("\n")
        if key.startswith("filter."):
            found.setdefault(key[len("filter."):].rsplit(".", 1)[0], {})[key] = value
    return found


def names_file(top, command):
    """Say whether a filter's command could run a file of the folder: a relative path, a variable, or a word that names
    one there."""
    for word in command.replace('"', " ").replace("'", " ").split():
        path = os.path.join(top, word)
        if "$" in word or "`" in word or "/" in word and not os.path.isabs(word) \
                or os.path.exists(path) and interpreter.inside(top, path):
            return True
    return False


def may_name_a_filter(repo):
    """Say whether the repository's own config could name a filter: its files hold `filter`, or include others. A
    file read in place of a git process; anything else than a plain .git folder above the path says yes."""
    if "GIT_DIR" in os.environ:
        return True
    folder = os.path.realpath(repo)
    while not os.path.lexists(os.path.join(folder, ".git")) and os.path.dirname(folder) != folder:
        folder = os.path.dirname(folder)
    for name in ("config", "config.worktree"):
        try:
            with open(os.path.join(folder, ".git", name), "rb") as handle:
                text = handle.read().lower()
        except FileNotFoundError:
            if name == "config.worktree":
                continue
            return True
        except OSError:
            return True
        if b"filter" in text or b"include" in text:
            return True
    return False


def before_yes(repo, args, cache=None):
    """Return (the arguments, the leading git options, the filters left with no command) of a git read: for ls-files,
    and for what the hook reads (`cache` is its one-call answers), made as project_off says; else as given."""
    word = args[0] if args else ""
    if word != "ls-files" and (cache is None or word not in HOOK_READS):
        return args, [], ()
    return (no_programs(args), *project_off(repo, args, cache))


def project_off(repo, args, cache=None):
    """Return (the leading git options of a read made before the person has said yes, the filters left with no
    command): no fsmonitor, no hook and, for a read of the work tree of a project not set up, no filter the project
    names. `cache` keeps the config's answer for one hook call."""
    if not args or args[0] not in FILTERED:
        return UNASKED, ()
    key = ("filters", repo)
    found = cache.get(key) if cache is not None else None
    if found is None:
        kept = trusted(repo) if may_name_a_filter(repo) else True
        found = ([], ()) if kept is True else filter_settings(repo, kept)
        if cache is not None:
            cache[key] = found
    return [*UNASKED, *found[0]], found[1]


def lfs_unchanged(repo, args, done, bare=True):
    """Return a finished `diff --name-only -z` without the files that differ only because a filter was switched off:
    a Git LFS pointer in git whose file on disk has the pointer's size and sha256. Anything else is left as git said."""
    if not (bare and args[:1] == ["diff"] and "-z" in args and "--name-only" in args and "--cached" not in args
            and done.returncode == 0 and done.stdout):
        return done
    words = args[1:args.index("--")] if "--" in args else args[1:]
    revisions = [word for word in words if not word.startswith("-")]
    if len(revisions) > 1 or any(".." in word for word in revisions):
        return done  # two commits: no work tree file is read
    top = ask(repo, "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        return done
    top = top.stdout.decode("utf-8", "surrogateescape").strip()
    text = isinstance(done.stdout, str)
    zero = "\0" if text else b"\0"
    kept = [name for name in done.stdout.split(zero) if name and not pointed(
        repo, f"{revisions[0] if revisions else ''}:{name if text else name.decode('utf-8', 'surrogateescape')}",
        os.path.join(top, name if text else name.decode("utf-8", "surrogateescape")))]
    done.stdout = zero.join(kept) + (zero if kept else zero[:0])
    return done


def pointed(repo, blob, path):
    """Say whether git holds a Git LFS pointer for a file (`rev:name`) and the file on disk is what it points at."""
    size = ask(repo, "cat-file", "-s", blob)
    if size.returncode != 0 or int(size.stdout) > POINTER_BYTES or os.path.islink(path) or not os.path.isfile(path):
        return False
    found = POINTER.match(ask(repo, "cat-file", "blob", blob).stdout)
    if not found or os.path.getsize(path) != int(found.group(2)):
        return False
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest() == found.group(1).decode("ascii")
