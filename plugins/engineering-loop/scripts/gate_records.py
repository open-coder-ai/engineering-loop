"""The files the gate refuses a write, delete or move of, by a file tool or a shell command it reads:
the driver's records in the loop's home, and the files git keeps its refs in.

In the loop's home, under project-run/: <project>-<tag>.state.json (the hash record), <project>-<tag>.stop (the stop
request; `project_run.py stop` writes it in its own process) and <project>-<tag>-sessions/<item>.session.json (the
marker of an item's live session); and in the home itself
dry-run-sandboxes.json, which dry_run.py writes, and hook-seen.json, which the hook writes. The hash record is
written when a project starts and stays until the next one of that name starts, so it also says a repo has a project
(project_records, present); the driver's lock beside it, <project>-<tag>.lock, says so too while a driver runs,
and is not protected. In a git folder: refs/**, packed-refs, HEAD, reftable/** and each linked
worktree's HEAD and refs: a write there moves a branch with no git command, so a project branch could move outside
`project_step.py run`. A git folder is known by its name (.git, in any case), so a bare repository or a git folder
given another name is not seen (gate-layers.md).

Also here, one broad rule for these files, read with no shell grammar: a command line that names one of them
in any word and also holds a program that removes or writes files and may be given that word is refused whole.

The gate reads `rm <file>` by rm's own words. It does not follow a for loop, a function, `set --`, a variable or
`while read` to see which file the remover inside gets, so there the file's name and the remover are two separate
words of the line, and this rule reads only that: every word of the line (quotes dropped, braces expanded, a glob
matched on disk, the value after an =), and whether a remover or a writer may get it (aim): one of its own words is
not plain literal text, it sits in a loop's or a function's body, or xargs or find hands it words. A remover whose
words are all plain literals gets those and no others, so a read of a record beside `rm -f tmp.txt` passes. A word
that a program the gate reads by its own grammar takes as its operand (rm, mv, cp, tee, ...) is left to that
reading, so `cp <record> <copy>` is judged as a copy. A line that only reads (cat, ls, stat, git log, grep, a script
of this plugin) holds no remover and passes. What still gets past it is in gate-layers.md.

literal() gives a command line with its $'...', $"..." and ${name:-word} words as the text they may name, so the
file rules read `rm $'<record>'` as `rm <record>`; in_specs and project_folder say where a specs repo is.
"""
import hashlib
import os
import re

import gate_folders
import gate_layout2

RECORDS = (".state.json", ".stop", ".lock", ".lock.break")  # hash record, stop request, driver lock and its breaker
MARK = ".session.json"
SANDBOXES = "dry-run-sandboxes.json"  # in the loop's home: the sandboxes the person's own dry-run command made
SEEN = "hook-seen.json"  # in the loop's home: the hook's own counts of what it saw, by repo and session
SEEN_DIR = "config-seen"  # in the loop's home: a file for each repo whose protected settings gate_confread has read
BASELINE = "config-baseline.json"  # in the loop's home: the protected git settings the gate first saw, by repo
GIT_NAME = re.compile(r"^(?:\.git|git~\d+)\Z", re.I)
REF_NAMES = ("refs", "packed-refs", "packed-refs.lock", "packed-refs.new", "head", "head.lock", "reftable")


def plain(part):
    """Return a path part as the file system matches it: case folded, trailing dots and spaces and an NTFS stream
    name dropped."""
    return part.split(":")[0].rstrip(" .").casefold() or part.casefold()


def home_record(path, home):
    """Return the name of the driver's record a resolved path is, in the loop's home, else None."""
    run = os.path.normcase(os.path.realpath(os.path.join(home, "project-run")))
    folder, name = os.path.split(os.path.normcase(path))
    name = plain(name)
    if folder == run and name.endswith(RECORDS):
        return name
    if os.path.dirname(folder) == run and name.endswith(MARK):
        return name
    return None


