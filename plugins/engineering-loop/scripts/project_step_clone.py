"""Clone a feature's checkout from the production repo's origin, and write its item before its session starts."""
import contextlib
import os
import stat
import subprocess
import tempfile

import folder_specs
import loop_paths
import project_net
import project_run as run
import project_run_folder
import suite_clone
from project_step_work import clear_path, git_in, remove_work, settle_left, work_folder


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
            raise project_net.failure("clone", "git clone failed in the work checkout", done.stdout + done.stderr)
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
    if ctx.get("folder_mode"):
        return project_run_folder.make_work(ctx, status, feature)
    code, url = run.run_git(ctx["production"], "remote", "get-url", "origin")
    if code != 0:
        raise run.Refused("the production repo has no origin: a feature runs in a checkout cloned from it")
    url = origin_url(ctx, url)
    folder = work_folder(ctx, feature)
    clear_path(folder)
    settle_left(folder, ctx["production"])
    try:
        plain_clone(url, folder)
    except project_net.Outage as error:  # a brief outage: told again, and the third one running is a stop
        project_net.counted(ctx, error)
    project_net.done(ctx, "clone")
    own = suite_clone.git(folder, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/loop/{feature}")
    start = f"origin/loop/{feature}" if own[0] == 0 else f"origin/{status['branch']}"
    git_in(folder, "checkout", "--quiet", "--no-track", "-B", f"loop/{feature}", start)
    return folder


@folder_specs.form
def write_item(ctx, status, feature):
    """Write and commit the feature's item.json (feature, base, both approved contents) before its session starts."""
    folder = run.spec_dir(ctx, feature)
    if run.registered_repair(status, feature):  # the driver's own item: no approved folder exists, so it makes one
        os.makedirs(folder, exist_ok=True)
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
        message = loop_paths.subject("item", feature=feature)
        code, output = run.run_git_waiting(ctx["specs"], "commit", "-m", message, "--", *names)
        if code != 0:
            raise run.Refused(f"cannot commit item.json of {feature} to the specs repo: {output}")
        if run.run_git(ctx["specs"], "rev-parse", "--abbrev-ref", "@{u}")[0] == 0:
            run.run_git(ctx["specs"], "push")


WORK = "work"  # in the driver's hash record: each feature's own work checkout, the folder its session runs in


def record_work_checkout(ctx, feature, folder):
    """Write a feature's work checkout into the driver's hash record, under the project lock: the one folder its item
    session may run commands in (run_in_worktree.py). The session reads it and cannot write it (the gate refuses)."""
    if not ctx.get("state"):
        return
    with run.synced(ctx):
        state = run.read_json(ctx["state"]) or {}
        kept = state.get(WORK) if isinstance(state.get(WORK), dict) else {}
        state[WORK] = {**kept, feature: os.path.realpath(folder)}
        run.write_record(ctx, state)


def prepare_feature(ctx, status, feature):
    """Layout 2, before a feature's session: its item.json is committed, its own checkout is made, and a catch-up
    (a feature parked because the branch moved) is marked for the session's prompt."""
    write_item(ctx, status, feature)
    if status["items"][feature].get("catch_up"):  # the earlier session's result is not the catch-up's
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(run.spec_dir(ctx, feature), "result.json"))
    ctx["work"] = make_work(ctx, status, feature)
    record_work_checkout(ctx, feature, ctx["work"])
