"""A catch-up the driver makes itself: the project branch merged into a finished feature when git finds no conflict."""
import sys

import loop_paths

FALLBACK = ("Open Coder Engineering Loop", "engineering-loop@localhost")  # the identity when git has none set


def git(repo, *args, extra=None, programs=False):
    """Run git in repo and return (exit code, output)."""
    done = loop_paths.run_in(repo, args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                             check=False, timeout=300, extra=extra, programs=programs)
    return done.returncode, (done.stdout if done.returncode == 0 else done.stdout + done.stderr).strip()


def identity(repo):
    """Return (name, email) git is set to commit as in repo, else the fallback."""
    name, email = (git(repo, "config", "--get", key) for key in ("user.name", "user.email"))
    return (name[1], email[1]) if name[0] == 0 and email[0] == 0 and name[1] and email[1] else FALLBACK


def merge(repo, commit, tip, branch, name):
    """Return the merge commit of tip into commit (see clean_merge), or None when git or the loop stops it."""
    try:
        return clean_merge(repo, commit, tip, branch, name)
    except SystemExit:  # loop_md stops with exit 2 when it cannot read git's config: the session merges instead
        return None


def clean_merge(repo, commit, tip, branch, name):
    """Return the commit that merges tip into commit, made without a checkout, or None when git cannot merge them
    cleanly (a conflict, a merge driver in any git config, or any error): the feature then gets its catch-up session
    as before.

    The new commit is in the repo's object store only; nothing is pushed and no branch moves.
    """
    if git(repo, "config", "--get-regexp", r"^merge\..*\.(driver|recursive)$", programs=True)[1]:
        return None  # a merge driver is a program git would run on a file's attribute: the session merges instead
    code, output = git(repo, "merge-tree", "--write-tree", "--no-messages", commit, tip, programs=True)
    if code != 0 or not output.split():
        return None
    who, mail = identity(repo)
    text = (f"Merge {branch} into loop/{name}\n\nThe driver merged it: git found no conflict, and the checks ran "
            f"again.\n\nSigned-off-by: {who} <{mail}>\n")
    made = {"GIT_AUTHOR_NAME": who, "GIT_AUTHOR_EMAIL": mail, "GIT_COMMITTER_NAME": who, "GIT_COMMITTER_EMAIL": mail}
    code, merged = git(repo, "commit-tree", output.split()[0], "-p", commit, "-p", tip, "-m", text, extra=made,
                       programs=True)
    return merged if code == 0 and len(merged) == 40 else None


def leave_on_project_branch(ctx, status, tip):
    """Check the project branch out in the production clone, so a record is committed where the gate allows it."""
    repo, branch = ctx["production"], status["branch"]
    if git(repo, "rev-parse", "--abbrev-ref", "HEAD")[1] == branch and git(repo, "rev-parse", "HEAD")[1] == tip:
        return
    local = git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
    if local[0] == 0 and git(repo, "merge-base", "--is-ancestor", local[1], tip)[0] != 0:
        print(f"warning: the local {branch} is not behind the project branch head; the clone is left where it is",
              file=sys.stderr)
        return
    code, output = git(repo, "checkout", "--quiet", "-B", branch, tip)
    if code != 0:
        print(f"warning: the production clone could not be left on {branch}: {output}", file=sys.stderr)


def record_refusal(record, named, commit, spec):
    """Return why an item's committed verify.md is not taken: the commit it names, or a table its verifier did not
    write (the item session's Agent hook sealed what it wrote)."""
    found = named.search(record)
    if not found or found.group(1).lower() != commit:
        return "the committed verify.md does not name the full 40-hex tip of the item branch"
    import agent_seal_review  # here: only a delivery reads the loop's home for it
    return agent_seal_review.verify_refusal(spec, record)
