"""Make a feature's own checkout folder: where it goes, what a left one holds, and when it may be removed."""
import contextlib
import os
import re
import stat

import loop_paths
import project_run as run
import suite_clone


def work_folder(ctx, feature):
    """Return the feature's own checkout: <loop home>/work/<project>/<feature>, outside both repos."""
    return os.path.join(loop_paths.home(), "work", ctx["project"], feature)


def remove_work(folder):
    """Remove a feature's checkout; a folder that is gone is nothing to do."""
    real = os.path.realpath(folder)
    with contextlib.suppress(FileNotFoundError):
        loop_paths.rmtree(folder)
    loop_paths.TRUSTED_CHECKOUTS.discard(real)  # a folder that is gone is no driver checkout: its name may be cloned


def git_in(folder, *args):
    """Run hardened git in a work checkout (suite_clone.git: loop_paths.run_in, no GIT_* variable); raise on failure."""
    code, output = suite_clone.git(folder, *args)
    if code != 0:
        raise run.Refused(f"git {' '.join(args[:2])} failed in the work checkout: {output}")
    return output


def clear_path(folder):
    """Refuse a link, or anything that is not a folder, at the checkout's path or at a folder of <home>/work above it:
    a clone or a session must never run through a link to another place."""
    work = os.path.join(loop_paths.home(), "work")
    path = work
    for part in ["", *os.path.relpath(folder, work).split(os.sep)]:
        path = os.path.join(path, part) if part else path
        try:
            mode = os.lstat(path).st_mode
        except FileNotFoundError:
            return
        if stat.S_ISLNK(mode) or not stat.S_ISDIR(mode):
            raise run.Refused(f"{path} is a link or not a folder: a feature's checkout is made only in a real folder "
                              f"under {work}; a person removes or renames it, then run the feature again")


KEPT = 10  # the most folders moved aside (<feature>.left-<n>) that one feature may have: more are listed, not made
LOCAL_REFS = ("refs/heads/", "refs/remotes/origin/")


GIT_FILES = frozenset({"HEAD", "config", "index", "packed-refs", "FETCH_HEAD", "ORIG_HEAD", "COMMIT_EDITMSG",
                       "config.worktree", "gc.log", "gc.log.lock", "MERGE_RR", "info/refs"})
GIT_PATHS = re.compile(r"^(?:logs/.+|refs/.+|objects/[0-9a-f]{2}/[0-9a-f]{38,62}"
                       r"|objects/pack/pack-[0-9a-f]{40,64}\.(?:pack|idx|rev|bitmap|mtimes|promisor)"
                       r"|objects/pack/multi-pack-index(?:-[0-9a-f]{40,64}\.(?:bitmap|rev))?"
                       r"|objects/info/(?:packs|commit-graph)"
                       r"|objects/info/commit-graphs/(?:commit-graph-chain|graph-[0-9a-f]{40,64}\.graph)"
                       r"|sharedindex\.[0-9a-f]{40,64})$")
SHAS = 200  # the most distinct commits the check will ask the production repo about; more is not provably nothing


def git_dir_unexpected(git_dir):
    """Return the first path in a .git folder that a clone of this loop and the git a session runs do not make (a note
    in info/, a hook, the LFS cache, a worktree, a link), or None: the files git writes are listed, nothing else is."""
    for root, folders, names in os.walk(git_dir):
        for name in [*folders, *names]:
            if os.path.islink(os.path.join(root, name)):
                return os.path.join(root, name)
        for name in names:
            rel = os.path.relpath(os.path.join(root, name), git_dir).replace(os.sep, "/")
            if rel not in GIT_FILES and not GIT_PATHS.fullmatch(rel):
                return rel
    return None


def hide_commit_graphs(git_dir):
    """Move the split commit-graph folder git writes (objects/info/commit-graphs/) out of the way of the hardened git,
    which will not read a folder there; return where it went, or None. Call it after git_dir_unexpected found no link
    on the way and only names of git's own in the folder; nothing is deleted, restore_commit_graphs puts it back."""
    folder = os.path.join(git_dir, "objects", "info", "commit-graphs")
    if not os.path.isdir(folder):
        return None
    held = os.path.join(git_dir, "loop-held-commit-graphs")
    os.rename(folder, held)
    return held


def restore_commit_graphs(git_dir, held):
    """Put a folder hide_commit_graphs moved back where git keeps it."""
    if held is not None and os.path.isdir(held):
        os.rename(held, os.path.join(git_dir, "objects", "info", "commit-graphs"))


def cache_file(path):
    """Say whether a path (relative, forward slashes) is a file a test run regenerates: Python bytecode (.pyc or .pyo),
    or one of the files pytest, mypy or ruff write in their own cache folder. A note or data file put in one is not."""
    parts = path.split("/")
    name = parts[-1]
    if name.endswith((".pyc", ".pyo")):
        return True
    if ".pytest_cache" in parts[:-1]:
        return name in {"README.md", "CACHEDIR.TAG", ".gitignore", "lastfailed", "nodeids", "stepwise"}
    if ".mypy_cache" in parts[:-1]:
        return name in {"CACHEDIR.TAG", ".gitignore", "missing_stubs"} or name.endswith(".json")
    if ".ruff_cache" in parts[:-1]:
        return name in {"CACHEDIR.TAG", ".gitignore"} or re.fullmatch(r"[0-9a-f]{8,}", name) is not None
    return False


def regenerable(folder, path):
    """Say whether an ignored path status names is only regenerable cache: a file by its name; a folder by every file
    in it (status names an ignored folder whole)."""
    if not path.endswith("/"):
        return cache_file(path)
    for root, _, names in os.walk(os.path.join(folder, path)):
        for name in names:
            if not cache_file(os.path.relpath(os.path.join(root, name), folder).replace(os.sep, "/")):
                return False
    return True


