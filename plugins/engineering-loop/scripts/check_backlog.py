"""Check a project folder (brief, rules, decisions, backlog), approve it with file hashes, verify the approval."""
import argparse
import datetime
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

import backlog_design
import backlog_runs_on
import loop_paths
import person_step
from loop_md import MAX_BYTES, console_replace, read_text, section, stop, table_rows, write_atomic

HERE = os.path.dirname(os.path.abspath(__file__))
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


class Anything:
    """A set that holds every name: a split with no feature yet has no source for a rule's test to be refused for."""

    def __contains__(self, _):
        return True


EVERY_NAME = Anything()
AREAS = ("api", "ui", "data", "security", "infra", "dependencies", "ai", "docs")
PACK_CAP = 800  # the largest real pack folder (skills/rules/checks, 8 entries) times 100
WALK_CAP = 10_000  # entries in one walk, run files not counted; 2,000 seen in review, and the record stays readable
HASH_CAP = 2 ** 30  # bytes hashed in one walk: 1 GiB, read in pieces (a 20 MB video seen in review)
MOCK_CAP = 8 * 2 ** 20  # a mock is parsed whole: 8 MB of tags parse in about 3 s (a 3 MB mock seen in review)
TOKENS = "design.tokens.json"  # optional, beside design.md: a DTCG file the loop checks for shape only
TOKEN_CAP = 2 * 2 ** 20  # a token file is parsed whole: the largest real design systems are a few hundred KB
TOKEN_SHOWN = 20  # findings printed for one token file; the rest are counted
ALIAS = re.compile(r"\{[^{}]+\}")  # a whole string of this form is a token alias: {group.token}
MOVE_OUT = "the project folder holds plan text, so move large or generated files (images, videos, exports) out of it"
FD_WALK = all(hasattr(os, name) for name in ("O_DIRECTORY", "O_NOFOLLOW")) and os.scandir in os.supports_fd \
    and os.open in os.supports_dir_fd  # folders can be opened and listed by descriptor (not on Windows)
UNSAFE = re.compile("[\x00-\x1f\x7f\x85\u2028\u2029]")
PACK_SECTIONS = ("Plan", "Tests", "Code", "Review", "Verify")
SECTIONS = {
    "brief.md": ("Goal", "Users", "Goals", "Not doing", "Milestones"),
    "rules.md": ("Sensitive paths", "Paths the loop must not change"),
    "decisions.md": ("Stack", "Allowed dependencies"),
}
PREFLIGHT_LABELS = ("Production repo", "Project branch", "Unit tests", "CI", "Budget", "Time limit per item")
FIELDS = ("Milestone", "After", "Kind", "Goal", "Must", "Not doing", "Goals", "Rules", "Decisions", "Areas",
          "Human checks", "Size", "Screens")
REQUIRED = FIELDS[1:-1]
DESIGN = "design.md"
DESIGN_DIR = "design"
DESIGN_SECTIONS = ("Screens", "Flows", "Visual language", "Components")
SCREEN_PARTS = ("Purpose", "Layout", "Controls", "States", "Wording", "Mock")
MOCK_BARRED = ("script", "iframe", "object", "embed", "base", "link", "frame", "frameset", "applet", "portal",
               "fencedframe")
MOCK_ADDRESS = ("href", "src", "action", "formaction", "data", "poster", "srcset", "ping", "background", "cite",
                "xlink:href", "longdesc", "manifest", "codebase", "usemap", "lowsrc", "dynsrc", "profile", "icon",
                "archive", "classid", "code", "srcdoc")
MOCK_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\.html")
MOCK_COMMENT = re.compile(r"<!--(?:[^<>!-]|-(?!-))*-->")
MOCK_IMAGE_TAGS = ("img", "source", "input", "image")
MOCK_IMAGE_ATTRS = ("src", "srcset", "href", "xlink:href")
KINDS = ("skeleton", "feature")
ENFORCEMENTS = ("test", "guardrail", "sensitive path", "check pack", "gate")
ID_FORMS = {"G": r"G\d+", "P": r"P\d+", "D": r"D\d+", "W": r"W\d{3}", "H": r"H\d+", "S": r"S\d+"}
DEFAULT_LIMIT = 6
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


def preflight_field(text, name):
    """Return a preflight line's (or dotted segment's) value without a comment, as project_run.py reads it."""
    found = re.search(rf"(?:^\s*-\s*|\u00b7\s*){re.escape(name)}:\s*([^\u00b7\n]*)", text, re.MULTILINE)
    return found.group(1).split("<!--")[0].strip() if found else None


def item_hours(value):
    """Return the hours a whole 'Time limit per item' value states ('[n] hours'), else None; both readers use it.

    The value must be that and nothing more, so a sign, a second number or a word around it is refused, never read
    past; the number must be finite and above zero.
    """
    whole = (value or "").split("<!--")[0].strip()
    found = re.fullmatch(r"\[?\s*(\d+(?:\.\d+)?)\s*\]?\s*hours?", whole, re.IGNORECASE)
    hours = float(found.group(1)) if found else None
    return hours if hours is not None and math.isfinite(hours) and hours > 0 else None


