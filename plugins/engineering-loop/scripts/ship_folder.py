"""Ship in folder mode (no git): write a handoff folder a person reads and applies. Git mode never reaches this file.

The folder holds the spec, the plan, the diff from a baseline snapshot to the verified one, the verify record, the run
summary and the kept run log, and nothing else; it is written under the spec folder, nowhere else. Best-effort, as
folder_backend.py is: the verify record is checked against the newest snapshot when ship runs, not at write time.
A change the diff cannot carry (a symbolic link, a permission other than the executable bit) is listed as a note on
the diff's first lines, which `git apply` and `patch` skip, and printed. A file whose old text holds a secret-shaped
line is kept clear of it: less context, or none (the file goes to change-zero.diff, which `git apply` places only with
--unidiff-zero, and a note names), or the new file whole under files/.
"""
import difflib
import glob
import os
import re
import sys
import tempfile
import time

import folder_backend
import guard_scan
import loop_folder
import loop_paths
import verify_folder

NAME = "handoff"
DIFF = "change.diff"
ZERO = "change-zero.diff"  # hunks with no context: only `git apply --unidiff-zero` places them correctly
COPIED = ("spec.md", "plan.md", "verify.md", "run-summary.md", "run-log.jsonl")
GENERATED = ("run-summary.md", "run-log.jsonl", "progress.md", ".run/*", NAME + "/*")  # written after verify
LEFT = ".tmp-handoff-"  # the staging folders this tool makes, each with a random suffix and MARK inside
MARK = ".made-by-ship"
NO_EOL = "\\ No newline at end of file\n"
LINES = re.compile(r"[^\n]*\n|[^\n]+")
MAX_LINKS = 100000
LIVE = 3600  # seconds a staging folder's marker counts as a running ship's


def refuse(message):
    """Refuse with one line."""
    raise verify_folder.Cannot(message)


def quoted(name, spaces=False):
    """Return a path as git writes it in a header: in quotes with C escapes when it holds a tab, quote, backslash,
    control character or a byte outside ASCII; with `spaces`, also when it holds a space (a note names two paths)."""
    out, plain = [], " " not in name or not spaces
    for byte in name.encode("utf-8"):
        char = chr(byte)
        if char in '"\\':
            out.append("\\" + char)
        elif char in "\t\n":
            out.append("\\" + ("t" if char == "\t" else "n"))
        elif byte < 32 or byte >= 127:
            out.append(f"\\{byte:03o}")
        else:
            out.append(char)
            continue
        plain = False
    text = "".join(out)
    return text if plain else f'"{text}"'


def lines(text):
    """Return a text's lines, each with its newline; a last line without one is marked by the diff writer."""
    return LINES.findall(text)


def secret_rows(rel, old):
    """Return {index in lines(old): its line number as the guard counts lines} for each line of the old text that the
    repo's secret_pattern flags; the guard also splits at a lone CR, which lines() does not."""
    if not old:
        return {}
    from guard_checks import secrets
    from guard_checks.base import ChangedFile, split_lines
    flagged = {item.line for item in secrets.secret_pattern([ChangedFile(rel, None, old, "added")])}
    found, number = {}, 1
    for index, row in enumerate(lines(old) if flagged else ()):
        text = row[:-1] if row.endswith("\n") else row
        text = text[:-1] if row.endswith("\n") and text.endswith("\r") else text
        count = split_lines(text).count("\n") + 1
        hit = [at for at in range(number, number + count) if at in flagged]
        if hit:
            found[index] = hit[0]
        number += count
    return found


def context_for(old, new, secret):
    """Return the widest context (3, 2, 1 or 0 lines) under which the diff carries no secret-shaped line, or None
    when a flagged line is removed and so cannot be left out.

    A removed line is carried exactly, since `git apply` and `patch` match it, so it cannot be masked or left out; a
    context line is matched too, but fewer lines of it can be asked for. With none (0), `git apply` needs
    --unidiff-zero, which the diff's first lines say.
    """
    matcher = difflib.SequenceMatcher(None, lines(old), lines(new))
    if any(tag in ("replace", "delete") and index in secret
           for tag, first, last, _, _ in matcher.get_opcodes() for index in range(first, last)):
        return None
    for width in (3, 2, 1):
        if not any(tag == "equal" and index in secret for group in matcher.get_grouped_opcodes(width)
                   for tag, first, last, _, _ in group for index in range(first, last)):
            return width
    return 0