def held_by_origin(production, sha):
    """Say whether a commit is held by the origin, as the production repo (which has just fetched it) knows: the commit
    is there and some origin branch contains it. A commit the production repo lacks was never pushed."""
    code, found = run.run_git(production, "for-each-ref", "--contains", sha, "--format=%(refname)",
                              "refs/remotes/origin")
    return code == 0 and bool(found.strip())


def reflog_shas(logs):
    """Return the commits every reflog under .git/logs names (old and new of each line), or None when one cannot be
    read."""
    found = set()
    for root, _, names in os.walk(logs):
        for name in names:
            try:
                with open(os.path.join(root, name), encoding="utf-8", errors="replace") as handle:
                    for line in handle:
                        found |= {word for word in line.split(" ", 2)[:2] if len(word) == 40 and word.strip("0")}
            except OSError:
                return None
    return found


def holds_nothing_to_lose(folder, production):
    """Say whether a left checkout is provably nothing: reproducible from the origin, so removing it loses no work.

    Read-only and hardened for the time of the check (it is a driver checkout: a program-running config refuses the
    git); the folder is not left registered. It must hold no change, no untracked file, no ignored file but a cache a
    run regenerates, no index flag (assume-unchanged, skip-worktree), no worktree, no LFS cache, no file in .git the
    loop's own git does not make, a HEAD on a branch, only local branches and origin refs (no tag, stash or notes),
    and every ref tip and every commit its reflogs name must be held by the origin (held_by_origin). A commit the
    reflog alone holds is work; one reachable from an origin branch is not. Anything it cannot read is not provably
    nothing.
    """
    real = os.path.realpath(folder)
    was = real in loop_paths.TRUSTED_CHECKOUTS
    loop_paths.trust_checkout(folder)
    git_dir = os.path.join(folder, ".git")
    held, nothing = None, False
    try:
        if not os.path.isdir(git_dir) or os.path.islink(git_dir):
            return False
        if git_dir_unexpected(git_dir) is not None:
            return False  # a file git itself does not make in .git (info/, hooks/, lfs/, worktrees/, a link, notes)
        held = hide_commit_graphs(git_dir)
        code, changed = suite_clone.git(folder, "status", "--porcelain=v1", "--untracked-files=all", "--ignored")
        if code != 0 or any(not line.startswith("!! ") or not regenerable(folder, line[3:])
                            for line in changed.splitlines()):
            return False
        code, flags = suite_clone.git(folder, "ls-files", "-v")
        if code != 0 or any(line[:1] != "H" for line in flags.splitlines()):
            return False  # h (assume-unchanged), S (skip-worktree) and the rest: edits git does not show
        if suite_clone.git(folder, "symbolic-ref", "--quiet", "HEAD")[0] != 0:
            return False  # a detached HEAD may hold a commit no branch does
        code, refs = suite_clone.git(folder, "for-each-ref", "--format=%(objectname) %(refname)")
        if code != 0:
            return False
        tips = set()
        for line in refs.splitlines():
            tip, _, name = line.partition(" ")
            if not name.startswith(LOCAL_REFS):
                return False  # a tag, a stash, notes or any other ref
            tips.add(tip)
        logged = reflog_shas(os.path.join(git_dir, "logs"))  # read as files: the hardened git's private copy has none
        if logged is None:
            return False
        tips |= logged
        if len(tips) > SHAS or run.run_git(production, "fetch", "--quiet", "origin")[0] != 0:
            return False
        nothing = all(held_by_origin(production, tip) for tip in sorted(tips))
        return nothing
    finally:
        if not nothing:
            restore_commit_graphs(git_dir, held)  # a folder that stays is left as it was
        if not was:
            loop_paths.TRUSTED_CHECKOUTS.discard(real)  # the clone that follows is made before it is registered again


def kept_folders(folder):
    """Return the folders moved aside for this checkout's path, sorted."""
    parent, name = os.path.dirname(folder), os.path.basename(folder)
    return sorted(os.path.join(parent, one) for one in os.listdir(parent) if one.startswith(name + ".left-")) \
        if os.path.isdir(parent) else []


def settle_left(folder, production):
    """Deal with a folder an earlier run left at the checkout's path: an empty one, or one provably nothing
    (holds_nothing_to_lose), is removed; anything else is moved aside to <feature>.left-<n> and said, never deleted. At
    KEPT folders already moved aside the run is refused, naming them, so they cannot pile up unseen."""
    if not os.path.lexists(folder):
        return
    if not os.listdir(folder) or holds_nothing_to_lose(folder, production):
        remove_work(folder)
        return
    kept = kept_folders(folder)
    if len(kept) >= KEPT:
        raise run.Refused(f"{len(kept)} checkouts of {os.path.basename(folder)} are kept aside already "
                          f"({', '.join(kept)}) and {folder} holds work that is not pushed or not clean: a person "
                          "reads them and removes the ones they do not need, then runs the feature again")
    number = 1
    while os.path.lexists(f"{folder}.left-{number}"):
        number += 1
    aside = f"{folder}.left-{number}"
    os.rename(folder, aside)
    loop_paths.TRUSTED_CHECKOUTS.discard(os.path.realpath(folder))  # the name is free again; the moved folder is not it
    print(f"{os.path.basename(folder)}: the checkout an earlier run left holds work that is not provably pushed or "
          f"is not clean; it was moved aside to {aside} (kept, never removed by the driver)")
