"""Which lean runs a project has: the list of open ones, the run that was dropped, and the same words asked again."""
import contextlib
import hashlib
import json
import os
from types import SimpleNamespace

import lean_end_git
import lean_kept
import lean_open
import lean_points
import loop_paths
from gate_base import git
from lean_points_text import request_part
from loop_md import clean_text, read_text, write_atomic

DROPPED, FROM = "lean_dropped", "lean_from"  # keys of the record in the loop's home


def record(spec, name, default=None):
    """Return one value of a run's record."""
    import lean_record  # here: the record loads the gate's own modules
    return lean_record.get(spec, name, default)


def dropped(spec):
    """Return {at, patch} of a dropped run, or None."""
    return lean_kept.held(DROPPED, os.path.realpath(spec))


def status_paths(repo):
    """Return the files git status lists: changed, staged, deleted and untracked, not the ignored ones."""
    out = git(repo, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all",
              "--ignore-submodules=dirty")
    return [entry[3:] for entry in out.split("\0") if entry]


def from_file(spec):
    """Return the run's own file in the loop's home: under a name the guard refuses every write to."""
    tag = hashlib.sha256(os.path.realpath(spec).encode("utf-8")).hexdigest()[:16]
    return os.path.join(loop_paths.home(), "project-run", f"lean-from-{tag}.state.json")


def came_from(spec, repo):
    """Keep, once, where the person stood when the run opened and which files were changed then: the names in the
    run's own file, its hash alone in the record."""
    real = os.path.realpath(spec)
    if lean_kept.held(FROM, real):
        return
    on = lean_open.branch_of(repo)
    data = json.dumps({"branch": None if on == "HEAD" else on, "changed": status_paths(repo)})
    os.makedirs(os.path.dirname(from_file(spec)), exist_ok=True)
    write_atomic(from_file(spec), data)
    lean_kept.keep(FROM, real, hashlib.sha256(data.encode("utf-8")).hexdigest())


def frozen(spec):
    """Return the run's copy of the settings in the loop's home: under a name the guard refuses every write to."""
    return lean_kept.store(spec).replace("lean-open-", "lean-settings-")


def seen_settings(spec, path):
    """Return the file the run's settings are read from: a copy of the text that was compared and shown at the step's
    start, written anew from the record; the settings file itself for a run that keeps none."""
    text = record(spec, "settings")
    if text is None:
        return path
    if not os.path.isfile(frozen(spec)) or read_text(frozen(spec)) != text:
        os.makedirs(os.path.dirname(frozen(spec)), exist_ok=True)
        write_atomic(frozen(spec), text)
    return frozen(spec)


