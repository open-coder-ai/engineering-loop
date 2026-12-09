"""Run the driver's own steps one at a time, so the lead session orchestrates and Python keeps every check."""
import os
import sys

if __name__ == "__main__":  # run only the plugin's source, as project_run.py does: the same flags, the same re-exec
    _NOWHERE = os.path.join(os.path.abspath(__file__), "no-bytecode")  # a folder under a file: it cannot exist
    os.environ.update(PYTHONPYCACHEPREFIX=_NOWHERE, PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")  # children
    if not (sys.flags.no_site and sys.flags.no_user_site and sys.flags.ignore_environment
            and sys.pycache_prefix == _NOWHERE):
        _ARGV = [sys.executable, "-S", "-B", "-X", f"pycache_prefix={_NOWHERE}", "-E", "-s", os.path.abspath(__file__),
                 *sys.argv[1:]]
        if os.name == "nt":  # no exec there: run the flagged step and pass on its exit code
            import subprocess as _subprocess
            sys.exit(_subprocess.call(_ARGV))
        os.execv(sys.executable, _ARGV)
    sys.dont_write_bytecode = True

import argparse
import contextlib
import copy
import json
import re
import signal
import stat
import subprocess
import tempfile
import traceback

import check_backlog
import dry_run_agent
import feature_overlap
import loop_paths
import person_step
import project_run as run
import project_sync as sync
import project_trust
import suite_clone
from loop_md import console_replace


NotNow = run.NotNow  # a step the project is not ready for: refused, and the project is not marked stopped
EXITS = "exit codes: 0 done; 1 stopped (the stop is named); 2 refused, or an internal error; 130 interrupted"
SIGNALS = [getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name)]

def guarded(ctx, status, step):
    """Run a step as the driver's loop runs an item: a stop is recorded and published, a refusal recorded too."""
    try:
        return step()
    except NotNow:
        raise
    except run.Stopped as stop:
        with run.synced(ctx, status):  # the specs repo commit too: one git writer at a time
            status["stopped"] = run.stop_entry(stop)
            run.save(ctx, status, force=True)
            reason, needs = status["stopped"]["reason"], status["stopped"]["needs"]
            run.publish(ctx, f"project status: stopped, {reason}")
        print(f"stopped: {reason}; needed: {needs}")
        return 1
    except Exception as error:  # a refusal, or an internal error: either is recorded as the stop, then raised
        internal = not isinstance(error, run.Refused)
        status["stopped"] = {"reason": f"internal error: {type(error).__name__}: {error}" if internal else str(error),
                             "needs": "a person to fix what stopped the step"}
        with contextlib.suppress(Exception) if internal else contextlib.nullcontext():
            run.save(ctx, status, force=True)
        raise


def load(ctx, backlog):
    """Load the status through resume's checks (hash record, anchor, plugin pin, backlog); refuse a stopped one."""
    status = run.reopen_project(ctx, backlog, one_session=False)
    ctx["sync_base"] = copy.deepcopy(status)
    if status.get("stopped"):
        raise NotNow(f"the project is stopped ({status['stopped']['reason']}); needed: "
                     f"{status['stopped']['needs']}; then project_step.py resume")
    return status


def start(ctx, backlog, args):
    """Start the project as the driver's start does (pin, approval, preflight, project branch); run no item."""
    if run.layout2(ctx) and run.run_git(ctx["production"], "remote", "get-url", "origin")[0] != 0:
        raise run.Refused("a split runs its features in checkouts of their own, made from the production repo's origin "
                          "(design OQ-8): this repo has no origin, so parallel runs cannot start; add one "
                          "(git remote add origin <address>), push the default branch, then start")
    with run.synced(ctx):
        status = run.open_project(ctx, backlog)
    print(f"started: project branch {status['branch']}; next: project_step.py tip")
    return 0


def resume(ctx, backlog, args):
    """Carry on after a stop or a crash, as the driver's resume does before its loop: clear the stop, check again."""
    with run.synced(ctx):
        status = run.reopen_project(ctx, backlog)  # refuses on a person's stop, and while a session or run lives
        status["stopped"] = None
        return guarded(ctx, status, lambda: resumed(ctx, status))


def resumed(ctx, status):
    """Run resume's checks and the preflight, its probe session counted; save and say what is next."""
    run.check_project(ctx, status["approval"])
    run.reconcile_delivery(ctx, status)
    run.retry_locks(ctx, status)
    run.budget_stop(ctx, status)  # before the preflight: its probe is a paid session
    run.run_preflight(ctx, status=status)
    run.save(ctx, status)
    print("resumed: the checks and the preflight passed; next: project_step.py tip")
    return 0


