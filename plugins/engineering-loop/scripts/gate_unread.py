"""Gate: the shell constructs the gate does not read, refused unread, and the item session the driver marks."""
import os
import re
import shlex

# The driver sets this in an item session's launch environment; the hook inherits it from the agent process, and a
# command the agent runs cannot change its parent's environment, so the agent cannot clear it from its shell.
ITEM_SESSION = "ENGINEERING_LOOP_ITEM_SESSION"
SHELLS = ("sh", "bash", "dash", "zsh", "ksh")
REFUSAL = ("the gate cannot read this command: {what} runs a command the gate does not see (inside one only plain "
           "readers such as cat, pwd or git rev-parse are read). Write the command out without it (a commit message "
           "goes in a file with git commit -F, or in a heredoc with a quoted delimiter: git commit -F - <<'EOF').")
POSITIONAL_REFUSAL = ("the gate cannot read this command: {shell} -c is given arguments after its script, which the "
                      "script reads as $0, $1 or \"$@\" and the gate does not see. Write the command out instead.")
NAMES = {"$(": "a command substitution $(...)", "`": "a backtick command substitution",
         "<(": "a process substitution <(...)", ">(": "a process substitution >(...)"}
WORD_BREAK = " \t\n;&|()<>"
HEREDOC = re.compile(r"<<(-?)[ \t]*((?:[^\s;&|()<>'\"\\]|\\.|'[^']*'|\"[^\"]*\")+)")


DEVNULL = re.compile(r"(?<![^\s;&|])(?:[12]?>\s*/dev/null|2>&1)(?![^\s;&|])")
PUNCTUATION = ";&|<>()"
PLAIN = ("cat", "head", "tail", "wc", "pwd", "date", "nproc", "basename", "dirname", "printf", "echo", "whoami",
         "uname", "which", "type")
GIT_READS = ("rev-parse", "log", "show", "status", "describe", "merge-base", "rev-list", "ls-files", "symbolic-ref",
             "branch", "config")
GIT_OPTION = re.compile(r"^(?:-\d+|-[nqs]|--(?:oneline|short|abbrev-ref|show-toplevel|show-current|show-prefix|"
                        r"show-cdup|git-dir|git-common-dir|absolute-git-dir|is-inside-work-tree|verify|quiet|"
                        r"porcelain(?:=v[12])?|name-only|tags|always|get|symbolic-full-name|count|first-parent)|"
                        r"--(?:format|pretty|abbrev|max-count|date)=.*)$", re.DOTALL)


def item_session():
    """Say whether this hook runs in an item session the driver started: every repo then counts as known."""
    return os.environ.get(ITEM_SESSION) == "1"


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


def reads_only(inner):
    """Say whether a substitution's text (heredoc bodies taken out) runs only commands that read: then it is read."""
    text = DEVNULL.sub(" ", inner).replace("\n", " ; ")
    try:
        lexer = shlex.shlex(text, posix=True, punctuation_chars=PUNCTUATION)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return False
    commands, index = [[]], 0
    while index < len(tokens):
        token = tokens[index]
        if token in (";", "&&", "||", "|"):
            commands.append([])
        elif token in ("<<", "<<-") and commands[-1][:1] == ["cat"] and index + 1 < len(tokens):
            index += 1  # a heredoc for cat: its body was taken out, and its quoting checked, by the scan
        elif set(token) <= set(PUNCTUATION) or "$(" in token or "`" in token:
            return False
        else:
            commands[-1].append(token)
        index += 1
    commands = [command for command in commands if command]
    return bool(commands) and all(reads(command) for command in commands)


def readable(kind, inner, nested):
    """Say whether a substitution is one the gate reads: arithmetic on numbers, or commands that only read."""
    if kind == "$((":
        return inner is not None and bool(re.fullmatch(r"\([\d\s+*/%()-]*\)", inner))
    return kind in ("$(", "`") and inner is not None and not nested and reads_only(inner)


def heredoc_bodies(text, end, pending):
    """Read the heredoc bodies after the newline at end; return (unread substitutions in them, index after them)."""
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
        found += [] if quoted else scan("\n".join(lines), body=True)[0]
    return found, index


def substitution(text, index):
    """Read the $(...), $((...)) or backtick at index; return (its kind, its text or None, unread in it, end)."""
    if text[index] == "`":
        stop = index + 1
        while stop < len(text) and text[stop] != "`":
            stop += 2 if text[stop] == "\\" else 1
        if stop >= len(text):
            return "`", None, [], len(text)
        nested, plain, _ = scan(re.sub(r"\\([`$\\])", r"\1", text[index + 1:stop]))
        return "`", plain, nested, stop + 1
    kind = "$((" if text.startswith("$((", index) else "$("
    nested, plain, stop = scan(text, index + 2, closing=True)
    if stop is None:
        return kind, None, nested, len(text)
    return kind, plain, nested, stop + 1


def scan(text, index=0, closing=False, body=False):
    """Return (unread constructs, the text with heredoc bodies and comments taken out, index of the closing paren).

    A $(...) or backtick is unread unless it only reads (readable); <( and >( always are; so is either in the body of
    a heredoc whose delimiter is not quoted. Single quotes, $'...', comments and quoted heredocs are literal text. A
    heredoc body (body) reads quotes as text. With closing, the scan stops at the paren that ends a $(...).
    """
    found, plain, quote, pending, depth, start = [], [], None, [], 0, True
    while index < len(text):
        char = text[index]
        if quote in ("'", "$'"):
            step = 2 if quote == "$'" and char == "\\" else 1
            quote = None if char == "'" and step == 1 else quote
            plain.append(text[index:index + step])
            index += step
            continue
        if char == "\\":
            plain.append(text[index:index + 2])
            index, start = index + 2, False
            continue
        if text.startswith("$(", index) or char == "`":
            kind, inner, nested, index = substitution(text, index)
            found += [] if readable(kind, inner, nested) else [kind[:2]]
            plain.append(" x ")
            continue
        if quote == '"' or body:
            quote = None if char == '"' and not body else quote
            plain.append(char)
            index += 1
            continue
        if char == "\n" and pending:
            more, index = heredoc_bodies(text, index, pending)
            found, pending, start = found + more, [], True
            plain.append("\n")
            continue
        if char == "#" and start:
            stop = text.find("\n", index)
            index = len(text) if stop < 0 else stop
            continue
        if closing and char == ")" and depth == 0:
            return found, "".join(plain), index
        if text.startswith("$'", index):
            quote, start = "$'", False
            plain.append("$'")
            index += 2
            continue
        heredoc = HEREDOC.match(text, index) if text.startswith("<<", index) and not text.startswith(
            "<<<", index) else None
        if heredoc:
            word = heredoc.group(2)
            delimiter = re.sub(r"\\(.)", r"\1", re.sub(r"'([^']*)'|\"([^\"]*)\"", r"\1\2", word))
            pending.append((heredoc.group(1) == "-", delimiter, bool(re.search(r"['\"\\]", word))))
            plain.append(text[index:heredoc.end()])
            index, start = heredoc.end(), False
            continue
        quote = char if char in "'\"" else quote
        found += [text[index:index + 2]] if text.startswith(("<(", ">("), index) else []
        depth += 1 if char == "(" else -1 if char == ")" else 0
        start = char in WORD_BREAK
        plain.append(char)
        index += 1
    return found, "".join(plain), None if closing else index


def constructs(text):
    """Return each construct in a command text that runs a command the gate does not read: $(, `, <( or >(."""
    return list(dict.fromkeys(scan(text)[0]))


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
