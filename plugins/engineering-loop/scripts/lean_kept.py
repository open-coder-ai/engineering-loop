"""What the loop's home keeps of a lean run's opening, where no agent writes: a copy of FACTS' list of the untracked
files that were there before the run, and their signatures, in a file of the run's own; the record holds its hash."""
import contextlib
import hashlib
import json
import os
import re

import close_witness
import gate_records
import lean_points
import loop_paths
import person_step
from lean_facts_tree import AT_OPEN
from gate_base import git, secret_paths
from loop_md import clean_text, read_text, stop, untracked, write_atomic

BEFORE = "lean_untracked"  # the accept record's key: the hash of the run's own file, no more
SAID = "kept.said"  # in the run folder: the end's lines
MOST_FILES, MOST_BYTES = 5_000, 100_000_000  # above either, names only
WHOLE = 1_000_000  # bytes up to which a file is compared by content, above it by size and time


def held(key, name):
    """Return what the record in the loop's home holds, or None."""
    try:
        return close_witness.held().get(key, {}).get(name)
    except (ValueError, TypeError, AttributeError) as error:
        stop(f"cannot read the record in the loop's home ({error}); a person fixes or removes it")


def keep(key, name, value):
    """Keep one value in the record, or drop it (None); every other key is written back as it was read."""
    with loop_paths.exclusive(loop_paths.home(), "the accept record"):
        record = close_witness.held()
        entries = record.setdefault(key, {})
        entries.pop(name, None) if value is None else entries.__setitem__(name, value)
        person_step.write_file(close_witness.path(), record, gate_records.ACCEPT_RECORD)


def signature(path):
    """Return what changes when a file's content does, or '' when there is no such file."""
    if os.path.islink(path):
        return "link " + os.readlink(path)
    if not os.path.isfile(path):
        return ""
    if os.path.getsize(path) > WHOLE:
        return f"{os.path.getsize(path)} {os.stat(path).st_mtime_ns}"
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def before(repo):
    """Return {name: signature} of the untracked files the project holds now, secret-named ones too; above the
    limits the names only, each with None."""
    found = untracked(repo, build_output=True)
    sizes = (os.lstat(os.path.join(repo, name)).st_size for name in found
             if os.path.lexists(os.path.join(repo, name)))
    if len(found) > MOST_FILES or sum(sizes) > MOST_BYTES:
        return dict.fromkeys(found)
    return {name: signature(os.path.join(repo, name)) for name in found}


def store(spec):
    """Return the run's own file in the loop's home: under a name the guard refuses every write to."""
    tag = hashlib.sha256(os.path.realpath(spec).encode("utf-8")).hexdigest()[:16]
    return os.path.join(loop_paths.home(), "project-run", f"lean-open-{tag}.state.json")


def record(spec):
    """Return what was kept at the run's open: {"listed", "files"}, else {}; the record holds that file's hash."""
    wanted = held(BEFORE, os.path.realpath(spec))
    if not wanted:
        return {}
    out = "the way out: `lean_step.py drop " + os.path.basename(spec) + "`, then a new run"
    try:
        with open(store(spec), "rb") as handle:
            data = handle.read()
    except OSError as error:
        stop(f"cannot read the run's list of the files that were there before it ({error}); {out}")
    if hashlib.sha256(data).hexdigest() != wanted:
        stop(f"{store(spec)} is not the file written when the run opened; {out}")
    return json.loads(data)


def first(spec, run, found):
    """Keep, once, the list FACTS noted in the run folder and the files' signatures; return what to say of it."""
    if held(BEFORE, os.path.realpath(spec)):
        return ""
    data = json.dumps({"listed": read_text(os.path.join(run, AT_OPEN)), "files": found})
    os.makedirs(os.path.dirname(store(spec)), exist_ok=True)
    write_atomic(store(spec), data)
    keep(BEFORE, os.path.realpath(spec), hashlib.sha256(data.encode("utf-8")).hexdigest())
    if None not in found.values():
        return ""
    return f"{len(found)} files were there before the run; a change to them is not watched."


