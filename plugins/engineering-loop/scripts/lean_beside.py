"""A run started beside an unfinished one: the checkout stays with the run whose files are not committed."""
import os
import shlex

import lean_kept
import lean_open
import lean_runs
import loop_paths
from gate_base import git
from loop_md import is_build_output, tracked_at


def not_committed(repo, spec):
    """Return the files of the unfinished run that are not committed; what was there before it is not its own."""
    out = git(repo, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all")
    found = [entry[3:] for entry in out.split("\0") if entry]
    if not found:
        return []
    theirs, tracked = lean_kept.theirs(spec, os.path.join(spec, ".run")), tracked_at(repo)
    return [name for name in found if name not in theirs and not is_build_output(name, tracked=tracked)]


def another_folder(repo, name):
    """Return the line that opens this run in a folder of its own."""
    folder = shlex.quote(f"{repo.rstrip('/')}-{name}".replace("\\", "/"))
    if git(repo, "rev-parse", "-q", "--verify", f"refs/heads/loop/{name}", check=False) is not None:
        add = f"add {folder} {shlex.quote(f'loop/{name}')}"
    else:
        default = lean_open.default_branch(loop_paths.locate(repo)["settings"])
        start = f"origin/{default}" if git(repo, "remote").strip() else default
        add = f"add --detach {folder} {shlex.quote(start)}"
    return f"git worktree {add} && cd {folder} && {lean_open.q('next', name)}"


def stopped(repo, name):
    """Return the step that keeps run `name` out of an unfinished run's checkout, or ''."""
    import lean_record
    other = lean_open.feature_of(repo)
    if not other or other == name:
        return ""
    spec = loop_paths.feature_dir(loop_paths.locate(repo), other)
    if not spec or not lean_record.is_lean(spec) or "over" in (lean_record.get(spec, "pr") or {}):
        return ""
    if lean_runs.dropped(spec):
        return ""
    if not not_committed(repo, spec):
        return ""
    return (f"Run {other} is not finished and its files are not committed: {name} would take them along.\n"
            f"DO: finish {other} first (the NEXT line). Or start {name} in a folder of its own, with this line:\n"
            f"{another_folder(repo, name)}\nNEXT: {lean_open.q('next', other)}")
