"""Gate: the commands a substitution may run, the values the gate computes itself, and where a reader's output lands."""
import os
import posixpath
import re
import shlex
import subprocess

import loop_paths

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
GH_TEXT = ("--body", "-b", "--title", "-t")  # the text of a gh pull request or issue, or of a comment on one
GH_WRITES = (["pr", "create"], ["pr", "edit"], ["pr", "comment"], ["issue", "create"], ["issue", "comment"])
LEADS = ("--message=", "--body=", "--title=", "-m", "-b", "-t")
HEX = "0" * 40
# What, in the same command, can change what a name runs or how a word splits: then no substitution is read.
SHADOWS = re.compile(r"(?:^|[\s;&|(){}])function\s+\S|[^\s;&|()<>'\"$`=]+[ \t]*\([ \t]*\)|"
                     r"(?:^|[;&|(){}\n]|\b(?:then|do|else)\b)\s*(?:\w+=\S*\s+)*(?:builtin\s+|command\s+)?"
                     r"(?:alias|source|\.|enable|hash|shopt|set\s+[-+]o)(?=[\s;&|]|$)|"
                     r"(?:^|[\s;&|(){}])(?:(?:export|declare|typeset|local|readonly)\s+(?:-\w+\s+)*)?"
                     r"(?:PATH|BASH_ENV|ENV|IFS)\+?=|\bexport\s+(?:[-\w]+\s+)*?(?:PATH|BASH_ENV|ENV|IFS)\b|"
                     r"BASH_FUNC_|%%|=['\"]?[ \t]*\([ \t]*\)")
LISTERS = (["git", "ls-files"], ["git", "diff"], ["git", "ls-tree"])  # git's own path listings, for a for loop
UNSAFE_OPTION = ("--output", "--ext-diff", "--textconv", "-O", "--open-files-in-pager", "--exec")
RUNS_VARIABLE = r"(?:^|[;&|\n(!{{}}]|\b(?:do|then|else)\b)\s*(?:(?:env|command|exec|nohup|sudo|xargs|nice|time|" \
                r"timeout\s+\S+)\s+)*[\"']?\$\{{?{name}\b"
ECHOED = re.compile(r"(?:[A-Za-z0-9_./:@+,%=~-]|\$\w+|\$\{\w+\})+")
LAUNCHERS = ("unshare", "strace", "ltrace", "sudo", "env", "nice", "nohup", "setsid", "setpriv", "runuser", "chroot",
             "exec", "command", "time", "stdbuf", "ionice", "prlimit", "nsenter")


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
    """Return the commands of one command or a pipeline: no redirect but a quoted heredoc into cat, no ; && ||."""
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
            result = loop_paths.run_in(folder, words[1:], capture_output=True, text=True,
                                       encoding="utf-8", errors="replace", timeout=30, check=False)
        except (OSError, subprocess.SubprocessError, loop_paths.NotSet):
            return None
        found = result.stdout.rstrip("\n") if result.returncode == 0 else ""
    if not found or "\n" in found:
        return None
    if quoted:
        return None if set(found) & set('"$`\\') else found
    return found if LITERAL.match(found) else f"'{found}'" if "'" not in found else None


def before_word(text, start, end, quoted, breaks):
    """Return (the words before a whole word at text[start:end] in its command, its --flag= lead), else None."""
    if quoted:
        if text[start - 1:start] != '"' or text[end:end + 1] != '"':
            return None
        start, end = start - 1, end + 1
    lead = next((flag for flag in LEADS if text[:start].endswith(flag)), "")
    begin = max(spot for spot in breaks if spot < start) + 1
    if end < len(text) and text[end] not in " \t\n;&|)" or start - len(lead) > begin and \
            text[start - len(lead) - 1] not in " \t":
        return None
    try:
        return shlex.split(text[begin:start - len(lead)]), lead
    except ValueError:
        return None


def sent_on(text, start, end, quoted, breaks):
    """Say whether the command holding text[start:end] sends its output on: piped, redirected or in a subshell."""
    after = [spot for spot in breaks if spot >= end + quoted]
    stop = min(after) if after else len(text)
    begin = max(spot for spot in breaks if spot < start)
    if stop < len(text) and (text[stop] == "|" and text[stop + 1:stop + 2] != "|" or text[stop] == ")"
                             or text.startswith("&>", stop)) or begin >= 0 and text[begin] == "(":
        return True
    try:
        rest = shlex.split(text[end + quoted:stop])
    except ValueError:
        return True
    return any(">" in word for word in rest)