def holds_records(path, home):
    """Say whether a resolved path is a folder the driver's records are in: project-run or one of its folders, or
    the loop's home, or a folder above it, while the home exists."""
    top = os.path.normcase(os.path.realpath(home))
    run = os.path.join(top, "project-run")
    seen = os.path.join(top, SEEN_DIR)
    path = os.path.normcase(path).rstrip(os.sep) or os.sep
    above = os.path.isdir(top) and (top + os.sep).startswith(path.rstrip(os.sep) + os.sep)
    return path in (run, seen) or above or os.path.dirname(path) == run and os.path.isdir(path) \
        or os.path.dirname(path) == seen


def project_records(folder, home):
    """Return the paths of the hash record and the lock the driver keeps in the loop's home for the project whose
    folder in the specs repo this is, as project_run.context names them."""
    tag = hashlib.sha256(folder.encode("utf-8")).hexdigest()[:10]
    start = os.path.join(home, "project-run", f"{os.path.basename(folder)}-{tag}")
    return [start + ".state.json", start + ".lock"]


def present(path, lstat=os.lstat):
    """Say whether a file is there, or cannot be told: only a path that names nothing counts as absent."""
    try:
        lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except (OSError, ValueError):
        return True
    return True


def record_ids(home):
    """Return the (device, inode) of each record in the loop's home, to catch a hard link to one."""
    found, run = set(), os.path.join(home, "project-run")
    try:
        entries = list(os.scandir(run))
    except OSError:
        return found
    paths = [entry.path for entry in entries]
    for entry in entries:
        try:
            paths += [os.path.join(entry.path, name) for name in os.listdir(entry.path)] \
                if os.path.isdir(entry.path) else []
        except OSError:
            pass
    for path in paths:
        if home_record(os.path.realpath(path), home):
            try:
                stat = os.stat(path)  # entry.stat() gives a file id of 0 on Windows
                found.add((stat.st_dev, stat.st_ino))
            except OSError:
                pass
    return found


def ref_file(path, above=False):
    """Return (the repo's folder, the file's name inside its git folder) when a path is a file git keeps refs in, or
    with above (a delete or a move) a folder that holds them: the git folder itself, refs or worktrees; else None."""
    parts = re.split(r"[\\/]+", path.rstrip("\\/"))
    at = next((index for index, part in enumerate(parts) if GIT_NAME.match(plain(part))), None)
    if at is None:
        return None
    rest = [plain(part) for part in parts[at + 1:]]
    if rest[:1] == ["worktrees"] and len(rest) > 2:
        rest = rest[2:]
    elif rest[:1] == ["worktrees"]:
        rest = [] if above else ["worktrees"]
    if rest and rest[0] not in REF_NAMES or not rest and not above:
        return None
    if rest in (["refs"], ["reftable"]) and not above and os.path.isdir(path):
        return None  # a write of the folder itself writes no ref
    top = os.sep.join(parts[:at]) or os.sep
    return top, "/".join(parts[at:])


REMOVERS = ("rm", "unlink", "rmdir", "mv")
WRITERS = (*REMOVERS, "cp", "truncate", "shred", "tee", "dd", "install", "ln")
LEDGERS = ("retro-ledger.json", "retro-ledger.json.lock")  # retro_counts.py's ledger and its lock, in a specs repo
LEDGER_RECORD = "retro-ledger-seen.json"  # in the loop's home: what retro_counts.py last wrote to each ledger
ACCEPT_RECORD = "close-review-accepted.json"  # in the loop's home: the rows a person accepted (close_review.py)
SPECS_NAMES = ("approval.json", "status.json")  # in a project folder of the specs repo: they say a repo has a project
BUILT = re.compile(r"\$|`")
NAMED_REFUSAL = ("protected record: this command names {name} and also holds {how}. The gate does not follow a loop, a "
           "function, a variable, `set --` or `while read` to see which file a remover or a writer gets, so a command "
           "that names one of the loop's records, or a file git keeps its refs in, together with one is refused "
           "whole. Read the record in a command of its own (cat, ls, stat and git log pass).")


