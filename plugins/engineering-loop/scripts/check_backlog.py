"""Check a project folder (brief, rules, decisions, backlog), approve it with file hashes, verify the approval."""
import argparse
import bisect
import datetime
import decimal
import errno
import hashlib
import json
import math
import os
import posixpath
import re
import stat
import sys
import unicodedata
from html.parser import HTMLParser

import approval_chain
import loop_paths
import person_step
from loop_md import MAX_BYTES, console_replace, read_text, section, stop, table_rows, write_atomic

FILES = ("brief.md", "rules.md", "decisions.md", "backlog.md", "preflight.md", "human-checks.md")
RUN_FILES = ("approval.json", "status.json", "status.md", "tests-lock.json")
ITEM_MERGES = ("pr-only", "auto")
COMMAND_PREFIX = re.compile(r"^[A-Za-z0-9_./][A-Za-z0-9_./-]*( [A-Za-z0-9_./-]+)*$")
COMMAND_FORMAT = "a program name followed by plain words of letters, digits, '-', '_', '.', '/'"
TOOL_NAMES = ("bash", "read", "edit", "write", "glob", "grep", "webfetch", "websearch", "skill", "agent", "task",
              "notebookedit", "todowrite")
APPROVAL = "approval.json"
SETTINGS = "engineering-loop.md"
SPLIT_FILES = ("brief.md", "rules.md", "decisions.md", "preflight.md", "human-checks.md")  # layout 2: no backlog.md
SPLIT_RUN_FILES = RUN_FILES + ("project-verify.md", SETTINGS)  # a split's own run files, never hashed
FEATURE_FILES = ("feature.md", "spec.md")  # a feature's approved files, besides everything under ref/
REF = "ref"


PACK_CAP = 800  # the largest real pack folder (skills/rules/checks, 8 entries) times 100
WALK_CAP = 10_000  # entries in one walk, run files not counted; 2,000 seen in review, and the record stays readable
HASH_CAP = 2 ** 30  # bytes hashed in one walk: 1 GiB, read in pieces (a 20 MB video seen in review)
MOCK_CAP = 8 * 2 ** 20  # a mock is parsed whole: 8 MB of tags parse in about 3 s (a 3 MB mock seen in review)
TOKENS = "design.tokens.json"  # optional, beside design.md: a DTCG file the loop checks for shape only
TOKEN_CAP = 2 * 2 ** 20  # a token file is parsed whole: the largest real design systems are a few hundred KB
MOVE_OUT = "the project folder holds plan text, so move large or generated files (images, videos, exports) out of it"
FD_WALK = all(hasattr(os, name) for name in ("O_DIRECTORY", "O_NOFOLLOW")) and os.scandir in os.supports_fd \
    and os.open in os.supports_dir_fd  # folders can be opened and listed by descriptor (not on Windows)
UNSAFE = re.compile("[\x00-\x1f\x7f\x85\u2028\u2029]")
FIELDS = ("Milestone", "After", "Kind", "Goal", "Must", "Not doing", "Goals", "Rules", "Decisions", "Areas",
          "Human checks", "Size", "Screens")
DESIGN = "design.md"
DESIGN_DIR = "design"
MOCK_BARRED = ("script", "iframe", "object", "embed", "base", "link", "frame", "frameset", "applet", "portal",
               "fencedframe")
MOCK_ADDRESS = ("href", "src", "action", "formaction", "data", "poster", "srcset", "ping", "background", "cite",
                "xlink:href", "longdesc", "manifest", "codebase", "usemap", "lowsrc", "dynsrc", "profile", "icon",
                "archive", "classid", "code", "srcdoc")
MOCK_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\.html")
MOCK_COMMENT = re.compile(r"<!--(?:[^<>!-]|-(?!-))*-->")
MOCK_IMAGE_TAGS = ("img", "source", "input", "image")
MOCK_IMAGE_ATTRS = ("src", "srcset", "href", "xlink:href")
ID_FORMS = {"G": r"G\d+", "P": r"P\d+", "D": r"D\d+", "W": r"W\d{3}", "H": r"H\d+", "S": r"S\d+"}
NOT_AN_AGENT = ("", "0", "false", "no", "off")
EMPTY = ("", "none", "n/a", "-")
SHELLS = ("sh", "bash", "zsh", "dash", "ksh", "fish", "csh", "env", "pwsh", "powershell", "cmd")
LAUNCHER = re.compile(r"\.(?:exe|cmd|bat|com)$", re.IGNORECASE)  # bash.exe, git.cmd: the same program
BARE = ("git", "gh")
INTERPRETER = re.compile(r"^python[0-9.]*$")
OTHER_INTERPRETERS = ("perl", "node", "ruby", "php", "awk", "gawk", "nawk", "lua", "deno", "bun", "tclsh")
WRAPPERS = ("command", "xargs", "nice", "sudo", "doas", "su", "timeout", "exec", "nohup", "time", "setsid", "stdbuf",
            "ionice", "chroot", "find", "busybox", "watch", "parallel", "eval", "source", ".", "builtin", "script")


HIDDEN = ("Cc", "Cf", "Zl", "Zp")  # control, format (bidi marks, zero-width), line and paragraph separators


def shown(text):
    """Return text with each control, format (bidi, zero-width) and separator character written as an escape.

    A file name then cannot forge an output line, move the cursor or reorder what is printed.
    """
    return "".join(c.encode("unicode_escape").decode("ascii") if unicodedata.category(c) in HIDDEN else c
                   for c in str(text))


def opened(path, entry=None, dir_fd=None):
    """Return (descriptor, fstat) of a regular file, opened without following a link or blocking; else stop.

    dir_fd, the walk's open folder, makes the open relative to it, so no folder above the file can be swapped.
    entry, the listing's DirEntry, must name the file that was opened: its lstat is taken just before the open, and a
    file swapped for another file in between is refused (st_dev and st_ino both compared).
    """
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags) if dir_fd is None else os.open(entry.name, flags, dir_fd=dir_fd)
        info = os.fstat(descriptor)
    except OSError as error:
        stop(f"cannot read {shown(path)}: {error.strerror}")
    if not stat.S_ISREG(info.st_mode):
        os.close(descriptor)
        stop(f"cannot check {shown(path)}: not a regular file")
    try:
        listed = entry.stat(follow_symlinks=False) if entry is not None else None
        listed_inode = (listed.st_ino or entry.inode()) if listed is not None else 0
    except OSError:
        os.close(descriptor)
        stop(f"cannot check {shown(path)}: it changed while it was read")
    different_device = listed is not None and listed.st_dev and info.st_dev and listed.st_dev != info.st_dev
    if different_device or (listed_inode and info.st_ino and listed_inode != info.st_ino):  # lstat's, as fstat's
        os.close(descriptor)
        stop(f"cannot check {shown(path)}: it changed while it was read")
    return descriptor, info


def over_hash_cap(budget, path):
    """Stop (cannot check) naming the folder, the cap, the file the walk was at and what to move out."""
    stop(f"cannot check {shown(budget['root'])}: its files pass {HASH_CAP // 2 ** 30} GiB (the walk was at "
         f"{shown(path)}); {MOVE_OUT}")


def sha256(path, entry=None, budget=None, dir_fd=None):
    """Return the sha256 of a regular file, with line endings read as LF so a checkout on Windows hashes the same.

    The file is read as a stream of 1 MB pieces, so its size costs no memory. budget, {"left": bytes, "root": folder},
    holds the bytes one walk may still hash; past it the walk stops (cannot check), before reading a file whose size
    alone passes it (a sparse file of a terabyte is never read).
    """
    descriptor, info = opened(path, entry, dir_fd)
    digest, carry = hashlib.sha256(), b""
    try:
        if budget is not None and info.st_size > budget["left"]:
            over_hash_cap(budget, path)
        while chunk := os.read(descriptor, 1 << 20):
            if budget is not None:
                budget["left"] -= len(chunk)
                if budget["left"] < 0:
                    over_hash_cap(budget, path)
            chunk = carry + chunk
            carry = b"\r" if chunk.endswith(b"\r") else b""
            digest.update(chunk[:len(chunk) - len(carry)].replace(b"\r\n", b"\n"))
    except OSError as error:
        stop(f"cannot read {shown(path)}: {error.strerror}")
    finally:
        os.close(descriptor)
    digest.update(carry)
    return digest.hexdigest()


