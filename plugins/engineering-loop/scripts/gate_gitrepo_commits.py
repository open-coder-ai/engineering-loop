"""Read the arguments and the message of a git commit, and the targets of a git reset."""
import os
import re
import stat
from gate_base import COMMIT_LONG_VALUES, COMMIT_VALUES, EXPANSION, UNREAD_REF, git


def operands(args, short_values="", long_values=()):
    """Return the words of a git command's arguments that are not options or an option's value; after -- all are."""
    found, index = [], 0
    while index < len(args):
        token = args[index]
        index += 1
        if token == "--":
            return found + args[index:]
        if token.startswith("--"):
            index += 1 if token in long_values else 0
        elif token.startswith("-") and len(token) > 1:
            for position, letter in enumerate(token[1:], 1):
                if letter in short_values:
                    index += 1 if position == len(token) - 1 else 0
                    break
        else:
            found.append(token)
    return found


PLAIN_LONG = ("--message", "--file", "--signoff", "--no-signoff", "--quiet", "--verbose", "--no-verbose", "--edit",
              "--no-edit", "--author", "--date", "--allow-empty", "--allow-empty-message", "--cleanup", "--no-verify",
              "--no-post-rewrite", "--gpg-sign", "--no-gpg-sign", "--status", "--no-status", "--trailer",
              "--template", "--dry-run", "--short", "--porcelain", "--long")
PLAIN_SHORT = "sqvnem" + COMMIT_VALUES.replace("c", "").replace("C", "").replace("t", "")
# git subcommands that leave the index as it is. Any other git command before the commit (an alias, `stage`, which is
# `add`, a script's own name) may stage, so the commit is read from the work tree.
KEEPS_INDEX = frozenset({"commit", "status", "log", "diff", "show", "branch", "fetch", "push", "tag", "remote",
                         "rev-parse", "ls-files", "ls-tree", "cat-file", "describe", "blame", "grep", "config",
                         "version", "help", "show-ref", "for-each-ref", "rev-list", "shortlog", "diff-tree",
                         "name-rev", "merge-base", "ls-remote", "var"})
STAGERS = frozenset({"add", "stage", "rm", "mv", "apply", "checkout", "restore", "reset", "stash", "merge",
                     "cherry-pick", "revert", "pull", "rebase", "switch", "am", "update-index", "read-tree", "clean"})
INSIDE_STAGER = re.compile(r"\bgit\b(?:[^;&|\n]|\\\n)*?\b(?:" + "|".join(sorted(STAGERS)) + r")\b")
GIT_WITH_VALUE = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--attr-source")


def stages_first(source):
    """Say whether a simple command of the line is a git command that may write the index: one the gate does not know
    to leave it alone (an alias, `stage`), or any word of a non-git command that names one (a shell -c). Read from the
    words, so a commit message that says "add" is no such command."""
    from gate_gitrepo import programs_flat  # noqa: PLC0415 - gate_gitrepo imports this module
    for tokens, _, text in programs_flat(source or ""):
        if os.path.basename(tokens[0]).removesuffix(".exe") != "git":
            if INSIDE_STAGER.search(text):  # a shell -c, xargs or env runs a git line the words do not show
                return True
            continue
        if any(token.startswith(("alias.", "-calias.")) for token in tokens):
            return True  # git -c alias.a=add a
        index = 1
        while index < len(tokens) and tokens[index].startswith("-"):
            index += 2 if tokens[index] in GIT_WITH_VALUE else 1
        if index >= len(tokens) or tokens[index] not in KEEPS_INDEX:
            return True
    return False


def index_only(args, source):
    """Say whether git commit's arguments commit the index alone: a plain commit, in a command staging nothing first.

    Anything else (-a, -i, -o, -p, a path, --amend, an option this reader does not know, git add or another index
    writer elsewhere in the command) is read as taking the work tree, as the gate always has."""
    if stages_first(source):
        return False
    index = 0
    while index < len(args):
        token = args[index]
        index += 1
        if token.startswith("--") and token != "--":
            flag, equals, _ = token.partition("=")
            if flag not in PLAIN_LONG:
                return False
            index += 1 if not equals and flag in COMMIT_LONG_VALUES else 0
        elif token.startswith("-") and len(token) > 1:
            letters = token[1:]
            taken = next((at for at, letter in enumerate(letters) if letter in COMMIT_VALUES), None)
            if any(letter not in PLAIN_SHORT for letter in letters[:taken]) or taken is not None and (
                    letters[taken] not in "mF"):
                return False
            if taken is not None and taken == len(letters) - 1:
                index += 1
        else:
            return False  # a path, or "--": a pathspec commit takes the work tree's version
    return True


