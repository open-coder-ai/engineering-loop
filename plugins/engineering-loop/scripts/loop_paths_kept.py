"""Answers git need not be asked for twice: a repo question outside every repo, and a config parsed once."""
import functools
import os
import subprocess

import interpreter


NEEDS_A_REPO = ("--show-toplevel", "--absolute-git-dir", "--git-dir", "--git-common-dir", "--abbrev-ref")
PLACE_VARIABLES = ("GIT_DIR", "GIT_WORK_TREE", "GIT_CEILING", "GIT_COMMON_DIR", "GIT_OBJECT", "GIT_NAMESPACE")


def outside_a_repo(folder, args):
    """Return git's own failure for a repo question asked in a folder with no repo in it or above it, else None.

    Only for rev-parse with a repo flag and for symbolic-ref, which fail there, and only when git is on the PATH (a
    missing git stays the failure it is). Any .git entry (a folder, or the file of a worktree or submodule), any
    bare-looking folder (HEAD and objects) or any variable that moves git's places means a repo may be there, so git is
    asked as before. A process start is what a Windows runner spends its seconds on, and a hook call in a folder
    outside every repo cost four of them."""
    word = args[0] if args else ""
    asks = word == "symbolic-ref" or word == "rev-parse" and any(arg in NEEDS_A_REPO for arg in args)
    if not asks or not os.path.isdir(folder) or any(name.startswith(PLACE_VARIABLES) for name in os.environ) \
            or not interpreter.present("git"):
        return None
    top = os.path.realpath(folder)
    while True:
        if os.path.lexists(os.path.join(top, ".git")) or all(os.path.exists(os.path.join(top, name))
                                                             for name in ("HEAD", "objects")):
            return None
        if top == os.path.dirname(top):
            break
        top = os.path.dirname(top)
    return subprocess.CompletedProcess(list(args), 128, "", "fatal: not a git repository (or any of the parent "
                                                            "directories): .git\n")


def kept_by_bytes(parse, limit=256):
    """Return parse(data, name) with its answer kept for the process by the bytes: a changed file is parsed afresh.

    Every git call in a specs repo checks its config files, and each check was a process start; a list answer is
    handed out as a copy, so no caller changes what the next one gets."""
    kept = {}

    @functools.wraps(parse)
    def wrapper(data, name="config"):
        """Return the kept answer for these bytes, or parse them and keep it."""
        if data not in kept:
            if len(kept) >= limit:
                kept.clear()
            found = parse(data, name)
            kept[data] = None if found is None else tuple(found)
        return None if kept[data] is None else list(kept[data])

    wrapper.kept = kept
    return wrapper


# git words that change nothing in a repo in any form; symbolic-ref, config and remote only in the forms `reads` names
READ_VERBS = frozenset({"rev-parse", "rev-list", "show", "log", "diff", "diff-tree", "ls-tree", "ls-files", "cat-file",
                        "merge-base", "for-each-ref", "status", "check-attr", "check-ignore", "show-ref", "var"})
CONFIG_READS = frozenset({"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--list", "-l"})
CONFIG_WRITES = frozenset({"--add", "--unset", "--unset-all", "--replace-all", "--rename-section", "--remove-section",
                           "--edit", "-e"})
# what may stand beside the one name of `git config <name>`, which reads it; a flag not listed here is not read
CONFIG_PLAIN = frozenset({"--bool", "--int", "--path", "--null", "-z", "--includes", "--no-includes", "--local",
                          "--global", "--system", "--worktree", "--show-origin", "--show-scope"})
KEYED = frozenset({"capture_output", "check", "text", "encoding", "errors", "stdin", "timeout", "universal_newlines"})


def reads(args):
    """Say whether git arguments (with any leading -c settings) are in a form that changes nothing in the repository."""
    while args[:1] == ["-c"] and len(args) > 1:
        args = args[2:]
    word, rest = (args[0], args[1:]) if args else ("", [])
    if any(arg.startswith("--output") for arg in rest):
        return False
    if word == "hash-object":
        return "-w" not in rest
    if word in READ_VERBS:
        return True
    if word == "symbolic-ref":  # with two names, or -d, it writes
        return len([arg for arg in rest if not arg.startswith("-")]) == 1 and not {"-d", "--delete", "-m"} & set(rest)
    if word == "config":
        if CONFIG_WRITES & set(rest):
            return False
        names = [arg for arg in rest if not arg.startswith("-")]
        plain = all(arg in CONFIG_PLAIN or arg.startswith("--type=") for arg in rest if arg.startswith("-"))
        return bool(CONFIG_READS & set(rest)) or plain and len(names) == 1 and "." in names[0]
    if word == "branch":
        return rest == ["--show-current"]
    return word == "remote" and (not rest or rest[0] == "get-url")


def scratch_hash(args, extra):
    """Say whether this is hash-object writing into a throwaway object folder: it leaves the repository as it was."""
    return args[:1] == ["hash-object"] and "GIT_OBJECT_DIRECTORY" in (extra or {})


def once(cache, repo, args, run, *, flags=(), env=None, extra=None, programs=False, **options):
    """Return run()'s finished git process, asked once while `cache` lives (one gate hook call; None keeps nothing).

    Kept only for a read form with no standard input, under all that shapes the answer: folder, arguments, leading
    options, environment, current folder and how the output is read. A form that may change the repository empties the
    whole cache first. A call that raises keeps nothing."""
    if cache is None:
        return run()
    args = [str(arg) for arg in args]
    if not reads(args):
        if not scratch_hash(args, extra):
            cache.clear()
        return run()
    if options.get("input") is not None or options.get("stdin") not in (None, subprocess.DEVNULL) \
            or set(options) - KEYED - {"input"}:
        return run()
    shape = sorted((name, value) for name, value in options.items() if name not in ("timeout", "input", "stdin"))
    key = ("git", str(repo), tuple(args), tuple(flags), tuple(sorted((os.environ if env is None else env).items())),
           tuple(sorted((extra or {}).items())), programs, os.getcwd(), tuple(shape))
    if key not in cache:
        cache[key] = run()
    done = cache[key]
    return subprocess.CompletedProcess(done.args, done.returncode, done.stdout, done.stderr)


def kept_runs(read):
    """Return run_in: read() gives (the cache of this hook call, or None; the function that starts git), looked up at
    each call, and a read is asked once while the cache lives (once)."""
    def run_in(repo, args, **asked):
        cache, run = read()
        return once(cache, repo, args, lambda: run(repo, args, **asked), **asked)
    return run_in