DELIVERY_SECONDS = 30  # the whole overlap report before a delivery, which holds the project lock meanwhile


def overlaps(ctx, status=None, seconds=None):
    """Return the printed lines of the overlap report (none when there are none), after setting `overlaps` in status.

    Detected, never a stop: only a layout-2 split is checked, a feature with no pushed branch or a check that cannot
    read says nothing, and any other failure of the check is one line "overlap: could not check (...)". Whatever
    happens here, the step goes on as it would without the check. It never saves: the caller does.
    """
    if not run.layout2(ctx):
        return []
    try:
        found = feature_overlap.compute(ctx, ctx["production"], only_split=ctx.get("split"), seconds=seconds)
        found.pop(feature_overlap.UNREADABLE_KEY, None)  # a feature with no branch yet is not an overlap
        if status is not None:
            trial = copy.deepcopy(status)
            feature_overlap.apply(trial, found)
            status.clear()
            status.update(trial)
        return [f"overlap: {line}" for line in feature_overlap.report_lines(found)] if any(found.values()) else []
    except feature_overlap.Expired:
        return ["overlap: could not check (it ran out of time)"]
    except (feature_overlap.Unreadable, run.Refused):
        return []
    except Exception as error:  # noqa: BLE001 the check never changes a delivery, an exit code or the record
        return [f"overlap: could not check ({type(error).__name__}: {str(error)[:200]})"]


def before_delivery(ctx):
    """Return run.deliver and a wrapper of it that prints the overlap report, bounded in time, before each delivery."""
    delivering = run.deliver

    def deliver(*args):
        """Print the overlaps (it writes nothing), then deliver as run.deliver does."""
        lines = overlaps(ctx, seconds=DELIVERY_SECONDS)
        if lines:
            print("\n".join(lines))
        return delivering(*args)

    return delivering, deliver


def finish(ctx, backlog, args):
    """Write the final record as project_run.py finish does, once no item runs; it starts no session."""
    with run.synced(ctx):
        status = run.load_status(ctx)
        before = copy.deepcopy(status)
        lines = overlaps(ctx, status)
        if status != before:
            run.save(ctx, status)  # the record is built from the saved status
        if lines:
            print("\n".join(lines))
        return run.close_project(ctx)  # refuses while any run or session of the project lives


def tip(ctx, backlog, args):
    """Run the suite on the project branch tip; red registers one repair item, red after a repair stops."""
    with run.synced(ctx):
        status = load(ctx, backlog)
        return guarded(ctx, status, lambda: tipped(ctx, status, backlog))


def tipped(ctx, status, backlog):
    """Check the tip (run.check_tip), record a green one for run and settle which items are ready (the first tip
    after start names them), or ready the repair item it registered."""
    repair = (status.get("repair") or {}).get("item")
    if repair and status["items"][repair]["state"] not in run.FINAL:
        raise NotNow(f"the repair item {repair} has not run yet: project_step.py run {run.item_words(ctx, repair)}")
    run.check_project(ctx, status["approval"])
    name = run.check_tip(ctx, status)
    if not name:
        lines = overlaps(ctx, status)  # saved with the green tip below
        if lines:
            print("\n".join(lines))
    if name:
        status["items"][name]["state"] = "ready"
        run.save(ctx, status)
        print(f"tip: red; repair item {name} registered; next: project_step.py run {run.item_words(ctx, name)}")
        return 1
    status["tip_green"] = [ctx["tip_checked"], run.suite_of(ctx, status)]  # the commit the suite ran on
    run.settle(status, backlog)  # as run does before an item: waiting, ready and blocked as the backlog has them
    run.save(ctx, status)
    print(f"tip: green at {status['tip_green'][0][:12]}; items ready: {', '.join(ready(status)) or 'none'}")
    return 0


def ready(status):
    """Return the items a run may start now: ready or running, the repair item alone while there is one."""
    repair = (status.get("repair") or {}).get("item")
    names = [repair] if repair else list(status["items"])
    return [name for name in names if status["items"][name]["state"] in ("ready", "running")]