def budget_count(value, unit):
    """Return the number before a unit in a budget line, None for 'none', 'absent' when there is no such number."""
    found = re.search(rf"\[?\s*(\d+(?:\.\d+)?|none)\s*\]?\s*{unit}", value or "", re.IGNORECASE)
    if not found:
        return "absent"
    return None if found.group(1).lower() == "none" else float(found.group(1))


def budget_runs(budget):
    """Return the whole, positive number of agent runs per item a Budget line names, None when it names none."""
    found = re.search(r"(?<![\d.\-])\[?\s*(\d+)\s*\]?\s*agent runs", budget, re.IGNORECASE)
    return int(found.group(1)) if found and int(found.group(1)) > 0 else None


def budget_findings(text):
    """Return the findings for the Budget line's sessions, tokens, hours and the per-item time limit."""
    found = []
    line = re.search(r"^\s*-\s*Budget:\s*(.*)$", text, re.MULTILINE)
    budget = line.group(1).split("<!--")[0].strip() if line else None
    if budget is not None:
        for unit, none_ok in (("sessions", False), ("tokens", True), ("hours", True)):
            number = budget_count(budget, unit)
            wrong = unit != "hours" and number not in (None, "absent") and number != int(number)
            minus = re.search(rf"-\s*\d+(?:\.\d+)?\s*\]?\s*{unit}", budget, re.IGNORECASE)
            if number == "absent" or (number is None and not none_ok) or (number is not None and number <= 0) \
                    or wrong or minus:
                found.append(f"preflight.md: Budget has no positive number of {unit}{' or none' if none_ok else ''}")
        runs = budget_runs(budget)
        if runs is None:
            found.append("preflight.md: Budget has no positive whole number of agent runs per item")
    if budget is not None and re.search(r"usd", budget, re.IGNORECASE):
        number = budget_count(budget, "usd")
        if number == "absent" or re.search(r"-\s*\d+(?:\.\d+)?\s*\]?\s*usd", budget, re.IGNORECASE) or (
                number is not None and (not math.isfinite(number) or number <= 0)):
            found.append("preflight.md: Budget has a usd cap that is not a positive number or none")
    line = re.search(r"^\s*-\s*Per session:\s*(.*)$", text, re.MULTILINE)
    session = line.group(1).split("<!--")[0].strip() if line else None
    for unit in (("turns", "usd") if session is not None else ()):
        number = budget_count(session, unit)
        bad = number == "absent" or (number is not None and (
            not math.isfinite(number) or number <= 0 or (unit == "turns" and number != int(number))))
        if re.search(r"-\s*\d", session) or bad:
            found.append(f"preflight.md: Per session has no positive {'whole ' if unit == 'turns' else ''}number of "
                         f"{unit} or none")
    limit = preflight_field(text, "Time limit per item")
    if limit is not None and item_hours(limit) is None:
        found.append("preflight.md: Time limit per item has no positive number of hours")
    return found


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


def branch_findings(text):
    """Return a finding when the Project branch is not one every item session accepts as --base (loop_paths')."""
    branch = (preflight_value(text, "Project branch") or "").strip("[]` ")
    if branch and not loop_paths.PROJECT_BRANCH.match(branch):
        return [f"preflight.md: Project branch '{branch}' is not accepted by the loop: write project/ then lowercase "
                "letters and digits, with single hyphens between words (project/my-app)"]
    return []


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


def ids_in(rows, letter):
    """Return (well-formed IDs in order, malformed first cells) among table rows whose first cell looks like an ID."""
    form, loose = re.compile(ID_FORMS[letter]), re.compile(rf"^{letter}[-_.\s]?\d[\w.-]*$", re.IGNORECASE)
    good = [cells[0] for cells in rows if form.fullmatch(cells[0])]
    bad = [cells[0] for cells in rows if loose.match(cells[0]) and not form.fullmatch(cells[0])]
    return good, bad


def id_findings(name, letter, rows):
    """Return the findings for malformed and repeated IDs of one letter, and the set of the good ones."""
    good, bad = ids_in(rows, letter)
    findings = [f"{name}: '{token}' is not a {letter} ID; an ID is {ID_FORMS[letter].replace(chr(92), '')} "
                f"({letter}1 style, no other characters)" for token in bad]
    findings += [f"{name}: {token} is used more than once" for token in dict.fromkeys(good) if good.count(token) > 1]
    return findings, set(good)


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


def size_match(settings_path):
    """Return (most Must lines, most tasks) from a settings file's 'Item size limit' line, None when it has none."""
    if os.path.isfile(settings_path):
        found = re.search(r"^-\s*Item size limit:\s*\[?(\d+)\]?[^\d\n]*\[?(\d+)\]?", read_text(settings_path),
                          re.MULTILINE)
        if found:
            return int(found.group(1)), int(found.group(2))
    return None


def size_limits(settings_path):
    """Return (most Must lines, most tasks) from the settings file's 'Item size limit' line, six and six if none."""
    return size_match(settings_path) or (DEFAULT_LIMIT, DEFAULT_LIMIT)


