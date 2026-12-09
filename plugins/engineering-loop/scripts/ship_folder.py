"""Ship in folder mode (no git): write a handoff folder a person reads and applies. Git mode never reaches this file.

The folder holds the spec, the plan, the diff from a baseline snapshot to the verified one, the verify record, the run
summary and the kept run log, and nothing else; it is written under the spec folder, nowhere else. Best-effort, as
folder_backend.py is: the verify record is checked against the newest snapshot when ship runs, not at write time.
"""
import difflib
import os
import re
import shutil
import sys
import tempfile

import folder_backend
import loop_folder
import loop_paths
import verify_folder

NAME = "handoff"
DIFF = "change.diff"
COPIED = ("spec.md", "plan.md", "verify.md", "run-summary.md", "run-log.jsonl")
FILES = COPIED[:2] + (DIFF,) + COPIED[2:]
GENERATED = ("run-summary.md", "run-log.jsonl", "progress.md", ".run/", NAME + "/")  # written by ship, after verify
NO_EOL = "\\ No newline at end of file\n"
LINES = re.compile(r"[^\n]*\n|[^\n]+")


def refuse(message):
    """Refuse with one line."""
    raise verify_folder.Cannot(message)


def lines(text):
    """Return a text's lines, each with its newline; a last line without one is marked by the diff writer."""
    return LINES.findall(text)


def body(old, new):
    """Return the unified diff lines of one file, keeping a missing final newline as git writes it."""
    out = []
    for line in difflib.unified_diff(lines(old), lines(new), "a", "b", n=3, lineterm="\n"):
        out.append(line if line.endswith("\n") else line + "\n" + NO_EOL)
    return out[2:]  # the ---/+++ lines are written by the caller, with /dev/null for an absent side


def file_diff(rel, old, new):
    """Return the diff of one text file as git writes it: new file, deleted file, or modified."""
    head = [f"diff --git a/{rel} b/{rel}\n"]
    if old is None:
        head.append("new file mode 100644\n")
    elif new is None:
        head.append("deleted file mode 100644\n")
    hunks = body(old or "", new or "")
    if hunks:
        was, now = ("/dev/null" if old is None else f"a/{rel}"), ("/dev/null" if new is None else f"b/{rel}")
        head += [f"--- {was}\n", f"+++ {now}\n"]
    return "".join(head + hunks)


def diff_of(folder, base, number):
    """Return (the diff text, [ChangedFile-like (path, old, new)]) from the baseline to snapshot `number`.

    A file whose text cannot be carried (binary, large, unreadable) is a refusal: a diff that left it out would not
    give the shipped tree.
    """
    out, pairs, lost = [], [], []
    before, after = loop_folder.sides(folder, base, str(number))[3]
    for rel, left, right in loop_folder.diff_pairs(folder, base, str(number)):
        if left is None:
            lost.append(rel)
            continue
        old = left if rel in before else None
        new = right if rel in after else None
        out.append(file_diff(rel, old, new))
        pairs.append((rel, old, new))
    if lost:
        refuse("cannot hand over: a changed file's text cannot be carried in a diff (binary, large or unreadable): "
               + ", ".join(lost[:10]))
    return "".join(out), pairs


def read_all(spec_dir):
    """Return {name: bytes} of the files to copy; refuse naming the first missing one."""
    found = {}
    for name in COPIED:
        path = os.path.join(spec_dir, name)
        if os.path.islink(path) or not os.path.isfile(path):
            refuse(f"cannot hand over: {name} is missing from {spec_dir}"
                   + (" (run collect_run_summary.py write, then keep_run_log.py)" if name.startswith("run-") else ""))
        with open(path, "rb") as handle:
            found[name] = handle.read()
    return found


def scrub(pairs, copied, diff):
    """Refuse when the repo's secret checks find a secret-named file or a secret-shaped value in what is written."""
    from guard_checks import secrets
    from guard_checks.base import ChangedFile
    names = [ChangedFile(rel, None, new, "added") for rel, old, new in pairs if old is None and new is not None]
    texts = [ChangedFile(rel, old, new, "modified" if old is not None else "added") for rel, old, new in pairs
             if new is not None]
    texts += [ChangedFile(f"{NAME}/{name}", None, data.decode("utf-8", "replace"), "added")
              for name, data in copied.items()]
    texts.append(ChangedFile(f"{NAME}/{DIFF}", None, diff, "added"))
    found = secrets.secret_file_name(names) + secrets.secret_pattern(texts)
    if found:
        first = found[0]
        refuse(f"cannot hand over: {len(found)} secret finding(s), first {first.check} in {first.file}"
               + (f" line {first.line}" if first.line else "") + "; nothing was written")


def clear(target):
    """Remove an earlier handoff folder if it holds only the files this writes; refuse any other."""
    if not os.path.lexists(target):
        return
    if os.path.islink(target) or not os.path.isdir(target) or set(os.listdir(target)) - set(FILES):
        refuse(f"{target} exists and holds something other than a handoff; move it away first")
    shutil.rmtree(target)


def write(spec_dir, diff, copied):
    """Write the handoff folder under the spec folder, all or nothing."""
    target = os.path.join(spec_dir, NAME)
    clear(target)
    staging = tempfile.mkdtemp(dir=spec_dir, prefix=".tmp-handoff-")
    try:
        for name, data in {**copied, DIFF: diff.encode("utf-8")}.items():
            with open(os.path.join(staging, name), "wb") as out:
                out.write(data)
        os.replace(staging, target)
    except OSError:
        shutil.rmtree(staging, True)
        refuse("the handoff folder cannot be written; nothing was kept")
    return target


def skipped(spec_dir, folder):
    """Return the paths, relative to the project folder, ship writes after verify: the spec folder's own outputs."""
    rel = os.path.relpath(os.path.realpath(spec_dir), folder).replace(os.sep, "/")
    if rel == ".." or rel.startswith("../") or os.path.isabs(rel):
        return ()
    return tuple(f"{rel}/{name}" for name in GENERATED)


def handoff(spec_dir, folder, anchor, base):
    """Check the verify record against the newest snapshot, then write the handoff folder; return its path."""
    real, state = loop_paths.folder_state(folder)
    found = verify_folder.findings(spec_dir, real, False, anchor, skipped(spec_dir, real))
    if found:
        refuse("cannot hand over: the verify record does not stand: " + found[0])
    number = verify_folder.covered(state, anchor)[1]
    copied = read_all(spec_dir)
    diff, pairs = diff_of(real, base, number)
    scrub(pairs, copied, diff)
    return write(spec_dir, diff, copied)


def run(spec_dir, folder, anchor, base):
    """Run handoff; a refusal is one line on stderr, exit 2; success prints the folder."""
    try:
        print(f"handoff: {handoff(spec_dir, folder, anchor, base)}")
        return 0
    except (verify_folder.Cannot, loop_paths.CannotCheck, folder_backend.Stop) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