def forget(spec):
    """Remove the run's file once the run is over."""
    keep(BEFORE, os.path.realpath(spec), None)
    with contextlib.suppress(FileNotFoundError):
        os.remove(store(spec))


def names(spec):
    """Return the names that were there before the run."""
    return set(record(spec).get("files", {}))


def named(run):
    """Return the files points.md names as the run's own."""
    path = os.path.join(run, "points.md")
    return lean_points.named_files(read_text(path)) if os.path.isfile(path) else set()


def theirs(spec, run):
    """Return the files that were there before and are not the run's: not named by the points, or secret-named."""
    there = names(spec)
    return there - (named(run) - set(secret_paths(sorted(there))))


def restore(spec, run):
    """Write the run folder's list from the record, so that a change made to the file does not count."""
    found = record(spec).get("listed")
    path = os.path.join(run, AT_OPEN)
    if found is not None and (not os.path.isfile(path) or read_text(path) != found):
        write_atomic(path, found)


def begun(spec):
    """Return the points step's line on the files that were there before and are not in git, or ''."""
    there = names(spec)
    shown = sorted(there - set(secret_paths(sorted(there))))
    if not shown:
        return ""
    listed = ", ".join(clean_text(name) for name in shown[:5])
    more = f" ({len(shown)} in all)" if len(shown) > 5 else ""
    return f"\nThere before the run and not in git: {listed}{more}. Name one under Files: if the request is about it."


def wanted(spec, run, repo, changed, rows):
    """Return the fix step's line on a left-out file that the change or a red row asks for, or ''."""
    left = theirs(spec, run)
    left -= set(secret_paths(sorted(left)))
    if not left:
        return ""
    texts = list(rows)
    for name in changed[:200]:
        path = os.path.join(repo, name)
        if os.path.isfile(path) and os.path.getsize(path) <= WHOLE:
            with open(path, encoding="utf-8", errors="replace") as handle:
                texts.append(handle.read())
    said = "\n".join(texts)
    for name in sorted(left):
        stem = os.path.splitext(os.path.basename(name))[0]
        asks = r"\b(?:import|from|require|include)\b[^\n]*\b|No module named '(?:[\w.]*\.)?"
        module = rf"(?m)(?:{asks}){re.escape(stem)}\b"
        if os.path.basename(name) in said or re.search(module, said):
            return (f"`{clean_text(name)}` was there before the run, isn't in git and isn't named, so the change is "
                    "checked without it. Ask the person if it belongs to the change; if yes, they commit it.\n")
    return ""


def unstage(spec, run, repo):
    """Take a file that is not the run's out of the index again, where someone staged it as new."""
    staged = git(repo, "diff", "--cached", "--name-only", "--diff-filter=A", "--no-renames", "-z").split("\0")
    ours = sorted(theirs(spec, run) & set(staged))
    for start in range(0, len(ours), 100):
        git(repo, "rm", "-q", "--cached", "--", *(f":(top,literal){name}" for name in ours[start:start + 100]))


def changed(spec, run, repo):
    """Return how many watched files that are not the run's are not as they were."""
    found, left = record(spec).get("files", {}), theirs(spec, run)
    return sum(found[name] is not None and signature(os.path.join(repo, name)) != found[name] for name in left)


def told(spec, run, repo, committed):
    """Return the end's lines on the files that were there before, kept in the run folder so that they can be said
    again once the run's file is removed."""
    path = os.path.join(run, SAID)
    if not held(BEFORE, os.path.realpath(spec)):
        return read_text(path) if os.path.isfile(path) else ""
    lines = [f"`{clean_text(name)}` was there before the run and is in the commit, because the points name it."
             for name in sorted((names(spec) - theirs(spec, run)) & set(committed))]
    touched = changed(spec, run, repo)
    if touched:
        lines.append(f"{touched} file(s) that were there before the run changed during it; they are not in the commit.")
    text = "".join(f"\nAlso tell the person: {line}" for line in lines)
    write_atomic(path, text)
    forget(spec)
    return text