def split_limits(split):
    """Return the size limits of a split: its own settings file's line, else the project's, else six and six."""
    for path in (os.path.join(split, SETTINGS), os.path.join(os.path.dirname(split), SETTINGS)):
        if size_match(path):
            return size_match(path)
    return DEFAULT_LIMIT, DEFAULT_LIMIT


def cycle_in(after):
    """Return one dependency cycle as a list of IDs, or an empty list when there is none."""
    state, path = {}, []

    def visit(node):
        """Depth-first walk; return a cycle when it meets a node already on the path."""
        if state.get(node) == "done":
            return []
        if state.get(node) == "open":
            return path[path.index(node):] + [node]
        state[node] = "open"
        path.append(node)
        for nxt in after.get(node, ()):
            if nxt in after and (found := visit(nxt)):
                return found
        path.pop()
        state[node] = "done"
        return []

    for start in after:
        if found := visit(start):
            return found
    return []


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
        text = read_text(os.path.join(pack_dir, name))
        have = {line[3:].strip().lower() for line in text.splitlines() if line.startswith("## ")}
        findings += [f"checks/{shown(name)}: section '## {title}' is missing (a pack has {', '.join(PACK_SECTIONS)})"
                     for title in PACK_SECTIONS if title.lower() not in have]
    return findings, names


def check_rules(text, items_ids, packs):
    """Return (findings, rule IDs, rule IDs by row) for rules.md's table of rules."""
    rows = [cells for cells in table_rows(text.splitlines()) if cells and re.match(r"^P", cells[0], re.IGNORECASE)]
    findings, known = id_findings("rules.md", "P", rows)
    for cells in rows:
        if cells[0] not in known or len(cells) < 5:
            continue
        rule, enforced, source = cells[0], cells[2], cells[4]
        tokens = [part.strip() for part in re.split(r"\s*[·,;]\s*", enforced.replace("`", "")) if part.strip()]
        if is_empty(enforced) or not tokens:
            findings.append(f"rules.md: {rule} names no enforcement (one of {', '.join(ENFORCEMENTS)})")
            continue
        for token in tokens:
            kind, _, argument = token.partition(":")
            kind, argument = kind.strip().lower(), argument.strip()
            if kind not in ENFORCEMENTS:
                findings.append(f"rules.md: {rule} names '{token}', which is not an enforcement "
                                f"({', '.join(ENFORCEMENTS)})")
            elif kind in ("guardrail", "check pack") and not argument:
                what = "policy id" if kind == "guardrail" else "name"
                findings.append(f"rules.md: {rule} names {kind} with no {what}")
            elif kind == "check pack" and argument and argument not in AREAS and argument not in packs:
                findings.append(f"rules.md: {rule} names check pack '{argument}', neither built in nor in checks/")
            elif kind == "test" and (is_empty(source) or source not in items_ids):
                findings.append(f"rules.md: {rule} names test but its 'From item' ({source or 'blank'}) is not an item")
    return findings, known


def check_items(items, ctx, only=None):
    """Return the findings for the items (a split's features if ctx["features"]); `only` limits whose are read."""
    findings, names = [], [token for token, _, _, _ in items]
    after, features = {}, bool(ctx.get("features"))
    max_must, max_tasks = ctx["limits"]
    for token, _, fields, must in items:
        label = f"feature {token}" if features else f"backlog.md: {token}"
        if not features and not re.fullmatch(ID_FORMS["W"], token):
            findings.append(f"backlog.md: '{token}' is not a W ID; an ID is W and three digits (W001)")
            continue
        after[token] = after_of(fields)
        if only is not None and token not in only:
            continue
        if features and not loop_paths.FEATURE_NAME.match(token):
            findings.append(f"{label}: the name is not a feature name (3 to 48 lowercase letters, digits and single "
                            "hyphens)")
        elif features and loop_paths.reserved_name(token):
            findings.append(f"{label}: the name is one the layout keeps for itself")
        findings += [f"{label} lacks the field '{name}'" for name in REQUIRED
                     if name != "Must" and not fields.get(name, "").strip()]
        if not must:
            findings.append(f"{label} has no 'Must' line")
        if len(must) > max_must:
            findings.append(f"{label} has {len(must)} 'Must' lines, over the limit of {max_must}")
        size = re.search(r"(\d+)", fields.get("Size", ""))
        if fields.get("Size", "").strip() and not size:
            findings.append(f"{label} 'Size' has no number of tasks ('about 4 tasks')")
        elif size and int(size.group(1)) > max_tasks:
            findings.append(f"{label} is about {size.group(1)} tasks, over the limit of {max_tasks}")
        kind = fields.get("Kind", "").strip().lower()
        if kind and kind not in KINDS:
            reason = "the driver makes those" if kind == "repair" else f"one of {', '.join(KINDS)}"
            findings.append(f"{label} Kind '{kind}' is not allowed in a backlog ({reason})")
        for name, letter, known in (("Goals", "G", ctx["goals"]), ("Rules", "P", ctx["rules"]),
                                    ("Decisions", "D", ctx["decisions"]), ("Human checks", "H", ctx["human"])):
            value = fields.get(name, "")
            named = [] if is_empty(value) else words(value)
            if name == "Goals" and value.strip() and not named:
                findings.append(f"{label} names no goal")
            findings += [f"{label} names {name.lower().rstrip('s')} {ref}, which does not exist"
                         for ref in named if ref not in known]
        for area in [] if is_empty(fields.get("Areas", "none")) else words(fields.get("Areas", "")):
            if area.lower() not in AREAS and area not in ctx["packs"]:
                findings.append(f"{label} area '{area}' is neither a built-in area nor a pack in checks/")
    elsewhere = ctx.get("elsewhere", {})
    for token, targets in after.items():
        label = f"feature {token}" if features else f"backlog.md: {token}"
        for ref in targets if only is None or token in only else ():
            if ref in after:
                continue
            if ref in elsewhere:
                findings.append(f"{label} comes after {ref}, which is in split {elsewhere[ref]}; After names only "
                                "features of the same split")
            else:
                findings.append(f"{label} comes after {ref}, which does not exist")
    cycle = cycle_in({token: [ref for ref in targets if ref in after] for token, targets in after.items()})
    if cycle:
        findings.append(("the features' After lines form a cycle: " if features else "backlog.md: dependencies form a "
                         "cycle: ") + " -> ".join(cycle))
    return findings, names


