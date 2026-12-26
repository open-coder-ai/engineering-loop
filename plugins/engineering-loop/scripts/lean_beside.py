"""What the opening looks at before anything is made or switched: an unfinished merge, an unfinished run beside this
one, a branch of the run's name that somebody else filled; and, once open, where the branch was cut from."""
import os
import shlex

import lean_kept
import lean_limits
import lean_moved
import lean_open
import lean_runs
import loop_paths
from gate_base import git
from lean_show import CUT as SAID
from loop_md import clean_text, is_build_output, tracked_at, write_atomic

UNFINISHED = (("merge", "MERGE_HEAD", "git merge --abort"), ("rebase", "rebase-merge", "git rebase --abort"),
              ("rebase", "rebase-apply", "git rebase --abort"),
              ("cherry-pick", "CHERRY_PICK_HEAD", "git cherry-pick --abort"),
              ("revert", "REVERT_HEAD", "git revert --abort"))
NAMED = 5  # files in conflict named, then the count


def not_committed(repo, spec):
    """Return the files of the unfinished run that are not committed; what was there before it is not its own."""
    out = git(repo, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all")
    found = [entry[3:] for entry in out.split("\0") if entry]
    if not found:
        return []
    theirs, tracked = lean_kept.theirs(spec, os.path.join(spec, ".run"), repo), tracked_at(repo)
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
    """Return the step that keeps run `name` from opening or being taken up here, or ''."""
    return beside(repo, name) or filled(repo, name) or lean_moved.gone(repo, name) or blocked(repo, name)


def over(repo, name):
    """Return the step for a finished run called by its name from another branch, or '': it is said, not taken up (a
    merged one would otherwise be asked to merge the default branch into its old branch)."""
    import lean_record
    spec = loop_paths.feature_dir(loop_paths.locate(repo), name)
    if lean_open.branch_of(repo) == f"loop/{name}" or not spec or not lean_record.is_lean(spec):
        return ""
    gone = lean_moved.gone(repo, name)
    return said_over(spec, name) or (gone if gone.endswith("the run is over.") else "")


def said_over(spec, name):
    """Return the step that says a finished run is over, with its pull request, or '' for one that is not."""
    import lean_record
    held = lean_record.get(spec, "pr") or {}
    if "over" not in held:
        return ""
    named = held.get("url") or (f"#{held['number']}" if held.get("number") else "")
    pull = f"Pull request: {named}." if named else f"No pull request was opened; the branch is loop/{name}."
    words = os.path.join(spec, "run-summary.md").replace("\\", "/")
    return (f"Run {name} is over. {pull}\n"
            f"DO: tell the person; its last words are in {words}. Something more is a new run, under another name.\n"
            "NEXT: nothing: the run is over.")


def beside(repo, name):
    """Return the step that keeps run `name` out of an unfinished run's checkout, or ''."""
    import lean_record
    other = lean_open.feature_of(repo)
    if not other or other == name:
        return ""
    spec = loop_paths.feature_dir(loop_paths.locate(repo), other)
    if not spec or not lean_record.is_lean(spec) or lean_runs.dropped(spec):
        return ""
    if "over" in (lean_record.get(spec, "pr") or {}):
        return left_uncommitted(repo, spec, other, name)
    if not not_committed(repo, spec):
        return ""
    return (f"Run {other} is not finished and its files are not committed: {name} would take them along.\n"
            f"DO: finish {other} first (the NEXT line). Or start {name} in a folder of its own, with this line:\n"
            f"{another_folder(repo, name)}\nNEXT: {lean_open.q('next', other)}")


def left_uncommitted(repo, spec, other, name):
    """Return the step for a run that ended without a commit (the person's limit, or a secret) and whose own files
    still lie in the folder: run `name` would take them along; else ''."""
    import lean_record
    facts = lean_record.get(spec, "facts") or {}
    if lean_limits.stop(spec) != "no commit" and not facts.get("secrets"):
        return ""
    mine = set((facts.get("files") or {}).get("changed") or [])
    left = [clean_text(one) for one in lean_runs.status_paths(repo) if one in mine]
    if not left:
        return ""
    more = f" and {len(left) - NAMED} more" if len(left) > NAMED else ""
    return (f"Run {other} ended without a commit and its files are still uncommitted: {', '.join(left[:NAMED])}{more}. "
            f"{name} would take them along.\n"
            f"DO: ask the person: commit them or throw them away, then run the NEXT line. Or start {name} in a folder "
            f"of its own, with this line:\n{another_folder(repo, name)}\nNEXT: {lean_open.q('next', name)}")


def names_of(repo, *args):
    """Return the names a git command lists, NUL between them."""
    return {one for one in git(repo, *args, "-z").split("\0") if one}


def blocked(repo, name):
    """Return the step for files the person changed that the checkout of the run's branch would overwrite, or '':
    said before anything is made, and not as git's own refusal."""
    import lean_record
    branch = f"loop/{name}"
    if lean_open.branch_of(repo) == branch:
        return ""
    spec = loop_paths.feature_dir(loop_paths.locate(repo), name)
    there = git(repo, "rev-parse", "-q", "--verify", f"refs/heads/{branch}", check=False) is not None
    target = branch if there and spec and lean_record.is_lean(spec) else default_ref(repo)[1]
    moved = ("diff", "--name-only", "--no-renames", "HEAD")
    clash = names_of(repo, *moved) & names_of(repo, *moved, target)
    new = names_of(repo, "ls-files", "--others", "--exclude-standard")
    clash |= new & names_of(repo, "diff", "--name-only", "--no-renames", "--diff-filter=A", "HEAD", target)
    if not clash:
        return ""
    files = sorted(clean_text(one) for one in clash)
    more = f" and {len(files) - NAMED} more" if len(files) > NAMED else ""
    return (f"The branch for run {name} stands on {target}, which differs from here in files you changed: "
            f"{', '.join(files[:NAMED])}{more}. Nothing was changed.\n"
            "DO: ask the person: commit those changes, stash them (git stash -u), or bring this branch up to date; "
            f"then run the NEXT line.\nNEXT: {lean_open.q('next', name)}")


def unfinished(repo, name):
    """Return the step for a merge, rebase, cherry-pick or revert that is not finished, or for files in conflict."""
    found = None
    for what, mark, abort in UNFINISHED:
        path = git(repo, "rev-parse", "--git-path", mark).strip()
        if os.path.exists(os.path.join(repo, path)):
            found = (what, abort)
            break
    out = git(repo, "ls-files", "-u", "-z")  # the index alone: no file is read, so nothing the project names starts
    files = [clean_text(one) for one in dict.fromkeys(entry.split("\t", 1)[1] for entry in out.split("\0") if entry)]
    if not found and not files:
        return ""
    what, abort = found or ("merge", "git checkout --merge")
    said = ""
    if files:
        more = f" and {len(files) - NAMED} more" if len(files) > NAMED else ""
        plural = "s" if len(files) > 1 else ""
        said = f", with {len(files)} file{plural} in conflict: {', '.join(files[:NAMED])}{more}"
    drop = f", or drop it ({abort})" if found else ""
    return (f"A {what} is not finished in this project{said}. The loop starts and judges nothing on top of it.\n"
            f"DO: ask the person: finish it{drop}; then run the NEXT line. Solve no conflict unless they ask.\n"
            f"NEXT: {lean_open.q('next', name)}")


def default_ref(repo):
    """Return (the default branch, the ref a new run is cut from), the remote's fetched when there is one."""
    default = lean_open.default_branch(loop_paths.locate(repo)["settings"])
    if not git(repo, "remote").strip():
        return default, default
    git(repo, "fetch", "-q", "origin", default, check=False)
    return default, f"origin/{default}"


def ahead(repo, start, ref):
    """Return how many commits ref holds that start does not."""
    return int(git(repo, "rev-list", "--count", f"{start}..{ref}").strip())


def filled(repo, name):
    """Return the step for a branch loop/[name] that holds commits no run of this record made, or ''."""
    import lean_record
    branch = f"loop/{name}"
    spec = loop_paths.feature_dir(loop_paths.locate(repo), name)
    if spec and lean_record.is_lean(spec):
        return ""  # this record's own branch
    if spec and (lean_open.old_small_run(spec) or os.path.exists(os.path.join(spec, ".run", "progress.md"))):
        return ""  # another path's run: the opening says so in its own words
    _, start = default_ref(repo)
    refs = [f"refs/heads/{branch}"] if git(repo, "rev-parse", "-q", "--verify", f"refs/heads/{branch}",
                                           check=False) is not None else []
    if git(repo, "remote").strip() and git(repo, "ls-remote", "origin", f"refs/heads/{branch}", check=False):
        git(repo, "fetch", "-q", "origin", f"refs/heads/{branch}")
        refs.append("FETCH_HEAD")
    for ref in refs:
        count = ahead(repo, start, ref)
        if count:
            where = " on origin" if ref == "FETCH_HEAD" else ""
            subject = clean_text(git(repo, "log", "-1", "--format=%s", ref).strip())[:80]
            said = "1 commit that is" if count == 1 else f"{count} commits that are"
            return (f"Branch {branch} is there already{where}, with {said} not on {start} (the newest: \"{subject}\"). "
                    "This run would take them into its pull request.\n"
                    f"DO: ask the person for another name for this run; nothing was changed.\n"
                    f"NEXT: {lean_open.q('next', 'new-task')}")
    return ""


def standing(repo):
    """Return (the branch or "HEAD", the commit) the checkout stands on before the run opens."""
    return lean_open.branch_of(repo), git(repo, "rev-parse", "HEAD").strip()


def keep_cut(repo, name, stood):
    """Keep in the run folder where its branch was cut from, and what the person has that is not in it: the points
    step says it each time."""
    default, start = default_ref(repo)
    branch, commit = stood
    found = []  # (how many, where) of the person's commits the new branch does not hold
    if branch != f"loop/{name}":
        found.append((ahead(repo, start, commit), "the commit you stood on" if branch == "HEAD" else branch))
    local = f"refs/heads/{default}"
    if branch != default and git(repo, "rev-parse", "-q", "--verify", local, check=False) is not None:
        unpushed = git(repo, "rev-list", "--count", local, f"^{start}", f"^{commit}")
        found.append((int(unpushed.strip()), default))
    lines = "".join(f"\n{'Your 1 commit' if count == 1 else f'Your {count} commits'} on {clean_text(place)} "
                    f"{'is' if count == 1 else 'are'} not in it." for count, place in found if count)
    if lines:
        base = clean_text(default)
        how = (f"bring that work into origin's {base} first (merge it, push it)" if git(repo, "remote").strip()
               else f"merge that work into {base} first")
        lines += (f"\nDO: tell the person that first. If the request builds on them, ask the person: they {how}, or "
                  "the run goes on without it.")
    spec = loop_paths.feature_dir(loop_paths.locate(repo), name)
    write_atomic(os.path.join(spec, ".run", SAID), f", cut from {start}\n{lines}")