def lost(spec):
    """Say whether lean_kept's own file is gone or is not the one written: what was there before is not known."""
    wanted = lean_kept.held(lean_kept.BEFORE, os.path.realpath(spec))
    if not wanted:
        return False
    if not os.path.isfile(lean_kept.store(spec)):
        return True
    with open(lean_kept.store(spec), "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest() != wanted


def came(spec):
    """Return {branch, changed} as kept at the run's open, or None when that is not known: nothing was kept, or the
    run's file is gone or is not the one written."""
    wanted = None if lost(spec) else lean_kept.held(FROM, os.path.realpath(spec))
    data = read_text(from_file(spec)) if os.path.isfile(from_file(spec)) else ""
    if hashlib.sha256(data.encode("utf-8")).hexdigest() != wanted:
        return None
    return json.loads(data)


def forget(spec):
    """Remove what was kept of the run's opening, once the run is dropped."""
    lean_kept.keep(FROM, os.path.realpath(spec), None)
    with contextlib.suppress(FileNotFoundError):
        os.remove(from_file(spec))
    lean_kept.forget(spec)


def run_name(spec):
    """Return the run's name, its folder's."""
    return os.path.basename(spec)


def runs(repo):
    """Return the spec folders of this project's lean runs whose branch this repository has, newest first."""
    import lean_record
    here = set(git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/loop").split())
    found = [path for name, _, path in loop_paths.feature_dirs(loop_paths.locate(repo))
             if f"loop/{name}" in here and lean_record.is_lean(path)]
    return sorted(found, key=lambda spec: lean_record.entry(spec).get("at", 0), reverse=True)


def open_runs(repo):
    """Return the runs that are neither over nor dropped, newest first."""
    return [spec for spec in runs(repo) if not dropped(spec) and not (record(spec, "pr") or {}).get("over")]


def pull_of(repo, spec):
    """Return (the words for the run's open pull request or "", whether gh could say)."""
    name, held = run_name(spec), record(spec, "pr") or {}
    if not git(repo, "remote").strip():
        return "", True
    try:
        pull = lean_end_git.open_pull(SimpleNamespace(repo=repo, branch=f"loop/{name}"))
    except lean_end_git.CannotAsk:
        known = held.get("url") or (f"#{held['number']}" if held.get("number") else "")
        return known, False
    return (pull.get("url") or f"#{pull['number']}") if pull else "", True


def listing(repo):
    """Return the text that lists the open runs with its NEXT line, or None when there is none."""
    found = open_runs(repo)
    if not found:
        return None
    lines = ["Open runs of this project, newest first:"]
    for spec in found:
        points = record(spec, "points") or {}
        said = next(iter(points.get("request", "").splitlines()), "")
        pull = (record(spec, "pr") or {}).get("number")
        lines.append(f"- {run_name(spec)} (step {record(spec, 'step') or 'points'}"
                     f"{f', pull request #{pull}' if pull else ''}){': ' + clean_text(said)[:80] if said else ''}")
    lines.append("DO: tell the person, and ask which one goes on. One they want dropped: "
                 f"{lean_open.q('drop', run_name(found[0]))}, with its name.")
    lines.append(f"NEXT: {lean_open.q('next', run_name(found[0]))}")
    return "\n".join(lines)


def status(repo):
    """Return the list when the checkout stands on no run's branch, else None."""
    top = lean_open.top(repo)
    return None if lean_open.feature_of(top) else listing(top)


def request_of(spec):
    """Return the request a run's points.md holds, else ""."""
    path = os.path.join(spec, ".run", "points.md")
    return request_part(read_text(path)) if os.path.isfile(path) else ""


def elsewhere(repo, branch):
    """Return the other folder that has the branch checked out, or ""."""
    folder = ""
    for line in git(repo, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            folder = line[len("worktree "):]
        elif line == f"branch refs/heads/{branch}" and os.path.realpath(folder) != os.path.realpath(repo):
            return folder
    return ""


def same_words(repo, spec, issue):
    """Return the step that stops a run not yet begun whose request another run holds already, or None."""
    if record(spec, "choice"):
        return None
    issue = issue or (record(spec, "flags") or {}).get("issue")
    words = [] if issue else lean_points.words(request_of(spec))
    if not issue and not words:
        return None
    for other in runs(repo):
        if os.path.realpath(other) == os.path.realpath(spec) or dropped(other) or not record(other, "points"):
            continue
        same = (record(other, "flags") or {}).get("issue") == issue if issue else \
            lean_points.words(record(other, "points")["request"]) == words
        if not same:
            continue
        pull, answered = pull_of(repo, other)
        over = (record(other, "pr") or {}).get("over")
        if over and not pull and answered:
            continue  # finished, and its pull request is merged or closed: the words may be asked again
        if not over and elsewhere(repo, f"loop/{run_name(other)}"):
            continue  # at work in a folder of its own: two runs side by side are the person's choice
        state = f"its pull request {pull} is open" if pull and answered else \
            f"gh did not say whether {pull} is still open" if pull else "it is not finished"
        name = run_name(other)
        return (f"Stopped: these are the words of run {name}, and {state}. Nothing was built.\n"
                f"DO: tell the person. To build it anew under this name, they drop that run first: "
                f"{lean_open.q('drop', name)}\nNEXT: {lean_open.q('next', name)}")
    return None


def before_next(repo, args):
    """Return (exit code, the step) when `next` has nothing to run here, else None."""
    on = lean_open.feature_of(repo)
    name = args.name or (f"issue-{args.issue}" if args.issue else on)
    if not name:
        said = listing(repo)
        return (1, said) if said else None
    if not loop_paths.FEATURE_NAME.match(name):
        return None
    spec = loop_paths.feature_dir(loop_paths.locate(repo), name)
    if not spec:
        return None
    gone = dropped(spec)
    if gone:
        kept = f" Its work is saved in {gone['patch']}." if gone.get("patch") else ""
        return 1, (f"Refused: run {name} was dropped.{kept}\nDO: tell the person; a new run takes another name."
                   f"\nNEXT: {lean_open.q('next', 'new-task')}")
    import lean_record
    said = same_words(repo, spec, args.issue) if lean_record.is_lean(spec) else None
    return (1, said) if said else None