def template_placeholders():
    """Return the [bracketed] placeholders of the design template, none when the template cannot be read."""
    path = os.path.join(HERE, "..", "skills", "rules", "templates", "project-design.md")
    try:
        with open(path, encoding="utf-8") as handle:
            text = re.sub(r"<!--.*?-->", "", handle.read(), flags=re.DOTALL)
    except OSError:
        return []
    return sorted(set(re.findall(r"\[[^\[\]\n]+\]", text)))


def placeholders_left(text):
    """Return the template placeholders that are the whole content of a table cell or of a line of the text.

    A line is read after its heading marks, list marker and 'Label:' prefix, so 'Hello, [name]' is wording, not a
    placeholder left."""
    template, left = set(template_placeholders()), set()
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("|"):
            candidates = [cell.strip() for cell in stripped.strip("|").split("|")]
        else:
            stripped = re.sub(r"^(?:#+|[-*+]|\d+[.)])\s+", "", stripped)
            candidates = [stripped, re.sub(r"^[^\[\]:]{1,60}:\s+", "", stripped)]
        left.update(each for each in candidates if each in template)
    return left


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


def has_content(lines):
    """Say whether the lines hold text or at least one table body row."""
    return any(line.strip() and not line.strip().startswith("|") for line in lines) or bool(table_rows(lines))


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


def flow_findings(text, goals, known):
    """Return the findings for the flows: each has a known goal and numbered steps naming only known screens."""
    flows, current = [], None
    for line in section(text, "Flows"):
        head = re.match(r"^###\s+(.*\S)", line)
        if head:
            current = (head.group(1).split(":")[0].split()[0], [], [])
            flows.append(current)
        elif current:
            goal = re.match(r"^\s*(?:[-*]\s*)?Goal:\s*(.*)$", line)
            step = re.match(r"^\s*\d+[.)]\s+(.*)$", line)
            if goal:
                current[1].append(goal.group(1))
            elif step:
                current[2].append(step.group(1))
    found = []
    for name, goal_lines, steps in flows:
        named = re.findall(r"\bG\d+\b", " ".join(goal_lines))
        found += [f"{DESIGN}: flow {name} names no goal ('- Goal: G1')"] if not named else []
        found += [f"{DESIGN}: flow {name} names goal {goal}, which does not exist"
                  for goal in dict.fromkeys(named) if goal not in goals]
        refs = re.findall(r"\bS\d+\b", " ".join(steps))
        found += [f"{DESIGN}: flow {name} has no numbered step naming a screen"] if not refs else []
        found += [f"{DESIGN}: flow {name} names screen {ref}, which does not exist"
                  for ref in dict.fromkeys(refs) if ref not in known]
    return found


def item_screens(items, known, features=False):
    """Return (findings, the screens named) for each item's Screens field against the known screen IDs."""
    found, named = [], set()
    for token, _, fields, _ in items:
        label = f"feature {token}" if features else f"backlog.md: {token}"
        value = fields.get("Screens", "").split("<!--")[0].strip().strip("`").strip()
        areas = [] if is_empty(fields.get("Areas", "none")) else [area.lower() for area in words(fields["Areas"])]
        if not value and "ui" in areas:
            found.append(f"{label} has Areas ui but no 'Screens' field (S1, S2 or none)")
        elif value.startswith("["):
            found.append(f"{label} 'Screens' is still the template's placeholder")
        elif value.lower() != "none":
            refs = words(value)
            named.update(refs)
            found += [f"{label} names screen {ref}, which does not exist" for ref in refs if ref not in known]
    return found, named


def item_screen_findings(items, known, features=False):
    """Return the findings for each item's Screens field, and for any screen that no item names."""
    found, named = item_screens(items, known, features)
    return found + [f"{DESIGN}: screen {screen} is named by no item" for screen in sorted(known) if screen not in named]


