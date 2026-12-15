"""Gate: the commands a substitution may run, the values the gate computes itself, and where a reader's output lands."""
import os
import bisect
import posixpath
import re
import shlex
import subprocess

import gate_base_clock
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
# date's format, as a value the gate may stand in for anywhere: conversions and separators, no literal letter (a
# literal could spell a program's name), and no option but -u and -d STRING.
DATE_FORMAT = re.compile(r"^\+(?:%[-_0^#]?[A-Za-z%]|[-:_./ ,T0-9])+$")
TEXT_FILTERS = ("cut", "tr", "grep")  # read their input and write to stdout, whatever the options
ORDERERS = ("sort", "uniq")  # the same, without -o, --output, --compress-program and uniq's output file
MKTEMP_TEMPLATE = re.compile(r"^(?:/tmp/|/var/tmp/)?[A-Za-z0-9_.-]*X{3,}[A-Za-z0-9_.-]*$")
STAND_IN_TEMP = "/tmp/tmp.XXXXXXXXXX"
# What a variable that holds a reader's output may not reach: a command, a shell, a wrapper or a git or gh word.
RUNNERS = ("git", "gh", "eval", "source", ".", "sh", "bash", "dash", "zsh", "ksh", "env", "command", "exec", "nohup",
           "sudo", "xargs", "find", "parallel", "nice", "time", "timeout", "trap", "unshare", "setsid", "builtin")
KEPT = ("do", "then", "else", "if", "while", "until", "!", "{", "(")
ASSIGNED_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
GIT_PATH_USERS = ("diff", "log", "show", "blame", "status", "ls-files", "rm", "restore", "checkout", "reset")
GH_VIEWS = (("pr", "view"), ("pr", "checks"), ("pr", "diff"), ("issue", "view"), ("run", "view"), ("run", "watch"))
GH_LISTS = (("pr", "list"), ("issue", "list"), ("run", "list"))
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


def command_start(breaks, start):
    """Return the last break before start. breaks is sorted: scan adds each one as it reads on, in order."""
    return breaks[bisect.bisect_left(breaks, start) - 1]


def command_end(breaks, end, length):
    """Return the first break at or after end, else length."""
    index = bisect.bisect_left(breaks, end)
    return breaks[index] if index < len(breaks) else length


def reads(words):
    """Say whether one command only reads: a plain reader, or git rev-parse, log, status and the like, plainly."""
    name, rest = words[0], words[1:]
    if name == "command":
        return rest[:1] in (["-v"], ["-V"])
    if name in PLAIN:
        return name != "date" or dates(rest)
    if name == "mktemp":
        return bool(temp_template(rest) is not None)
    if name in TEXT_FILTERS:
        return True
    if name in ORDERERS:
        return not any(word.startswith(("--output", "--compress")) or word == "--" or (
            word.startswith("-") and not word.startswith("--") and "o" in word) for word in rest) and (
                name == "sort" or len([word for word in rest if not word.startswith("-")]) <= 1)
    if name != "git" or not rest or rest[0] not in GIT_READS:
        return False
    word, args = rest[0], rest[1:]
    if not all(GIT_OPTION.match(arg) or not arg.startswith("-") for arg in args):
        return False
    if word in ("branch", "config"):
        return args == ["--show-current"] if word == "branch" else args[:1] == ["--get"] and len(args) == 2
    return word != "symbolic-ref" or len([arg for arg in args if not arg.startswith("-")]) <= 1


def dates(rest):
    """Say whether the words after date only name a time to show: -u, -d STRING, and format words starting with +."""
    index = 0
    while index < len(rest):
        word = rest[index]
        if word in ("-d", "--date"):
            index += 1
            if index >= len(rest):
                return False
        elif not (word in ("-u", "--utc") or word.startswith(("+", "--date="))):
            return False
        index += 1
    return True


def date_value(rest):
    """Return the stand-in for a date that prints one formatted time (digits, names and separators), else None."""
    formats = [word for word in rest if word.startswith("+")]
    return "1" if dates(rest) and len(formats) == 1 and DATE_FORMAT.match(formats[0]) else None


def temp_template(rest):
    """Return the path mktemp makes when it is made under the temporary folder (the stand-in for it), else None."""
    flags = [word for word in rest if word.startswith("-")]
    named = [word for word in rest if not word.startswith("-")]
    if not set(flags) <= {"-d", "-t"} or len(named) > 1:
        return None
    if not named:
        return STAND_IN_TEMP
    if not MKTEMP_TEMPLATE.match(named[0]) or ".." in named[0]:
        return None
    return named[0] if named[0].startswith("/") else f"/tmp/{named[0]}" if "-t" in flags else None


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


def ticking_split(text):
    """Return shlex.split(text), counting each character read against the hook's clock (OutOfTime when it is spent)."""
    lexer = shlex.shlex(gate_base_clock.TickingText(text), posix=True)
    lexer.whitespace_split, lexer.commenters = True, ""
    return list(lexer)