def body(old, new, width=3):
    """Return the unified diff lines of one file, keeping a missing final newline as git writes it."""
    out = []
    for line in difflib.unified_diff(lines(old), lines(new), "a", "b", n=width, lineterm="\n"):
        out.append(line if line.endswith("\n") else line + "\n" + NO_EOL)
    return out[2:]  # the ---/+++ lines are written by the caller, with /dev/null for an absent side


def executable(info):
    """Return whether a manifest entry has an executable bit, the one permission git (and so `git apply`) keeps."""
    return bool(info and info.get("mode", 0) & 0o111)


def mode_code(info):
    """Return the git mode word of a manifest entry."""
    return "100755" if executable(info) else "100644"


def file_diff(rel, old, new, was=None, now=None, width=3):
    """Return the diff of one file as git writes it: new file, deleted file, mode change, or modified.

    `old` and `new` are the texts (None when absent; the same text for a mode-only change); `was` and `now` are the
    manifest entries, for the executable bit.
    """
    head = [f"diff --git {quoted('a/' + rel)} {quoted('b/' + rel)}\n"]
    if old is None:
        head.append(f"new file mode {mode_code(now)}\n")
    elif new is None:
        head.append(f"deleted file mode {mode_code(was)}\n")
    elif executable(was) != executable(now):
        head += [f"old mode {mode_code(was)}\n", f"new mode {mode_code(now)}\n"]
    hunks = body(old or "", new or "", width)
    if hunks:
        left = "/dev/null" if old is None else quoted("a/" + rel)
        right = "/dev/null" if new is None else quoted("b/" + rel)
        head += [f"--- {left}\n", f"+++ {right}\n"]
    return "".join(head + hunks)


def links(root):
    """Return (the first symbolic links under a folder, relative; how many in all), following none."""
    found, total, seen = [], 0, 0
    for top, folders, names in os.walk(root):
        for name in folders + names:
            seen += 1
            path = os.path.join(top, name)
            if os.path.islink(path):
                total += 1
                if len(found) < 10:
                    found.append(os.path.relpath(path, root).replace(os.sep, "/"))
        if seen > MAX_LINKS:
            break
    return sorted(found), total


def notes_of(real, before, after):
    """Return the lines that name what the diff cannot carry: other permission changes, and symbolic links."""
    odd = sorted(rel for rel in before.keys() & after.keys()
                 if before[rel]["mode"] != after[rel]["mode"] and executable(before[rel]) == executable(after[rel]))
    found = []
    if odd:
        found.append("note: a permission other than the executable bit changed, and is not in this diff: "
                     + ", ".join(map(quoted, odd[:10])) + (f" and {len(odd) - 10} more" if len(odd) > 10 else ""))
    names, total = links(real)
    if total:
        found.append("note: symbolic links are not tracked, so a change to one is not in this diff; the folder holds "
                     + ", ".join(map(quoted, names))
                     + (f" and {total - len(names)} more" if total > len(names) else ""))
    return found