def not_json_constant(name):
    """Refuse NaN and Infinity, which JSON does not have."""
    raise ValueError(f"{name} is not JSON")


def token_walk(root):
    """Return ({path tuple: (token object, its type)}, whether a group extends another, the type findings).

    Iterative, so a deeply nested file costs no stack. A token is an object holding $value (also a group's $root); a
    group is any other object, and keys that start with $ (but $root) are properties, never walked. The type is the
    token's own $type, else the closest group's, else None; only a $type that is not a string is a finding.
    """
    tokens, found, extends = {}, [], False
    stack = [((), root, None)]
    while stack:
        path, node, inherited = stack.pop()
        own = node.get("$type", inherited)
        if "$value" in node:
            if not isinstance(node.get("$type", ""), str):
                found.append((path, "has a $type that is not a string"))
            tokens[path] = (node, own if isinstance(own, str) else None)
            continue
        extends = extends or "$extends" in node
        stack += [(path + (key,), child, own if isinstance(own, str) else None) for key, child in node.items()
                  if isinstance(child, dict) and (not key.startswith("$") or key == "$root")]
    return tokens, extends, found


def alias_names(value):
    """Return the whole-string aliases {a.b} inside a token's $value (the value itself, or any part of one)."""
    names, stack = [], [value]
    while stack:
        part = stack.pop()
        if isinstance(part, str) and ALIAS.fullmatch(part):
            names.append(part[1:-1])
        elif isinstance(part, dict):
            stack += part.values()
        elif isinstance(part, list):
            stack += part
    return names


class RepeatedName(ValueError):
    """A name written twice in one JSON object (legal JSON, but a reader keeps only one of the two)."""


def no_repeated_key(pairs):
    """Build an object from its (key, value) pairs; a key written twice is refused, not silently last-wins."""
    found = {}
    for key, value in pairs:
        if key in found:
            raise RepeatedName(f"the name '{shown(key)}' is written twice in one object, so one value is lost")
        found[key] = value
    return found


def token_file_problems(data):
    """Return the shape problems of a token file's bytes (JSON, an object, string $type, resolvable aliases).

    Nothing else of the format is checked: no value shape, no $type name, no $ref pointer, no cycle. An alias is
    looked up by its path only, and not at all when the file has a group with $extends (the target may come from there).
    """
    try:
        root = json.loads(data.decode("utf-8-sig"), parse_constant=not_json_constant, object_pairs_hook=no_repeated_key)
    except UnicodeDecodeError:
        return ["is not UTF-8 text"]
    except RepeatedName as error:
        return [str(error)]
    except RecursionError:
        return ["is nested too deeply to read"]
    except ValueError as error:
        return [f"is not valid JSON ({error})"]
    if not isinstance(root, dict):
        return ["is not a JSON object at the top level"]
    tokens, extends, found = token_walk(root)
    problems = [f"token {shown('.'.join(path)) or '(top level)'} {why}" for path, why in found]
    named = {}
    for path in tokens:
        named.setdefault(".".join(path), []).append(path)
    problems += [f"tokens {shown(name)} are written two ways (a name holds a '.'), so an alias cannot tell them apart"
                 for name, paths in sorted(named.items()) if len(paths) > 1]
    if not extends:
        problems += [f"token {shown('.'.join(path))} names the alias {{{shown(name)}}}, which is no token"
                     for path, (node, _) in sorted(tokens.items()) for name in alias_names(node["$value"])
                     if tuple(name.split(".")) not in tokens]
    return problems


def token_findings(folder):
    """Return the findings for design.tokens.json beside design.md: a shape check only, nothing for no such file."""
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
    problems = token_file_problems(read_bytes(path, TOKEN_CAP, "a token file"))
    more = len(problems) - TOKEN_SHOWN
    return [f"{TOKENS}: {why} (shape check only)" for why in problems[:TOKEN_SHOWN]] + (
        [f"{TOKENS}: and {more} more (shape check only)"] if more > 0 else [])