def catch_up(status, item):
    """Say whether a feature is parked because the driver found the project branch ahead of it (its own field `moved`,
    never the reason text a session wrote): run --feature then starts a catch-up session (design 4.5), which merges the
    branch into the feature's and delivers it again."""
    entry = status["items"].get(item) or {}
    return entry.get("state") == "parked" and entry.get("moved") is True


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
CACHE_FILES = {".pytest_cache": {"README.md", "CACHEDIR.TAG", ".gitignore", "lastfailed", "nodeids", "stepwise"},
               ".mypy_cache": {"CACHEDIR.TAG", ".gitignore", "missing_stubs"}}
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


def origin_url(ctx, url):
    """Return the origin as git would reach it from the production repo: an address as it is, a relative path joined to
    the production repo's folder (git reads it from there, not from where the clone runs)."""
    if loop_paths.SCHEME.match(url) or loop_paths.SCP.match(url) or os.path.isabs(url):
        return url
    return os.path.normpath(os.path.join(ctx["production"], url))


LOCATION_NAMES = ("GIT_DIR", "GIT_WORK_TREE", "GIT_IMPLICIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                  "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX",
                  "GIT_CEILING_DIRECTORIES", "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE", "GIT_REPLACE_REF_BASE",
                  "GIT_NO_REPLACE_OBJECTS", "GIT_DISCOVERY_ACROSS_FILESYSTEM")


def clone_environment():
    """Return the process's own environment, the account's, less the names that say where a repository is (an inherited
    GIT_DIR or GIT_WORK_TREE would put the clone's git folder in the wrong place); the account's config stays."""
    return {name: value for name, value in os.environ.items() if name.upper() not in LOCATION_NAMES}


def plain_clone(url, folder):
    """Clone the origin into a new folder with the account's plain environment and git settings (the owner's decision,
    2026-12-08): one git process receives the account's credentials and config while it fetches from the origin the
    production repository already names. It clones into a private folder of its own made beside the checkout (a name
    no other process can know beforehand), checks that folder is still the one made, and only then moves it into place
    and registers it as a driver checkout, before any other git runs there. The command names the remote `origin`,
    `core.sharedRepository` off and no template folder, so an account setting cannot change what the clone writes into
    its own config. The checkout step stays hardened: LFS files arrive as pointers."""
    clear_path(folder)
    parent = os.path.dirname(folder)
    os.makedirs(parent, exist_ok=True)
    clear_path(parent)
    if os.path.lexists(folder):
        raise run.Refused(f"{folder} is there already: a feature's checkout is cloned into a new folder only")
    if loop_paths.driver_checkout(folder) is not None:
        raise run.Refused(f"{folder} is registered as a driver checkout before its clone: refused")
    scratch = tempfile.mkdtemp(prefix=".clone-", dir=parent)
    made = os.lstat(scratch)
    if os.path.exists(url):
        loop_paths.trust_local(url)  # a local origin this process was told about
    try:
        done = loop_paths.run_in(parent, ["clone", "--quiet", "--no-checkout", "--no-hardlinks", "--template=", "--",
                                          url, scratch],
                                 flags=["-c", "clone.defaultRemoteName=origin", "-c", "core.sharedRepository=false"],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
                                 timeout=600, env=clone_environment())
        now = os.lstat(scratch)
        if (now.st_ino, now.st_dev) != (made.st_ino, made.st_dev) or not stat.S_ISDIR(now.st_mode):
            raise run.Refused(f"{scratch} was replaced while it was cloned into: refused, nothing was registered")
        if done.returncode != 0:
            raise run.Refused(f"git clone failed in the work checkout: {(done.stdout + done.stderr).strip()}")
        if os.path.lexists(folder):
            raise run.Refused(f"{folder} appeared while it was cloned: refused")
        os.rename(scratch, folder)
        placed = os.lstat(folder)  # the final path, after the move: a real folder, the one made, ours
        if (stat.S_ISLNK(placed.st_mode) or not stat.S_ISDIR(placed.st_mode)
                or (placed.st_ino, placed.st_dev) != (made.st_ino, made.st_dev)
                or (hasattr(os, "getuid") and placed.st_uid != os.getuid())):
            if stat.S_ISLNK(placed.st_mode):
                os.unlink(folder)  # the link, never what it points at
            raise run.Refused(f"{folder} is not the folder that was cloned into (a link, or another folder): refused")
    except (OSError, subprocess.SubprocessError, loop_paths.NotSet) as error:
        if os.path.isdir(scratch) and not os.path.islink(scratch):
            remove_work(scratch)
        raise run.Refused(f"git clone failed in the work checkout: {error}")
    except run.Refused:
        if os.path.isdir(scratch) and not os.path.islink(scratch):
            remove_work(scratch)
        raise
    loop_paths.trust_checkout(folder)  # a driver's checkout from here: guarded (config, hooks) before any other git


