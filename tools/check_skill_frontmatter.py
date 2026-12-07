"""Check the frontmatter of every skill and agent file: exit 0 clean, 1 on a refusal, 2 when a file cannot be read."""
import json
import os
import re
import stat
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
KEYS_FILE = os.path.join(HERE, "skill_frontmatter_keys.json")
MAX_BYTES = 1024 * 1024
MAX_DESCRIPTION = 1024  # no limit is documented in this repo's docs or packaging checks, so the default applies
NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*\Z")
FIELD = re.compile(r"([A-Za-z][\w-]*):(?:[ \t]+(.*?))?[ \t]*\Z")
BRACKET_KEYS = ("name", "description", "argument-hint")


def read_bounded(path):
    """Return the text of a regular file read up to MAX_BYTES; raise OSError or ValueError otherwise."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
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


def allowed_keys():
    """Return the set of top-level keys the data file allows."""
    with open(KEYS_FILE, encoding="utf-8") as handle:
        return set(json.load(handle)["keys"])


def check_text(text, folder_name, keys):
    """Return (refusals, cannot) as lists of (line, message) for one file's text."""
    lines = text.split("\n")
    if lines[0].rstrip("\r") != "---":
        return [(1, "the file does not start with a --- frontmatter block")], []
    end = next((i for i in range(1, len(lines)) if lines[i].rstrip("\r") == "---"), None)
    if end is None:
        return [], [(1, "the --- frontmatter block is not closed")]
    refusals, cannot, fields = [], [], {}
    for index in range(end + 1):
        line = lines[index].removesuffix("\r")
        number = index + 1
        for char in line:
            if char != "\t" and unicodedata.category(char) in ("Cf", "Cc"):
                refusals.append((number, f"invisible character U+{ord(char):04X} in the frontmatter"))
                break
        if index in (0, end):
            continue
        field = FIELD.match(line)
        if not field:
            cannot.append((number, f"not a simple key: value line: {line[:60]!r}"))
            continue
        key, value = field.group(1), unquote(field.group(2) or "")
        if key not in keys:
            refusals.append((number, f"unknown frontmatter key {key!r}"))
        fields.setdefault(key, (number, field.group(2) or "", value))
    if cannot:
        return refusals, cannot
    return refusals + field_refusals(fields, folder_name), cannot


def field_refusals(fields, folder_name):
    """Return the refusals for the name, description and bracket rules over the parsed fields."""
    refusals = []
    for key in ("name", "description"):
        if key not in fields or not fields[key][2].strip():
            refusals.append((1, f"{key} is missing or empty"))
    if "name" in fields and fields["name"][2].strip():
        line, _, name = fields["name"]
        if not NAME.match(name):
            refusals.append((line, f"name {name!r} is not lower-case letters, digits and hyphens"))
        elif name != folder_name:
            refusals.append((line, f"name {name!r} is not the folder name {folder_name!r}"))
    if "description" in fields and fields["description"][2].strip():
        line, raw, value = fields["description"]
        if raw[:1] in ("|", ">"):
            refusals.append((line, "description is not on one line"))
        if len(value) > MAX_DESCRIPTION:
            refusals.append((line, f"description is {len(value)} characters; the limit is {MAX_DESCRIPTION}"))
    for key in BRACKET_KEYS:
        if key in fields and ("<" in fields[key][2] or ">" in fields[key][2]):
            refusals.append((fields[key][0], f"{key} holds an angle bracket < or >"))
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
    keys, status = allowed_keys(), 0
    for path in paths:
        try:
            refusals, cannot = check_text(read_bounded(path), folder_name_of(path), keys)
        except (OSError, ValueError) as error:
            refusals, cannot = [], [(1, f"cannot read: {error}")]
        for line, message in refusals:
            print(f"{path}:{line}: refused: {message}")
        for line, message in cannot:
            print(f"{path}:{line}: cannot check: {message}")
        status = max(status, 2 if cannot else 1 if refusals else 0)
    if not paths:
        print("cannot check: no skill or agent file found")
        return 2
    print(f"checked {len(paths)} files: " + ("clean" if status == 0 else "findings above"))
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