def read_bytes(path, cap=None, what="a mock"):
    """Return a mock's (or, with its cap, a token file's) bytes; stop (cannot check) past the cap, as it is parsed."""
    cap = MOCK_CAP if cap is None else cap
    descriptor, _ = opened(path)
    chunks, size = [], 0
    try:
        while size <= cap and (chunk := os.read(descriptor, min(1 << 20, cap + 1 - size))):
            chunks.append(chunk)
            size += len(chunk)
    except OSError as error:
        stop(f"cannot read {shown(path)}: {error.strerror}")
    finally:
        os.close(descriptor)
    if size > cap:
        stop(f"cannot check {shown(path)}: {what} is parsed whole, and this one is over "
             f"{cap // 2 ** 20} MB; cut it down or split it")
    return b"".join(chunks)


def folder_of(path):
    """Return the folder holding the six files: the argument itself, or its project/ subfolder."""
    inner = os.path.join(path, "project")
    if os.path.isdir(inner) and not os.path.exists(os.path.join(path, "brief.md")):
        return inner
    return path


def tracked_files(folder):
    """Return ({relative path: sha256} of every regular file but the run's own, the symbolic links found).

    A link is listed, never followed or read (a 'not read:' line); a pipe, socket or device stops (cannot check). A
    split omits its features (they are approved one by one, by feature_files) and hashes its own files only.
    """
    split = os.path.isfile(os.path.join(folder, loop_paths.SPLIT_FILE))
    skip = SPLIT_RUN_FILES if split else RUN_FILES
    features = set(loop_paths.child_dirs(folder, loop_paths.FEATURE_FILE)) if split else set()
    found, links, budget = {}, [], {"left": HASH_CAP, "root": folder}
    for root, pinned, dirs, names in walk_pinned(folder, skip=skip, leave=features):
        for entry, other in [(entry, False) for entry in dirs] + [(entry, True) for entry in names]:
            rel = os.path.relpath(entry.path, folder).replace(os.sep, "/")
            if entry.is_symlink():
                print(f"not read: {shown(rel)}: a symbolic link", file=sys.stderr)
                links.append(rel)
            elif other and not entry.is_file(follow_symlinks=False):
                stop(f"cannot check {shown(entry.path)}: not a regular file (a pipe, a socket or a device)")
            elif other and rel not in skip:
                found[rel] = sha256(entry.path, entry, budget, pinned)
    return dict(sorted(found.items())), sorted(links)


def feature_files(folder):
    """Return ({path: sha256} of feature.md, spec.md and ref/, the links found); run outputs are not approved.

    A link is listed, never followed or read (a 'not read:' line); a pipe, socket or device under ref/ stops (cannot
    check), as in tracked_files.
    """
    found, links, budget = {}, [], {"left": HASH_CAP, "root": folder}
    for name in FEATURE_FILES:
        full = os.path.join(folder, name)
        if os.path.islink(full):
            print(f"not read: {shown(name)}: a symbolic link", file=sys.stderr)
            links.append(name)
        elif os.path.isfile(full):
            found[name] = sha256(full, None, budget)
    inner = os.path.join(folder, REF)
    if os.path.islink(inner):
        print(f"not read: {REF}: a symbolic link", file=sys.stderr)
        links.append(REF)
    for root, pinned, dirs, names in [] if os.path.islink(inner) or not os.path.isdir(inner) else walk_pinned(inner):
        for entry, other in [(entry, False) for entry in dirs] + [(entry, True) for entry in names]:
            rel = os.path.relpath(entry.path, folder).replace(os.sep, "/")
            if entry.is_symlink():
                print(f"not read: {shown(rel)}: a symbolic link", file=sys.stderr)
                links.append(rel)
            elif other and not entry.is_file(follow_symlinks=False):
                stop(f"cannot check {shown(entry.path)}: not a regular file (a pipe, a socket or a device)")
            elif other:
                found[rel] = sha256(entry.path, entry, budget, pinned)
    return dict(sorted(found.items())), sorted(links)


def link_findings(links):
    """Return one finding per symbolic link found in the project folder."""
    return [f"{shown(name)}: symbolic links are not allowed in the project folder" for name in links]


def item_hours(value):
    """Return the hours a whole 'Time limit per item' value states ('[n] hours'), else None; both readers use it.

    The value must be that and nothing more, so a sign, a second number or a word around it is refused, never read
    past; the number must be finite and above zero.
    """
    whole = (value or "").split("<!--")[0].strip()
    found = re.fullmatch(r"\[?\s*(\d+(?:\.\d+)?)\s*\]?\s*hours?", whole, re.IGNORECASE)
    hours = float(found.group(1)) if found else None
    return hours if hours is not None and math.isfinite(hours) and hours > 0 else None


def budget_tokens(value, unit):
    """Return ([the first value written before a unit], why) in one linear pass, as project_run.py reads the first.

    A value is exactly one bracketed group, or a bare run (cut at spaces, the middle dot and , ( ) / ; :) holding a
    digit or ending in none. A unit word with no value in front is prose. why names a word glued onto a unit after a
    value (tokens2): project_run.py reads that as the unit.
    """
    value = value or ""
    hits = list(re.finditer(unit, value, re.IGNORECASE))
    if not hits:
        return [], ""
    starts = [run.start() for run in re.finditer(r"[^\s\u00b7\[\],()/;:]+", value)]
    opens, closes, digits = (
        [mark.start() for mark in re.finditer(pattern, value)] for pattern in (r"\[", r"\]", r"\d"))
    found = []
    for hit in hits:
        end = hit.start()
        while end and value[end - 1].isspace():
            end -= 1
        if end and value[end - 1] == "]":
            index = bisect.bisect_left(opens, end - 1) - 1
            opened = opens[index] if index >= 0 else 0
            whole = index >= 0 and closes[bisect.bisect_right(closes, opened)] == end - 1
            token = value[opened + 1:end - 1].strip() if whole else value[opened:end]
        elif end and value[end - 1] not in "\u00b7[,()/;:":
            begin = starts[bisect.bisect_right(starts, end - 1) - 1]
            first = bisect.bisect_left(digits, begin)
            numeric = first < len(digits) and digits[first] < end
            if not numeric and value[max(begin, end - 4):end].lower() != "none":
                continue
            token = value[begin:end]
            if numeric and begin > 1 and value[begin - 1] in ",()/;:" and value[begin - 2] in "0123456789.":
                reach = begin - 1
                while reach and value[reach - 1] in "0123456789.,()/;:":
                    reach -= 1
                token = value[reach:end]
        else:
            continue
        found.append(token)
        word = re.compile(r"\w*").match(value, hit.end()).group(0)
        if word:
            return found, f"`{value[hit.start():hit.end()]}{word}` after a value is not the unit `{unit}`"
        return found, ""
    return found, ""


def budget_count(value, unit):
    """Return the number before a unit in a budget line, None for 'none', 'absent' unless there is one plain number."""
    found, why = budget_tokens(value, unit)
    if why or len(found) != 1 or not re.fullmatch(r"\d+(?:\.\d+)?|none", found[0], re.IGNORECASE):
        return "absent"
    return None if found[0].lower() == "none" else float(found[0])


def budget_runs(budget):
    """Return the whole, positive number of agent runs per item a Budget line names, None when it names none."""
    found, why = budget_tokens(budget, "agent runs")
    try:
        whole = not why and len(found) == 1 and re.fullmatch(r"\d+", found[0])
        return int(found[0]) if whole and int(found[0]) > 0 else None
    except ValueError:
        return None


def budget_note(value, unit):
    """Return ': <what is wrong>' naming the word or value that budget_count refused, or '' when nothing names it."""
    found, why = budget_tokens(value, unit)
    odd = [token for token in found if not re.fullmatch(r"\d+(?:\.\d+)?|none", token, re.IGNORECASE)]
    why = why or (f"`{odd[0]}` is not a plain number" if odd else "")
    return f": {why}" if why else ""


def budget_bad(number, whole=False):
    """Return True when a budget_count result is not 'none' or a positive finite number (whole when asked)."""
    if number is None:
        return False
    return number == "absent" or not math.isfinite(number) or number <= 0 or (whole and number != int(number))


def prefix_problem(entry):
    """Return why a command prefix still grants too much (bare git/gh, shell, wrapper, bare interpreter), else None."""
    words_ = entry.split(" ")
    first = LAUNCHER.sub("", re.split(r"[\\/]", words_[0])[-1]).lower()
    second = words_[1] if len(words_) > 1 else ""
    if first in SHELLS:
        return f"'{first}' starts a shell or changes the environment of any command that follows"
    if first in WRAPPERS:
        return f"'{first}' runs whatever command follows it, so the prefix grants any command"
    if first in BARE:
        if not second or second.startswith("-"):
            return f"'{entry}' lets a session run any {first} command or change its configuration; name the subcommand"
    elif INTERPRETER.match(first) or first in OTHER_INTERPRETERS:
        module = first.startswith("python") and second == "-m" and len(words_) > 2
        if not module and (not second or second.startswith("-")):
            return f"'{entry}' runs code the person did not read; name a script path"
    return None


