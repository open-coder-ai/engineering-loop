"""Read a repo's State for the project branch rule with git: what is checked out, and where pushes and fetches land."""
import os
import subprocess

import loop_paths
from gate_project_names import HEADS, State, is_project

# The stored settings a rebase reads (gate_project_stored judges them).
STORED = r"^(sequence\.editor|core\.editor|rebase\.instructionformat|pull\.rebase|branch\..*\.rebase)$"


def state_of(repo, run=None):
    """Read a repo's State: the branch checked out, its project branches and aliases, push and fetch settings."""
    def git(*args):
        """Return (exit code, output) of a git command in the repo."""
        try:
            done = (run(["git", "-C", repo, *args], capture_output=True, text=True, check=False, timeout=20) if run
                    else loop_paths.run_in(repo, args, capture_output=True, text=True, check=False, timeout=20))
        except (OSError, subprocess.SubprocessError, loop_paths.NotSet):
            return 128, ""
        return done.returncode, done.stdout.strip()

    code, head = git("symbolic-ref", "--quiet", "HEAD")
    current = HEADS.sub("", head) if code == 0 else "" if git("rev-parse", "--verify", "--quiet", "HEAD")[0] == 0 \
        else None
    rebasing = None
    for folder in ("rebase-merge", "rebase-apply"):
        code, path = git("rev-parse", "--git-path", f"{folder}/head-name")
        try:
            with open(path if os.path.isabs(path) else os.path.join(repo, path), encoding="utf-8") as handle:
                rebasing = HEADS.sub("", handle.read().strip()) if code == 0 else rebasing
        except OSError:
            pass
    code, listed = git("for-each-ref", "--format=%(refname)", "refs/heads/project/")  # :short says heads/x beside a tag
    projects = tuple(HEADS.sub("", name) for name in listed.split()) if code == 0 else (
        "a branch the gate cannot list",)
    code, links = git("for-each-ref", "--format=%(refname) %(symref)", "refs/heads/")
    aliases = tuple(HEADS.sub("", line.split()[0]) for line in links.splitlines()
                    if len(line.split()) > 1 and is_project(line.split()[1])) if code == 0 else ("*",)
    read = [git("config", *args) for args in (("--get-regexp", r"^remote\..*\.push$"), ("push.default",),
                                               ("--type=bool", "--get-regexp", r"^remote\..*\.mirror$"),
                                               ("--get-regexp", r"^remote\..*\.fetch$"),
                                               ("--type=bool", "rebase.updateRefs"),
                                               ("branch.{}.merge".format(current or "."),),
                                               ("--get-regexp", r"^branch\..*\.merge$"))]
    (pushes, mode, mirrors, fetches, updates, merge, tracked), conf = read, None
    if current is not None and all(code <= 1 for code, _ in read):  # git config exits 1 when nothing is set
        conf = (tuple(line.split(None, 1)[-1] for line in pushes[1].splitlines()),
                any(line.split()[-1] == "true" for line in mirrors[1].splitlines()), mode[1], merge[1])
    fetched = tuple(line.split(None, 1)[-1] for line in fetches[1].splitlines()) if fetches[0] <= 1 else None

    merges = tuple((line.split(None, 1)[0][len("branch."):-len(".merge")], line.split(None, 1)[-1])
                   for line in tracked[1].splitlines()) if tracked[0] <= 1 else None

    code, folders = git("rev-parse", "--absolute-git-dir", "--git-common-dir")
    where = (os.path.realpath(repo), *(os.path.realpath(os.path.join(repo, line)) for line in folders.splitlines())
             ) if code == 0 and len(folders.splitlines()) == 2 else None
    code, stored = git("config", "init.templateDir")
    template = stored if code == 0 else "" if code == 1 else None

    def commit(word):
        """Say whether git reads a word as a revision: git reset takes it as one before it tries it as a path."""
        return git("rev-parse", "--verify", "--quiet", "--end-of-options", word)[0] == 0

    return State(current, rebasing, projects, bare_of(conf, current), fetched, updates[1] == "true" or updates[0] > 1,
                 aliases, commit, conf, merges, where, template, read_stored(git), read_todo(repo, git, rebasing))


def read_todo(repo, git, rebasing):
    """Return the command words of the lines a stopped rebase has left to run; () when none stopped, None unread."""
    if rebasing is None:
        return ()
    code, path = git("rev-parse", "--git-path", "rebase-merge/git-rebase-todo")
    if code != 0:
        return None
    try:
        with open(os.path.join(repo, path), encoding="utf-8", errors="replace") as handle:  # a join keeps an absolute
            lines = handle.read().splitlines()
    except FileNotFoundError:
        return ()  # a rebase of the apply kind keeps no todo list
    except OSError:
        return None
    return tuple(line.split()[0] for line in lines if line.strip() and not line.lstrip().startswith("#"))


def read_stored(git):
    """Return ((key, value), ...) of the stored settings a rebase reads, keys lower-cased; None when unread."""
    code, listed = git("config", "--get-regexp", STORED)
    if code > 1:
        return None
    pairs = (line.partition(" ") for line in listed.splitlines() if line.strip())
    return tuple((name.lower(), value) for name, _, value in pairs)


def bare_of(conf, current):
    """Return the refspecs a push with none sends, from (remote.<name>.push, mirror, push.default, upstream).

    With push.default=upstream and no upstream, git stops, or with push.autoSetupRemote sends the branch by name.
    """
    if conf is None or current is None:
        return None
    specs, mirror, default, merge = conf
    derived = {"nothing": "", "matching": ":", "upstream": merge or current, "tracking": merge or current}.get(
        (default or "simple").lower(), current) if current else ""
    return tuple(specs) + (("--mirror",) if mirror else ()) + ((derived,) if derived else ())