def make_work(ctx, status, feature):
    """Make the feature's checkout: a clone of the production repo's origin on loop/[feature], cut from the feature's
    own pushed branch when it has one (a rerun), else from origin/project/[split]. Return its folder.

    A folder left by an earlier run is removed only when it holds nothing to lose; else it is moved aside and said
    (settle_left). A link at the path or above it is refused (clear_path). Nothing of the production clone's working
    tree is shared.
    """
    code, url = run.run_git(ctx["production"], "remote", "get-url", "origin")
    if code != 0:
        raise run.Refused("the production repo has no origin: a feature runs in a checkout cloned from it")
    url = origin_url(ctx, url)
    folder = work_folder(ctx, feature)
    clear_path(folder)
    settle_left(folder, ctx["production"])
    plain_clone(url, folder)
    own = suite_clone.git(folder, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/loop/{feature}")
    start = f"origin/loop/{feature}" if own[0] == 0 else f"origin/{status['branch']}"
    git_in(folder, "checkout", "--quiet", "--no-track", "-B", f"loop/{feature}", start)
    note_lfs(folder, feature)
    return folder


def note_lfs(folder, feature):
    """Say once when the checkout holds LFS pointer files (any .gitattributes in it names the lfs filter): the hardened
    checkout runs no filter, so the session sees pointer text and runs `git lfs pull` itself where the project uses
    LFS."""
    code, listed = suite_clone.git(folder, "ls-files", "-z", "--", ":(glob)**/.gitattributes")
    for name in listed.split("\0") if code == 0 else []:
        try:
            with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as handle:
                found = "filter=lfs" in handle.read()
        except OSError:
            continue
        if found:
            print(f"{feature}: the checkout holds LFS pointer files (the driver runs no LFS filter): run `git lfs "
                  f"pull` in {folder} if the project uses LFS")
            return


def write_item(ctx, status, feature):
    """Write and commit the feature's item.json (feature, base, both approved contents) before its session starts."""
    folder = run.spec_dir(ctx, feature)
    try:
        content = loop_paths.approved_content(os.path.join(folder, loop_paths.APPROVAL_FILE))
    except loop_paths.NotSet as error:
        raise run.Refused(str(error))
    item = {"feature": feature, "base": status["branch"], "split_content": status["approval"],
            "feature_content": content}
    path = os.path.join(folder, loop_paths.ITEM)
    if run.read_json(path) != item:
        loop_paths.write_item(folder, item)
    names = [os.path.relpath(path, ctx["specs"])]
    if run.stage(ctx["specs"], names, "item.json"):
        code, output = run.run_git_waiting(ctx["specs"], "commit", "-m", f"{feature}: item.json", "--", *names)
        if code != 0:
            raise run.Refused(f"cannot commit item.json of {feature} to the specs repo: {output}")
        if run.run_git(ctx["specs"], "rev-parse", "--abbrev-ref", "@{u}")[0] == 0:
            run.run_git(ctx["specs"], "push")


def prepare_feature(ctx, status, feature):
    """Layout 2, before a feature's session: its item.json is committed, its own checkout is made, and a catch-up
    (a feature parked because the branch moved) is marked for the session's prompt."""
    write_item(ctx, status, feature)
    if status["items"][feature].get("catch_up"):  # the earlier session's result is not the catch-up's
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(run.spec_dir(ctx, feature), "result.json"))
    ctx["work"] = make_work(ctx, status, feature)


def split_to_drive(args):
    """Return the split a layout-2 command works on; tip, resume and finish take the only started one when none is
    named, and refuse and list them otherwise. None in layout 1 (and for a run, whose feature names its split)."""
    try:
        paths = loop_paths.resolve(args.repo, args.specs)
    except loop_paths.NotSet as error:
        raise run.Refused(str(error))
    if paths.get("layout") != 2:
        return None
    if getattr(args, "feature", None):
        try:
            folder = loop_paths.feature_dir(paths, args.feature)
        except loop_paths.NotSet as error:
            raise run.Refused(str(error))
        if not folder:
            raise run.Refused(f"there is no feature {args.feature!r} in {paths['folder']}")
        return os.path.basename(os.path.dirname(folder))
    started = []
    for name, folder in sorted(loop_paths.split_dirs(paths).items()):
        status = run.read_json(os.path.join(folder, "status.json"))
        if isinstance(status, dict) and not status.get("shipped"):
            started.append(name)
    if len(started) != 1:
        raise run.Refused("name the split with --split: " + (
            f"{len(started)} splits are started ({', '.join(started)})" if started else "no split is started"))
    return started[0]