def diff_of(folder, base, number):
    """Return (the diff text, [(path, old text, new text)], the notes, the baseline manifest, {path under the handoff
    folder: bytes} of the files copied whole) from the baseline to snapshot `number`.

    A file whose old text holds a line the secret check flags is kept clear of it: context is narrowed, down to none
    (the file then goes to change-zero.diff, which a note names, with --unidiff-zero); where the change removes the
    line the file is not in the diff, its new text is copied under files/ or a note says to delete it (a refusal when
    the file keeps another such line).

    A file whose text cannot be carried (binary, large, unreadable) is a refusal: a diff that left it out would not
    give the shipped tree.
    """
    out, pairs, lost, whole, gone, zero = {}, [], [], {}, [], {}
    before, after = loop_folder.sides(folder, base, str(number))[3]
    for rel, left, right in loop_folder.diff_pairs(folder, base, str(number)):
        if left is None:
            lost.append(rel)
            continue
        old, new = (left if rel in before else None), (right if rel in after else None)
        pairs.append((rel, old, new))
        secret = secret_rows(rel, old)
        width = context_for(old or "", new or "", secret) if secret else 3
        if width is None:  # an old secret-shaped line is removed: the new file goes whole, or is deleted
            if secret_rows(rel, new):
                refuse(f"cannot hand over: {quoted(rel)} loses one secret-shaped line and keeps another, which the "
                       "diff or a copy would carry; nothing was written")
            if new is None:
                gone.append(rel)
            else:
                whole[rel] = (new, before.get(rel), after.get(rel))
            continue
        (zero if width == 0 else out)[rel] = file_diff(rel, old, new, before.get(rel), after.get(rel), width)
    if lost:
        refuse("cannot hand over: a changed file's text cannot be carried in a diff (binary, large or unreadable): "
               + ", ".join(lost[:10]))
    for rel in sorted(before.keys() & after.keys() - out.keys() - zero.keys()):  # same text, other mode
        if executable(before[rel]) != executable(after[rel]):
            out[rel] = file_diff(rel, "", "", before[rel], after[rel])
    notes = ["note: there is no diff to apply in this file"] * (not out)
    notes += notes_of(folder, before, after)
    notes += [f"note: also apply {ZERO} with git apply --unidiff-zero (plain git apply misplaces its hunks)"
              ] * bool(zero)
    notes += [f"note: delete {quoted(rel, True)}" for rel in sorted(gone)]
    notes += [f"note: replace {quoted(rel, True)} with {quoted('files/' + rel, True)}"
              + ("" if executable(was) == executable(now) or was is None else
                 " and make it " + ("executable" if executable(now) else "not executable"))
              for rel, (_, was, now) in sorted(whole.items())]
    copies = {"files/" + rel: text.encode("utf-8") for rel, (text, _, _) in whole.items()}
    if zero:
        copies[ZERO] = ("# note: apply with git apply --unidiff-zero\n" + "".join(zero[rel] for rel in sorted(zero))
                        ).encode("utf-8")
    return ("".join(f"# {line}\n" for line in notes) + "".join(out[rel] for rel in sorted(out)), pairs, notes, before,
            copies)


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


def spec_rel(spec_dir, folder):
    """Return the spec folder's path relative to the project folder, or None when it is outside it."""
    rel = os.path.relpath(os.path.realpath(spec_dir), folder).replace(os.sep, "/")
    return None if rel == ".." or rel.startswith("../") or os.path.isabs(rel) else rel


def scrub(pairs, copied, before, where, baseline_text=None):
    """Refuse when the repo's secret checks find a secret-named file added, or a secret-shaped value that the change
    adds (as guard_scan reports it: what the baseline text already held is not new).

    A copied file the baseline already held is compared with its baseline text (baseline_text(rel) -> bytes or None),
    so only the lines it adds count; when that text cannot be read the whole file is read as new, never skipped.
    """
    from guard_checks import secrets
    from guard_checks.base import ChangedFile
    change = [ChangedFile(rel, old, new, "added" if old is None else "deleted" if new is None else "modified")
              for rel, old, new in pairs]
    prefix = f"{where}/" if where else f"{NAME}/"
    for name, data in copied.items():
        rel, new = prefix + name, data.decode("utf-8", "replace")
        old = baseline_text(rel) if baseline_text and where is not None and rel in before else None
        if old is None:
            change.append(ChangedFile(rel, None, new, "added"))
        else:
            change.append(ChangedFile(rel, old.decode("utf-8", "replace"), new, "modified"))
    found = secrets.secret_file_name(change)
    found += guard_scan.added_findings(secrets.secret_pattern, change, guard_scan.baseline(change))
    if found:
        first = found[0]
        refuse(f"cannot hand over: {len(found)} secret finding(s), first {first.check} in {first.file}"
               + (f" line {first.line}" if first.line else "") + "; nothing was written")


def check_old(target):
    """Refuse when an earlier handoff folder holds a link, or a folder other than files/: plain files are replaced."""
    if not os.path.lexists(target):
        return
    if os.path.islink(target) or not os.path.isdir(target):
        refuse(f"{target} exists and is not a folder of plain files; move it away first")
    for name in os.listdir(target):
        path = os.path.join(target, name)
        copies = name == "files" and os.path.isdir(path) and not any(
            os.path.islink(os.path.join(top, one)) for top, folders, names in os.walk(path) for one in folders + names)
        if os.path.islink(path) or not (os.path.isfile(path) or copies):
            refuse(f"{target} exists and is not a folder of plain files; move it away first")


def running(mark):
    """Return whether a marker file names a ship still writing: its text is "pid start-time", the start was within an
    hour, and the process is alive (checked on posix only; elsewhere the start time alone decides)."""
    try:
        with open(mark, encoding="ascii") as source:
            pid, start = source.read(64).split()
        pid, start = int(pid), float(start)
    except (OSError, ValueError, UnicodeDecodeError):
        return False
    if not 0 <= time.time() - start < LIVE:
        return False
    if os.name != "posix":
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass  # the process exists but is another user's
    return True


