"""Shell words: split a command line into words and read program names, subcommands and options."""
import os
import posixpath
import re
import shlex
import gate_readings
import gate_wrappers
from gate_base import EXPANSION, GIT_VALUE_FLAGS, SHELLS, WINDOWS, TickingText, tick
from gate_once import once


ASSIGN = re.compile(r"^([A-Za-z_]\w*)=(.*)$", re.DOTALL)


VARIABLE = re.compile(r"\$(?:(\w+)|\{(\w+)\})")


PROGRAM_SUFFIX = re.compile(r"\.(?:exe|cmd|bat)$", re.IGNORECASE)


WINDOWS_PATH_CHAR = re.compile(r"[\w.@%+=:,-]")


def program_name(token):
    """Return the program a word names: no folders (/ or \\), no .exe, .cmd or .bat; lower case when it had one, and
    always for git and gh (a case-insensitive file system runs GIT and Gh as git and gh)."""
    tick()
    name = re.split(r"[/\\]", token)[-1]
    bare = PROGRAM_SUFFIX.sub("", name)
    return bare.lower() if bare != name or WINDOWS or bare.lower() in ("git", "gh") else bare


def windows_word(text, index):
    """Say whether the unquoted word around a backslash looks like a Windows path (bash drops it elsewhere)."""
    start, end = index, index
    tick()
    while start > 0 and not (text[start - 1].isspace() or text[start - 1] in ";&|()<>"):
        start -= 1
    while end < len(text) and not (text[end].isspace() or text[end] in ";&|()<>"):
        end += 1
    word = text[start:end]
    if re.search(r"(?:^|=)(?:[A-Za-z]:\\|\\\\|\.\.?\\)", word):
        return True
    parts = [part for part in word.split("\\") if part]
    return len(parts) >= 2 and ("/" in word or any("." in part for part in parts))


def keep_backslashes(text):
    """Double each unquoted backslash that is part of a Windows path, so the shell reading drops none of them.

    A backslash before a quote, a backslash, a semicolon, a space or another shell character keeps its shell meaning.
    """
    out, quote, index = [], None, 0
    while index < len(text):
        tick()
        char = text[index]
        if quote:
            if char == "\\" and quote == '"':
                out.append(text[index:index + 2])
                index += 2
                continue
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "\\":
            following = text[index + 1:index + 2]
            starts = index == 0 or text[index - 1].isspace() or text[index - 1] in ";&|()<>"
            if starts and following == "\\" and WINDOWS_PATH_CHAR.match(text[index + 2:index + 3] or " "):
                out.append("\\" * 4)
                index += 2
                continue
            if WINDOWS_PATH_CHAR.match(following or " ") and windows_word(text, index):
                out.append("\\")
        out.append(char)
        index += 1
    return "".join(out)


def split_words(text, windows=None):
    """Return a shell fragment split into words; raise ValueError when its quoting cannot be read.

    On Windows (or with windows set) a backslash that is part of a path stays in the word.
    """
    windows = gate_readings.keeps_backslashes(WINDOWS) if windows is None else windows
    lexer = shlex.shlex(TickingText(keep_backslashes(text) if windows else text), posix=True)
    lexer.whitespace_split, lexer.commenters = True, ""  # what shlex.split sets
    return list(lexer)


def words(text, windows=None):
    """Return a shell fragment split into words; whitespace-split when its quoting cannot be read."""
    windows = gate_readings.keeps_backslashes(WINDOWS) if windows is None else windows
    return list(once(("words", text, windows), lambda: tuple(split_or_spaced(text, windows))))


def split_or_spaced(text, windows):
    """Return words' answer, split afresh."""
    try:
        return split_words(text, windows)
    except ValueError:
        return text.split()


def comment_at(text, index):
    """Say whether the # at index starts a shell comment: it begins a word (after a space, ; & | or a parenthesis)."""
    if text[index] != "#":
        return False
    if index == 0:
        return True
    slashes = len(text[:index - 1]) - len(text[:index - 1].rstrip("\\"))
    return text[index - 1] in " \t\n;&|()" and slashes % 2 == 0


