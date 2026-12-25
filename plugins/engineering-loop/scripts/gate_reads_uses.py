"""Gate: where a reader's output may land (a whole argument of echo, a message, a variable, an ordinary git or gh
argument), for gate_unread."""
import os
import re

from gate_reads import before_word, lists_paths, pipeline, sent_on
from gate_reads_forms import command_end, command_start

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


LAUNCHERS = ("unshare", "strace", "ltrace", "sudo", "env", "nice", "nohup", "setsid", "setpriv", "runuser", "chroot",
             "exec", "command", "time", "stdbuf", "ionice", "prlimit", "nsenter")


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

def assigned_to(text, sub, breaks):
    """Return the name of the variable a substitution is the whole value of, in a plain assignment (name=$(...)) that
    sends its output nowhere else and whose variable no later word of the command runs, passes to a shell, a wrapper,
    git or gh, or sends on; else None. A lowercase name only: git and the shell read their own names (GIT_*, PATH)."""
    start, end, quoted = sub["start"], sub["end"], sub["quoted"]
    if sub["body"]:
        return None
    begin = command_start(breaks, start) + 1
    found = re.fullmatch(r"\s*(?:(?:do|then|else|\{|!)\s+)*([a-z][a-z0-9_]*)=\"?", text[begin:start])
    stop = command_end(breaks, end + quoted, len(text))
    if not found or text[end + quoted:stop].strip() or sent_on(text, start, end, quoted, breaks):
        return None
    name = found.group(1)
    if "${" + name + "@" in text:  # ${name@P} runs what the value says
        return None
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
    if not re.match(r"\s*g(?:it|h)\s", sub["inner"]):  # a cheap look first: reading the words before costs a split
        return None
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

def program_word(text, start, end, quoted, breaks):
    """Say whether a whole word is the program its command runs: the first word, or the first after a launcher."""
    found = before_word(text, start, end, quoted, breaks)
    return found is not None and not found[1] and (not found[0] or found[0][0] in LAUNCHERS and all(
        word.startswith("-") or word == found[0][0] for word in found[0]))