def design_findings(folder, goals, items, features=False):
    """Return the findings for design.md and design/, or for a design/ or a Screens value with no design.md."""
    path = os.path.join(folder, DESIGN)
    if not os.path.isfile(path):
        found = [f"{DESIGN_DIR}/ is there but {DESIGN} is not: write {DESIGN} or remove the folder"] \
            if os.path.lexists(os.path.join(folder, DESIGN_DIR)) else []
        found += [f"{TOKENS} is there but {DESIGN} is not: write {DESIGN} or remove the file"] \
            if os.path.lexists(os.path.join(folder, TOKENS)) else []
        for token, _, fields, _ in items:
            value = fields.get("Screens", "").split("<!--")[0].strip().strip("`").strip()
            if value and value.lower() != "none":
                found.append(f"{'feature ' + token if features else 'backlog.md: ' + token} names Screens '{value}' "
                             f"but the folder has no {DESIGN}; write none or remove the line")
        return found
    text = re.sub(r"<!--.*?-->", "", read_text(path), flags=re.DOTALL)
    lines = text.splitlines()
    have = {line[3:].strip().lower() for line in lines if line.startswith("## ")}
    found = [f"{DESIGN}: section '## {title}' is missing" for title in DESIGN_SECTIONS if title.lower() not in have]
    found += [f"{DESIGN}: the template's placeholder {each} is still there"
              for each in sorted(placeholders_left(text))]
    rows = [cells for cells in table_rows(section(text, "Screens")) if re.match(r"^S", cells[0], re.IGNORECASE)]
    problems, known = id_findings(DESIGN, "S", rows)
    found += problems
    sections = screen_sections(lines)
    tokens = [token for token, _ in sections]
    found += [f"{DESIGN}: '## {token}' is not an S ID; an ID is S and digits (S1 style, no other characters)"
              for token in tokens if not re.fullmatch(ID_FORMS["S"], token)]
    found += [f"{DESIGN}: '## {token}' is used more than once" for token in dict.fromkeys(tokens)
              if tokens.count(token) > 1]
    found += [f"{DESIGN}: {screen} has a row in '## Screens' but no '## {screen}' section"
              for screen in sorted(known) if screen not in tokens]
    found += [f"{DESIGN}: '## {token}' has no row in '## Screens'"
              for token in dict.fromkeys(tokens) if re.fullmatch(ID_FORMS["S"], token) and token not in known]
    named = set()
    for token, parts in sections:
        if token not in known:
            continue
        found += [f"{DESIGN}: {token} has no {name}" for name in SCREEN_PARTS
                  if not has_content(parts.get(name.lower(), []))]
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
    return found + token_findings(folder) + flow_findings(text, goals, known) + (
        item_screen_findings(items, known, features) if items or not features else [])


def document_findings(folder, text):
    """Return (findings, goal rows, goals, decisions, human checks, packs) for the documents both layouts share."""
    findings = []
    for name, titles in SECTIONS.items():
        have = {line[3:].strip().lower() for line in text[name].splitlines() if line.startswith("## ")}
        findings += [f"{name}: section '## {title}' is missing" for title in titles if title.lower() not in have]
    findings += [f"preflight.md: the line '{label}:' is missing" for label in PREFLIGHT_LABELS
                 if preflight_value(text["preflight.md"], label) is None]
    findings += branch_findings(text["preflight.md"]) + guard_scan_findings(text["preflight.md"])
    findings += command_findings(text["preflight.md"]) + budget_findings(text["preflight.md"])
    findings += [item for item in repeat_count(text["preflight.md"])[1:] if item]
    merges = preflight_value(text["preflight.md"], "Item merges")
    if merges is not None and merges not in ITEM_MERGES:
        findings.append(f"preflight.md: Item merges '{merges}' is not pr-only or auto")
    pack_found, packs = pack_findings(folder)
    findings += pack_found
    goal_rows = table_rows(section(text["brief.md"], "Goals"))
    found, goals = id_findings("brief.md", "G", goal_rows)
    findings += found
    decision_rows = [c for c in table_rows(text["decisions.md"].splitlines()) if re.match(r"^D", c[0], re.IGNORECASE)]
    found, decisions = id_findings("decisions.md", "D", decision_rows)
    findings += found
    human_rows = [c for c in table_rows(text["human-checks.md"].splitlines()) if re.match(r"^H", c[0], re.IGNORECASE)]
    found, human = id_findings("human-checks.md", "H", human_rows)
    return findings + found, goal_rows, goals, decisions, human, packs


def skeleton_finding(text, items, subject, any_item=False):
    """Return [subject] for a repo with no working test command and no skeleton item to start it, else []."""
    tests = preflight_value(text["preflight.md"], "Unit tests")
    if tests is None or not is_empty(tests):
        return []
    for _, _, fields, _ in items if any_item else items[:1]:
        if fields.get("Kind", "").strip().lower() == "skeleton" and is_empty(fields.get("After", "none")):
            return []
    return [subject]


def check_folder(folder, settings):
    """Return (item count, findings) for a project folder."""
    missing = [name for name in FILES if not os.path.isfile(os.path.join(folder, name))]
    if missing:
        return 0, [f"{name}: the file is missing" for name in missing]
    text = {name: read_text(os.path.join(folder, name)) for name in FILES}
    findings, goal_rows, goals, decisions, human, packs = document_findings(folder, text)
    items = parse_items(text["backlog.md"])
    if not [line for line in text["backlog.md"].splitlines() if re.match(r"^## M\d+\b", line)] or not items:
        findings.append("backlog.md: needs a milestone ('## M1: name') with at least one item ('### W001: title')")
    if not goals and not any("'## Goals' is missing" in finding for finding in findings):
        findings.append("brief.md: no goal rows (G1, G2, ...) under '## Goals'")
    ctx = {"goals": goals, "decisions": decisions, "human": human, "packs": packs, "limits": size_limits(settings)}
    item_ids = {token for token, _, _, _ in items}
    rule_found, ctx["rules"] = check_rules(text["rules.md"], item_ids, packs)
    findings += rule_found
    item_found, names = check_items(items, ctx)
    findings += item_found
    well_formed = [token for token in names if re.fullmatch(ID_FORMS["W"], token)]
    findings += [f"backlog.md: {token} is used more than once" for token in dict.fromkeys(well_formed)
                 if well_formed.count(token) > 1]
    named = {ref for _, _, fields, _ in items for ref in words(fields.get("Goals", ""))}
    findings += [f"brief.md: goal {goal} is named by no item" for goal in goal_rows_in_order(goal_rows, goals)
                 if goal not in named]
    findings += design_findings(folder, goals, items)
    findings += backlog_runs_on.findings(text["decisions.md"], human)
    findings += skeleton_finding(text, items, "backlog.md: the repo has no working test command, so the first item "
                                              "must be a 'skeleton' item with 'After: none'")
    return len(items), findings