def lands(text, start, end, quoted, breaks):
    """Say whether a reader's output at text[start:end] is a whole argument of echo or printf whose output goes
    nowhere else, a commit or tag message, a gh pull request's or issue's text, or a for loop's list."""
    found = before_word(text, start, end, quoted, breaks)
    if found is None or sent_on(text, start, end, quoted, breaks):
        return False
    before, lead = found
    if not before or any(">" in word or "<" in word for word in before):  # a redirect's file is no argument
        return False
    if before[0] in LANDS and not lead:
        return not (before[0] == "printf" and any(word.startswith("-v") for word in before))
    if before[0] == "gh" and before[1:3] in GH_WRITES:
        return lead in ("--body=", "--title=", "-b", "-t") or not lead and before[-1] in GH_TEXT
    return before[0] == "git" and bool({"commit", "tag"} & set(before)) and (
        lead in ("--message=", "-m") or not lead and before[-1] in MESSAGE)


def lists_paths(inner):
    """Say whether a substitution is only git's own listing of paths: ls-files, diff or ls-tree naming only paths."""
    commands = pipeline(inner)
    if not commands or len(commands) != 1 or commands[0][:2] not in LISTERS:
        return False
    words, args = commands[0], commands[0][2:]
    named = {"diff": ("--name-only", "--name-status"), "ls-tree": ("--name-only",)}.get(words[1])
    plain = [arg.replace("*", "").replace("?", "") or "x" for arg in args]  # a pathspec glob names paths too
    return (not named or bool(set(named) & set(args))) and all(
        LITERAL.match(word) and not arg.startswith(UNSAFE_OPTION) for word, arg in zip(plain, args))


def for_list(text, sub, breaks):
    """Return None for no for loop's list, else whether it is git's path listing in a loop that keeps it in."""
    found = before_word(text, sub["start"], sub["end"], sub["quoted"], breaks)
    if not found or found[1] or found[0][:1] != ["for"] or len(found[0]) < 3 or found[0][2] != "in":
        return None
    name, end = found[0][1], sub["end"]
    closing = re.search(r"\bdone\b", text[end:])
    if not lists_paths(sub["inner"]) or not closing or not re.fullmatch(r"\w+", name):
        return False
    body, after = text[end:end + closing.start()], text[end + closing.end():].lstrip(" \t")
    begin = max(spot for spot in breaks if spot < sub["start"])
    if re.search(r"\b(?:for|while|until|select)\b", body) or begin >= 0 and text[begin] == "(":
        return False
    if after.startswith(("|", ">", "&>", ")")) and not after.startswith("||"):
        return False
    return not re.search(RUNS_VARIABLE.format(name=re.escape(name)), body)


def shadows(plain):
    """Say whether a command defines a function or alias, sources a file, changes the shell, or sets PATH or IFS."""
    return bool(SHADOWS.search(plain))


def same_words(inner):
    """Return (the words a substitution stands for, "program" or "anywhere"): which X, a fixed shape, echo WORDS."""
    commands = pipeline(inner)
    if not commands or not all(reads(command) for command in commands):
        return None
    last = commands[-1]
    if len(commands) == 1 and len(last) == 2 and last[0] == "which" or last[:2] in (["command", "-v"],) and \
            len(last) == 3 and len(commands) == 1:
        name = last[-1]
        return (name, "program") if LITERAL.match(name) and "/" not in name and not name.startswith("-") else None
    if len(commands) == 1 and last in (["date"], ["nproc"]):
        return ("Thu Jan 1 00:00:00 UTC 1970", "anywhere") if last == ["date"] else ("1", "anywhere")
    if last[0] == "wc" and len(last) == 2 and last[1] in ("-l", "-c", "-w") and len(commands) > 1:
        return "1", "anywhere"
    if len(commands) == 1 and last[:2] == ["git", "merge-base"] and len(last) == 4 and all(
            LITERAL.match(word) and not word.startswith("-") for word in last[2:]):
        return HEX, "anywhere"
    revs = [word for word in last[2:] if word not in ("--verify", "-q", "--quiet", "--short")]
    if len(commands) == 1 and last[:2] == ["git", "rev-parse"] and len(revs) == 1 and LITERAL.match(revs[0]) \
            and not revs[0].startswith("-"):
        return (HEX[:7] if "--short" in last else HEX), "anywhere"
    words = inner.split()
    if len(commands) == 1 and words[:1] == ["echo"] and len(words) > 1 and not words[1].startswith("-") and all(
            ECHOED.fullmatch(word) for word in words[1:]):
        return " ".join(words[1:]), "anywhere"
    return None


def program_word(text, start, end, quoted, breaks):
    """Say whether a whole word is the program its command runs: the first word, or the first after a launcher."""
    found = before_word(text, start, end, quoted, breaks)
    return found is not None and not found[1] and (not found[0] or found[0][0] in LAUNCHERS and all(
        word.startswith("-") or word == found[0][0] for word in found[0]))
