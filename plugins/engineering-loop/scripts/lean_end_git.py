"""What the end of a lean run asks git and gh, each started hardened and with a time limit."""
import json
import os
import re
import subprocess

import interpreter
import lean_points
import loop_paths
import loop_run_ended
from lean_end_facts import safe
from lean_end_who import open_rows, row_words
from loop_md import read_text

# what stands in a workflow under its `on:`
ON = re.compile(r"(?m)^[\"']?on[\"']?:(.*\n?(?:(?:[ \t]+.*|-.*|[ \t]*)(?:\n|\Z))*)")
# checks that read no code: a sign-off, a licence agreement, a title, a label
QUICK = re.compile(r"(?i)(?:dco|sign(?:ed)?[- ]?off.*|license/.*|cla(?:[/ :-].*)?|wip|label.*|.*\bpr title.*|"
                   r"semantic.*title.*)\Z")
AT_OPEN = "untracked-at-open"  # in the run folder: names separated by NUL, as lean_facts_tree reads them


class CannotAsk(Exception):
    """git or gh did not answer: what it would say is unknown, never taken as no."""


class GhFailed(CannotAsk):
    """gh is not there or did not answer; the words say which, for the person."""


def process(ctx, argv, seconds=120):
    """Run a program in the production repo and return the finished process."""
    argv, env = loop_paths.harden(argv, ctx.repo, None)
    try:
        return loop_run_ended.run_ended(argv, executable=interpreter.started(argv), cwd=ctx.repo, env=env,
                                        capture_output=True, text=True, encoding="utf-8", errors="replace",
                                        check=False, timeout=seconds)
    except (OSError, subprocess.SubprocessError) as error:
        raise CannotAsk(f"{argv[0]} did not run ({type(error).__name__})") from error


def gh(ctx, argv):
    """Run a gh command; GhFailed with the reason when it cannot be started or does not answer."""
    try:
        return process(ctx, ["gh", *argv], 60)
    except CannotAsk as error:
        if isinstance(error.__cause__, FileNotFoundError):
            raise GhFailed("gh is not installed") from error
        if isinstance(error.__cause__, subprocess.TimeoutExpired):
            raise GhFailed("gh did not answer within 60 s") from error
        raise GhFailed("gh could not be started") from error


def refusal(done):
    """Return why a gh command that ran gave no usable answer."""
    said = (done.stderr or "").strip()
    if done.returncode == 4 or "gh auth login" in said:  # 4 is gh's code for "sign in first"
        return "gh is not signed in"
    if "known GitHub host" in said:
        return "gh knows no GitHub host among this project's remotes"
    if not done.returncode:
        return "gh's answer could not be read"
    first = safe(said.split("\n", 1)[0], 120).rstrip(".")
    return f"gh answered with an error ({first})" if first else f"gh stopped with exit code {done.returncode}"


def git(ctx, *args):
    """Return what a git command prints."""
    done = process(ctx, ["git", "-C", ctx.repo, *args])
    if done.returncode:
        raise CannotAsk(f"git {args[0]} failed")
    return done.stdout


def remote(ctx):
    """Say whether the production repo has a remote."""
    return bool(git(ctx, "remote").strip())


def origin(ctx):
    """Say whether the production repo has a remote named origin, the only one the run pushes to."""
    return "origin" in git(ctx, "remote").split()


def head(ctx):
    """Return the commit the branch is at."""
    return git(ctx, "rev-parse", "HEAD").strip()


def there_at_open(ctx):
    """Return the untracked files the person had when the run opened and the points do not name: not the run's."""
    held = os.path.join(ctx.run, AT_OPEN)
    if not os.path.exists(held):
        return set()
    try:
        points = os.path.join(ctx.run, "points.md")
        named = lean_points.named_files(read_text(points)) if os.path.isfile(points) else set()
        return set(read_text(held).split("\0")) - named
    except (OSError, UnicodeError) as error:
        raise CannotAsk(f"the list of your own files could not be read ({type(error).__name__})") from error