def before_word(text, start, end, quoted, breaks):
    """Return (the words before a whole word at text[start:end] in its command, its --flag= lead), else None."""
    if quoted:
        if text[start - 1:start] != '"' or text[end:end + 1] != '"':
            return None
        start, end = start - 1, end + 1
    lead = next((flag for flag in LEADS if text[:start].endswith(flag)), "")
    begin = command_start(breaks, start) + 1
    if end < len(text) and text[end] not in " \t\n;&|)" or start - len(lead) > begin and \
            text[start - len(lead) - 1] not in " \t":
        return None
    try:
        return ticking_split(text[begin:start - len(lead)]), lead
    except ValueError:
        return None


def sent_on(text, start, end, quoted, breaks):
    """Say whether the command holding text[start:end] sends its output on: piped, redirected or in a subshell."""
    stop = command_end(breaks, end + quoted, len(text))
    begin = command_start(breaks, start)
    if stop < len(text) and (text[stop] == "|" and text[stop + 1:stop + 2] != "|" or text[stop] == ")"
                             or text.startswith("&>", stop)) or begin >= 0 and text[begin] == "(":
        return True
    try:
        rest = ticking_split(text[end + quoted:stop])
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


def assigned_to(text, start, end, quoted, breaks):
    """Return the name of the variable a substitution is the whole value of, in a plain assignment (name=$(...)) that
    sends its output nowhere else and whose variable no later word of the command runs, passes to a shell, a wrapper,
    git or gh, or sends on; else None. A lowercase name only: git and the shell read their own names (GIT_*, PATH)."""
    begin = command_start(breaks, start) + 1
    found = re.fullmatch(r"\s*(?:(?:do|then|else|\{|!)\s+)*([a-z][a-z0-9_]*)=\"?", text[begin:start])
    stop = command_end(breaks, end + quoted, len(text))
    if not found or text[end + quoted:stop].strip() or sent_on(text, start, end, quoted, breaks):
        return None
    name = found.group(1)
    if not ASSIGNED_NAME.match(name) or name.endswith("proxy") or bool(quoted) != text[start - 1:start].endswith('"'):
        return None
    for use in re.finditer(r"\$\{?" + re.escape(name) + r"\b", text):
        if begin <= use.start() < stop:
            continue
        spot = command_start(breaks, use.start())
        words = [word for word in text[spot + 1:use.start()].split() if word not in KEPT]
        while words and re.match(r"^\w+=", words[0]):
            words.pop(0)
        within = text[use.start() - 1:use.start()] == '"' and text[use.end():use.end() + 1] == '"'
        if not words or os.path.basename(words[0].lstrip("'\"")) in RUNNERS \
                or sent_on(text, use.start(), use.end(), within, breaks):
            return None
    return name


def argument_value(text, sub, breaks):
    """Return the word a substitution stands for when it is a whole argument of an ordinary git or gh command and its
    output cannot start an option or name a place: git's path listing after git add (or after -- of a command that
    takes paths), a gh list of pull requests, issues or runs after a gh command that only shows one; else None."""
    found = before_word(text, sub["start"], sub["end"], sub["quoted"], breaks)
    if found is None or found[1] or sent_on(text, sub["start"], sub["end"], sub["quoted"], breaks):
        return None
    before, inner = found[0], sub["inner"]
    if len(before) < 2 or any(">" in word or "<" in word for word in before):
        return None
    if before[0] == "git" and lists_paths(inner) and (before[1] == "add" or before[1] in GIT_PATH_USERS
                                                      and "--" in before[2:]):
        return "x"
    commands = pipeline(inner)
    if before[0] == "gh" and tuple(before[1:3]) in GH_VIEWS and commands and len(commands) == 1 and \
            commands[0][:1] == ["gh"] and tuple(commands[0][1:3]) in GH_LISTS:
        return "1"
    return None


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
    if text.find("for", command_start(breaks, sub["start"]) + 1, sub["start"]) < 0:
        return None
    found = before_word(text, sub["start"], sub["end"], sub["quoted"], breaks)
    if not found or found[1] or found[0][:1] != ["for"] or len(found[0]) < 3 or found[0][2] != "in":
        return None
    name, end = found[0][1], sub["end"]
    closing = re.search(r"\bdone\b", text[end:])
    if not lists_paths(sub["inner"]) or not closing or not re.fullmatch(r"\w+", name):
        return False
    body, after = text[end:end + closing.start()], text[end + closing.end():].lstrip(" \t")
    begin = command_start(breaks, sub["start"])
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
    if len(commands) == 1 and last[:1] == ["date"] and date_value(last[1:]):
        return date_value(last[1:]), "anywhere"
    if len(commands) == 1 and last[:1] == ["mktemp"] and temp_template(last[1:]):
        return temp_template(last[1:]), "anywhere"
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
