"""`drop NAME`: end a run without finishing it, and lose nothing.

The run's own uncommitted files are saved as a patch in the run's folder, the patch is shown to give the same tree, and
only then are they put back as the last commit has them. Every other file stays as it is.
"""
import os
import tempfile
import time
from types import SimpleNamespace

import lean_check_stop
import lean_facts_tree
import lean_kept
import lean_open
import loop_paths
import suite_clone
from gate_base import git
from lean_runs import DROPPED, came, dropped, elsewhere, forget, pull_of, run_name, status_paths
from loop_md import clean_text, stop

UNFINISHED = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")
MOST_NAMES = 5


def before_the_run(spec, repo):
    """Return the files that were changed or untracked when the run opened."""
    return set(came(spec).get("changed", [])) | lean_kept.names(spec, repo)


def split_files(repo, spec):
    """Return (the run's own uncommitted files, the other uncommitted files). Which files are the change's has one
    answer, lean_facts_tree.taken; what was there before the run is the person's, named or not."""
    run = os.path.join(spec, ".run")
    lean_kept.restore(spec, run)  # the lists taken() reads, as the record holds them
    ours = lean_facts_tree.taken(repo, run)[0] - before_the_run(spec, repo)
    changed = status_paths(repo)
    return [name for name in changed if name in ours], [name for name in changed if name not in ours]


def left_lines(repo, spec, left):
    """Say which files stay as they are, and why, in words that are true of each."""
    said, built = lean_facts_tree.somebody_named(os.path.join(spec, ".run"))
    earlier = before_the_run(spec, repo)
    groups = {"because they were changed or there before the run": [name for name in left if name in earlier],
              "because their names say they hold secrets": [name for name in left if name not in earlier
                                                            and name in said | built]}
    nobody = [name for name in left if name not in earlier and name not in said | built]
    lines = [f"Left as they are, {why}: {some(names)}." for why, names in groups.items() if names]
    return lines + ([f"Left as they are; nobody named them as the run's: {some(nobody)}."] if nobody else [])


def some(names):
    """Return at most five names as words, and how many more there are."""
    more = f" and {len(names) - MOST_NAMES} more" if len(names) > MOST_NAMES else ""
    return ", ".join(clean_text(name) for name in names[:MOST_NAMES]) + more


def raw(repo, args, index=None, data=None):
    """Run git with bytes in and out, on another index when one is given; stop when it fails."""
    env = suite_clone.git_environment(tuple(args))
    if index:
        env = {**env, "GIT_INDEX_FILE": index}
    done = loop_paths.run_in(repo, args, capture_output=True, input=data, check=False, timeout=600, env=env)
    if done.returncode:
        stop(f"git {args[0]}: {done.stderr.decode('utf-8', 'replace').strip()[:300]}; nothing was put back")
    return done.stdout


def free(folder, stem):
    """Return a path in the folder that no earlier patch has."""
    count, path = 1, os.path.join(folder, stem + ".patch")
    while os.path.exists(path):
        count += 1
        path = os.path.join(folder, f"{stem}-{count}.patch")
    return path


def literal(names):
    """Return names as pathspecs that mean themselves."""
    return [f":(top,literal){name}" for name in names]


def save(repo, folder, files):
    """Write the files' changes against the last commit as a patch, proven to give the same tree; return its path,
    and the path of a second patch when what was staged differs from what stands in the files."""
    diff = ["diff", "--cached", "--binary", "--full-index", "--no-renames", "--no-ext-diff", "--no-textconv",
            "--no-color", "--src-prefix=a/", "--dst-prefix=b/", "HEAD", "--"]
    with tempfile.TemporaryDirectory(prefix="lean-drop-") as temp:
        now, proof = os.path.join(temp, "now"), os.path.join(temp, "proof")
        raw(repo, ["read-tree", "HEAD"], now)
        raw(repo, ["update-index", "--add", "--remove", "-z", "--stdin"], now,
            b"".join(os.fsencode(name) + b"\0" for name in files))
        patch = raw(repo, [*diff, *literal(files)], now)
        raw(repo, ["read-tree", "HEAD"], proof)
        if patch:
            raw(repo, ["apply", "--cached", "--whitespace=nowarn"], proof, patch)
        if raw(repo, ["write-tree"], proof) != raw(repo, ["write-tree"], now):
            stop("the saved patch does not give the files as they are; nothing was put back")
    staged = raw(repo, [*diff, *literal(files)])
    paths = []
    for stem, data in (("dropped", patch), ("dropped-staged", staged if staged != patch else b"")):
        if data:
            paths.append(free(folder, stem))
            with open(paths[-1], "xb") as handle:
                handle.write(data)
            with open(paths[-1], "rb") as handle:
                if handle.read() != data:
                    stop(f"{paths[-1]} was not written whole; nothing was put back")
    return [path.replace("\\", "/") for path in paths]