def uncommitted(ctx, facts):
    """Return the files of the change, as the facts list them, that are not committed."""
    changed = set((facts.get("files") or {}).get("changed") or []) - there_at_open(ctx)
    out = git(ctx, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all")
    return [name for name in (entry[3:] for entry in out.split("\0") if entry) if name in changed]


def behind(ctx):
    """Return by how many commits origin's default branch is ahead, or 0 when origin cannot be asked."""
    if process(ctx, ["git", "-C", ctx.repo, "fetch", "-q", "origin", ctx.default]).returncode:
        return 0
    done = process(ctx, ["git", "-C", ctx.repo, "rev-list", "--count", f"HEAD..origin/{ctx.default}"])
    return int(done.stdout.strip() or 0) if done.returncode == 0 else 0


def holds(ctx):
    """Say whether origin holds HEAD on the run's branch, or None when origin cannot be asked."""
    done = process(ctx, ["git", "-C", ctx.repo, "rev-parse", "-q", "--verify", f"origin/{ctx.branch}"])
    if done.returncode == 0:
        return done.stdout.strip() == head(ctx)
    # a single-branch clone (a shallow one is) tracks no other branch: ask origin itself
    asked = process(ctx, ["git", "-C", ctx.repo, "ls-remote", "origin", f"refs/heads/{ctx.branch}"])
    return None if asked.returncode else asked.stdout.split("\t")[0] == head(ctx)


def pushed(ctx):
    """Say whether origin is known to hold HEAD on the run's branch."""
    return holds(ctx) is True


def listed(done):
    """Return the JSON list a gh command printed, or None."""
    try:
        found = json.loads(done.stdout)
    except ValueError:
        return None
    return found if isinstance(found, list) else None


def barred(spec, facts, reader):
    """Return, as words, the reader's open rows that bar a pull request, without those a person accepted."""
    if not open_rows(reader):
        return []
    import lean_record
    if not hasattr(lean_record, "open_rows"):
        return open_rows(reader)
    return row_words([row for _, row in lean_record.open_rows(spec, facts.get("tree"))])


def pulls(ctx):
    """Return this repository's pull requests for the branch in every state (number, url, body, state)."""
    done = gh(ctx, ["pr", "list", "--head", ctx.branch, "--state", "all", "--json",
                    "number,url,body,isCrossRepository,state"])
    found = listed(done)
    if done.returncode or found is None:
        raise GhFailed(refusal(done))
    return [row for row in found if not row.get("isCrossRepository")]


def open_pull(ctx, found=None):
    """Return the branch's open pull request, or None."""
    return next((row for row in (pulls(ctx) if found is None else found) if row.get("state", "OPEN") == "OPEN"), None)


def unchanged(ctx):
    """Say whether the branch holds no commit over the run's base."""
    return git(ctx, "rev-list", "--count", f"{ctx.base}..HEAD").strip() == "0"


def files_of(ctx, commit):
    """Return the files a commit changes, in order."""
    out = git(ctx, "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", "--no-renames", commit)
    return sorted(filter(None, out.split("\0")))


def made_by(ctx, ordered):
    """Return the commit an ordered line made: the one right on that head with its title, or with exactly its files,
    whatever its message says; else ""."""
    if not ordered.get("title") or head(ctx) == ordered.get("head"):
        return ""
    out = git(ctx, "log", "-z", "--format=%H%x01%P%x01%B", f"{ordered['head']}..HEAD")
    for made, parents, message in (row.split("\1", 2) for row in out.split("\0") if row):
        if parents.split()[:1] != [ordered["head"]]:
            continue
        if ordered["title"] in message or files_of(ctx, made) == ordered.get("files"):
            return made
    return ""


def unpushed_commits(ctx):
    """Return (commit, subject) of the branch's own commits that origin does not hold, the oldest first."""
    known = [f"^{ctx.base}", f"^origin/{ctx.default}"]
    if not process(ctx, ["git", "-C", ctx.repo, "rev-parse", "-q", "--verify", f"origin/{ctx.branch}"]).returncode:
        known.append(f"^origin/{ctx.branch}")
    out = git(ctx, "log", "--no-merges", "--reverse", "-z", "--format=%H%x09%s", "HEAD", *known)
    return [tuple(row.split("\t", 1)) for row in out.split("\0") if row]


def on_change(text):
    """Say whether a workflow starts for a pull request, or for a push to any branch: `push` in a line or a list, or
    `push:` with no filter of branches or tags below it."""
    found = ON.search(re.sub(r"(?m)(?:^|(?<=\s))#.*$", "", text))
    if not found:
        return False
    said = found[1]
    if re.search(r"\bpull_request(?:_target)?\b", said):
        return True
    push = re.search(r"(?m)^([ \t]*)[\"']?push[\"']?:[ \t]*\n((?:\1[ \t]+.*\n|[ \t]*\n)*)", said)
    return not re.search(r"\b(?:branches|tags)\b", push[2]) if push else bool(re.search(r"\bpush\b", said))


def workflow_expected(ctx):
    """Say whether a workflow of the project runs on pull requests, or on every push."""
    folder = os.path.join(ctx.repo, ".github", "workflows")
    names = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
    texts = (read_text(os.path.join(folder, name)) for name in names if name.endswith((".yml", ".yaml")))
    return any(map(on_change, texts))


def checks(ctx, number):
    """Return (state, names) of the pull request's checks: passed (and the names of those skipped), failed, pending,
    none, skipped (every one) or partly (these passed, and each is a bot's or reads no code, though a workflow of the
    project is due)."""
    done = gh(ctx, ["pr", "checks", str(number), "--json", "name,bucket,workflow"])
    found = listed(done)
    if found is None:
        if "no checks reported" in done.stderr:
            return "none", []
        raise GhFailed(refusal(done))
    buckets, names = {row.get("bucket") for row in found}, [str(row.get("name") or "a check") for row in found]
    if buckets & {"fail", "cancel"}:
        return "failed", names
    if not buckets:
        return "none", names
    if not buckets <= {"pass", "skipping"}:
        return "pending", names
    if "pass" not in buckets:
        return "skipped", names
    passed = [(name, row) for name, row in zip(names, found) if row["bucket"] == "pass"]
    telling = [name for name, row in passed if row.get("workflow", "not said") and not QUICK.match(name)]
    if telling or not workflow_expected(ctx):
        return "passed", [name for name, row in zip(names, found) if row["bucket"] == "skipping"]
    return "partly", [name for name, _ in passed]