def goal_rows_in_order(rows, goals):
    """Return the well-formed goal IDs in the order the brief lists them."""
    return [cells[0] for cells in rows if cells[0] in goals]


def parse_feature(name, text):
    """Return a feature.md as the (name, title, {field: value}, must lines) an item of a backlog is."""
    body = "\n".join(line for line in text.splitlines() if not re.match(r"^#\s", line))
    return parse_items(f"### {name}\n{body}")[0]


def read_features(split):
    """Return [(name, folder, feature.md text)] for the features of a split folder, in name order."""
    return [(name, path, read_text(os.path.join(path, loop_paths.FEATURE_FILE)))
            for name, path in loop_paths.child_dirs(split, loop_paths.FEATURE_FILE).items()]


def elsewhere_of(split):
    """Return ({feature: split} of the project's other splits, findings for names this split shares with another)."""
    mine, found, other, where = os.path.basename(split), [], {}, {}
    for name, owner, path in loop_paths.feature_dirs({"folder": os.path.dirname(split)}):
        where.setdefault(name, []).append((owner, path))
        if owner != mine:
            other[name] = owner
    for name, places in where.items():
        if len(places) > 1 and any(owner == mine for owner, _ in places):
            found.append(f"feature {name}: duplicate feature name, in {', '.join(path for _, path in places)}; "
                         "keep one of them")
    return other, found


def split_branch_findings(text, split):
    """Return a finding when the Project branch is not project/[split]: a split's branch is its own."""
    branch = (preflight_value(text, "Project branch") or "").strip("[]` ")
    if branch and loop_paths.PROJECT_BRANCH.match(branch) and branch != f"project/{split}":
        return [f"preflight.md: Project branch '{branch}' is not project/{split}: the branch of a split is project/ "
                "and its own name"]
    return []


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


def uncovered_goals(goal_rows, goals, items):
    """Return a finding for each goal of the brief that no feature in items names; none when there is no feature."""
    covered = {ref for _, _, fields, _ in items for ref in words(fields.get("Goals", ""))}
    return [f"brief.md: goal {goal} is named by no feature" for goal in goal_rows_in_order(goal_rows, goals)
            if goal not in covered] if items else []


def split_coverage(split):
    """Return the findings for goals no feature of the split names, read from its brief and its features."""
    text, missing = split_documents(split)
    if missing:
        return []
    rows = table_rows(section(text["brief.md"], "Goals"))
    items = [parse_feature(name, body) for name, _, body in read_features(split)]
    return uncovered_goals(rows, id_findings("brief.md", "G", rows)[1], items)


def approved_feature(folder):
    """Say whether a feature folder holds an approval that matches it and its split's approved documents."""
    try:
        return not feature_approval_findings(folder)
    except (ValueError, OSError):
        return False


def spec_findings(folder, name):
    """Return the finding for a spec.md that is empty."""
    spec = os.path.join(folder, "spec.md")
    if os.path.isfile(spec) and not read_text(spec).strip():
        return [f"feature {name}: spec.md is empty: write the spec or remove the file"]
    return []


def check_split(folder, named=None):
    """Return (feature count, findings) for a split; `named` limits fault reading and coverage to those features."""
    why = split_refusal(folder)
    if why:
        return 0, [why]
    text, missing = split_documents(folder)
    if missing:
        return 0, [f"{name}: the file is missing" for name in missing]
    findings, goal_rows, goals, decisions, human, packs = document_findings(folder, text)
    findings += split_branch_findings(text["preflight.md"], os.path.basename(folder))
    items = [parse_feature(name, body) for name, _, body in read_features(folder)]
    elsewhere, duplicates = elsewhere_of(folder)
    findings += duplicates
    ctx = {"goals": goals, "decisions": decisions, "human": human, "packs": packs, "limits": split_limits(folder),
           "features": True, "elsewhere": elsewhere}
    if not goals and not any("'## Goals' is missing" in finding for finding in findings):
        findings.append("brief.md: no goal rows (G1, G2, ...) under '## Goals'")
    present = {token for token, _, _, _ in items}
    rule_found, ctx["rules"] = check_rules(text["rules.md"], present if present else EVERY_NAME, packs)
    item_found, _ = check_items(items, ctx, None if named is None else set(named))
    findings += rule_found + item_found
    folders = loop_paths.child_dirs(folder, loop_paths.FEATURE_FILE)
    counted = [item for item in items if named is None or item[0] in named or approved_feature(folders[item[0]])]
    for name in [] if named is None else named:
        findings += spec_findings(folders[name], name)
    gaps = uncovered_goals(goal_rows, goals, items)  # every feature present counts, drafts too, on every path
    findings += gaps
    if counted and (named is None or named):  # of those, the ones approved or being approved must also cover each goal
        findings += [found for found in uncovered_goals(goal_rows, goals, counted) if found not in gaps]
        findings += skeleton_finding(text, counted, "the repo has no working test command, so one feature must be a "
                                                    "'skeleton' with 'After: none'", any_item=True)
    findings += design_findings(folder, goals, items, features=True)
    return len(items), findings + backlog_runs_on.findings(text["decisions.md"], human)


