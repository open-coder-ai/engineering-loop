"""Gate: the shell constructs the gate does not read, refused unread, and the item session the driver marks."""
import os
import re

# The driver sets this in an item session's launch environment; the hook inherits it from the agent process, and a
# command the agent runs cannot change its parent's environment, so the agent cannot clear it from its shell.
ITEM_SESSION = "ENGINEERING_LOOP_ITEM_SESSION"
SHELLS = ("sh", "bash", "dash", "zsh", "ksh")
REFUSAL = ("the gate cannot read this command: {what} runs a command the gate does not see. Write the command out "
           "without it (a commit message goes in a file with git commit -F, or in a heredoc with a quoted "
           "delimiter: git commit -F - <<'EOF').")
POSITIONAL_REFUSAL = ("the gate cannot read this command: {shell} -c is given arguments after its script, which the "
                      "script reads as $0, $1 or \"$@\" and the gate does not see. Write the command out instead.")
NAMES = {"$(": "a command substitution $(...)", "`": "a backtick command substitution",
         "<(": "a process substitution <(...)", ">(": "a process substitution >(...)"}
WORD_BREAK = " \t\n;&|()<>"
HEREDOC = re.compile(r"<<(-?)[ \t]*((?:[^\s;&|()<>'\"\\]|\\.|'[^']*'|\"[^\"]*\")+)")


def item_session():
    """Say whether this hook runs in an item session the driver started: every repo then counts as known."""
    return os.environ.get(ITEM_SESSION) == "1"


def body_constructs(body):
    """Return the substitutions that run in a heredoc body whose delimiter is not quoted: $( and backticks."""
    found, index = [], 0
    while index < len(body):
        if body[index] == "\\":
            index += 2
            continue
        if body.startswith("$(", index) or body[index] == "`":
            found.append("$(" if body[index] == "$" else "`")
        index += 1
    return found


def heredoc_bodies(text, end, pending):
    """Read the heredoc bodies that start after the newline at end; return (constructs found, index after them)."""
    found, index = [], end + 1
    for strip, delimiter, quoted in pending:
        lines = []
        while index < len(text):
            stop = text.find("\n", index)
            stop = len(text) if stop < 0 else stop
            line = text[index:stop]
            index = stop + 1
            if (line.lstrip("\t") if strip else line) == delimiter:
                break
            lines.append(line)
        found += [] if quoted else body_constructs("\n".join(lines))
    return found, index


def constructs(text):
    """Return each shell construct in a command text that runs a command the gate does not read.

    $( and backticks unquoted or in double quotes, <( and >( unquoted, and both in the body of a heredoc whose
    delimiter is not quoted. Text in single quotes, in $'...', after a comment # or in a quoted heredoc is literal.
    """
    found, index, quote, pending, size = [], 0, None, [], len(text)
    start = True
    while index < size:
        char = text[index]
        if quote in ("'", "$'"):
            if quote == "$'" and char == "\\":
                index += 2
                continue
            quote = None if char == "'" else quote
            index += 1
            continue
        if char == "\\":
            index += 2
            start = False
            continue
        if quote == '"':
            if char == '"':
                quote = None
            elif text.startswith("$(", index) or char == "`":
                found.append("$(" if char == "$" else "`")
            index += 1
            continue
        if char == "\n" and pending:
            more, index = heredoc_bodies(text, index, pending)
            found, pending, start = found + more, [], True
            continue
        if char == "#" and start:
            stop = text.find("\n", index)
            index = size if stop < 0 else stop
            continue
        if text.startswith("$'", index):
            quote, index, start = "$'", index + 2, False
            continue
        if char in "'\"":
            quote = char
        elif text.startswith("$(", index) or char == "`":
            found.append("$(" if char == "$" else "`")
        elif text.startswith(("<(", ">("), index):
            found.append(text[index:index + 2])
        elif text.startswith("<<", index) and not text.startswith("<<<", index):
            heredoc = HEREDOC.match(text, index)
            if heredoc:
                word = heredoc.group(2)
                delimiter = re.sub(r"\\(.)", r"\1", re.sub(r"'([^']*)'|\"([^\"]*)\"", r"\1\2", word))
                pending.append((heredoc.group(1) == "-", delimiter, bool(re.search(r"['\"\\]", word))))
                index, start = heredoc.end(), False
                continue
        start = char in WORD_BREAK
        index += 1
    return list(dict.fromkeys(found))


def refusals(command):
    """Return the refusal for a command text with a construct the gate does not read, else an empty list."""
    found = constructs(command)
    return [REFUSAL.format(what=", ".join(NAMES[item] for item in found))] if found else []


def shell_arguments(rest):
    """Return (index of the first word after a shell's options, whether -c was given): as loop_gate reads them."""
    index, command = 0, False
    while index < len(rest):
        token = rest[index]
        if token == "--":
            index += 1
            break
        if len(token) < 2 or token[0] not in "-+":
            break
        index += 1
        if token.startswith("--"):
            index += 1 if token in ("--rcfile", "--init-file") else 0
            continue
        for letter in token[1:]:
            index += 1 if letter in "oO" else 0
            command = command or letter == "c" and token[0] == "-"
    return index, command


def positional(tokens, program_name):
    """Return the shell's name when the words are sh|bash|dash|zsh|ksh -c SCRIPT with arguments after it, else None."""
    name = program_name(tokens[0]) if tokens else ""
    if name not in SHELLS:
        return None
    index, command = shell_arguments(tokens[1:])
    return name if command and index + 1 < len(tokens) - 1 else None