def clean(spec_dir):
    """Remove the staging folders an earlier run of this tool left in the spec folder: real folders named LEFT plus
    a suffix that hold MARK, nothing else. A handoff that a crash moved aside is put back when none stands."""
    target = os.path.join(spec_dir, NAME)
    for name in sorted(os.listdir(spec_dir)):
        path = os.path.join(spec_dir, name)
        if not name.startswith(LEFT) or os.path.islink(path) or not os.path.isdir(path):
            continue
        if not os.path.isfile(os.path.join(path, MARK)) or os.path.islink(os.path.join(path, MARK)):
            continue
        if running(os.path.join(path, MARK)):
            continue  # a ship in another process is writing it right now
        aside = os.path.join(path, "old")
        if not os.path.lexists(target) and os.path.isdir(aside) and not os.path.islink(aside):
            os.replace(aside, target)
        loop_paths.rmtree(path, True)


def write(spec_dir, diff, copied, extra=None):
    """Write the handoff folder under the spec folder, all or nothing: the old one stays until the new one is whole."""
    target = os.path.join(spec_dir, NAME)
    check_old(target)
    staging = tempfile.mkdtemp(dir=spec_dir, prefix=LEFT)  # holds MARK, the new folder and, briefly, the old one
    aside = os.path.join(staging, "old")
    try:
        with open(os.path.join(staging, MARK), "w", encoding="ascii") as mark:
            mark.write(f"{os.getpid()} {time.time()}\n")
        os.mkdir(os.path.join(staging, "new"))
        for name, data in {**copied, DIFF: diff.encode("utf-8")}.items():
            with open(os.path.join(staging, "new", name), "wb") as out:
                out.write(data)
        for name, data in (extra or {}).items():
            where = os.path.join(staging, "new", *name.split("/"))
            os.makedirs(os.path.dirname(where), exist_ok=True)
            with open(where, "wb") as out:
                out.write(data)
        if os.path.lexists(target):
            os.replace(target, aside)
        try:
            os.replace(os.path.join(staging, "new"), target)
        except OSError:
            if os.path.lexists(aside):
                os.replace(aside, target)
            raise
    except OSError:
        loop_paths.rmtree(staging, True)
        refuse("the handoff folder cannot be written; any earlier handoff was kept")
    loop_paths.rmtree(staging, True)
    return target


def skipped(spec_dir, folder):
    """Return the patterns, relative to the project folder, of what ship writes after verify in the spec folder."""
    rel = spec_rel(spec_dir, folder)
    return () if rel is None else tuple(f"{glob.escape(rel)}/{name}" for name in GENERATED)


def handoff(spec_dir, folder, anchor, base):
    """Check the verify record against the newest snapshot, then write the handoff folder; return (path, notes)."""
    real, state = loop_paths.folder_state(folder)
    if spec_rel(spec_dir, real) == ".":
        refuse("cannot hand over: the spec folder is the project folder itself, which folder mode does not support "
               "(a spec folder is a subfolder of it)")
    clean(spec_dir)
    found = verify_folder.findings(spec_dir, real, False, anchor, skipped(spec_dir, real))
    if found:
        refuse("cannot hand over: the verify record does not stand: " + found[0])
    number = verify_folder.covered(state, anchor)[1]
    copied = read_all(spec_dir)
    diff, pairs, notes, before, copies = diff_of(real, base, number)
    root, state, numbers = loop_folder.sides(real, base, str(number))[:3]

    def baseline_text(rel):
        """Return the bytes the baseline held for a file, or None when they cannot be read."""
        return loop_folder.text_of_side(root, state, numbers, before[rel], rel, False)

    scrub(pairs, copied, before, spec_rel(spec_dir, real), baseline_text)
    return write(spec_dir, diff, copied, copies), notes


def run(spec_dir, folder, anchor, base):
    """Run handoff; a refusal is one line on stderr, exit 2; success prints the folder and any notes."""
    try:
        path, notes = handoff(spec_dir, folder, anchor, base)
    except (verify_folder.Cannot, loop_paths.CannotCheck, folder_backend.Stop) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"handoff: {path}")
    for line in notes:
        print(line)
    return 0
