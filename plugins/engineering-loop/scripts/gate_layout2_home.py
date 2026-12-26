"""Gate layout 2: recursive programs and the loop home variable (H5 split of gate_layout2.py)."""
import os
import re

import person_step

from gate_heredoc import write_hint
from gate_heredoc_data import without_data_heredocs
from gate_layout2_base import BUILT


RECURSIVE_PROGRAMS = frozenset({"tar", "bsdtar", "pax", "cpio", "rsync", "zip", "unzip", "7z", "7za", "tree", "scp"})
RECURSIVE_FLAGGED = frozenset({"cp", "mv", "grep", "egrep", "fgrep", "rgrep", "rg", "ag", "ack", "ls", "diff", "du",
                               "install", "chmod", "chown", "chgrp", "zgrep", "bzgrep"})  # with -r, -R or --recursive
SEARCHERS = frozenset({"find"})  # recursive, but only reads names unless it runs or writes something
FIND_ACTS = ("-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls")
RECURSIVE_FLAG = re.compile(r"^-[A-Za-z]*[rR][A-Za-z]*$|^--recursive$|^--directories=recurse$")
ARCHIVE_FLAG = re.compile(r"^-[A-Za-z]*a[A-Za-z]*$|^--archive$")  # cp -a, rsync -a, scp: recursive
HOME_ASSIGN = re.compile(r"(?<![\w-])ENGINEERING_LOOP_HOME=(\"[^\"]*\"|'[^']*'|\S*)")
HOME_DEFAULT = re.compile(r"\$\{ENGINEERING_LOOP_HOME:?=([^}]*)\}")  # ${X=v} and ${X:=v} assign when X is unset
HOME_UNSET = re.compile(r"(?:\bunset\b|\s-u|\s--unset(?:=|\s+)|\benv\s+-\w*i)\s*ENGINEERING_LOOP_HOME\b")
HOME_REFUSAL = ("loop settings: ENGINEERING_LOOP_HOME is the loop's own folder, with the grants a person gives; a "
                "command does not set it to another folder or unset it ({how}).")
HOME_WORD_REFUSAL = ("loop settings: {word} is the loop's home or a folder above it, and this command {does} "
                     "everything below it, the folder of the person's grants among it ({how}).")


def recursion(tokens):
    """Return what a simple command does to every file below the folders it names (a phrase), or '': a program that
    reads or writes a tree (tar, zip, rsync, find that acts), or an option that makes another one recurse."""
    if not tokens:
        return ""
    program = re.split(r"[/\\]", tokens[0])[-1].lower()
    program = re.sub(r"\.exe$", "", program)
    options = [token for token in tokens[1:] if token.startswith("-")]
    if program in RECURSIVE_PROGRAMS:
        return f"{program} reads or writes"
    if program in SEARCHERS:
        return "find acts on" if any(token in FIND_ACTS for token in tokens[1:]) else ""
    if program not in RECURSIVE_FLAGGED:  # -R means a repo to gh and -r a reverse to sort: only these programs recurse
        return ""
    flag = next((token for token in options if RECURSIVE_FLAG.match(token)
                 and (program != "ls" or "R" in token or token == "--recursive")), None)
    if flag is None and program in ("cp", "scp", "rsync"):
        flag = next((token for token in options if ARCHIVE_FLAG.match(token)), None)
    return f"{program} {flag} reads or writes" if flag else ""


STEP_SCRIPT = re.compile(r"check_backlog|project_run|project_step|loop_features")
HOME_VARIABLE = re.compile(r"(?<![\w-])(?:HOME|USERPROFILE)=")
COMPUTED_NAME = re.compile(r"\b(?:export|declare|typeset|readonly|env)\b[^;&|\n]*?\s(?:-\w+\s+)*"
                           r"[\"']?\S*(?:\$\{?\w+\}?|`[^`]*`|\$\([^)]*\))\S*=")
