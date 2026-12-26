"""The git and file helpers of loop_features: the specs repo's fetch, push, revert and upstream reads."""
import json
import os

import loop_paths
import records_looked
import records_setup
import records_step
import records_start
from loop_md import clean_text as shown
from loop_md import write_atomic
from loop_paths import Failed, NotSet, git, run_git


def in_git(paths):
    """Say whether the specs folder is a git repository."""
    return run_git(paths["specs"], "rev-parse", "--git-dir")[0] == 0


def has_upstream(paths):
    """Say whether the specs repo's branch tracks a remote branch."""
    return run_git(paths["specs"], "rev-parse", "--abbrev-ref", "@{u}")[0] == 0


def project_rel(paths):
    """Return the project folder as a path inside the specs repo, with forward slashes."""
    return os.path.relpath(paths["folder"], paths["specs"]).replace(os.sep, "/")


def rel(paths, *parts):
    """Return a path under the project folder as git names it, relative to the specs repo."""
    return "/".join([project_rel(paths), *parts])


def read_json(path):
    """Return the JSON object in a file, {} when it is not there; a file that is no object raises NotSet."""
    try:
        with records_looked.text(path) as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as error:
        raise NotSet(f"cannot read {path}: {error}") from error
    if not isinstance(data, dict):
        raise NotSet(f"{path} holds no object")
    return data


def read_text(path):
    """Return a file's text, '' when it is not there; NotSet, naming the file, when it is not UTF-8."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except FileNotFoundError:
        return ""
    except UnicodeDecodeError as error:
        raise NotSet(f"cannot read {path}: it is not UTF-8 text; save it as UTF-8, then run it again") from error


def prepare_paths(args):
    """Return the paths for the repo, refusing a project folder still in layout 1."""
    if not args.light:
        records_step.before_in(args.repo)
    paths = loop_paths.locate(args.repo, args.specs)
    if not args.light:
        records_setup.there(paths, loop_paths)
    several(paths, args.command == "split" and not args.single)
    if paths["layout"] == 1:
        raise NotSet(f"{paths['folder']} is laid out as layout 1 (a project/ or NNN-* folder, no {loop_paths.LAYOUT}); "
                     "run loop_features.py migrate first, which never guesses which layout is meant")
    names = [name for name, _, _ in loop_paths.feature_dirs(paths)]
    for name in sorted({name for name in names if names.count(name) > 1}):
        loop_paths.feature_dir(paths, name)
    return paths


def several(paths, wanted):
    """Refuse a split of a project of several features (`wanted`) in the project itself, before anything is written."""
    if wanted:
        records_setup.for_several(paths)


def noted(args, paths):
    """Have the loop's home know of the files a step of the full path has written in the records."""
    if not args.light:
        records_step.after(paths["specs"], args.command, start=True)


def carried(paths, folder, target):
    """Move a feature's folder in git, and in the copy the loop's home keeps."""
    records_step.rename(folder, target, "move",
                        lambda: loop_paths.must(paths, "move the feature", "mv", folder, target))


def lock_folder(paths):
    """Take the project folder's reservation lock; return its path."""
    os.makedirs(paths["folder"], exist_ok=True)
    return loop_paths.locked(paths["folder"])


def new_folder(folder):
    """Make a feature's folder; what lies there already, and is no feature, is a person's to look at."""
    try:
        os.mkdir(folder)
    except FileExistsError:
        names = sorted(os.listdir(folder)) if os.path.isdir(folder) and not os.path.islink(folder) else []
        held = ": it holds " + ", ".join(shown(name) for name in names[:5]) if names else ""
        raise Failed(f"{shown(folder)} is there already, though it is no feature{held}. A person looks at it and moves "
                     "it away, or the feature gets another name") from None


def settle(paths, files, message):
    """Commit exactly these files in the specs repo, when it is a git repository."""
    if in_git(paths):
        loop_paths.must(paths, "stage the files", "add", "--", *files)
        loop_paths.must(paths, "commit the files", "commit", "-q", "-m", message, "--", *files)


def prepare(paths):
    """Write and commit the project-level files layout 2 needs (the marker, the claim, .run/ ignored) when new."""
    os.makedirs(paths["folder"], exist_ok=True)
    marker = os.path.join(paths["folder"], loop_paths.LAYOUT)
    if not os.path.exists(marker):
        write_atomic(marker, loop_paths.LAYOUT_LINE + "\n")
    loop_paths.claim_folder(paths)
    loop_paths.keep_working_files_out(paths["specs"])
    if why := records_start.begin(paths["production"])[1]:
        raise NotSet(why)
    files = [marker, os.path.join(paths["folder"], loop_paths.CLAIM), os.path.join(paths["specs"], loop_paths.IGNORE)]
    new = [path for path in files if os.path.exists(path) and in_git(paths) and loop_paths.untracked_file(
        paths["specs"], path)]
    if new:
        settle(paths, new, loop_paths.subject("layout2", project=paths["project"]))


