"""Gate: the commands a substitution may run, the values the gate computes itself, and where a reader's output lands."""
import os
import posixpath
import re
import shlex
import subprocess

PUNCTUATION = ";&|<>()"
HEREDOC = re.compile(r"<<(-?)[ \t]*((?:[^\s;&|()<>'\"\\]|\\.|'[^']*'|\"[^\"]*\")+)")
PLAIN = ("cat", "head", "tail", "wc", "pwd", "date", "nproc", "basename", "dirname", "printf", "echo", "whoami",
         "uname", "which", "type")
GIT_READS = ("rev-parse", "log", "show", "status", "describe", "merge-base", "rev-list", "ls-files", "symbolic-ref",
             "branch", "config")
GIT_OPTION = re.compile(r"^(?:-\d+|-[nqs]|--(?:oneline|short|abbrev-ref|show-toplevel|show-current|show-prefix|"
                        r"show-cdup|git-dir|git-common-dir|absolute-git-dir|is-inside-work-tree|verify|quiet|"
                        r"porcelain(?:=v[12])?|name-only|tags|always|get|symbolic-full-name|count|first-parent)|"
                        r"--(?:format|pretty|abbrev|max-count|date)=.*)$", re.DOTALL)
# The values the gate works out itself, in the folder the command starts in, and then reads as if written literally.
VALUES = (("pwd",), ("nproc",), ("git", "rev-parse", "--show-toplevel"), ("git", "rev-parse", "--abbrev-ref", "HEAD"),
          ("git", "rev-parse", "--git-dir"), ("git", "rev-parse", "--show-prefix"), ("git", "branch", "--show-current"),
          ("git", "symbolic-ref", "--short", "HEAD"))
LITERAL = re.compile(r"^[A-Za-z0-9_./:@+,%=~-]+$")
LANDS = ("echo", "printf")  # a reader's output may be a whole argument of these, or a commit or tag message
MESSAGE = ("-m", "--message")


def reads(words):
    """Say whether one command only reads: a plain reader, or git rev-parse, log, status and the like, plainly."""
    name, rest = words[0], words[1:]
    if name == "command":
        return rest[:1] in (["-v"], ["-V"])
    if name in PLAIN:
        return name != "date" or all(word.startswith("+") or word in ("-u", "--utc") for word in rest)
    if name != "git" or not rest or rest[0] not in GIT_READS:
        return False
    word, args = rest[0], rest[1:]
    if not all(GIT_OPTION.match(arg) or not arg.startswith("-") for arg in args):
        return False
    if word in ("branch", "config"):
        return args == ["--show-current"] if word == "branch" else args[:1] == ["--get"] and len(args) == 2
    return word != "symbolic-ref" or len([arg for arg in args if not arg.startswith("-")]) <= 1


def pipeline(inner):
    """Return the commands of a substitution's text that is one command or a pipeline, else None.

    No redirect but a heredoc with a quoted delimiter into cat (its body is already taken out); no ; && || or &.
    """
    if any(not re.search(r"['\"\\]", found.group(2)) for found in HEREDOC.finditer(inner)):
        return None
    try:
        lexer = shlex.shlex(inner.replace("\n", " ; "), posix=True, punctuation_chars=PUNCTUATION)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return None
    while tokens and tokens[-1] == ";":  # the line end after the heredoc operator, or before the closing paren
        tokens.pop()
    commands, index = [[]], 0
    while index < len(tokens):
        token = tokens[index]
        if token == "|":
            commands.append([])
        elif token in ("<<", "<<-") and commands[-1][:1] == ["cat"] and index + 1 < len(tokens):
            index += 1
        elif set(token) <= set(PUNCTUATION):
            return None
        else:
            commands[-1].append(token)
        index += 1
    return commands if all(commands) else None


def sort(inner):
    """Return "value" for a substitution the gate computes, "read" for one that only reads, None for any other."""
    commands = pipeline(inner)
    if not commands or not all(reads(command) for command in commands):
        return None
    one = commands[0]
    if len(commands) == 1 and (tuple(one) in VALUES or one[0] in ("basename", "dirname") and len(one) == 2
                               and LITERAL.match(one[1])):
        return "value"
    return "read"


def value(inner, folder, quoted):
    """Return the text a value substitution gives in the folder, written so the shell reads it literally, else None."""
    words = pipeline(inner)[0]
    if words[0] == "pwd":
        found = os.path.abspath(folder)
    elif words[0] == "nproc":
        found = str(os.cpu_count() or 1)
    elif words[0] in ("basename", "dirname"):
        found = getattr(posixpath, words[0])(words[1].rstrip("/") or "/") or "."
    else:
        try:
            result = subprocess.run(["git", "-C", folder, *words[1:]], capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=30, check=False)
        except (OSError, subprocess.SubprocessError):
            return None
        found = result.stdout.rstrip("\n") if result.returncode == 0 else ""
    if not found or "\n" in found:
        return None
    if quoted:
        return None if set(found) & set('"$`\\') else found
    return found if LITERAL.match(found) else f"'{found}'" if "'" not in found else None


def lands(text, start, end, quoted, breaks):
    """Say whether a reader's output at text[start:end] is a whole argument of echo or printf, or a -m message."""
    if quoted:
        if text[start - 1:start] != '"' or text[end:end + 1] != '"':
            return False
        start, end = start - 1, end + 1
    lead = next((flag for flag in ("--message=", "-m") if text[:start].endswith(flag)), "")
    begin = max(spot for spot in breaks if spot < start) + 1
    if end < len(text) and text[end] not in " \t\n;&|)" or start - len(lead) > begin and \
            text[start - len(lead) - 1] not in " \t":
        return False
    try:
        before = shlex.split(text[begin:start - len(lead)])
    except ValueError:
        return False
    if not before or lead and before[0] != "git" or before[-1][-1:] in ("<", ">"):  # a redirect's file is no argument
        return False
    if before[0] in LANDS and not lead:
        return True
    return before[0] == "git" and bool({"commit", "tag"} & set(before)) and (bool(lead) or before[-1] in MESSAGE)