def uncommented(line):
    """Return a line without its trailing shell comment; a # inside quotes or in the middle of a word is no comment."""
    quote, index = None, 0
    while index < len(line):
        tick()
        char = line[index]
        if char == "\\" and quote != "'":
            index += 1
        elif quote:
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif comment_at(line, index):
            return line[:index]
        index += 1
    return line


def expand(word, variables, home=False):
    """Return the word with $NAME and ${NAME} filled from the command's own assignments and the environment."""
    def fill(found):
        value = variables.get(found.group(1) or found.group(2), os.environ.get(found.group(1) or found.group(2)))
        return found.group(0) if value is None else value
    word = VARIABLE.sub(fill, word)
    return os.path.expanduser(word) if home else word


def shell_arguments(rest):
    """Return (index of the first word after a shell's options, whether -c was given, whether -s was given)."""
    index, command, stdin = 0, False, False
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
            stdin = stdin or letter == "s" and token[0] == "-"
    return index, command, stdin


def inner_command(tokens):
    """Return the command text a shell -c or an eval runs, or None when the words are neither."""
    program, rest = program_name(tokens[0]), tokens[1:]
    if program == "eval":
        return " ".join(rest)
    launched = gate_wrappers.launcher_command(tokens, program_name)
    if launched is not None:
        return launched
    if program in SHELLS:
        index, command, _ = shell_arguments(rest)
        if command and index < len(rest):
            return rest[index]
    return None


def subcommand(tokens, value_flags):
    """Return (index of the first word that is not a flag or a flag's value, that word); (len, None) when none."""
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token in value_flags:
            index += 2
        elif token.startswith("-"):
            index += 1
        else:
            return index, token
    return len(tokens), None


def option_pairs(options):
    """Return (flag, value) for each option of git itself that takes a value: -C and -c attached or apart, --x=y."""
    pairs, index = [], 0
    while index < len(options):
        token = options[index]
        index += 1
        flag, value = token, None
        if token.startswith("--"):
            flag, _, value = token.partition("=") if "=" in token else (token, "", None)
        elif token[:2] in ("-C", "-c") and len(token) > 2:
            flag, value = token[:2], token[2:]
        if flag in GIT_VALUE_FLAGS:
            if value is None and index < len(options):
                value, index = options[index], index + 1
            if value is not None:
                pairs.append((flag, value))
    return pairs


def drive_path(value):
    """Return a Git Bash drive path /c/x as C:/x on Windows; any other value, and any value elsewhere, unchanged.

    A path from / with a . or .. part is folded as text first: /tmp/../d/x names the drive path /d/x."""
    path = value
    if os.name == "nt" and value.startswith("/") and {".", ".."} & set(value.split("/")):
        path = posixpath.normpath(value) + ("/" if value.endswith("/") else "")
    found = re.match(r"/([A-Za-z])(?:/(.*))?$", path, re.DOTALL) if os.name == "nt" else None
    return f"{found.group(1).upper()}:/{found.group(2) or ''}" if found else value


def git_folder(cwd, tokens):
    """Return (the folder a git command acts on, whether it was readable): each -C, then --work-tree or --git-dir."""
    folder, work_tree, git_dir, resolved = cwd, None, None, True
    for token, value in option_pairs(tokens):
        if token in ("-C", "--work-tree", "--git-dir") and value:
            value = drive_path(os.path.expanduser(value))
            if EXPANSION.search(value):
                resolved = False
            elif token == "-C":
                folder = os.path.join(folder, value)
            elif token == "--work-tree":
                work_tree = value
            else:
                git_dir = value.rstrip("/\\")
    if work_tree:
        return os.path.realpath(os.path.join(folder, work_tree)), resolved
    if git_dir:
        path = os.path.realpath(os.path.join(folder, git_dir))
        return (os.path.dirname(path) if os.path.basename(path) == ".git" else path), resolved
    return folder, resolved


def cd_target(tokens):
    """Return the folder a cd or pushd names, past its options and a --; None when it names none."""
    rest = tokens[1:]
    for index, token in enumerate(rest):
        if token == "--":
            return rest[index + 1] if index + 1 < len(rest) else None
        if not token.startswith("-") or token == "-":
            return token
    return None