def words(value):
    """Return the IDs and names in a list cell, split at commas, dots between spaces, 'and' and semicolons."""
    return [part.strip(" `") for part in re.split(r"\s*(?:,|;|·|\band\b)\s*", value) if part.strip(" `")]


def is_empty(value):
    """Say whether a field's value says nothing (blank, none, or an unfilled [placeholder])."""
    text = value.strip().strip("`").lower()
    return text in EMPTY or (text.startswith("[") and text.endswith("]"))


def after_of(fields):
    """Return the item IDs an item's 'After' field names; the one reading the driver and the check share."""
    value = fields.get("After", "none")
    return [] if is_empty(value) else words(value)


def parse_items(text):
    """Return the backlog's items as (heading token, title, {field: value}, must lines) in order."""
    items, current = [], None
    for line in text.splitlines():
        heading = re.match(r"^###\s+(\S+?):?(?:\s+(.*))?$", line)
        if heading:
            current = [heading.group(1).rstrip(":"), (heading.group(2) or "").strip(), {}, [], None]
            items.append(current)
            continue
        if re.match(r"^#{1,2}\s", line):
            current = None
        if current is None:
            continue
        top = re.match(r"^- (.*)$", line)
        nested = re.match(r"^\s{2,}[-*]\s+(.*\S)", line)
        if top:
            current[4] = None
            for part in re.split(r"\s+·\s+", top.group(1)):
                key = re.match(rf"^({'|'.join(FIELDS)}):\s*(.*)$", part)
                if key:
                    current[4] = key.group(1)
                    current[2][key.group(1)] = key.group(2).strip()
                elif current[4]:
                    current[2][current[4]] += " · " + part
        elif nested and current[4] == "Must":
            current[3].append(nested.group(1))
    return [tuple(item[:4]) for item in items]


def preflight_value(text, label):
    """Return the value after 'label:' on a preflight line, backticks removed, or None when the label is absent."""
    for line in text.splitlines():
        for part in re.split(r"\s+·\s+", line.lstrip("- ")):
            if part.startswith(label + ":"):
                return part[len(label) + 1:].strip().strip("`").strip()
    return None


def repeat_count(text):
    """Return (k, finding) for the optional 'Repeat new tests: k' line: k is None when it is absent; else 2 to 20."""
    value = preflight_value(text, "Repeat new tests")
    if value is None:
        return None, None
    value = value.split("<!--")[0].strip()
    if re.fullmatch(r"[0-9]{1,3}", value) and 2 <= int(value) <= 20:
        return int(value), None
    return None, f"preflight.md: Repeat new tests '{value}' is not a whole number from 2 to 20 (no line is off)"


def pack_entries(pack_dir):
    """Return the .md entries of the packs folder; stop (cannot check) past PACK_CAP entries or for a link out."""
    if os.path.islink(pack_dir):
        project = os.path.dirname(pack_dir)
        target, root = os.path.realpath(pack_dir), os.path.realpath(project)
        if target != root and not target.startswith(root + os.sep):
            stop(f"cannot check {shown(pack_dir)}: it is a link out of {shown(project)}")
    return sorted((entry for entry in listed(pack_dir) if entry.name.endswith(".md")), key=lambda entry: entry.name)


def listed(directory, count=None, root=None, skip=(), label=None):
    """Return a folder's entries in listing order; stop (cannot check) past the cap or when it cannot be read.

    Alone it lists one folder against PACK_CAP. In a walk, count (a one-item list) carries the entries seen under root
    against WALK_CAP; the names in skip (the run's own files) are not counted, so the run never pushes an approved
    folder over the cap. directory may be an open folder's descriptor; label then names it in messages.
    """
    count, cap = ([0], PACK_CAP) if count is None else (count, WALK_CAP)
    kept = []
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                count[0] += entry.name not in skip
                if count[0] > cap:
                    where = f"{shown(root)}: more than {cap} entries in it and its folders; {MOVE_OUT}" if root else \
                        f"{shown(directory)}: more than {cap} entries; a pack folder holds one .md file per pack"
                    stop(f"cannot check {where}")
                kept.append(entry)
    except OSError as error:
        stop(f"cannot check {shown(label or directory)}: {error.strerror}")
    return kept


class Entry:
    """A DirEntry listed through a folder's descriptor, with the path it has under the walk's top folder."""

    def __init__(self, entry, path):
        self.entry, self.name, self.path = entry, entry.name, path

    def __getattr__(self, name):
        return getattr(self.entry, name)


