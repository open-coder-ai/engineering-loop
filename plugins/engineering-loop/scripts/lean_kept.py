"""What the loop's home keeps of a lean run's opening, where no agent writes: a copy of the lists of what was there
and not committed, in a file of the run's own; the record holds its hash. They only say whose a file is."""
import contextlib
import hashlib
import json
import os
import re

import close_witness
import gate_records
import lean_points
import lean_points_text
import loop_paths
import person_step
from lean_facts_tree import AT_OPEN, CHANGED_AT_OPEN, head_blobs, taken, unmoved
from gate_base import git, names as parted, secret_paths
from loop_md import clean_text, read_text, stop, write_atomic

BEFORE = "lean_untracked"  # the accept record's key: the hash of the run's own file, no more
AGREED = "lean_agreed"  # its key for the files from before the run that the person agreed to
MOST_SHOWN, WHOLE = 5, 1_000_000  # names a line lists; bytes of a changed file that are searched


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


def before(repo):
    """Return the tracked files that differ from HEAD now, each with HEAD's object: the person's work in hand."""
    found = set()
    for staged in ((), ("--cached",)):  # a change may be in the index alone
        found |= set(parted(git(repo, "diff", *staged, "--name-only", "--no-renames", "--ignore-submodules=dirty", "-z",
                               "HEAD")))
    held = head_blobs(repo) if found else {}
    return {name: held.get(name, "") for name in sorted(found)}


def store(spec):
    """Return the run's own file in the loop's home: under a name the guard refuses every write to."""
    tag = hashlib.sha256(os.path.realpath(spec).encode("utf-8")).hexdigest()[:16]
    return os.path.join(loop_paths.home(), "project-run", f"lean-open-{tag}.state.json")


def record(spec):
    """Return what was kept at the run's open: {"listed", "changed"}, else {}; the record holds that file's hash."""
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


def first(spec, run, changed):
    """Keep, once, the list FACTS noted in the run folder and the tracked files changed by then."""
    if held(BEFORE, os.path.realpath(spec)):
        return
    data = json.dumps({"listed": read_text(os.path.join(run, AT_OPEN)), "changed": changed})
    os.makedirs(os.path.dirname(store(spec)), exist_ok=True)
    write_atomic(store(spec), data)
    keep(BEFORE, os.path.realpath(spec), hashlib.sha256(data.encode("utf-8")).hexdigest())
    restore(spec, run)


def forget(spec):
    """Remove the run's file once the run is over."""
    keep(BEFORE, os.path.realpath(spec), None)
    keep(AGREED, os.path.realpath(spec), None)
    for path in (store(spec), store(spec).replace("lean-open-", "lean-settings-")):
        with contextlib.suppress(FileNotFoundError):
            os.remove(path)


def restore(spec, run):
    """Write the run folder's lists from the record, so that a change made to a file does not count."""
    found = record(spec)
    if not found:
        return
    os.makedirs(run, exist_ok=True)
    for name, wanted in ((AT_OPEN, found["listed"]), (CHANGED_AT_OPEN, json.dumps(found["changed"]))):
        path = os.path.join(run, name)
        if not os.path.isfile(path) or read_text(path) != wanted:
            write_atomic(path, wanted)


def untracked_then(spec):
    """Return the untracked files there at the open."""
    return set(filter(None, record(spec).get("listed", "").split("\0")))


def plain(found):
    """Return names that may be printed: no secret-named one."""
    return sorted(set(found) - set(secret_paths(sorted(found))))


def some(found):
    """Return at most five names as words, and the count when there are more."""
    listed = ", ".join(clean_text(name) for name in found[:MOST_SHOWN])
    return listed + (f" ({len(found)} in all)" if len(found) > MOST_SHOWN else "")


def begun(spec, silent=False):
    """Return the points step's lines on what was there before the run and is not committed, or ''."""
    said = ""
    changed, loose = plain(record(spec).get("changed", {})), plain(untracked_then(spec))
    if changed:
        ask = "Naming one stops the run." if silent else "Ask before naming one: it goes into the pull request."
        said += f"\nUncommitted before the run: {some(changed)}. {ask}"
    if loose:
        said += (f"\nThere before the run and not in git: {some(loose)}. Name one under Files: if the request is about "
                 "it.")
    return said


def imported(said):
    """Return (the words that stand after an import on a line or in a missing module's name, those lines)."""
    lines = re.findall(r"(?m)\b(?:import|from|require|include)\b([^\n]*)", said)
    lines += re.findall(r"No module named '([\w.]+)", said)
    rest = "\n".join(lines)
    return set(re.findall(r"\w+", rest)), rest