class Mark:
    """A place in a command line that is no word: the end of a simple command, a backtick, or a > before its file."""


END, TICK, INTO = Mark(), Mark(), Mark()
UNPLAIN = re.compile(r"[$*?\[]")  # a word the shell builds or matches at run time
FEEDERS = ("xargs", "parallel", "-exec", "-execdir", "-ok", "-okdir")  # they hand a program words the line lacks


def scan(command):
    """Return (the words of a command line with a Mark where a simple command ends, at a backtick and before a
    redirect's file; whether a > or >> writes to a word a variable or a substitution builds).

    No grammar: quotes and backslashes are dropped, and a word ends at a blank or at one of ; | & ( ) < > and a
    backtick, in a heredoc body and a comment too.
    """
    words, word, built, index, size = [], [], False, 0, len(command)

    def flush(mark=None):
        if word:
            words.append("".join(word))
            word.clear()
        if mark:
            words.append(mark)

    while index < size:
        char = command[index]
        if char == "\\" and index + 1 < size:
            word += [] if command[index + 1] == "\n" else [command[index + 1]]
            index += 2
        elif char == "'":
            end = command.find("'", index + 1)
            end = size if end < 0 else end
            word.append(command[index + 1:end])
            index = end + 1
        elif char == '"':
            index += 1
            while index < size and command[index] != '"':
                index += 1 if command[index] == "\\" and command[index + 1:index + 2] in ('"', "\\", "$", "`") else 0
                word.append(command[index:index + 1])
                index += 1
            index += 1
        elif char == ">":
            flush()
            index += 2 if command[index + 1:index + 2] in (">", "|") else 1
            copy = re.match(r"&(?:\d+|-)", command[index:])  # 2>&1 copies a descriptor and names no file
            if copy:
                index += copy.end()
                continue
            words.append(INTO)
            target = re.match(r"[ \t]*(\S*)", command[index:]).group(1)
            built = built or not target.startswith("&") and bool(BUILT.search(target))
        elif char in " \t\r<":
            flush()
            index += 1
        elif char in "\n;|&()`":
            flush(TICK if char == "`" else END)
            index += 1
        else:
            word.append(char)
            index += 1
    flush()
    return words, built


def pieces(command):
    """Return (the words of a command line, whether a > or >> writes to a word a variable or a substitution builds),
    as scan reads them."""
    words, built = scan(command)
    return [word for word in words if isinstance(word, str)], built


def aim(command):
    """Return (whether a remover or a writer in the line may get a file the line names elsewhere, the words the
    others are given themselves).

    It may when one of its words is not a plain literal (a variable, a positional, "$@", a substitution, a glob, {}),
    when it sits in a loop's or a function's body (after do or {), when xargs or find -exec hands it words, with
    `while read`, and with a redirect to a built word. One whose words are all plain literals gets those and nothing
    else, so only they are looked at for it, with the file of each redirect.
    """
    words, built = scan(command)
    loose, own, depth, start = built, [], 0, 0
    for stop in [at for at, word in enumerate(words) if word is END] + [len(words)]:
        part, start = words[start:stop], stop + 1
        fed = any(isinstance(word, str) and word.lower() in FEEDERS for word in part)
        for at, word in enumerate(part):
            rest = [other for other in part[at + 1:] if other is not INTO]
            if word is INTO:
                own += [other for other in rest[:1] if isinstance(other, str)]
            if not isinstance(word, str):
                continue
            depth += 1 if word in ("do", "{") else -1 if word in ("done", "}") and depth else 0
            name = re.split(r"[/\\]", word)[-1].lower().removesuffix(".exe")
            loose = loose or name == "while" and rest[:1] == ["read"]
            if name in WRITERS:
                built_word = any(other is TICK or other == "{}" or UNPLAIN.search(other) for other in rest)
                loose = loose or bool(depth) or fed or built_word
                own += [other for other in rest if isinstance(other, str)]
    return loose, own