def descended(parent, entry):
    """Return the descriptor of a folder opened inside the parent's, never through a link; stop if it was swapped."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    try:
        return os.open(entry.name, flags, dir_fd=parent)
    except OSError as error:
        why = "it changed while it was read" if error.errno in (errno.ELOOP, errno.ENOTDIR, errno.ENOENT) \
            else error.strerror
        stop(f"cannot check {shown(entry.path)}: {why}")


def walk_pinned(top, skip=(), leave=()):
    """Yield (folder, descriptor or None, folder entries, other entries) top-down, never into a link, capped by listed.

    Where folders can be opened (FD_WALK) each folder is opened inside its parent's descriptor without following a
    link, and listed through that descriptor, so a folder swapped for a link after its parent was listed is refused
    and a file opened with dir_fd cannot come from outside the folder. Elsewhere the walk is by path and the
    descriptor is None. skip names entries of top that are not counted against the cap; leave names folders of top that
    are listed but not entered.
    """
    count, frames = [0], []  # a frame is [folder, descriptor, iterator over its folders still to enter]
    try:
        try:
            frames.append([top, os.open(top, os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_CLOEXEC", 0))
                           if FD_WALK else None, None])
        except OSError as error:
            stop(f"cannot check {shown(top)}: {error.strerror}")
        while frames:
            frame = frames[-1]
            if frame[2] is None:
                folder, descriptor = frame[0], frame[1]
                dirs, names = [], []
                for found in listed(folder if descriptor is None else descriptor, count, top,
                                    skip if len(frames) == 1 else (), label=folder):
                    found = found if descriptor is None else Entry(found, os.path.join(folder, found.name))
                    try:
                        is_dir = found.is_dir()
                    except OSError:
                        is_dir = False
                    (dirs if is_dir else names).append(found)
                held = leave if len(frames) == 1 else ()
                frame[2] = iter([entry for entry in dirs if not entry.is_symlink() and entry.name not in held])
                yield folder, descriptor, dirs, names
            entry = next(frame[2], None)
            if entry is None:
                frames.pop()
                if frame[1] is not None:
                    os.close(frame[1])
                continue
            frames.append([entry.path, descended(frame[1], entry) if FD_WALK else None, None])
    finally:
        for frame in frames:
            if frame[1] is not None:
                os.close(frame[1])


def walked(top, skip=()):
    """Yield (folder, folder entries, other entries) top-down as os.walk does, never into a link, capped by listed."""
    for folder, _, dirs, names in walk_pinned(top, skip):
        yield folder, dirs, names


def pack_findings(folder):
    """Return the findings for each project check pack under checks/ and the set of pack names."""
    findings, names = [], set()
    pack_dir = os.path.join(folder, "checks")
    for entry in pack_entries(pack_dir) if os.path.isdir(pack_dir) else []:
        name = entry.name
        if not entry.is_file(follow_symlinks=False):
            print(f"not read: checks/{shown(name)}: not a regular file", file=sys.stderr)
            what = ("symbolic links are not allowed in the project folder" if entry.is_symlink() else
                    "is a directory, not a pack file" if entry.is_dir(follow_symlinks=False) else
                    "is not a regular file (a pipe or a device), so it was not read")
            findings.append(f"checks/{shown(name)}: {what}")
            continue
        names.add(name[: -len(".md")])
    return findings, names


def screen_sections(lines):
    """Return [(token, {part name in lower case: its lines})] for each '## S..' section of design.md, in order."""
    found, part = [], None
    for line in lines:
        if re.match(r"^##\s", line):
            head = re.match(r"^##\s+(S[-_.]?\d[\w.-]*?):?(?:\s|$)", line, re.IGNORECASE)
            found.append((head.group(1), {}) if head else None)
            part = None
        elif found and found[-1] is not None:
            sub = re.match(r"^###\s+(.*\S)", line)
            if sub:
                part = sub.group(1).strip().lower()
                found[-1][1].setdefault(part, [])
            elif part:
                found[-1][1][part].append(line)
    return [each for each in found if each]


def css_problems(text):
    """Return what in style text is refused: @import, image-set, expression, a url( that is not #id or an image."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    text = re.sub(r"\\([0-9a-fA-F]{1,6})\s?", lambda each: chr(min(int(each.group(1), 16), 0x10FFFF)), text)
    flat = re.sub(r"\\(.)", r"\1", text, flags=re.DOTALL).lower()
    found = ["imports a stylesheet"] if "@import" in flat else []
    allowed = re.compile(r"url\(\s*[\"']?\s*(?:#|data:image/)")
    if any(not allowed.match(flat[each.start():]) for each in re.finditer(r"url\(", flat)):
        found.append("holds a style address that is not #id or an inline image")
    if re.search(r"image-set\(|image\(|cross-fade\(|expression\(|(?<![\w-])src\(", flat):
        found.append("holds a style function that loads an address")
    return found


class MockScan(HTMLParser):
    """Read a mock with the standard library's HTML parser and note what it must not hold."""

    def __init__(self, siblings):
        super().__init__(convert_charrefs=False)
        self.siblings, self.problems, self.style, self.in_style, self.starts = siblings, [], [], False, 0
        self.foreign = 0

    def note(self, why):
        """Record a problem once."""
        if why not in self.problems:
            self.problems.append(why)

    def address_ok(self, tag, name, value):
        """Say whether an address attribute holds only a #fragment, another mock, or (for an image) an inline image."""
        if re.fullmatch(r"#\S*", value) or value.split("#", 1)[0] in self.siblings:
            return True
        return tag in MOCK_IMAGE_TAGS and name in MOCK_IMAGE_ATTRS and re.fullmatch(
            r"data:image/[a-z0-9.+-]+[;,][^\s\"'<>]*", value, re.IGNORECASE) is not None

    def handle_starttag(self, tag, attrs):
        attrs = [(name.lower(), value or "") for name, value in attrs]
        names = dict(attrs)
        self.starts += tag != "style"
        if tag in MOCK_BARRED:
            self.note(f"holds the element <{tag}>")
        if tag == "meta" and "http-equiv" in names:
            self.note("holds <meta http-equiv>")
        target = names.get("attributename", "").strip().lower()
        if tag in ("set", "animate") and re.match(r"(?:xlink:)?href$|on", target):
            self.note(f"holds <{tag}> that changes an address or a handler")
        for name, value in attrs:
            if name.startswith("on"):
                self.note(f"holds the event-handler attribute {name}")
            if name in MOCK_ADDRESS and not self.address_ok(tag, name, value):
                self.note(f"holds the address {value[:40]!r} in {name}, which is not a #fragment, a mock in "
                          f"{DESIGN_DIR}/ or an inline image")
            if name == "style" or "url(" in value.lower():
                for why in css_problems(value):
                    self.note(why)
        if tag in ("svg", "math"):
            self.foreign += 1
        if tag == "style" and self.foreign:
            self.note("holds <style> inside <svg> or <math>, which browsers read as markup")
        self.in_style = self.in_style or tag == "style"

    def handle_endtag(self, tag):
        self.in_style = self.in_style and tag != "style"
        if tag in ("svg", "math") and self.foreign:
            self.foreign -= 1

    def handle_data(self, data):
        if self.in_style:
            self.style.append(data)
            if "<" in data:
                self.note("holds a < inside <style>, which a browser may read as markup")
        elif re.search(r"<[A-Za-z/!?]", data):
            self.note("holds markup the parser could not read")

    def handle_decl(self, decl):
        if not decl.lower().startswith("doctype"):
            self.note("holds a declaration other than the doctype")

    def handle_pi(self, data):
        self.note("holds a processing instruction")

    def unknown_decl(self, data):
        self.note("holds a declaration the parser could not read")


def mock_problems(text, siblings):
    """Return what a mock holds that is refused: a script or frame, an event handler, or an address outside the folder.

    Allowed, never listed refused: an address attribute holds only a #fragment, the file name of a mock in design/, or
    an inline image. A plain-text check with the standard library's parser, not a browser sandbox."""
    scan = MockScan(siblings)
    if any(not MOCK_COMMENT.match(text, each.start()) for each in re.finditer(r"<!--", text)):
        scan.note("holds a comment that browsers and the parser may read differently")
    try:
        scan.feed(text)
        scan.close()
    except Exception:  # the parser cannot make sense of it: refuse, never pass
        return ["cannot be read as HTML"]
    bare = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    bare = re.sub(r"<style\b.*?</style\s*>", "", bare, flags=re.DOTALL | re.IGNORECASE)
    if len(re.findall(r"<[A-Za-z]", bare)) != scan.starts or "<!--" in bare:
        scan.note("holds markup the parser could not read")
    if re.search(r"<\s*script", text, re.IGNORECASE):
        scan.note("holds the element <script>")
    for why in css_problems("\n".join(scan.style)):
        scan.note(why)
    return scan.problems


def through_link(folder, path):
    """Say whether any part of a relative path under the folder is a symbolic link."""
    parts = path.split("/")
    return any(os.path.islink(os.path.join(folder, *parts[:count])) for count in range(1, len(parts) + 1))


def mock_findings(folder, screen, mock):
    """Return the findings for one screen's Mock path: it is an .html file under design/ with nothing refused."""
    path = posixpath.normpath(mock.replace("\\", "/"))
    full = os.path.join(folder, *path.split("/"))
    parts = path.split("/")
    if not path.startswith(DESIGN_DIR + "/") or ".." in parts or not MOCK_NAME.fullmatch(parts[-1]):
        return [f"{DESIGN}: {screen} Mock '{shown(mock)}' is not an .html file under {DESIGN_DIR}/"]
    if through_link(folder, path) or not os.path.isfile(full):
        return [f"{DESIGN}: {screen} Mock '{shown(mock)}' is not a file ({DESIGN_DIR}/ holds no such regular file)"]
    inner = os.path.join(folder, DESIGN_DIR)
    siblings = {entry.name for entry in listed(inner, [0], inner)
                if MOCK_NAME.fullmatch(entry.name) and os.path.isfile(entry.path)}
    text = read_bytes(full).decode("utf-8", errors="replace")
    return [f"{shown(path)}: the mock of {screen} {why}" for why in mock_problems(text, siblings)]


def token_findings(folder):
    """Return the findings for design.tokens.json beside design.md: a link, a device or a file over the cap."""
    path = os.path.join(folder, TOKENS)
    try:
        kind = os.lstat(path).st_mode
    except OSError as error:
        if error.errno in (errno.ENOENT, errno.ENOTDIR):
            return []
        stop(f"cannot check {shown(path)}: {error.strerror}")
    if stat.S_ISLNK(kind):
        print(f"not read: {TOKENS}: a symbolic link", file=sys.stderr)
        return [f"{TOKENS}: symbolic links are not allowed in the project folder"]
    read_bytes(path, TOKEN_CAP, "a token file")  # refuses a file over the cap or one that is not regular
    return []


def design_findings(folder):
    """Return the findings for the mocks and files in design/ and design.tokens.json, or for them with no design.md."""
    path = os.path.join(folder, DESIGN)
    if not os.path.isfile(path):
        found = [f"{DESIGN_DIR}/ is there but {DESIGN} is not: write {DESIGN} or remove the folder"] \
            if os.path.lexists(os.path.join(folder, DESIGN_DIR)) else []
        return found + ([f"{TOKENS} is there but {DESIGN} is not: write {DESIGN} or remove the file"]
                        if os.path.lexists(os.path.join(folder, TOKENS)) else [])
    text = re.sub(r"<!--.*?-->", "", read_text(path), flags=re.DOTALL)
    found, named = [], set()
    for token, parts in screen_sections(text.splitlines()):
        mock = next((line.strip().lstrip("-* ").strip("` ") for line in parts.get("mock", []) if line.strip()), "")
        if mock and mock.lower() != "none":
            found += mock_findings(folder, token, mock)
            named.add(posixpath.normpath(mock.replace("\\", "/")))
    inner = os.path.join(folder, DESIGN_DIR)
    if os.path.islink(inner):
        found.append(f"{DESIGN_DIR}: symbolic links are not allowed in the project folder")
    for root, dirs, names in [] if os.path.islink(inner) or not os.path.isdir(inner) else walked(inner):
        for entry, other in [(entry, False) for entry in dirs] + [(entry, True) for entry in names]:
            rel = os.path.relpath(entry.path, folder).replace(os.sep, "/")
            if entry.is_symlink():
                print(f"not read: {shown(rel)}: a symbolic link", file=sys.stderr)
                found.append(f"{shown(rel)}: symbolic links are not allowed in the project folder")
            elif other and not entry.is_file(follow_symlinks=False):
                print(f"not read: {shown(rel)}: not a regular file", file=sys.stderr)
                found.append(f"{shown(rel)}: is not a regular file (a pipe, a socket or a device), so it was not read")
            elif other and rel not in named:
                found.append(f"{shown(rel)}: named by the Mock of no screen")
    return found + token_findings(folder)


def document_findings(folder, text):
    """Return the findings both layouts share: a Guard scan near-miss line, a link or a device in checks/."""
    return guard_scan_findings(text["preflight.md"]) + pack_findings(folder)[0]


def split_refusal(folder):
    """Return why a folder cannot be checked or approved as a project split, else None."""
    try:
        kind = loop_paths.split_kind(folder)
    except loop_paths.NotSet as error:
        return str(error)
    if kind != "project":
        return f"{loop_paths.SPLIT_FILE}: a {kind} split holds no project documents and takes no approval"
    return None


def split_documents(folder):
    """Return ({file name: text}, the names of the split documents that are missing)."""
    missing = [name for name in SPLIT_FILES if not os.path.isfile(os.path.join(folder, name))]
    return ({} if missing else {name: read_text(os.path.join(folder, name)) for name in SPLIT_FILES}), missing


def parse_feature(name, text):
    """Return a feature.md as the (name, title, {field: value}, must lines) an item of a backlog is."""
    body = "\n".join(line for line in text.splitlines() if not re.match(r"^#\s", line))
    return parse_items(f"### {name}\n{body}")[0]


def read_features(split):
    """Return [(name, folder, feature.md text)] for the features of a split folder, in name order."""
    return [(name, path, read_text(os.path.join(path, loop_paths.FEATURE_FILE)))
            for name, path in loop_paths.child_dirs(split, loop_paths.FEATURE_FILE).items()]


def check_folder(folder, settings):
    """Return (item count, findings) for a project folder; `settings` is kept for the dry run's call."""
    missing = [name for name in FILES if not os.path.isfile(os.path.join(folder, name))]
    if missing:
        return 0, [f"{name}: the file is missing" for name in missing]
    text = {name: read_text(os.path.join(folder, name)) for name in FILES}
    return len(parse_items(text["backlog.md"])), document_findings(folder, text) + design_findings(folder)


AMENDMENTS = "amendments.md"
AMEND_RULE = (f"{AMENDMENTS} holds one block per re-pin: A1 opens approval 2, A2 opens approval 3 and so on; "
              "a feature-only change is not recorded here")
AMEND_PLACEHOLDERS = ("<title>", "<what changes>", "<why>", "<the amendable features this touches, or none>",
                      "<the new features that cover it, or none>")  # what project_run.py amend writes to be filled in
AMEND_FIELDS = ("Date", "Previous approval", "What", "Why", "Features changed", "Merged work")
AMEND_BLOCK = re.compile(r"^## (A(\d+): ?[^\n]*)\n(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)


def amendment_findings(folder, features):
    """Return the findings of a split's amendments.md: none when it has no such file (an unamended split is as before).

    A block is `## A<n>: title` with the six fields project_run.py amend writes. Refused: a heading that is no block,
    numbers that are not 1..n in order, a block still holding the skeleton's placeholders, a field missing or empty, a
    Date that is no day, a Previous approval that is not a sha256, and a Features changed word that names no feature of
    the split. Whether a named feature is merged is not known here: resume --approval refuses that.
    """
    path = os.path.join(folder, AMENDMENTS)
    if not os.path.lexists(path):
        return []
    text = read_text(path)
    found = [f"{AMENDMENTS}: '## {head[:60]}' is no amendment heading; write `## A<n>: <title>`"
             for head in re.findall(r"^## (.*)$", text, re.MULTILINE) if not re.match(r"A\d+: \S", head)]
    blocks = AMEND_BLOCK.findall(text)
    if not blocks:
        return found or [f"{AMENDMENTS}: holds no `## A<n>: <title>` block; project_run.py amend writes one"]
    numbers = [int(number) for _, number, _ in blocks]
    if numbers != list(range(1, len(numbers) + 1)):
        found.append(f"{AMENDMENTS}: the blocks are numbered {', '.join(f'A{one}' for one in numbers)}, not A1 to "
                     f"A{len(blocks)} in order. {AMEND_RULE}")
    for heading, number, body in blocks:
        found += block_findings(f"{AMENDMENTS} A{number}", heading, body, features)
    return found


def block_findings(label, heading, body, features):
    """Return the findings of one amendment block: its heading line (without `## `) and the lines after it."""
    found = [f"{label}: still holds the skeleton's `{one}`: fill it in" for one in AMEND_PLACEHOLDERS
             if one in heading + "\n" + body]
    fields = {}
    for name in AMEND_FIELDS:
        value = re.search(rf"^- {name}:(.*?)(?=^- |\Z)", body, re.MULTILINE | re.DOTALL)
        fields[name] = value.group(1).strip() if value else None
        if value is None:
            found.append(f"{label}: has no `- {name}:` line")
        elif not fields[name]:
            found.append(f"{label}: `- {name}:` is empty")
    if fields["Date"] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", fields["Date"]):
        found.append(f"{label}: Date `{fields['Date'][:30]}` is not a day written YYYY-MM-DD")
    if fields["Previous approval"] and not re.fullmatch(r"[0-9a-f]{64}", fields["Previous approval"]):
        found.append(f"{label}: Previous approval is not a 64-digit sha256 (project_run.py amend writes it from "
                     "status.json; do not type it)")
    changed = fields["Features changed"] or ""
    words = [] if any(one in changed for one in AMEND_PLACEHOLDERS) else [  # a placeholder is reported as one, above
        word.lstrip("-") for word in re.split(r"[\s,;`]+", changed)]
    unknown = [word for word in dict.fromkeys(words) if word and word.lower() != "none" and word not in features]
    if unknown:
        found.append(f"{label}: Features changed names {', '.join(unknown)}, not a feature of the split "
                     f"({', '.join(sorted(features)) or 'it has none'}); write feature names separated by commas, "
                     "or none")
    return found


def check_split(folder):
    """Return (feature count, findings) for a split: what the gate and the person's browser rest on."""
    why = split_refusal(folder)
    if why:
        return 0, [why]
    text, missing = split_documents(folder)
    if missing:
        return 0, [f"{name}: the file is missing" for name in missing]
    features = loop_paths.child_dirs(folder, loop_paths.FEATURE_FILE)
    return len(features), document_findings(folder, text) + design_findings(folder) + amendment_findings(
        folder, features)


def spec_findings(folder, name):
    """Return the finding for a spec.md that is empty: the person approves it, so an empty one is not approved."""
    spec = os.path.join(folder, "spec.md")
    if os.path.isfile(spec) and not read_text(spec).strip():
        return [f"feature {name}: spec.md is empty: write the spec or remove the file"]
    return []


def check_feature(folder):
    """Return findings for one feature: its split must be a project split with its documents, and its spec not empty."""
    split = os.path.dirname(folder)
    why = split_refusal(split)
    if why:
        return [why]
    name, path = os.path.basename(folder), os.path.join(folder, loop_paths.FEATURE_FILE)
    empty = [f"feature {name}: {loop_paths.FEATURE_FILE} is empty"] if os.path.isfile(path) and not read_text(
        path).strip() else []
    return [f"split {os.path.basename(split)}: {each} is missing; a feature is read against it"
            for each in split_documents(split)[1]] + empty + spec_findings(folder, name)


def report(count, findings, folder):
    """Print the check's verdict and return its exit code."""
    if findings:
        print(f"check_backlog: FAIL ({len(findings)} finding(s), {count} item(s) in backlog.md)")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print(f"check_backlog: ok ({count} item(s), the safety checks pass; the reviewers read the rest) in {folder}")
    return 0


LEGACY = re.compile(r"^legacy:[ \t]*yes[ \t]*$", re.MULTILINE | re.IGNORECASE)


def legacy_refusal(scope, folder):
    """Return why a migrated layout-1 split (split.md says 'legacy: yes') is not approved or verified, or None."""
    split = folder if scope == "split" else os.path.dirname(folder) if scope == "feature" else None
    if split and LEGACY.search(read_text(os.path.join(split, loop_paths.SPLIT_FILE))):
        return (f"{split} is a project finished in layout 1 and migrated as it was (split.md says 'legacy: yes'); "
                "it is a record, never approved again and never run again")
    return None


def scope_of(path):
    """Return ('split'|'feature'|'legacy', folder): split.md or feature.md decides; else a layout-1 folder."""
    full = os.path.abspath(path)
    if os.path.isfile(os.path.join(full, loop_paths.SPLIT_FILE)):
        return "split", full
    if os.path.isfile(os.path.join(full, loop_paths.FEATURE_FILE)) \
            and os.path.isfile(os.path.join(os.path.dirname(full), loop_paths.SPLIT_FILE)):
        return "feature", full
    return "legacy", folder_of(path)


def report_layout2(count, findings, path, scope):
    """Print the verdict of a split or feature check and return its exit code."""
    if findings:
        print(f"check_backlog: FAIL ({len(findings)} finding(s), {count} feature(s) in the split)" if scope == "split"
              else f"check_backlog: FAIL ({len(findings)} finding(s) in the feature)")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print(f"check_backlog: ok ({count} feature(s), the safety checks pass; the reviewers read the rest) in {path}"
          if scope == "split" else f"check_backlog: ok (feature {os.path.basename(path)}) in {path}")
    return 0


def run_check(path):
    """Check the folder (a split, a feature, or a layout-1 project folder) and return (exit code, folder)."""
    scope, folder = scope_of(path)
    if scope != "legacy":
        count, findings = check_split(folder) if scope == "split" else (0, check_feature(folder))
        return report_layout2(count, findings, path, scope), folder
    if not os.path.isdir(folder):
        stop(f"{path} is not a folder")
    count, findings = check_folder(folder, os.path.join(os.path.dirname(os.path.abspath(folder)), SETTINGS))
    return report(count, findings, path), folder


def agent_signal():
    """Return the first marker of an agent's shell, as Chock reads it, or None in a person's own terminal."""
    env = os.environ
    if env.get("CHOCK_AGENT_COMMIT", "").strip().lower() not in NOT_AN_AGENT:
        return "CHOCK_AGENT_COMMIT"
    if env.get("CLAUDECODE") == "1":
        return "CLAUDECODE=1"
    if env.get("AI_AGENT", "").strip():
        return "AI_AGENT"
    return None


GUARD_LABEL = re.compile(  # the whole line: a list marker, the label, a separator or none, one value word, nothing else
    r"^[ \t]*[-*+>#]*[ \t]*guard[\s_-]*scan(?:[\s_-]*required)?[ \t]*[:=]?[ \t]*"
    r"(?:[\[`]*(?:report|enforce|off|yes|no)[\]`]*|\[(?:report \| enforce \| off|yes \| no)\])[ \t]*$", re.IGNORECASE)
GUARD_EXACT = re.compile(r"^[ \t]*-[ \t]*Guard scan(?: required)?:")


def guard_scan_findings(preflight):
    """Return a finding for each line that is only a guard scan label and one value but not in the accepted form.

    The driver reads only '- Guard scan: ...' and '- Guard scan required: ...', so a near miss would silently leave the
    scan on its default. A line with any other words is prose and passes.
    """
    return [f"preflight.md: '{line.strip()[:80]}' looks like a Guard scan line but is not written as "
            "'- Guard scan: report | enforce | off' or '- Guard scan required: yes | no'"
            for line in preflight.splitlines() if GUARD_LABEL.match(line) and not GUARD_EXACT.match(line)]


def settings_lines(preflight):
    """Return ([(label, value)] the approved preflight.md sets, findings), read as check reads them."""
    budget = re.search(r"^\s*-\s*Budget:\s*(.*)$", preflight, re.MULTILINE)
    found = {"Project budget": budget.group(1).split("<!--")[0].strip() if budget else None}
    for label in ("Project branch", "Item merges", "Time limit per item", "Stop after", "Rule tests"):
        value = preflight_value(preflight, label)
        value = value.split("<!--")[0].strip() if value else value
        found[label] = f"`{value}`" if label == "Rule tests" and value and value.lower() != "none" else value
    runs = budget_runs(found["Project budget"] or "")
    lines, problems = [], []
    for label in ("Project branch", "Item merges", "Time limit per item", "Budget", "Stop after", "Rule tests"):
        if any(f"{label}:" in line and UNSAFE.search(line.rstrip("\r")) for line in preflight.split("\n")):
            problems.append(f"preflight.md: {label} holds a control character; it cannot go in the settings file")
    if problems:
        return lines, problems
    for label in ("Project branch", "Item merges", "Time limit per item", "Project budget", "Stop after", "Rule tests"):
        value = found[label]
        if value:
            lines.append((label, value))
        if label == "Project budget" and runs:
            cap = budget_count(found["Project budget"], "tokens")
            typed = budget_tokens(found["Project budget"], "tokens")[0]
            cap = "none" if cap in (None, "absent") else format(decimal.Decimal(typed[0]), "f").split(".")[0]
            lines.append(("Budget per run", f"[{runs}] agent runs \u00b7 [{cap}] tokens"))
    return lines, problems


def settings_text(settings, lines):
    """Return the settings file's text with each line set, replacing a line with the same label or appending."""
    text = read_text(settings) if os.path.isfile(settings) else "# engineering-loop.md: settings\n"
    for label, value in lines:
        line = f"- {label}: {value}"
        pattern = re.compile(rf"^-\s*{re.escape(label)}:.*$", re.MULTILINE)
        text = pattern.sub(lambda _: line, text, count=1) if pattern.search(text) \
            else text.rstrip("\n") + "\n" + line + "\n"
    return text


def write_record(target, record):
    """Write an approval record: the file is made first, then replaced whole."""
    if not os.path.exists(target):
        open(target, "a", encoding="utf-8").close()
    write_atomic(target, json.dumps(record, indent=2) + "\n")


def stamp():
    """Return the time an approval is written, to the second, with its offset."""
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def open_amendment(folder):
    """Say whether the split's status.json (in the split folder, where project_run reads it) holds an open amendment."""
    try:
        with open(os.path.join(folder, "status.json"), encoding="utf-8") as handle:
            return isinstance(json.load(handle).get("amending"), dict)
    except (OSError, ValueError, AttributeError):
        return False


def approve_split(path, who, names):
    """Approve a split's documents and the features named: nothing is written unless every one of them passes."""
    folder = scope_of(path)[1]
    features = loop_paths.child_dirs(folder, loop_paths.FEATURE_FILE)
    unknown = [name for name in names if name not in features]
    if unknown:
        print(f"REFUSED: --features names {', '.join(unknown)}, which is not a feature of {os.path.basename(folder)}; "
              "nothing was approved")
        return 1
    code, _ = run_check(path)
    if code or refused_approval(approve_refusals("split", folder, set(names))):
        return code or 1
    if not who.strip():
        print("REFUSED: --by needs the name of the person approving")
        return 1
    files, links = tracked_files(folder)
    seen = {name: feature_files(features[name]) for name in names}
    links += [f"{name}/{link}" for name in names for link in seen[name][1]]
    if links:
        print("REFUSED: " + "; ".join(link_findings(links)))
        return 1
    lines, problems = settings_lines(read_text(os.path.join(folder, "preflight.md")))
    if problems:
        print("REFUSED: " + "; ".join(problems))
        return 1
    settings = os.path.join(folder, SETTINGS)
    text = settings_text(settings, lines)
    brief = read_text(os.path.join(folder, "brief.md"))
    phase = re.search(r"^-\s.*?\bPhase:\s*(.+?)\s*$", brief, re.MULTILINE)
    staged = os.path.join(folder, ".approval.json.new")
    try:  # the features first and the split last: a failure leaves no split approval covering unwritten features
        record = {"approved_by": who.strip(), "approved_at": stamp(),
                  "phase": phase.group(1).strip().strip('"') if phase else "single", "files": files}
        write_record(staged, record)
        shown_hash = approval_chain.content_of(json.dumps(record, indent=2) + "\n")[:12]  # the text just written
        content = loop_paths.approved_content(staged)
        for name in names:
            write_record(os.path.join(features[name], APPROVAL), {
                "feature": name, "files": seen[name][0], "split_content": content, "by": who.strip(), "at": stamp()})
            print(f"approved: feature {name}: {APPROVAL} written ({len(seen[name][0])} file(s) hashed)")
        os.replace(staged, os.path.join(folder, APPROVAL))
    except BaseException:
        if os.path.exists(staged):
            os.remove(staged)
        raise
    print(f"approved: {APPROVAL} written in {folder} ({len(files)} file(s) hashed)")
    print(f"approved content: {shown_hash}")
    if open_amendment(folder):
        print(f"next: project_run.py resume --approval {shown_hash} --split {os.path.basename(folder)} "
              "--repo <production repo>")
    if not names:
        print("features approved: none (approve each with: check_backlog.py approve <split>/<feature> --by <name>)")
    write_atomic(settings, text)
    print(f"settings: {len(lines)} line(s) written in {settings}, nothing committed")
    for label, value in lines:
        print(f"- {label}: {value}")
    return 0


def approve_feature(path, who):
    """Approve one feature of a split whose documents are approved and unchanged since."""
    code, folder = run_check(path)
    split, name = os.path.dirname(folder), os.path.basename(folder)
    if code or refused_approval(approve_refusals("split", split)):
        return code or 1
    try:
        found = approval_findings(split)
    except ValueError as error:
        found = [str(error)]
    if found:
        print(f"REFUSED: the split {os.path.basename(split)} is not approved as it stands ({'; '.join(found)}); "
              "approve the split first")
        return 1
    if not who.strip():
        print("REFUSED: --by needs the name of the person approving")
        return 1
    files, links = feature_files(folder)
    if links:
        print("REFUSED: " + "; ".join(link_findings(links)))
        return 1
    write_record(os.path.join(folder, APPROVAL), {
        "feature": name, "files": files, "split_content": loop_paths.approved_content(os.path.join(split, APPROVAL)),
        "by": who.strip(), "at": stamp()})
    print(f"approved: feature {name}: {APPROVAL} written in {folder} ({len(files)} file(s) hashed)")
    return 0


def approve(path, who, words=None, names=None):
    """Run the check, then write approval.json with the hash of each file; return the exit code.

    In an agent's shell it runs only on the grant the person gave at the app's permission prompt for this command
    line (words, as typed after the script; person_step).
    """
    refused = legacy_refusal(*scope_of(path))
    if refused:
        print(f"REFUSED: {refused}")
        return 1
    signal = agent_signal()
    if signal:
        line = ["approve", path, "--by", who] + (["--features", ",".join(names)] if names else [])
        why = person_step.use_grant("check_backlog.py", words or line)
        if why:
            print(f"REFUSED: {person_step.refusal('approve', signal, why)}. The folder is yours to approve.")
            return 1
    scope = scope_of(path)[0]
    if scope == "split":
        return approve_split(path, who, list(dict.fromkeys(names or [])))
    if names is not None:
        print("REFUSED: --features goes with a split: it names the features approved in the same step")
        return 1
    if scope == "feature":
        return approve_feature(path, who)
    code, folder = run_check(path)
    if code or refused_approval(approve_refusals("project", folder)):
        return code or 1
    if not who.strip():
        print("REFUSED: --by needs the name of the person approving")
        return 1
    files, links = tracked_files(folder)
    if links:
        print("REFUSED: " + "; ".join(link_findings(links)))
        return 1
    lines, problems = settings_lines(read_text(os.path.join(folder, "preflight.md")))
    if problems:
        print("REFUSED: " + "; ".join(problems))
        return 1
    settings = os.path.join(os.path.dirname(os.path.abspath(folder)), SETTINGS)
    text = settings_text(settings, lines)
    brief = read_text(os.path.join(folder, "brief.md"))
    phase = re.search(r"^-\s.*?\bPhase:\s*(.+?)\s*$", brief, re.MULTILINE)
    record = {"approved_by": who.strip(), "approved_at": datetime.datetime.now().astimezone().isoformat(
        timespec="seconds"), "phase": phase.group(1).strip().strip('"') if phase else "single",
        "files": files}
    target, content = os.path.join(folder, APPROVAL), json.dumps(record, indent=2) + "\n"
    if len(content.encode("utf-8")) > MAX_BYTES:  # verify-approval reads the record whole: never write one it refuses
        stop(f"cannot approve {shown(folder)}: the approval record would be over {MAX_BYTES // 2 ** 20} MB "
             f"({len(files)} files), more than verify-approval reads; {MOVE_OUT}")
    if not os.path.exists(target):
        open(target, "a", encoding="utf-8").close()
    write_atomic(target, content)
    print(f"approved: {APPROVAL} written in {folder} ({len(record['files'])} file(s) hashed)")
    write_atomic(settings, text)
    print(f"settings: {len(lines)} line(s) written in {settings}, nothing committed")
    for label, value in lines:
        print(f"- {label}: {value}")
    return 0


def preflight_field(text, name):
    """Return a preflight line's (or dotted segment's) value without a comment, as project_run.py reads it."""
    found = re.search(rf"(?:^\s*-\s*|\u00b7\s*){re.escape(name)}:\s*([^\u00b7\n]*)", text, re.MULTILINE)
    return found.group(1).split("<!--")[0].strip() if found else None


def budget_minus(value, unit):
    """Return the text of a minus sign written on a number that sits before the unit (-5, - [5], -[5]), else ''.

    Scans back from each unit word, so a long run of spaces or digits costs one pass, not one per start.
    """
    for hit in re.finditer(unit, value or "", re.IGNORECASE):
        end = hit.start()
        while end and value[end - 1].isspace():
            end -= 1
        closed = end and value[end - 1] == "]"
        end -= bool(closed)
        while end and value[end - 1].isspace():
            end -= 1
        start = end
        while start and (value[start - 1].isdecimal() or value[start - 1] == "."):
            start -= 1
        if not re.fullmatch(r"\d+(?:\.\d+)?", value[start:end]):
            continue
        while start and value[start - 1].isspace():
            start -= 1
        if start and value[start - 1] == "[":
            start -= 1
            while start and value[start - 1].isspace():
                start -= 1
        if start and value[start - 1] == "-":
            return value[start - 1:hit.end()]
    return ""


def budget_named(value, unit, none_ok=True):
    """Return ': <the token budget_count refused>' for a unit on a Budget line, so no refusal is left unnamed."""
    note = budget_note(value, unit)
    if note:
        return note
    minus = budget_minus(value, unit)
    if minus:
        return f": `{minus}` is negative"
    if not none_ok and budget_count(value, unit) is None:
        return f": `none` is not allowed before `{unit}` here; write a number"
    hit = re.search(unit, value, re.IGNORECASE)
    if not hit:
        return f": no number in front of `{unit}`"
    words = value[:hit.start()].split()[-1:]  # the word before the unit, found without a backtracking pattern
    shown = f"{words[0]} {hit.group(0)}" if words else hit.group(0)
    if budget_count(value, unit) not in (None, "absent"):
        return f": `{shown}` is not a positive number" + ("" if unit in ("hours", "usd") else " that is whole")
    return f": `{shown}` has no plain number"


def budget_problems(budget):
    """Return what is wrong with a Budget line's value: the one verdict project_run.py shares with the approval."""
    found = []
    for unit, none_ok in (("sessions", False), ("tokens", True), ("hours", True)):
        number = budget_count(budget, unit)
        minus = budget_minus(budget, unit)
        if (number is None and not none_ok) or budget_bad(number, unit != "hours") or minus:
            found.append(f"preflight.md: Budget has no positive number of {unit}{' or none' if none_ok else ''}"
                         + budget_named(budget, unit, none_ok))
    if budget_runs(budget) is None:
        found.append("preflight.md: Budget has no positive whole number of agent runs per item"
                     + budget_named(budget, "agent runs"))
    if re.search(r"usd", budget, re.IGNORECASE):
        number = budget_count(budget, "usd")
        minus = budget_minus(budget, "usd")
        if budget_bad(number) or minus:
            found.append("preflight.md: Budget has a usd cap that is not a positive number or none"
                         + budget_named(budget, "usd"))
    return found


def budget_findings(text):
    """Return the findings for the Budget line's sessions, tokens, hours and the per-item time limit."""
    found = []
    line = re.search(r"^\s*-\s*Budget:\s*(.*)$", text, re.MULTILINE)
    budget = line.group(1).split("<!--")[0].strip() if line else None
    if budget is not None:
        found += budget_problems(budget)
    line = re.search(r"^\s*-\s*Per session:\s*(.*)$", text, re.MULTILINE)
    session = line.group(1).split("<!--")[0].strip() if line else None
    for unit in (("turns", "usd") if session is not None else ()):
        number = budget_count(session, unit)
        if re.search(r"-\s*\d", session) or budget_bad(number, unit == "turns"):
            found.append(f"preflight.md: Per session has no positive {'whole ' if unit == 'turns' else ''}number of "
                         f"{unit} or none" + budget_note(session, unit))
    limit = preflight_field(text, "Time limit per item")
    if limit is not None and item_hours(limit) is None:
        found.append("preflight.md: Time limit per item has no positive number of hours")
    return found


def command_findings(text):
    """Return one finding per entry on the 'Commands allowed without a prompt' line that is not a plain prefix."""
    found = re.search(r"Commands allowed without a prompt:\s*(.*)$", text, re.MULTILINE)
    value = found.group(1).split("<!--")[0] if found else ""
    entries = re.findall(r"`([^`]+)`", value) or [part.strip(" []") for part in value.split(",")]
    result = []
    for entry in (name for name in entries if name and name.lower() not in ("none", "list")):
        word = entry.split(" ")[0]
        if not COMMAND_PREFIX.match(entry) or word.startswith("-") or word.lower() in TOOL_NAMES \
                or word.startswith("mcp__"):
            result.append(f"preflight.md: '{entry}' is not a plain command prefix ({COMMAND_FORMAT})")
        elif prefix_problem(entry):
            result.append(f"preflight.md: '{entry}' is too broad: {prefix_problem(entry)}; name the subcommand, "
                          "such as 'git status' or 'python3 -m unittest'")
    return result


def goals_of(brief):
    """Return the goal IDs of the brief's Goals table in order."""
    return [cells[0] for cells in table_rows(section(brief, "Goals")) if re.fullmatch(ID_FORMS["G"], cells[0])]


def coverage_findings(folder, approving=None):
    """Return a finding for each goal no feature of the split names: among all, and among those being approved.

    `approving` is empty or None for the first set only; else the names of the features approved in this step,
    counted with the ones already approved, so a goal covered only by a draft cannot be approved around.
    """
    goals = goals_of(read_text(os.path.join(folder, "brief.md")))
    features = {name: parse_feature(name, body)[2] for name, _, body in read_features(folder)}
    if not features:
        return []
    def named(names):
        """Return the goals the features of these names list."""
        return {ref for name in names for ref in re.findall(r"G\d+", features[name].get("Goals", ""))}

    found = [f"brief.md: goal {goal} is named by no feature" for goal in goals if goal not in named(features)]
    if approving:
        folders = loop_paths.child_dirs(folder, loop_paths.FEATURE_FILE)
        counted = [name for name in features if name in approving or approved_feature(folders[name])]
        if counted:
            found += [f"brief.md: goal {goal} is named by no feature"
                      for goal in goals if goal not in named(counted) and goal in named(features)]
    return found


def approved_feature(folder):
    """Say whether a feature folder holds an approval that matches it and its split's approved documents.

    A feature merged under an earlier approval of an amended run is judged against the approval chain.
    """
    allowed = approval_chain.allowed_for(folder)
    try:
        found = feature_approval_findings(folder, allowed)
        return not [one for one in found if not (allowed is not None and approval_chain.own_spec(folder)
                                                 and one == "spec.md was added after approval")]
    except (ValueError, OSError):
        return False


def approve_refusals(scope, folder, approving=None):
    """Return what approve refuses on top of `check`: the limits, the commands, the names and the coverage.

    A person's approval rests on these (money, time, what a session may run, which goals have a feature), so they
    stay code here though `check` leaves the format to the reviewers.
    """
    text = read_text(os.path.join(folder, "preflight.md"))
    found = [f"{name}: the file is empty: write it before it is approved" for name in (SPLIT_FILES if scope == "split"
             else FILES) if not read_text(os.path.join(folder, name)).strip()]
    found += [f"preflight.md: the line '{label}:' is missing" for label in ("Budget", "Time limit per item")
              if preflight_value(text, label) is None]
    found += budget_findings(text) + command_findings(text)
    merges = preflight_value(text, "Item merges")
    if merges is not None and merges not in ITEM_MERGES:
        found.append(f"preflight.md: Item merges '{merges}' is not pr-only or auto")
    if not goals_of(read_text(os.path.join(folder, "brief.md"))):
        found.append("brief.md: no goal rows (G1, G2, ...) under '## Goals'")
    if scope == "split":
        found += [f"feature {name}: the name is not one the layout accepts (3 to 48 lowercase letters, digits and "
                  "single hyphens, not reserved)" for name in loop_paths.child_dirs(folder, loop_paths.FEATURE_FILE)
                  if not loop_paths.FEATURE_NAME.match(name) or loop_paths.reserved_name(name)]
        found += coverage_findings(folder, approving)
        for name in sorted(approving or ()):
            found += check_feature(os.path.join(folder, name))
    else:
        goals = goals_of(read_text(os.path.join(folder, "brief.md")))
        named = {ref for _, _, fields, _ in parse_items(read_text(os.path.join(folder, "backlog.md")))
                 for ref in re.findall(r"G\d+", fields.get("Goals", ""))}
        found += [f"brief.md: goal {goal} is named by no item" for goal in goals if goal not in named]
    return found


def refused_approval(findings):
    """Print the refusal for approve's findings and return 1, or return 0 when there are none."""
    if findings:
        print("REFUSED: " + "; ".join(findings))
    return 1 if findings else 0


def approval_findings(folder):
    """Return the findings from comparing a project folder with its approval.json; raise ValueError if unreadable."""
    target = os.path.join(folder, APPROVAL)
    if not os.path.isfile(target):
        return [f"{APPROVAL} is missing: the folder has not been approved"]
    try:
        approved = json.loads(read_text(target))["files"]
        if not isinstance(approved, dict):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        raise ValueError(f"{target} is not an approval record (no 'files' hashes)") from None
    now, links = tracked_files(folder)
    findings = link_findings(links)
    findings += [f"{shown(name)} was approved and is now missing" for name in approved if name not in now]
    findings += [f"{shown(name)} was changed after approval" for name in approved
                 if name in now and now[name] != approved[name]]
    findings += [f"{shown(name)} was added after approval" for name in now if name not in approved]
    return findings


def feature_approval_findings(folder, allowed=None):
    """Return the findings from comparing a feature with its approval.json; raise ValueError if it is unreadable.

    With `allowed` (a set of split contents: the approvals of a run that was amended), a feature approved with any of
    them stands, and one approved with another is not in the approval chain. None: the split as approved now.
    """
    target = os.path.join(folder, APPROVAL)
    split = os.path.dirname(folder)
    if not os.path.isfile(target):
        return [f"{APPROVAL} is missing: the feature has not been approved"]
    try:
        record = json.loads(read_text(target))
        approved, content = record["files"], record["split_content"]
        if not isinstance(approved, dict) or not isinstance(content, str):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        raise ValueError(f"{target} is not a feature approval record (no 'files' hashes and 'split_content')") from None
    now, links = feature_files(folder)
    findings = link_findings(links)
    if record.get("feature") != os.path.basename(folder):
        findings.append(f"the approval is of feature {record.get('feature')!r}, not {os.path.basename(folder)!r}: a "
                        "copied folder is not approved")
    findings += [f"{name} was approved and is now missing" for name in approved if name not in now]
    findings += [f"{name} was changed after approval" for name in approved
                 if name in now and now[name] != approved[name]]
    findings += [f"{name} was added after approval" for name in now if name not in approved]
    try:
        current = loop_paths.approved_content(os.path.join(split, APPROVAL))
    except loop_paths.NotSet as error:
        raise ValueError(str(error)) from None
    if current is None:
        findings.append(f"the split {os.path.basename(split)} has no approval.json: it is not approved")
    elif allowed is not None:
        if content not in allowed:
            findings.append(f"the split {os.path.basename(split)}'s approval chain does not hold the documents this "
                            "feature was approved with")
    elif current != content:
        findings.append(f"the split {os.path.basename(split)}'s documents are not the ones this feature was approved "
                        "with; check_backlog.py verify-approval on the split names what changed since its approval, "
                        "and the feature needs approval again")
    return findings


def verify(path):
    """Compare the folder with approval.json; return 0 when nothing changed, 1 when something did."""
    scope, folder = scope_of(path)
    refused = legacy_refusal(scope, folder)
    if refused:
        print(f"REFUSED: {refused}")
        return 1
    try:
        if scope == "feature":
            findings = feature_approval_findings(folder)
            count = len(feature_files(folder)[0]) if not findings else 0
        else:
            findings = approval_findings(folder)
            count = len(tracked_files(folder)[0]) if not findings else 0
    except (ValueError, OSError) as error:  # a file that cannot be read is "could not check" (2), not "changed" (1)
        stop(str(error))
    if findings:
        print(f"verify-approval: FAIL ({len(findings)} finding(s))")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print(f"verify-approval: ok ({count} file(s) match {APPROVAL})")
    return 0


def main(argv=None):
    """Run a command; exit 0 when it passes, 1 when it fails or refuses, 2 when it cannot check."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="refuse a project folder with any fault").add_argument(
        "project", help="the project folder in the specs repo (or its project/ folder)")
    approving = commands.add_parser("approve", allow_abbrev=False,
                                    help="check, then write approval.json (a person, in their own terminal)")
    approving.add_argument("project", help="the project folder in the specs repo (or its project/ folder)")
    approving.add_argument("--by", required=True, help="the name of the person approving")
    approving.add_argument("--features", help="with a split: the features approved in the same step, a,b,c (a feature "
                                              "not named is not approved)")
    commands.add_parser("verify-approval", help="refuse a folder edited after approval").add_argument(
        "project", help="the project folder in the specs repo (or its project/ folder)")
    args = parser.parse_args(argv)
    if args.command == "check":
        return run_check(args.project)[0]
    if args.command == "approve":
        names = None if args.features is None else [name.strip() for name in args.features.split(",")]
        if names is not None and not all(names):
            print("REFUSED: --features names a feature as a,b,c; an empty name is not one")
            return 1
        return approve(args.project, args.by, list(sys.argv[1:] if argv is None else argv), names)
    return verify(args.project)


if __name__ == "__main__":
    sys.exit(main())