def asked_for(spec, run, repo, changed, rows):
    """Return the left-out files that the change or a red row asks for; the text is read through once."""
    texts = list(rows)
    for name in changed[:200]:
        path = os.path.join(repo, name)
        if os.path.isfile(path) and os.path.getsize(path) <= WHOLE:
            with open(path, encoding="utf-8", errors="replace") as handle:
                texts.append(handle.read())
    said, found = "\n".join(texts), []
    words = {word.strip(".") for word in re.findall(r"[\w.\-]+", said)}
    words |= {word for word in re.findall(r"[\w.\-]+", said) if word.startswith(".")}
    stems, rest = imported(said)
    for name in plain(taken(repo, run)[1]):
        base = os.path.basename(name)
        stem = os.path.splitext(base)[0]
        named_in = base in words if re.fullmatch(r"[\w.\-]+", base) else base in said
        used = stem in stems if re.fullmatch(r"\w+", stem) else re.search(rf"\b{re.escape(stem)}\b", rest)
        if named_in or used:
            found.append(name)
    return found


def wanted(spec, run, repo, changed, rows):
    """Return the fix step's line on a left-out file that the change asks for, or ''."""
    for name in asked_for(spec, run, repo, changed, rows):
        word = f"`{clean_text(name)}`"
        if name in untracked_then(spec):
            why = "was there before the run, isn't in git and isn't named"
        elif name in record(spec).get("changed", {}):
            why = "was there before the run with changes of its own and isn't named"
        else:
            return (f"{word} isn't named, so the change is checked without it. If the builder changed it for this "
                    "request, add `Also: ...` to shown.md.\n")
        return (f"{word} {why}, so the change is checked without it. Ask the person if it belongs to the change; if "
                "yes, they commit it.\n")
    return ""


def named(run):
    """Return the files points.md names as the run's own."""
    points = os.path.join(run, "points.md")
    return lean_points.named_files(read_text(points)) if os.path.isfile(points) else set()


def changed_still(spec, repo):
    """Return the tracked files changed at the open that the person has not committed since."""
    return unmoved(repo, record(spec).get("changed", {}))


def names(spec, repo):
    """Return what was there at the open and is still not committed."""
    return untracked_then(spec) | changed_still(spec, repo)


def person_words(run):
    """Return (the person's own request, the issue's text): the request is what stands in points.md before the first
    point. A run of an issue has none until a later wish: the issue's text and comments are not the person's words."""
    path = os.path.join(run, "points.md")
    if not os.path.isfile(path):
        return "", ""
    said = lean_points_text.request_part(read_text(path))
    if not os.path.isfile(os.path.join(run, "request.md")):
        return said, ""
    import lean_record  # here: the record loads the gate's own modules
    spec = os.path.dirname(run)
    wishes = lean_record.get(spec, "wishes") or []
    if not wishes:
        return "", ""
    # what the record holds of the words since: the issue's text stands in each, so a name the issue holds is not one
    later = [wish["request"] for wish in wishes[1:]] + [(lean_record.get(spec, "points") or {}).get("request", "")]
    return "\n".join([said, *later]), wishes[0]["request"]


def holds(text, name):
    """Say whether a text holds a file's name."""
    words = {word.strip(".") for word in re.findall(r"[\w.\-]+", text)}
    return name in text or os.path.basename(name) in words


def unsaid_of(run, found):
    """Return the names, of those found, that the person's own words do not hold."""
    request, issue = person_words(run)
    return {name for name in found if not holds(request, name) or holds(issue, name)}


def counted(run, said, before):
    """Return the named files that count as named: one that was there before the run only when the request holds its
    name, or the person was asked and agreed."""
    agreed = held(AGREED, os.path.realpath(os.path.dirname(run))) if run else None
    return said - (unsaid_of(run, said & before) - set(agreed or ()))


def agree(spec, found):
    """Keep what the person agreed to, beside what they agreed to before."""
    real = os.path.realpath(spec)
    keep(AGREED, real, sorted(set(held(AGREED, real) or ()) | set(found)))


def theirs(spec, run, repo):
    """Return what was there at the open and is not this run's: without what counts as named."""
    before = names(spec, repo)
    return before - counted(run, named(run), before)


def held_before(spec, repo, committed):
    """Return the committed files that held changes from before the run."""
    return sorted(set(committed) & names(spec, repo))
