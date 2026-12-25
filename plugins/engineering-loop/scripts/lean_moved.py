"""What the person did to the run's branch beside the run: deleted, renamed, merged, rewritten or added to it."""
from types import SimpleNamespace

import lean_end_git as ask
import lean_open
import loop_paths
from gate_base import git
from lean_end_facts import fill


def is_in(repo, commit, ref):
    """Say whether ref holds the commit."""
    return bool(commit) and git(repo, "merge-base", "--is-ancestor", commit, ref, check=False) is not None


def ref_of(repo, default):
    """Return the default branch as origin has it, or the local one without a remote."""
    return f"origin/{default}" if git(repo, "remote").strip() else default


def on_origin(repo, branch):
    """Return the commit origin's branch of this name is at, fetched, or "" when there is none or it cannot be asked."""
    if not git(repo, "remote").strip():
        return ""
    ctx, named = SimpleNamespace(repo=repo), f"refs/heads/{branch}"
    try:
        asked = ask.process(ctx, ["git", "-C", repo, "ls-remote", "origin", named])
        tip = asked.stdout.split("\t")[0].strip() if asked.returncode == 0 else ""
        return "" if tip and ask.process(ctx, ["git", "-C", repo, "fetch", "-q", "origin", named]).returncode else tip
    except ask.CannotAsk:
        return ""


def made(spec):
    """Return the last commit a printed line of the run made, or ""."""
    import lean_record  # here: the record loads the gate's own modules
    return ((lean_record.get(spec, "pr") or {}).get("ours") or [""])[-1]


def gone(repo, name):
    """Return the step for a run whose branch, with what was built on it, is in neither place any more, or ''.

    A run that has built nothing is taken up anew; one with a pull request is told of its merge or close; one whose
    branch origin holds is checked out from there.
    """
    import lean_record
    branch = f"loop/{name}"
    spec = loop_paths.feature_dir(loop_paths.locate(repo), name)
    if not spec or not lean_record.is_lean(spec) or lean_record.get(spec, "step") in (None, "points"):
        return ""
    held = lean_record.get(spec, "pr") or {}
    if "over" in held or held.get("published") or held.get("number"):
        return ""
    if git(repo, "rev-parse", "-q", "--verify", f"refs/heads/{branch}", check=False) is not None:
        return ""
    if on_origin(repo, branch):
        return ""
    default = lean_open.default_branch(loop_paths.locate(repo)["settings"])
    if is_in(repo, made(spec), ref_of(repo, default)):
        return fill("step_gone_merged", branch=branch, default=ref_of(repo, default))
    return fill("step_gone", branch=branch, drop=lean_open.q("drop", name), next=lean_open.q("next", name))


def lost_commit(ctx):
    """Return the run's own commit when the branch holds it no more, or ''."""
    commit = made(ctx.spec)
    return "" if not commit or is_in(ctx.repo, commit, "HEAD") else commit


def in_default(ctx, facts):
    """Say whether the default branch already holds the commits of the run's change."""
    changed = (facts.get("files") or {}).get("changed")
    return bool(changed) and not ask.unchanged(ctx) and is_in(ctx.repo, "HEAD", ref_of(ctx.repo, ctx.default))


def apart(ctx):
    """Return the step for origin's run branch holding commits this one does not, or '': a plain push is refused."""
    tip = on_origin(ctx.repo, ctx.branch)
    if not tip or is_in(ctx.repo, tip, "HEAD"):
        return ""
    if is_in(ctx.repo, "HEAD", tip):
        count = git(ctx.repo, "rev-list", "--count", f"HEAD..{tip}").strip()
        return fill("step_origin_ahead", n=count, branch=ctx.branch, line=f"git merge --ff-only {tip}")
    return fill("step_origin_apart", branch=ctx.branch)