def amends(args):
    """Say whether git commit's arguments ask for --amend (or a prefix git takes for it), read up to --."""
    index = 0
    while index < len(args):
        token = args[index]
        index += 1
        if token == "--":
            return False
        if token.startswith("--"):
            flag = token.partition("=")[0]
            if len(flag) >= 4 and "--amend".startswith(flag):
                return True
            index += 1 if token in COMMIT_LONG_VALUES else 0
        elif token.startswith("-") and len(token) > 1:
            letters = token[1:]
            taken = next((at for at, letter in enumerate(letters) if letter in COMMIT_VALUES), None)
            index += 1 if taken is not None and taken == len(letters) - 1 else 0
    return False


NONBLOCK = os.O_NONBLOCK if os.name != "nt" else 0  # reading a message file must never wait
MESSAGE_BYTES = 65536  # of a commit message file read for its subject
HEREDOC_OPERATOR = re.compile(r"(?<!<)<<-?\s*(['\"]?)(\w+)\1")
CAT_HEREDOC = re.compile(r"\$\(\s*cat\s*<<-?\s*(['\"]?)(\w+)\1")


def heredoc_subject(source, delimiter=None):
    """Return the first line of the body of the heredoc on the git commit line of a command text, else None."""
    lines = source.split("\n")
    for at, line in enumerate(lines):
        operator = HEREDOC_OPERATOR.search(line) if "commit" in line else None
        if operator and delimiter in (None, operator.group(2)):
            for body in lines[at + 1:]:
                if body.strip() == operator.group(2):
                    return None
                if body.strip():
                    return body.strip()
    return None


def commit_subject(args, source, folder):
    """Return the subject (first line) of the message the arguments of git commit give, or None when it is not readable.

    It is read from the first -m, a -F file (up to MESSAGE_BYTES, from folder), a heredoc fed to -F -, or the heredoc
    of a $(cat <<EOF) message. None when git takes the message from an editor, another commit (-C, -c, --fixup), a
    pipe, a variable or a command, a file the same command writes, or a file that is not there.
    """
    index, kind, value = 0, None, None
    while index < len(args) and kind is None:
        token = args[index]
        index += 1
        if token == "--":
            break
        if token.startswith("--"):
            flag, equals, rest = token.partition("=")
            if flag in ("--message", "--file"):
                kind = "m" if flag == "--message" else "F"
                value = rest if equals else args[index] if index < len(args) else None
            elif flag in ("--reuse-message", "--reedit-message", "--fixup", "--squash"):
                return None
            else:
                index += 1 if not equals and flag in COMMIT_LONG_VALUES else 0
        elif token.startswith("-") and len(token) > 1:
            letters = token[1:]
            taken = next((at for at, letter in enumerate(letters) if letter in COMMIT_VALUES), None)
            letter = letters[taken] if taken is not None else ""
            if letter in ("c", "C"):
                return None
            if letter in ("m", "F"):
                kind, value = letter, letters[taken + 1:] or (args[index] if index < len(args) else None)
            elif letter:  # -t takes a value this reader does not use
                index += 1 if taken == len(letters) - 1 else 0
    if value is None or kind is None:
        return None
    if kind == "F" and value == "-":
        text = heredoc_subject(source)
    elif kind == "F":
        if source.count(value) > 1:  # the same command may write the file
            return None
        path = os.path.join(folder, os.path.expanduser(value))
        try:  # a regular file only: a pipe, a device or a socket would block the read
            if not stat.S_ISREG(os.stat(path).st_mode):
                return None
            descriptor = os.open(path, os.O_RDONLY | NONBLOCK)
            with os.fdopen(descriptor, "rb") as handle:
                text = handle.read(MESSAGE_BYTES).decode("utf-8", "replace").strip().partition("\n")[0].strip()
        except OSError:
            return None
    else:
        cat = CAT_HEREDOC.match(value)
        text = heredoc_subject(source, cat.group(2)) if cat else value.strip().partition("\n")[0].strip()
    return None if text is None or "$" in text or "`" in text else text


def moves_head(args, where):
    """Say whether git reset's arguments move HEAD: no path is named and the target is a commit other than HEAD.

    A target the gate cannot resolve is read as git reads it: a path, so HEAD stays.
    """
    if "--" in args or any(token.startswith("--pathspec-from-file") for token in args):
        return False
    named = [token for token in args if not token.startswith("-")]
    if len(named) != 1:  # none: HEAD itself; two or more: a commit and paths
        return False
    if EXPANSION.search(named[0]) or UNREAD_REF.search(named[0]):
        return True
    target = (git(where, "rev-parse", "--verify", "--quiet", f"{named[0]}^{{commit}}", check=False) or "").strip()
    head = (git(where, "rev-parse", "--verify", "--quiet", "HEAD", check=False) or "").strip()
    return bool(target) and target != head


def short_flags(args):
    """Return the letters of the short options in the arguments, each bundle read up to a letter with a value."""
    found = set()
    for token in args:
        if token == "--":
            break
        if token.startswith("-") and not token.startswith("--"):
            for letter in token[1:]:
                found.add(letter)
                if letter in COMMIT_VALUES:
                    break
    return found