def feature_screen_findings(split, item):
    """Return the findings for one feature's Screens field against the split's design.md."""
    path = os.path.join(split, DESIGN)
    if not os.path.isfile(path):
        return design_findings(split, set(), [item], features=True)
    text = re.sub(r"<!--.*?-->", "", read_text(path), flags=re.DOTALL)
    rows = [cells for cells in table_rows(section(text, "Screens")) if re.match(r"^S", cells[0], re.IGNORECASE)]
    return item_screens([item], id_findings(DESIGN, "S", rows)[1], True)[0]


def check_feature(folder):
    """Return findings for one feature: feature.md read against the split's documents, and its spec.md when present."""
    split, name = os.path.dirname(folder), os.path.basename(folder)
    why = split_refusal(split)
    if why:
        return [why]
    text, missing = split_documents(split)
    if missing:
        return [f"split {os.path.basename(split)}: {each} is missing; a feature is read against it" for each in missing]
    _, _, goals, decisions, human, packs = document_findings(split, text)
    items = [parse_feature(each, body) for each, _, body in read_features(split)]
    elsewhere, duplicates = elsewhere_of(split)
    ctx = {"goals": goals, "decisions": decisions, "human": human, "packs": packs, "limits": split_limits(split),
           "features": True, "elsewhere": elsewhere,
           "rules": check_rules(text["rules.md"], {token for token, _, _, _ in items}, packs)[1]}
    findings = check_items(items, ctx, {name})[0]
    findings += [found for found in duplicates if found.startswith(f"feature {name}:")]
    findings += feature_screen_findings(split, next(item for item in items if item[0] == name))
    return findings + spec_findings(folder, name)


def report(count, findings, folder):
    """Print the check's verdict and return its exit code."""
    if findings:
        print(f"check_backlog: FAIL ({len(findings)} finding(s), {count} item(s) in backlog.md)")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print(f"check_backlog: ok ({count} item(s), every goal covered, every rule enforced) in {folder}")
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
    print(f"check_backlog: ok ({count} feature(s), every goal covered, every rule enforced) in {path}"
          if scope == "split" else f"check_backlog: ok (feature {os.path.basename(path)}) in {path}")
    return 0


def run_check(path, names=None):
    """Check the folder (a split, a feature, or a layout-1 project folder) and return (exit code, folder)."""
    scope, folder = scope_of(path)
    if scope != "legacy":
        count, findings = check_split(folder, names) if scope == "split" else (0, check_feature(folder))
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
        if label == "Item merges" and value and value not in ITEM_MERGES:
            problems.append(f"preflight.md: Item merges '{value}' is not pr-only or auto")
        elif value:
            lines.append((label, value))
        if label == "Project budget" and runs:
            cap = budget_count(found["Project budget"], "tokens")
            cap = "none" if cap in (None, "absent") else int(cap)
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


def approve_split(path, who, names):
    """Approve a split's documents and the features named: nothing is written unless every one of them passes."""
    folder = scope_of(path)[1]
    features = loop_paths.child_dirs(folder, loop_paths.FEATURE_FILE)
    unknown = [name for name in names if name not in features]
    if unknown:
        print(f"REFUSED: --features names {', '.join(unknown)}, which is not a feature of {os.path.basename(folder)}; "
              "nothing was approved")
        return 1
    code, _ = run_check(path, names)
    if code:
        return code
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
        write_record(staged, {"approved_by": who.strip(), "approved_at": stamp(),
                              "phase": phase.group(1).strip().strip('"') if phase else "single", "files": files})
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
    if code:
        return code
    split, name = os.path.dirname(folder), os.path.basename(folder)
    gaps = split_coverage(split)
    if gaps:
        print("REFUSED: " + "; ".join(gaps) + "; no feature of the split is approved while a goal has none")
        return 1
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
    if code:
        return code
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


def feature_approval_findings(folder):
    """Return the findings from comparing a feature with its approval.json; raise ValueError if it is unreadable."""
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
    designed = commands.add_parser("design", help="print what an item is handed from design.md (read-only)")
    designed.add_argument("project", help="the project folder in the specs repo (or its project/ folder)")
    wanted = designed.add_mutually_exclusive_group(required=True)
    wanted.add_argument("--item", help="the backlog item, W012 style (layout 1)")
    wanted.add_argument("--feature", help="the feature of the split named (layout 2)")
    args = parser.parse_args(argv)
    if args.command == "design":
        return backlog_design.show(sys.modules[__name__], args.project, args.item, args.feature)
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