LOOP_NAME = re.compile(r"ENGINEERING_LOOP(?!_SPECS|_ITEM|_ALLOWED|_FEATURE)")
NAME_VERBS = re.compile(r"\b(?:eval|declare|typeset|printf\s+-v|read|export|unset|env|set|source)\b|(?:^|\s)\.\s")
DRIVER_NAMES = r"(?:ENGINEERING_LOOP_ALLOWED|ENGINEERING_LOOP_FEATURE|CLAUDE_PROJECT_DIR)"  # what the driver sets
DRIVER_SCRIPT = re.compile(r"run_in_checkout|run_in_worktree")
DRIVER_BUILT = re.compile(r"\bprintf\s+-v\s+" + DRIVER_NAMES + r"\b|\bread\b[^;&|\n]*\b" + DRIVER_NAMES + r"\b")
DRIVER_PREFIX = re.compile(r"(?<![\w-])" + DRIVER_NAMES + "=")
SHELL_FUNCTION = re.compile(r"\(\s*\)\s*\{|\bfunction\s+\w+")
DRIVER_REFUSAL = ("loop settings: {how} sets what the driver sets for an item session (ENGINEERING_LOOP_ALLOWED, "
                  "ENGINEERING_LOOP_FEATURE, CLAUDE_PROJECT_DIR) by printf -v, read or a function's prefix, and runs "
                  "run_in_checkout.py or run_in_worktree.py: run the script without setting them.")
EXPANSION_OF_HOME = re.compile(r"\$\{?ENGINEERING_LOOP_HOME\}?")
# a read of any loop variable: $NAME, ${NAME}, ${#NAME}, ${NAME+x}, ${NAME:+x}, ${NAME-x}, ${NAME:-x} (a default that
# holds no $ or backtick); ${NAME=x}, ${NAME:=x} assign and are not matched (HOME_DEFAULT judges the home's)
READ_OF_LOOP = re.compile(r"\$\{#?ENGINEERING_LOOP\w*(?::?[-+][^}$`]*)?\}|\$ENGINEERING_LOOP\w*")


MESSAGE_TEXT = re.compile(r"""(\s(?:-m|--message|--body|-b|--title|-t|--notes)(?:=|\s+))(?:"[^"$`\\]*"|'[^']*')""")


SEARCH_TEXT = re.compile(
    r"""(?<![\w-])((?:grep|egrep|fgrep|rg|ag|ack|echo|printf)(?:\s+-[-\w=]+)*\s+|--grep(?:=|\s+))"""
    r"""(?:"[^"$`\\]*"|'[^']*')""")
RUNS_TEXT = re.compile(r"\b(?:eval|bash|sh|zsh|dash|ksh|source|exec|xargs|python[\d.]*|perl|ruby|node|ssh|su|sudo)\b|"
                       r"(?:^|\s)\.\s")


def without_messages(command):
    """Return the command with each quoted message that follows -m, --message, --body, --title or --notes (a commit's
    or a pull request's text, with no $ or backtick) and each quoted pattern or text a search or echo takes emptied:
    its words are prose, not commands. A command that also runs text (a shell, eval, xargs...) keeps its strings."""
    command = MESSAGE_TEXT.sub(lambda found: found.group(1) + '""', command)
    return command if RUNS_TEXT.search(command) else SEARCH_TEXT.sub(lambda found: found.group(1) + '""', command)


def home_override(command, how="a command"):
    """Return the refusal for a command that sets ENGINEERING_LOOP_HOME to another folder than the session's own, or
    unsets it, or builds its name (export $E=, ENGINEERING_LOOP_${X}HOME=, eval, declare, printf -v, env), or sets HOME
    or USERPROFILE in a command that mentions a person's step script."""
    hint = write_hint(command)
    command, prose = without_data_heredocs(command), without_messages(without_data_heredocs(command, python=True))
    own = os.path.realpath(person_step.home())
    found = []
    for value in HOME_ASSIGN.findall(command) + HOME_DEFAULT.findall(command):
        value = value.strip("\"'")
        if BUILT.search(value) or not value or os.path.realpath(os.path.expanduser(value)) != own:
            found.append(value)
    bare = READ_OF_LOOP.sub("", EXPANSION_OF_HOME.sub("", prose))  # a mention in python's data is no command
    if DRIVER_SCRIPT.search(command) and (DRIVER_BUILT.search(prose)
                                          or SHELL_FUNCTION.search(prose) and DRIVER_PREFIX.search(prose)):
        return [DRIVER_REFUSAL.format(how=how)]
    if found or HOME_UNSET.search(command) or COMPUTED_NAME.search(command) \
            or LOOP_NAME.search(bare) and NAME_VERBS.search(bare) and not (HOME_ASSIGN.search(command) and not found) \
            or HOME_VARIABLE.search(command) and STEP_SCRIPT.search(command):
        return [HOME_REFUSAL.format(how=how) + hint]
    return []