def fetch(paths):
    """Fetch the specs repo's upstream, when it has one; a failed fetch stops the caller (fail closed)."""
    if in_git(paths) and has_upstream(paths):
        loop_paths.must(paths, "fetch the specs repo", "fetch", "-q")


def upstream_files(paths):
    """Return every file path of this project the upstream branch holds, relative to the project folder."""
    if not (in_git(paths) and has_upstream(paths)):
        return []
    code, out, error = run_git(paths["specs"], "ls-tree", "-r", "-z", "--name-only", "@{u}", "--",
                              project_rel(paths) + "/")
    if code != 0:
        raise Failed(f"cannot read the upstream of {paths['specs']}: {error}")
    return [line[len(project_rel(paths)) + 1:] for line in out.split("\0") if line]


def upstream_where(paths, files=None):
    """Return {feature name: [split]} for the features and {split name: True} the upstream holds."""
    features, splits = {}, set()
    for path in upstream_files(paths) if files is None else files:
        parts = path.split("/")
        if len(parts) == 3 and parts[2] == loop_paths.FEATURE_FILE:
            features.setdefault(parts[1], []).append(parts[0])
        if len(parts) == 2 and parts[1] == loop_paths.SPLIT_FILE:
            splits.add(parts[0])
    return features, splits


def upstream_token(paths, split, name):
    """Return the reservation token of a feature's claim file in the upstream branch, or None."""
    shown = git(paths["specs"], "show", f"@{{u}}:{rel(paths, split, name, loop_paths.RESERVATION)}")
    found = loop_paths.TOKEN.search(shown or "")
    return found.group(1) if found else None


def pushed_branch(paths, name):
    """Say whether loop/[name] exists on the production repo's origin; no origin says no, a failed ask stops."""
    if run_git(paths["production"], "remote", "get-url", "origin")[0] != 0:
        return False
    code, out, error = run_git(paths["production"], "ls-remote", "--heads", "origin", f"refs/heads/loop/{name}")
    if code != 0:
        raise Failed(f"cannot ask the production repo's origin whether loop/{name} exists: {error}")
    return bool(out)


def revert(paths, sha, why):
    """Undo a reservation commit with a new commit (never a reset); raise Failed when git cannot."""
    try:
        code, _, error = run_git(paths["specs"], "revert", "--no-edit", sha)
    except NotSet as refused:  # a revert that stopped on a conflict was aborted in the private copy
        raise Failed(f"could not revert {sha[:10]} ({why}): {refused}") from refused
    if code != 0:
        run_git(paths["specs"], "revert", "--abort")
        raise Failed(f"could not revert {sha[:10]} ({why}): {error}")


def sync_down(paths):
    """Merge the upstream into the branch (never a rebase); a merge that fails is aborted and stops the caller."""
    try:
        code, _, why = run_git(paths["specs"], "pull", "-q", "--no-rebase", "--no-edit")
    except NotSet as error:  # a merge that stopped on a conflict was aborted in the private copy: nothing was applied
        raise Failed(f"pulling {paths['specs']} did not merge: {error}") from error
    if code != 0:
        run_git(paths["specs"], "merge", "--abort")
        raise Failed(f"pulling {paths['specs']} did not merge: {why}")


def push(paths, what, check=None):
    """Push the branch; if the remote moved, fetch, run check (it may refuse), merge, retry (5 tries)."""
    error = ""
    for _ in range(loop_paths.ATTEMPTS):
        code, _, error = run_git(paths["specs"], "push", "-q")
        if code == 0:
            return
        loop_paths.must(paths, "fetch the specs repo after a refused push", "fetch", "-q")
        refusal = check() if check else None
        if refusal:
            raise Failed(refusal)
        sync_down(paths)
    raise Failed(f"the push of {what} was refused {loop_paths.ATTEMPTS} times; it is committed locally only: {error}")


def conflict(paths, split, name, token):
    """Return why a new split (split None) or a reservation lost the name upstream, or None."""
    features, splits = upstream_where(paths)
    held = features.get(name)
    if held and any(upstream_token(paths, other, name) != token for other in held):
        return f"taken: {shown(held[0])}/{shown(name)} was reserved first by another session"
    if name in splits:
        return f"taken: {shown(name)} is a split upstream; a split and a feature never share a name"
    return None