ESCAPES = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}
CODED = re.compile(r"\\(?:x([0-9A-Fa-f]{1,2})|u([0-9A-Fa-f]{1,4})|U([0-9A-Fa-f]{1,8})|([0-7]{1,3})|c(.)|(.))", re.S)
NAME = r"(?:[A-Za-z_][A-Za-z_0-9]*(?:\[[^\]{}]*\])?|[0-9]+|[@*])"  # a variable, an array's element, a positional
CODED_WORD = re.compile(r"\$['\"]|\$\{" + NAME + r":?[-=+]")  # a line literal() may read otherwise
DEFAULTED = re.compile(r"\$\{" + NAME + r":?[-=+]")


def ansi(body):
    """Return the text bash makes of the body of a $'...' word."""
    def made(found):
        number = found.group(1) or found.group(2) or found.group(3)
        if number or found.group(4):
            code = int(number, 16) if number else int(found.group(4), 8) % 256
            return chr(code) if 0 < code < 0x110000 else ""
        if found.group(5):
            return chr(ord(found.group(5)) & 31)
        return ESCAPES.get(found.group(6), found.group(6) if found.group(6) in "\\'\"?" else found.group(0))
    return CODED.sub(made, body)


def literal(command):
    """Return a command line with each word bash would read as plain text written as that text: $'...' (ANSI-C)
    decoded and single-quoted, $"..." as "...", and ${name:-word}, ${name-word}, ${name:=word}, ${name=word},
    ${name:+word} and ${name+word} as word, which is what the word may name. Everything else is left as written."""
    out, index, size, double = [], 0, len(command), False
    while index < size:
        char = command[index]
        found = DEFAULTED.match(command, index) if char == "$" else None
        if char == "\\" and index + 1 < size:
            out.append(command[index:index + 2])
            index += 2
        elif char == "'" and not double:
            end = command.find("'", index + 1)
            end = size - 1 if end < 0 else end
            out.append(command[index:end + 1])
            index = end + 1
        elif found:
            end, depth = found.end(), 1
            while end < size and depth:
                end += 1 if command[end] == "\\" else 0
                depth += {"{": 1, "}": -1}.get(command[end:end + 1], 0)
                end += 1
            out.append(literal(command[found.end():end - 1 if not depth else end]))
            index = end
        elif char == "$" and command[index + 1:index + 2] == "'" and not double:
            end = index + 2
            while end < size and command[end] != "'":
                end += 2 if command[end] == "\\" else 1
            out.append("'" + ansi(command[index + 2:end]).replace("'", "'\\''") + "'")
            index = end + 1
        elif char == "$" and command[index + 1:index + 2] == '"' and not double:
            index += 1
        else:
            double = double != (char == '"')
            out.append(char)
            index += 1
    return "".join(out)


def changes(words, built):
    """Return what in a command line removes or writes files, in words for the refusal, or None: a remover or a
    writer named anywhere, `while read`, or a redirect to a word a variable or a substitution builds."""
    for at, word in enumerate(words):
        name = re.split(r"[/\\]", word)[-1].lower().removesuffix(".exe")
        if name in WRITERS:
            return f"{name}, which removes or writes files"
        if name == "while" and words[at + 1:at + 2] == ["read"]:
            return "`while read`, which hands each line it reads to a command"
    return "a redirect (> or >>) to a file a variable or a substitution names" if built else None


def spread(words):
    """Return each word as the shell may hand it on: braces expanded, and the value after an = (of=x, --file=x, f=x)
    beside the whole word; a word a variable or a substitution builds is left out."""
    found = []
    for word in words:
        for made in gate_folders.braces(word):
            found += [made, made.partition("=")[2]] if "=" in made else [made]
    return [word for word in dict.fromkeys(found) if word and not BUILT.search(word)]


