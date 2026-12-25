"""The command texts a shell is given on its standard input: heredocs, here-strings and printed words piped to it.

Each text is read once, left to right: a guard that runs into its time limit guards nothing.
"""
import re
import shlex

from gate_heredoc import heredocs
from gate_once import once

SHELL = re.compile(r"(?:[\w./-]*/)?(?:bash|sh|zsh|dash|ksh)")
# a word with its quotes (one never closed runs to the end, so nothing is read twice), or an operator
TOKEN = re.compile(r"""<<<|<<|\|\||&&|\d*>&|&>|>>|>\||[;&|()<>\n]|"""
                   r"""(?:'[^']*'?|"(?:[^"\\]|\\.)*"?|\\.|[^\s'";|&<>()\\])+""", re.DOTALL)
REDIRECTS = ("<", "<<", ">", ">>", ">|", "&>")
SHELL_C = re.compile(r"-\w*c\w*")


def value(word):
    """Return the word as the shell hands it on, or as written when its quoting cannot be read."""
    try:
        return " ".join(shlex.split(word))
    except ValueError:
        return word


def is_shell(word):
    """Say whether a word names a shell."""
    return bool(SHELL.fullmatch(word.strip("'\"")))


def piped_and_said(source):
    """Return (the texts printed into a shell or given as a here-string, the texts after a shell's -c)."""
    fed, handed = [], []
    printed, piped, here, shell_line, flagged, dash_c, last = None, None, [], False, False, False, ""
    for token in [*TOKEN.findall(source), "\n"]:
        if token in ("\n", ";", "&", "&&", "||", "|", "(", ")"):
            if token == "|":
                piped = printed
            elif token != "\n" or last != "|":
                piped = None
            if token == "\n":
                fed += [value(word) for word in here] if shell_line else []
                here, shell_line = [], False
            printed, flagged, dash_c = None, False, False
        elif token == "<<<":
            pass
        elif token not in REDIRECTS and not token.endswith(">&"):
            shell = is_shell(token)
            shell_line = shell_line or shell
            if last == "<<<":
                here.append(token)
            if dash_c:
                handed.append(value(token))
                dash_c = flagged = False
            elif flagged and token.startswith("-"):
                dash_c = bool(SHELL_C.fullmatch(token))
            else:
                flagged = shell
            if piped is not None and "=" not in token:
                if shell:
                    plain = [word for word in map(value, piped) if not word.startswith(("-", "%"))]
                    fed.append(" ".join(plain).replace("\\n", "\n"))
                piped = None
            if printed is not None:
                printed.append(token)
            elif token in ("echo", "printf"):
                printed = []
        last = token
    return fed, handed


def fed_texts(source):
    """Return each text a shell on this command may read as commands.

    A heredoc whose opening line names a shell is that shell's; when none does (a group or a pipe over two lines),
    every heredoc is taken. In an unquoted one the outer shell removes the backslash before a $.
    """
    bodies = []
    for start, end, _, quoted in heredocs(source):
        body = source[start:end] if quoted else source[start:end].replace("\\$", "$")
        opening = source[source.rfind("\n", 0, max(start - 1, 0)) + 1:start]
        bodies.append((any(map(is_shell, TOKEN.findall(opening))), body))
    found = [body for named, body in bodies if named] or [body for _, body in bodies]
    said, handed = piped_and_said(source)
    found += said
    for inner in handed:  # a shell -c text may itself feed a shell
        found += fed_texts(inner) if len(inner) < len(source) else []
    return [text for text in dict.fromkeys(found) if text.strip()]


def texts(source):
    """Return fed_texts(source), read once in one hook call, however many shells the line holds."""
    return list(once(("fed", source), lambda: tuple(fed_texts(source))))