def person_change(script, word, args, change, note):
    """Run a person's step on a split (reopen, ship): refused in an agent's shell without the person's Allow of this
    exact command line, then under the lock: load, change, save and publish."""
    signal_name = check_backlog.agent_signal()
    if signal_name:
        why = person_step.use_grant(script, getattr(args, "words", None) or [word])
        if why:
            raise run.Refused(person_step.refusal(word, signal_name, why))
    ctx = run.context(args)
    if not run.layout2(ctx):
        raise run.Refused(f"{word} is for a split of a layout-2 specs folder; this project is not laid out in splits")
    run.take_lock(ctx)
    try:
        status = run.load_status(ctx)
        run.refuse_live(ctx, status, word)
        change(ctx, status)
        run.save(ctx, status)
        run.publish(ctx, f"project status: {note}")
    finally:
        run.drop_lock(ctx)
    print(f"{word}: the split {ctx['split']} is now {run.split_state(status)}")
    return 0


def reopen(args):
    """Reverse a finish, as a person: the split takes runs again, and the next finish writes a new record."""
    return person_change("project_step.py", "reopen", args, run.reopen_split, "split reopened by a person")


def ship(args, script="loop_features.py"):
    """Record, as a person, that the split's final pull request merged: the split takes no feature or run again."""
    return person_change(script, "ship", args, lambda ctx, status: run.ship_split(status),
                         "split shipped, its pull request merged")


def run_item(ctx, backlog, args):
    """Run one item (layout 1) or feature (layout 2) as the driver does: its checks, its own session, its delivery."""
    item = args.feature or args.item
    if run.layout2(ctx) != bool(args.feature):
        raise run.Refused("name the feature with --feature in a split, the item with --item in a layout-1 project")
    sync.install(ctx, own=[item])
    with run.synced(ctx):
        status = load(ctx, backlog)
        code = guarded(ctx, status, lambda: claimed(ctx, status, backlog, item))
        ctx["sync_base"] = copy.deepcopy(status)
    if code:
        return code
    try:
        if run.layout2(ctx):
            try:
                guarded(ctx, status, lambda: prepare_feature(ctx, status, item))  # outside the lock: it clones
            except run.Refused:
                with run.synced(ctx, status):  # nothing ran: the feature is as it was before this call
                    entry = status["items"][item]
                    entry.pop("catch_up", None)
                    entry.update(ctx.get("before") or {})
                    run.save(ctx, status)
                raise
        return guarded(ctx, status, lambda: drive(ctx, status, item))
    finally:
        listen()  # the session's kill is over: a signal ends the wait for the lock below
        with run.synced(ctx, status):
            (status.get(sync.RUNS) or {}).pop(item, None)
            run.save(ctx, status)
        if ctx.get("work") and status["items"][item]["state"] == "merged":
            remove_work(ctx["work"])  # delivered: nothing of the checkout is needed again


def claimed(ctx, status, backlog, item):
    """Make the checks the driver's loop makes before an item, then mark it running as this process's run."""
    run.stop_requested(ctx, status)
    if item in run.live_runs(status, ctx):
        raise NotNow(f"{item} is already running in another project_step.py run")
    run.check_project(ctx, status["approval"])
    run.reconcile_delivery(ctx, status)
    run.retry_locks(ctx, status)
    run.budget_stop(ctx, status)
    if status["streak"] >= ctx["cfg"]["stop_after"]:
        raise run.Stopped(f"{status['streak']} items in a row are failed or parked", "a person to read the reasons")
    run.settle(status, backlog)
    catching = run.layout2(ctx) and catch_up(status, item)
    if item not in ready(status) and not catching:
        state = (status["items"].get(item) or {}).get("state", "not an item of this project")
        raise NotNow(f"{item} cannot run now ({state}); items that can: {', '.join(ready(status)) or 'none'}")
    if item != (status.get("repair") or {}).get("item"):
        green = status.get("tip_green") or [None, None]
        if green != [run.project_tip(ctx, status), run.suite_of(ctx, status)]:
            raise NotNow("the project branch tip has not been checked green since it moved: project_step.py tip")
    ctx["before"] = {key: copy.deepcopy(value) for key, value in status["items"][item].items()
                     if key in ("state", "reason", "moved", "catch_up")}
    sync.claim(status, item)
    if catching:
        status["items"][item].pop("moved", None)
        status["items"][item]["catch_up"] = True  # drive_item starts a session though a result.json is there
    run.open_item(ctx, status, item)
    return 0