def put_back(repo, files):
    """Make each file what the last commit has; remove one the commit has not."""
    in_head = set(raw(repo, ["ls-tree", "-r", "-z", "--name-only", "HEAD"]).split(b"\0"))
    old = [name for name in files if os.fsencode(name) in in_head]
    for start in range(0, len(old), 100):
        git(repo, "checkout", "-q", "HEAD", "--", *literal(old[start:start + 100]))
    for name in (one for one in files if one not in old):
        git(repo, "rm", "-q", "--cached", "--force", "--ignore-unmatch", "--", *literal([name]))
        path = os.path.join(repo, name)
        if os.path.islink(path) or os.path.isfile(path):
            os.remove(path)


def stands_in_the_way(repo, spec, branch, on):
    """Return why the run cannot be dropped now, or ""."""
    other = elsewhere(repo, branch)
    if other:
        return f"{branch} is checked out in {other}; run drop from that folder"
    gits = loop_paths.git_dirs(repo, contained=False)[0]
    if on == branch and any(os.path.exists(os.path.join(gits, name)) for name in UNFINISHED):
        return "a merge or rebase is not finished; the person finishes or aborts it first"
    if on != branch and came(spec) is not None and split_files(repo, spec)[0]:
        named = ", ".join(clean_text(name) for name in split_files(repo, spec)[0][:MOST_NAMES])
        return (f"this checkout is on {on} and has changes in files the run names ({named}). Nothing was touched. "
                f"If they are the run's: git checkout {branch}, then drop again")
    if not lean_check_stop.stop(SimpleNamespace(repo=repo, run=os.path.join(spec, ".run"))):  # last: a drop only
        return "its check is still at work and could not be stopped; run drop again in a few minutes"
    return ""


def go_back(repo, spec, default):
    """Check out the branch the person came from; return the line that says where the checkout is."""
    branch = f"loop/{run_name(spec)}"
    target = came(spec).get("branch")
    for name in (target, default):
        switch = ["git", "-C", repo, "checkout", "-q", name]
        if name and name != branch and lean_open.process(switch, repo).returncode == 0:
            return f"The checkout is on {name} again."
    return f"The checkout stays on {branch}: git did not switch."


def drop(repo, name):
    """Drop the run of this name; return (exit code, what to say)."""
    import lean_record
    repo = lean_open.top(repo)
    paths = loop_paths.locate(repo)
    spec = loop_paths.feature_dir(paths, name) if loop_paths.FEATURE_NAME.match(name) else None
    if not spec or not lean_record.is_lean(spec):
        return 1, (f"Refused: there is no run named {clean_text(name)} here.\nDO: tell the person.\n"
                   f"NEXT: {lean_open.q('status')}")
    if dropped(spec):
        patch = dropped(spec).get("patch")
        kept = f" Its work is in {patch}." if patch else ""
        return 0, f"Run {name} was dropped already.{kept}\nDO: tell the person.\nNEXT: nothing: the run is over."
    branch, on = f"loop/{name}", lean_open.branch_of(repo)
    why = stands_in_the_way(repo, spec, branch, on)
    if why:
        return 1, f"Refused: {why}.\nDO: tell the person.\nNEXT: {lean_open.q('drop', name)}"
    pull, answered = pull_of(repo, spec)
    lines, patches = [f"Run {name} is dropped."], []
    opened = came(spec)  # None: nothing may be judged the run's, so no file is touched and no branch switched
    mine, left = split_files(repo, spec) if opened is not None and on == branch else ([], [])
    left = status_paths(repo) if opened is None else left
    if mine:
        patches = save(repo, os.path.join(spec, ".run"), mine)
        put_back(repo, mine)
    lean_kept.keep(DROPPED, os.path.realpath(spec), {"at": time.time(), "patch": patches[0] if patches else ""})
    if patches:
        lines.append(f"Its {len(mine)} uncommitted file(s) are saved and put back as the last commit has them. "
                     f"To get them again, on {branch}: git apply {patches[0]}")
        lines += [f"What was staged and then changed again is in {path}." for path in patches[1:]]
    elif opened is None:
        lines.append("No file was changed and the checkout stays where it is: what was kept when the run opened is "
                     "gone or changed.")
    else:
        lines.append("It had no uncommitted file of its own here; no file was changed.")
    if left and opened is None:
        named = ", ".join(clean_text(one) for one in left)
        lines.append(f"Left as they are, because it isn't known which of these were yours before the run: {named}.")
    elif left:
        lines += left_lines(repo, spec, left)
    lines.append(f"Its commits, if any, stay on {branch}.")
    if pull:
        lines.append(f"The pull request {pull} is not closed; the person closes it if they don't want it."
                     if answered else f"gh did not answer: if {pull} is still open, it is not closed.")
    if on == branch and opened is not None:
        lines.append(go_back(repo, spec, lean_open.default_branch(paths["settings"])))
    forget(spec)
    said = "\n".join(lines)
    return 0, f"{said}\nDO: tell the person these lines.\nNEXT: nothing: the run is over."
