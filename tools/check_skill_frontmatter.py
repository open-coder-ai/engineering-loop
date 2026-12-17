"""Check the name, description and argument-hint of every skill and agent file (a ZWJ or ZWNJ is refused too)."""
import errno
import os
import re
import stat
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MAX_BYTES = 1024 * 1024
MAX_DESCRIPTION = 1024  # no limit is documented in this repo's docs or packaging checks, so the default applies
MAX_SHOWN = 50
NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*\Z")
KEY = re.compile(r"""(["']?)(name|description|argument-hint)\1[ \t]*:(?:[ \t]+(.*?))?[ \t]*\Z""")
BLOCK = re.compile(r"[|>][-+0-9]*[ \t]*(#.*)?\Z")
CHECKED = ("name", "description", "argument-hint")


def read_bounded(path):
    """Return the text of a regular file read up to MAX_BYTES; raise OSError or ValueError otherwise."""
    if not hasattr(os, "O_NOFOLLOW") and os.path.islink(path):  # Windows has no O_NOFOLLOW: a link is refused by name
        raise OSError(errno.ELOOP, "a symbolic link")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
                 | getattr(os, "O_NOFOLLOW", 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("not a regular file")
        data = b""
        while len(data) <= MAX_BYTES:
            chunk = os.read(fd, MAX_BYTES + 1 - len(data))
            if not chunk:
                break
            data += chunk
    finally:
        os.close(fd)
    if len(data) > MAX_BYTES:
        raise ValueError(f"over {MAX_BYTES} bytes")
    return data.decode("utf-8")


def unquote(value):
    """Return a value without one pair of surrounding quotes (a double-quoted value loses its backslash escapes)."""
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return re.sub(r"\\(.)", r"\1", value[1:-1])
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return value


def closing_quote(text, quote):
    """Return the index of the quote that ends a quoted scalar whose opening quote is text[0], or -1."""
    index = 1
    while index < len(text):
        if quote == '"' and text[index] == "\\":
            index += 2
            continue
        if text[index] == quote:
            if quote == "'" and text[index + 1:index + 2] == "'":
                index += 2
                continue
            return index
        index += 1
    return -1


def scalar(first, rest):
    """Return (value, error) for a value on a key line and the indented or blank lines that follow it."""
    parts = [first.strip()] + [line.strip() for line in rest if line.strip()]
    if BLOCK.match(first.strip()):
        return " ".join(parts[1:]), None
    if first[:1] in ('"', "'"):
        joined = " ".join(part for part in parts if part)
        end = closing_quote(joined, joined[0])
        if end < 0:
            return joined, "a quoted value is not closed"
        return unquote(joined[:end + 1]), None
    return " ".join(re.sub(r"[ \t]+#.*\Z", "", part) for part in parts if part), None


def field_lines(lines):
    """Return {key: [(line number, first value, following lines)]} for name, description and argument-hint."""
    found = {}
    for index, line in enumerate(lines):
        match = KEY.match(line)
        if not match:
            continue
        rest = []
        for follower in lines[index + 1:]:
            if follower.strip() and follower[:1] not in (" ", "\t"):
                break
            rest.append(follower)
        found.setdefault(match.group(2), []).append((index + 1, match.group(3) or "", rest))
    return found


def check_text(text, folder_name):
    """Return (refusals, cannot) as lists of (line, message) for one file's text."""
    if "\x00" in text:
        return [(1, "the file holds a NUL byte")], []
    text = text.removeprefix("\ufeff")
    lines = text.split("\n")
    if lines[0].rstrip() != "---":
        return [(1, "the file does not start with a --- frontmatter block")], []
    end = next((i for i in range(1, len(lines)) if lines[i].rstrip() == "---"), None)
    if end is None:
        return [], [(1, "the --- frontmatter block is not closed")]
    block = [line.removesuffix("\r") for line in lines[:end + 1]]
    refusals = []
    for number, line in enumerate(block, 1):
        for char in line:
            if char != "\t" and unicodedata.category(char) in ("Cf", "Cc"):
                refusals.append((number, f"invisible character U+{ord(char):04X} in the frontmatter"))
                break
    return refusals + field_refusals(field_lines(block[1:end]), folder_name), []


def field_refusals(found, folder_name):
    """Return the refusals for the name, description and angle-bracket rules over the fields found."""
    refusals, values = [], {}
    for key in CHECKED:
        entries = found.get(key, [])
        if len(entries) > 1:
            refusals.append((entries[1][0] + 1, f"{key} appears twice"))
        if entries:
            number, first, rest = entries[0]
            values[key], error = scalar(first, rest)
            if error:
                refusals.append((number + 1, f"{key}: {error}"))
            for bracket in "<>":
                if bracket in values[key]:
                    refusals.append((number + 1, f"{key} holds an angle bracket {bracket}"))
            values[key + "@"] = number + 1
    for key in ("name", "description"):
        if not values.get(key, "").strip():
            refusals.append((1, f"{key} is missing or empty"))
    name = values.get("name", "").strip()
    if name and not NAME.match(name):
        refusals.append((values["name@"], f"name {name!r} is not lower-case letters, digits and hyphens"))
    elif name and name != folder_name:
        refusals.append((values["name@"], f"name {name!r} is not the folder name {folder_name!r}"))
    if len(values.get("description", "")) > MAX_DESCRIPTION:
        size = len(values["description"])
        refusals.append((values["description@"], f"description is {size} characters; the limit is {MAX_DESCRIPTION}"))
    return refusals


def files_under(root):
    """Return the SKILL.md files and the agents/*.md files under a folder, sorted."""
    found = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in (".git", "node_modules"))
        for name in sorted(names):
            if name == "SKILL.md" or (name.endswith(".md") and os.path.basename(folder) == "agents"):
                found.append(os.path.join(folder, name))
    return found


def folder_name_of(path):
    """Return the name a file's `name` must equal: its folder for SKILL.md, else its file name without .md."""
    if os.path.basename(path) == "SKILL.md":
        return os.path.basename(os.path.dirname(os.path.abspath(path)))
    return os.path.basename(path)[:-3]


def main(argv):
    """Check the files named on the command line, or every skill and agent file under plugins/."""
    paths = argv or files_under(os.path.join(ROOT, "plugins"))
    if not paths:
        print("cannot check: no skill or agent file found")
        return 2
    findings, status = [], 0
    for path in paths:
        try:
            refusals, cannot = check_text(read_bounded(path), folder_name_of(path))
        except (OSError, ValueError) as error:
            refusals, cannot = [], [(1, f"cannot read: {error}")]
        findings += [f"{path}:{line}: refused: {message}" for line, message in refusals]
        findings += [f"{path}:{line}: cannot check: {message}" for line, message in cannot]
        status = max(status, 2 if cannot else 1 if refusals else 0)
    if findings:
        print("\n".join(findings[:MAX_SHOWN]))
    shown = f", first {MAX_SHOWN} shown" if len(findings) > MAX_SHOWN else ""
    print(f"checked {len(paths)} files: {len(findings)} findings{shown}")
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
