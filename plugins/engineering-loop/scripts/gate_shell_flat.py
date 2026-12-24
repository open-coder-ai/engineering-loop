"""A fragment rewritten so that a flat quote reader (shlex) ends each word where bash ends it."""
import re

from gate_base import tick
from gate_shell_quotes import closing, double_end, escaped_end, nested_end, quote_end, single_end


def bare(region):
    """Return a nested region of a double-quoted string with its own double quotes taken out and every quote character
    that is text escaped, so a flat reading of the string around it ends where bash ends it."""
    out, single, index = [], False, 0
    while index < len(region):
        tick()
        char = region[index]
        if single:
            single = char != "'"
            out.append("\\" + char if char in '"\\' else char)
        elif char == "\\":
            out.append(region[index:index + 2])
            index += 2
            continue
        elif char != '"':
            single = char == "'" and region.find("'", index + 1) >= 0
            out.append(char)
        index += 1
    return "".join(out)


ASSIGNING = re.compile(r"[A-Za-z_]\w*(?:\[\w*\])?\+?=")


def held(region):
    """Return a region of an assigned value with its unquoted blanks escaped: bash splits no words there."""
    out, index, ticks = [], 0, region.startswith("`")
    while index < len(region):
        tick()
        end = None if ticks else quote_end(region, index)  # a quote between backticks opens nothing outside them
        if region[index] == "\\":
            end = index + 1
        elif region[index] == "`" and not ticks:
            end = escaped_end(region, index + 1, "`")
            out.append(held(region[index:end + 1]))
            index = end + 1
            continue
        if end is None:
            out.append("\\" + region[index] if region[index] in (" \t\"'" if ticks else " \t") else region[index])
            index += 1
        else:
            out.append(region[index:end + 1])
            index = end + 1
    return "".join(out)


def flat(text):
    """Return a fragment as a flat quote reader (shlex) may split it: each word ends where bash ends it."""
    nests = "$(" in text or "${" in text or "`" in text or "=(" in text
    if not (nests and ('"' in text or "=" in text)) and "$'" not in text:
        return text
    out, index, word = [], 0, 0  # word: where the word being read starts
    while index < len(text):
        tick()
        char = text[index]
        if char == "\\":
            out.append(text[index:index + 2])
            index += 2
        elif text.startswith("$'", index):
            end = escaped_end(text, index + 2, "'")
            out.append("$'" + text[index + 2:end].replace("\\'", "'\\''") + text[end:end + 1])
            index = end + 1
        elif char == "'":
            end = single_end(text, index)
            out.append(text[index:end + 1])
            index = end + 1
        elif char == '"':
            end, at = double_end(text, index), index + 1
            out.append(char)
            while at < min(end, len(text)):
                inner = None if text[at] == "\\" else nested_end(text, at)
                if inner is None:
                    step = 2 if text[at] == "\\" else 1
                    out.append(text[at:at + step])
                    at += step
                else:
                    out.append(bare(text[at:inner + 1]))
                    at = inner + 1
            out.append(text[end:end + 1])
            index = end + 1
        else:
            end = closing(text, index + 1) if char == "(" and text[index - 1:index] == "=" else nested_end(text, index)
            if end is not None and ASSIGNING.match(text, word):
                out.append(held(text[index:end + 1]))
                index = end + 1
                continue
            out.append(char)
            index += 1
            word = index if char in " \t\n;&|()<>" else word
    return "".join(out)