def named(word, home):
    """Say whether a word or a path may name a protected file or a folder of records, by its text alone."""
    parts = [plain(part) for part in re.split(r"[\\/]+", word.rstrip("\\/")) if part]
    name = parts[-1] if parts else ""
    return name in (*SPECS_NAMES, *LEDGERS) or name == SEEN_DIR \
        or name.removesuffix(".lock") in (SEEN, BASELINE, LEDGER_RECORD, ACCEPT_RECORD) \
        or name.endswith((*RECORDS, MARK, "-sessions")) \
        or name in ("project-run", plain(os.path.basename(home.rstrip("\\/")))) \
        or any(GIT_NAME.match(part) for part in parts)


def shaped(word, home):
    """Say whether a word is worth resolving: one that may name a protected file, or a glob that may match one."""
    return named(word, home) or gate_folders.GLOB.search(word) is not None


def left(words, read):
    """Return the words of the line that no program the gate reads by its own grammar takes as an operand: each
    word as often as the line holds it, less once for each time such a program is given it."""
    spare, kept = {}, []
    for word in read:
        spare[word] = spare.get(word, 0) + 1
    for word in words:
        if spare.get(word):
            spare[word] -= 1
        else:
            kept.append(word)
    return kept


def record_folder(path, home):
    """Say whether a resolved path is the loop's home, its project-run folder or a folder of session markers in
    it: a folder a remover takes the driver's records away with (a folder above the home is rm's and mv's own
    reading, not this one's)."""
    top = os.path.normcase(os.path.realpath(home))
    run = os.path.join(top, "project-run")
    path = os.path.normcase(path).rstrip(os.sep) or os.sep
    return path in (top, run) or os.path.dirname(path) == run and os.path.isdir(path)


def inside(path, home):
    """Say whether a resolved path is the loop's home or in it."""
    top = os.path.normcase(os.path.realpath(home))
    path = os.path.normcase(os.path.realpath(path))
    return path == top or path.startswith(top.rstrip(os.sep) + os.sep)


def in_specs(path, home, known):
    """Say whether a resolved path is in a specs repo kept in the loop's home: the home's own specs folder (where
    the setup skill puts one) or a specs repo the person's settings name, strictly inside the home and not the
    folder of the driver's records."""
    top = os.path.normcase(os.path.realpath(home))
    path = os.path.normcase(os.path.realpath(path))
    for specs in dict.fromkeys((os.path.join(top, "specs"), *(os.path.normcase(folder) for folder in known))):
        run = os.path.join(top, "project-run") + os.sep
        if specs.startswith(top + os.sep) and not (specs + os.sep).startswith(run) \
                and (path + os.sep).startswith(specs + os.sep):
            return True
    return False


def ledger_file(path, known):
    """Say whether a resolved path is the retro ledger (or its lock) inside a specs repo the settings name. Only
    retro_counts.py writes it, adding `proposed` entries in its own process, and a person sets `applied` and
    `rejected`; an agent's file tool or shell write of it is refused (the script, run by name, is not a write the
    gate reads)."""
    path = os.path.normcase(path)
    return plain(os.path.basename(path)) in LEDGERS \
        and any((path + os.sep).startswith(os.path.normcase(specs).rstrip(os.sep) + os.sep) for specs in known)


def project_folder(path, known):
    """Say whether a resolved path is a project's folder in a specs repo the settings name (<specs>/<name>/project
    with approval.json or status.json in it), one of those two files, or a folder of that repo above them."""
    path = os.path.normcase(path)
    for specs in (os.path.normcase(folder) for folder in known):
        if not (path + os.sep).startswith(specs + os.sep):
            continue
        try:
            names = os.listdir(specs)
        except OSError:
            names = []
        for name in names:
            files = [os.path.join(specs, name, "project", last) for last in SPECS_NAMES]
            files += gate_layout2.project_files(os.path.join(specs, name))  # layout 2: [split]/approval, status
            for file in files:
                if present(file) and (file + os.sep).startswith(path + os.sep):
                    return True
    return False
