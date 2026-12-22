"""Gate layout 2: which heredoc bodies are data a command never runs (home_override reads the rest as commands).

A body is data only when its opening line is a plain reader (cat, tee...) or, for a mention of the loop home in prose,
python, and that line stands at the top level: no heredoc is open, no quote is open and no backslash carries the
line on. A heredoc inside another heredoc's body, or inside a quoted string, is only text of that body or string: the
shell that reads it may end it elsewhere. A delimiter that cannot be read stops the reading: the rest stays commands.
"""
import re

READERS = ("cat", "tee", "head", "tail", "wc", "sort", "uniq", "tr", "cut", "diff", "cmp", "grep", "egrep", "fgrep",
           "base64", "md5sum", "sha1sum", "sha256sum")
_AFTER = r"\b[^;|&()`$<]*<<-?\s*(['\"]?)(\w+)\1[^;|&()`$<]*$"
_CD = r"(?:cd\s+[\w./-]+\s*(?:;|&&)\s*)?"  # a move to a folder written out, before the reader
DATA_HEREDOC = re.compile(r"^\s*" + _CD + r"(?:" + "|".join(READERS) + r")" + _AFTER)
# a program that reads its script from stdin (python) or a message (git commit, gh pr create)
PYTHON_HEREDOC = re.compile(r"^\s*(?:python[\d.]*|git\s+commit|gh\s+\w+\s+\w+)" + _AFTER)
OPERATOR = re.compile(r"""<<(-?)[ \t]*(?:'([^'\n]*)'|"([^"\n]*)"|(\\?)([\w.-]+))""")
EXPANDS = re.compile(r"[$`]")


def scan(line, quote):
    """Return (the heredocs the line opens outside any quote, the quote left open at its end, whether a delimiter
    could not be read). A heredoc is (delimiter, tabs stripped from its end line, whether its body is quoted)."""
    opened, at = [], 0
    while at < len(line):
        char = line[at]
        if quote == "'":
            quote = "" if char == "'" else quote
        elif quote:
            if char == "\\" and at + 1 < len(line):
                at += 1
            elif char == quote[-1]:
                quote = ""
        elif char == "\\":
            at += 1
        elif char in "'\"":
            quote = "$'" if char == "'" and line[at - 1:at] == "$" else char
        elif char == "#" and (at == 0 or line[at - 1] in " \t;&|()"):
            break
        elif line.startswith("<<<", at):
            at += 2
        elif line.startswith("<<", at):
            found = OPERATOR.match(line, at)
            if not found:
                return opened, quote, True
            dash, single, double, slash, word = found.groups()
            text = next(item for item in (single, double, word) if item is not None)
            opened.append((text, bool(dash), single is not None or double is not None or bool(slash)))
            at = found.end() - 1
        at += 1
    return opened, quote, False


def body(lines, start, heredoc):
    """Return the index just past the heredoc's end line (or the end of the command) from the first body line."""
    delimiter, dash, _ = heredoc
    for at in range(start, len(lines)):
        if (lines[at].lstrip("\t") if dash else lines[at]) == delimiter:
            return at + 1
    return len(lines)


def without_data_heredocs(command, python=False):
    """Return the command with the body of each heredoc removed that a plain reader (cat, tee...) takes alone on a
    top-level line, and with python=True those python, `git commit` and `gh <noun> <verb>` take (a program or a
    message): the text of such a body is data. A quoted delimiter's body
    goes; an unquoted one's goes only when it holds no $ or backtick (the shell would expand it). A heredoc fed to
    a shell or anything else, one that is not at the top level, a line with a pipe, a list, a substitution or a
    variable, and every line after an unreadable delimiter stay as they are."""
    lines, kept, quote, at, carried = command.split("\n"), [], "", 0, False
    while at < len(lines):
        line, top = lines[at], not quote and not carried
        kept.append(line)
        at += 1
        opened, quote, unreadable = scan(line, quote)
        carried = not quote and re.search(r"(?<!\\)(?:\\\\)*\\$", line) is not None
        if unreadable:
            return "\n".join(kept + lines[at:])
        data = top and not quote and len(opened) == 1 and line.count("<<") == 1 and (
            DATA_HEREDOC.match(line) or python and PYTHON_HEREDOC.match(line) and " -c" not in line)
        for heredoc in opened:
            end = body(lines, at, heredoc)
            if not (data and (heredoc[2] or not any(EXPANDS.search(item) for item in lines[at:end]))):
                kept.extend(lines[at:end])
            at = end
    return "\n".join(kept)
