"""Plain-text helpers for check_backlog.py: shown text, list items, labelled values, words."""
import math
import os
import re
import stat
import unicodedata

import loop_paths
from loop_md import read_text, section, stop, table_rows


FIELDS = ("Milestone", "After", "Kind", "Goal", "Must", "Not doing", "Goals", "Rules", "Decisions", "Areas",
          "Human checks", "Size", "Screens")


ID_FORMS = {"G": r"G\d+", "P": r"P\d+", "D": r"D\d+", "W": r"W\d{3}", "H": r"H\d+", "S": r"S\d+"}


EMPTY = ("", "none", "n/a", "-")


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


def folder_of(path):
    """Return the folder holding the six files: the argument itself, or its project/ subfolder."""
    inner = os.path.join(path, "project")
    if os.path.isdir(inner) and not os.path.exists(os.path.join(path, "brief.md")):
        return inner
    return path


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


def budget_bad(number, whole=False):
    """Return True when a budget_count result is not 'none' or a positive finite number (whole when asked)."""
    if number is None:
        return False
    return number == "absent" or not math.isfinite(number) or number <= 0 or (whole and number != int(number))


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


def parse_feature(name, text):
    """Return a feature.md as the (name, title, {field: value}, must lines) an item of a backlog is."""
    body = "\n".join(line for line in text.splitlines() if not re.match(r"^#\s", line))
    return parse_items(f"### {name}\n{body}")[0]


def read_features(split):
    """Return [(name, folder, feature.md text)] for the features of a split folder, in name order."""
    return [(name, path, read_text(os.path.join(path, loop_paths.FEATURE_FILE)))
            for name, path in loop_paths.child_dirs(split, loop_paths.FEATURE_FILE).items()]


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


def goals_of(brief):
    """Return the goal IDs of the brief's Goals table in order."""
    return [cells[0] for cells in table_rows(section(brief, "Goals")) if re.fullmatch(ID_FORMS["G"], cells[0])]
