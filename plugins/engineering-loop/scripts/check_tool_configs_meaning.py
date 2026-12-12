"""Read what a config file says, apart from its comments and layout, for check_tool_configs.py."""
import posixpath
import re

import check_dependencies
from check_dependencies import CannotCheck, NotChecked

JS_NAMES = {".json", ".jsonc", ".json5", ".js", ".cjs", ".mjs", ".ts", ".cts", ".mts"}
INI_NAMES = {".ini", ".cfg"}
INI_FILES = {".flake8", ".pylintrc", "pylintrc", ".coveragerc", ".isort.cfg", ".mypy.ini"}
WORD = re.compile(r"[A-Za-z0-9_$]")


def strip_js(text):
    """Return JSON or script text without comments and without whitespace that carries no meaning."""
    out, index, size = [], 0, len(text)
    while index < size:
        char = text[index]
        if char in "\"'`":
            end = index + 1
            while end < size and text[end] != char:
                end += 2 if text[end] == "\\" else 1
            out.append(text[index:end + 1])
            index = end + 1
        elif text.startswith("//", index):
            index = text.find("\n", index)
            index = size if index < 0 else index
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            index = size if end < 0 else end + 2
        elif char.isspace():
            while index < size and text[index].isspace():
                index += 1
            if out and WORD.match(out[-1][-1]) and index < size and WORD.match(text[index]):
                out.append(" ")
        else:
            out.append(char)
            index += 1
    return "".join(out)


def ini_lines(text):
    """Return an ini-style text as comparable lines: no comments or blanks, one spacing around the sign."""
    found = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if raw[:1] in " \t" or line.startswith("["):
            found.append(" ".join(line.split()))
            continue
        parts = re.split(r"\s*[=:]\s*", line, maxsplit=1)
        found.append(f"{parts[0].casefold()}={' '.join(parts[1].split())}" if len(parts) == 2
                     else " ".join(line.split()))
    return tuple(found)


def meaning(path, data):
    """Return what a config file says, apart from its comments and its layout, as a comparable value."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return ("bytes", data)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    name = posixpath.basename(path).casefold()
    suffix = posixpath.splitext(name)[1]
    if suffix == ".toml":
        try:
            return ("toml", check_dependencies.parse_toml(text))
        except (CannotCheck, NotChecked):
            pass
    if suffix in JS_NAMES or (not suffix and text.lstrip().startswith("{")):
        return ("js", strip_js(text))
    if suffix in INI_NAMES or name in INI_FILES:
        return ("ini", ini_lines(text))
    return ("lines", tuple(line.rstrip() for line in text.splitlines()
                           if line.strip() and not line.lstrip().startswith("#")))