def drive(ctx, status, item):
    """Drive the item through the driver's own path (drive_item); a green delivery leaves its tip checked."""
    original, run.deliver = before_delivery(ctx)
    try:
        run.drive_item(ctx, status, item, run.item_prompt(status, item))
    finally:
        run.deliver = original
    entry = status["items"][item]
    entry.pop("catch_up", None)
    if entry["state"] == "merged" and ctx.get("suite_green"):
        with run.synced(ctx, status):
            status["tip_green"] = [ctx["suite_green"][0], list(ctx["suite_green"][1])]
            run.save(ctx, status)
    run.stop_at_park(ctx, status, item)
    return 0 if entry["state"] == "merged" else 1


def listen(handler=None):
    """Make a termination signal end the step as Ctrl-C does (interrupted), or set another handler for them all."""
    for number in SIGNALS:
        signal.signal(number, handler or interrupted)


def interrupted(number, frame):
    """Turn a signal into KeyboardInterrupt (run_session then ends the session's group); until ctx["killed"] listens
    again, further signals are ignored, so a second one never aborts that kill."""
    listen(signal.SIG_IGN)
    raise KeyboardInterrupt


def main(argv=None):
    """Run a step; exit 0 done, 1 a stop (named), 2 refused or an internal error (said), 130 interrupted."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__, epilog=EXITS, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, function, text in (
        ("start", start, "start the project as project_run.py start does, and run no item"),
        ("resume", resume, "after a stop or a crash: clear the stop (a person's stop is lifted by the person first) "
                           "and make resume's checks and preflight again"),
        ("tip", tip, "run the suite on the project branch tip; a red tip registers one repair item"),
        ("run", run_item, "run one item: its checks, its own agent session, its delivery into the project branch"),
        ("finish", finish, "write the final record and print the pull request command; it starts no session"),
        ("reopen", reopen, "a person's step: reverse a finish of a layout-2 split so it takes runs again"),
    ):
        sub = commands.add_parser(name, help=text, epilog=EXITS, allow_abbrev=False)
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
        sub.add_argument("--specs", help="use this specs repo instead of the saved one")
        sub.add_argument("--split", help="layout 2: the split to drive (start and reopen name it; a run finds it from "
                                         "the feature; tip, resume and finish take the only started one)")
        if name == "run":
            which = sub.add_mutually_exclusive_group(required=True)
            which.add_argument("--item", help="layout 1: the item, as status.json names it (W001, R001)")
            which.add_argument("--feature", help="layout 2: the feature, as status.json names it")
        sub.set_defaults(step=function, agent="claude", agent_command=None, gh="gh", backlog_check=None,
                         preflight=None, gate_check=None)  # the checks are the real ones: no override here
    args = parser.parse_args(argv)
    args.words = list(sys.argv[1:] if argv is None else argv)  # the command line a person's grant names
    args.feature = getattr(args, "feature", None)
    listen()  # ended from outside: the item session's group ends too, as on Ctrl-C
    adopted = project_trust.adopt_orphans()
    try:
        if args.step is reopen:
            return reopen(args)
        if not args.split:
            args.split = split_to_drive(args) if args.command != "start" else None
        ctx, backlog = run.prepare(args)
        ctx["preflight"] = dry_run_agent.step_preflight(ctx["folder"], ctx["production"]) or ctx["preflight"]
        sync.install(ctx)
        ctx["killed"] = listen
        return args.step(ctx, backlog, args)
    except run.Stopped as halt:
        print(f"stopped: {halt.reason}; needed: {halt.needs}")
        return 1
    except run.Refused as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted: the step and its item session were ended", file=sys.stderr)
        return 130
    except Exception as error:  # neither a stop nor a refusal: said apart; guarded() recorded it where it could
        traceback.print_exc()
        print(f"error: internal error ({type(error).__name__}: {error})", file=sys.stderr)
        return 2
    finally:
        if adopted:
            project_trust.release_orphans()


if __name__ == "__main__":
    sys.exit(main())
