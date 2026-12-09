"""Split a shell command line into words and commands for the loop gate."""
import gate_base
import gate_commands
import gate_config
import gate_layout2
import gate_lines
import gate_readings
import gate_step_env
import gate_unread
import gate_wrappers
import glob
import io
import os
import re
import shlex
from gate_base import (
    BUILT, CARRIED, COMMAND_ENV, ENV_SET, EXPANSION, GIT_VALUE_FLAGS, POSITIONAL, REDIRECTED, SCRIPT, SHELLS,
    STDIN_CONFIG, STDIN_GIT, STDIN_PUSH, STEP_ENV, UNPARSED, UNREAD_WORD, WINDOWS, WRAPPED, XARGS_SHELL,
)
from gate_ghwords import gh_repo, only_expansions


ASSIGN = re.compile(r"^([A-Za-z_]\w*)=(.*)$", re.DOTALL)


VARIABLE = re.compile(r"\$(?:(\w+)|\{(\w+)\})")


WRAPPERS = tuple(gate_wrappers.SPECS)


CONFIG_ENV = ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM", "HOME", "XDG_CONFIG_HOME", "GIT_DIR")


GIT_ENV = (("GIT_WORK_TREE", "--work-tree"), ("GIT_DIR", "--git-dir"))


XARGS_VALUES = ("-I", "-n", "-P", "-L", "-d", "-E", "-s", "-a", "-J", "--max-args", "--max-procs", "--delimiter",
                "--arg-file", "--max-lines", "--replace", "--eof", "--max-chars")


PARALLEL_VALUES = ("-j", "-n", "-N", "-S", "-a", "-I", "--jobs", "--max-args", "--sshlogin", "--arg-file", "--colsep")


FIND_RUNS = ("-exec", "-execdir", "-ok", "-okdir")


KEYWORDS = ("if", "then", "else", "elif", "do", "while", "until", "!", "{", "}")


REDIRECT = re.compile(r"&?(?:<<<|<<-?|>>|>\||<>|>|<)(?:&(\d+-?|-)?)?")


HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_]\w*)\1")


PROGRAM_SUFFIX = re.compile(r"\.(?:exe|cmd|bat)$", re.IGNORECASE)


WINDOWS_PATH_CHAR = re.compile(r"[\w.@%+=:,-]")


PROCESS_FILE = "/dev/fd/63"  # the file bash gives a <(...) or >(...) word


PLAIN_ENV = ("GIT_TERMINAL_PROMPT",)


CHECK_EVERY = 256  # units of work (a character, a piece of a command) between two looks at the hook's clock


WORK = [0]


def tick(weight=1):
    """Count units of reading work; every CHECK_EVERY of them look at the hook's clock, which raises OutOfTime when the
    time is spent (the command is then one the gate cannot read)."""
    WORK[0] += weight
    if WORK[0] >= CHECK_EVERY:
        WORK[0] = 0
        gate_base.check_clock()


class TickingText(io.StringIO):
    """The text a shell lexer reads, one character at a time, counting each read against the hook's clock."""

    def read(self, size=-1):
        """Return the next characters, as StringIO does, after counting the read."""
        tick()
        return super().read(size)


def program_name(token):
    """Return the program a word names: no folders (/ or \\), no .exe, .cmd or .bat; lower case when it had one."""
    tick()
    name = re.split(r"[/\\]", token)[-1]
    bare = PROGRAM_SUFFIX.sub("", name)
    return bare.lower() if bare != name or WINDOWS else bare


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


def ansi_quotes(text):
    """Return (start, end, kind) of each unquoted $'...' (ANSI-C) or $"..." (locale) word part in a command fragment."""
    found, quote, index = [], None, 0
    while index < len(text):
        tick()
        char = text[index]
        if char == "\\" and quote != "'":
            index += 2
            continue
        if quote:
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "$" and text[index + 1:index + 2] in ("'", '"'):
            kind, end = text[index + 1], index + 2
            while end < len(text) and text[end] != kind:
                end += 2 if text[end] == "\\" else 1
            found.append((index, end, kind))
            index = end
        index += 1
    return found


def redirect_end(command, index):
    """Return where the redirection that starts at index ends, its file or word included; a bare fd copy has none."""
    found = REDIRECT.match(command, index)
    end = found.end()
    if found.group(1):
        return end
    while end < len(command) and command[end] in " \t":
        end += 1
    if command[end:end + 1] == "(":
        return found.end()
    quote = None
    while end < len(command):
        tick()
        char = command[end]
        if quote:
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char.isspace() or char in ";|&()<>":
            break
        end += 1
    return end


def simple_commands(command):
    """Return (depth change, text, redirection targets) pieces: the command cut at unquoted ; && || | & newlines, ().

    Redirections (>file, 2>&1, &>file, |&) are left out of the text: they are not the command's arguments. The files
    an output redirection writes are kept, as the third item, for the check on the loop's git hooks.
    """
    pieces, text, quote, index, targets = [], "", None, 0, []
    while index < len(command):
        tick()
        char = command[index]
        if quote:
            if char == "\\" and quote == '"' and index + 1 < len(command):
                text += command[index:index + 2]
                index += 2
                continue
            if char == quote:
                quote = None
            text += char
        elif char in "'\"":
            quote = char
            text += char
        elif char == "\\" and index + 1 < len(command):
            text += command[index:index + 2]
            index += 1
        elif comment_at(command, index):
            end = command.find("\n", index)
            index = len(command) if end < 0 else end
            continue
        elif char in "<>" and command[index + 1:index + 2] == "(" and command[index - 1:index] != char:
            end = closing(command, index + 2)  # <(...) and >(...): commands of their own, one word of this command
            pieces += [(1, "", []), *simple_commands(command[index + 2:end]), (-1, "", [])]
            text += "" if command[:index].rstrip()[-1:] in ("<", ">") else PROCESS_FILE  # `< <(..)` is no word
            index = end + 1
            continue
        elif char in "<>" or char == "&" and command[index + 1:index + 2] == ">" and command[index - 1:index] != "&":
            text = re.sub(r"(?<!\S)\d+$", "", text)
            found, end = REDIRECT.match(command, index), redirect_end(command, index)
            written = command[found.end():end].strip() if ">" in found.group(0) and not found.group(1) else ""
            if written and not written.startswith("("):
                targets += words(written)[:1]
            index = end
            continue
        elif char == "&" and command[index - 1:index] == "|":
            pass
        elif char in ";|&\n()":
            pieces.append((0, text, targets))
            targets = []
            if char in "()":
                pieces.append((1 if char == "(" else -1, "", []))
            text = ""
        else:
            text += char
        index += 1
    pieces.append((0, text, targets))
    return pieces


def split_heredocs(command):
    """Return (the command with every heredoc body removed, those bodies): the lines are data, not commands.

    In a body whose delimiter is not quoted bash runs each $(...) and backtick, so those are kept as a line of
    their own after the command, where they are read like any other substitution.
    """
    kept, bodies, waiting, runs = [], [], [], []
    for line in command.split("\n"):
        tick()
        if waiting:
            if line.strip() == waiting[0][0]:
                waiting.pop(0)
            else:
                bodies.append(line)
                runs += heredoc_substitutions(line) if not waiting[0][1] else []
            continue
        kept.append(line)
        waiting = [(found.group(2), found.group(1)) for found in
                   HEREDOC.finditer(uncommented(line).replace("<<<", "   "))]
    kept += [": " + " ".join(f"$({text})" for text in runs)] if runs else []
    return "\n".join(kept), bodies


def heredoc_substitutions(line):
    """Return the $(...) and backtick commands bash runs in a line of an unquoted heredoc, where quotes are text."""
    masked = line.replace("'", "\x01").replace('"', "\x02")
    return [text.replace("\x01", "'").replace("\x02", '"') for text in substitutions(masked)]


def without_heredocs(command):
    """Return the command with every heredoc body removed."""
    return split_heredocs(command)[0]


def expand(word, variables, home=False):
    """Return the word with $NAME and ${NAME} filled from the command's own assignments and the environment."""
    def fill(found):
        value = variables.get(found.group(1) or found.group(2), os.environ.get(found.group(1) or found.group(2)))
        return found.group(0) if value is None else value
    word = VARIABLE.sub(fill, word)
    return os.path.expanduser(word) if home else word


def assigned(tokens):
    """Return {name: value} when the words only set variables (after an optional export), else None."""
    found = {}
    declared = tokens[:1] and tokens[0] in DECLARING  # all set a variable
    for token in [word for word in tokens[1:] if not word.startswith("-")] if declared else tokens:
        match = ASSIGN.match(token)
        if not match:
            return None
        found[match.group(1)] = match.group(2)
    return found or None


def unwrapped(tokens, env=None):
    """Return a simple command's words without leading shell keywords, wrappers, their flags and assignments.

    The NAME=value words it drops are noted in env when one is given.
    """
    while tokens:
        name = program_name(tokens[0])
        if tokens[0] in KEYWORDS or re.match(r"^\w+=", tokens[0]):
            match = ASSIGN.match(tokens[0])
            if match and env is not None:
                env[match.group(1)] = match.group(2)
            tokens = tokens[1:]
        elif tokens[0] == "function" and len(tokens) > 1:
            tokens = tokens[2:]
        elif name in WRAPPERS:
            rest = gate_wrappers.unwrap(name, tokens[1:], words)
            if rest is None:
                return [WRAPPED, name, *tokens[1:]]
            tokens = rest
        else:
            break
    return tokens


def settled(tokens, variables, env=None):
    """Return a command's words unwrapped, with its program word and every $NAME that is known filled in."""
    for _ in range(4):
        tokens = unwrapped(tokens, env)
        if not tokens or "$" not in tokens[0] or "$(" in tokens[0]:
            break
        value = expand(tokens[0], variables)
        if "$" in value:
            break
        tokens = words(value) + tokens[1:]
    return [expand(token, variables) for token in tokens]


def carried(tokens):
    """Return the commands a launcher runs: what follows xargs or parallel, and each find -exec."""
    program, rest, found = program_name(tokens[0]), tokens[1:], []
    if program in ("xargs", "parallel"):
        values, index = XARGS_VALUES if program == "xargs" else PARALLEL_VALUES, 0
        while index < len(rest) and rest[index].startswith("-"):
            index += 2 if rest[index] in values else 1
        stop = next((at for at, token in enumerate(rest) if token in (":::", "::::") and at >= index), len(rest))
        found = [rest[index:stop]] if rest[index:stop] else []
        if program == "parallel" and len(found) == 1 and len(found[0]) == 1 and " " in found[0][0]:
            found = [words(found[0][0])]
    elif program == "find":
        index = 0
        while index < len(rest):
            if rest[index] in FIND_RUNS:
                end = next((at for at in range(index + 1, len(rest)) if rest[at] in (";", "+")), len(rest))
                found.append(rest[index + 1:end])
                index = end
            index += 1
    return found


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
    """Return a Git Bash drive path /c/x as C:/x on Windows; any other value, and any value elsewhere, unchanged."""
    found = re.match(r"/([A-Za-z])(?:/(.*))?$", value, re.DOTALL) if os.name == "nt" else None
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


def closing(text, start):
    """Return where the parenthesis opened just before start closes, quotes respected; the end when it never does."""
    depth, quote, index = 1, None, start
    while index < len(text):
        tick()
        char = text[index]
        if char == "\\" and quote != "'":
            index += 1
        elif quote:
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        elif comment_at(text, index):
            end = text.find("\n", index)
            index = len(text) if end < 0 else end
            continue
        elif char in "()":
            depth += 1 if char == "(" else -1
            if depth == 0:
                return index
        index += 1
    return len(text)


def substitutions(text):
    """Return the command texts inside $( ) and backticks of a command fragment, except within single quotes."""
    found, index, single, double = [], 0, False, False
    while index < len(text):
        tick()
        char = text[index]
        if char == "\\" and not single:
            index += 1
        elif single:
            single = char != "'"
        elif char == "'" and not double:
            single = True
        elif char == "#" and not double and comment_at(text, index):
            end = text.find("\n", index)
            index = len(text) if end < 0 else end
            continue
        elif char == '"':
            double = not double
        elif char == "$" and text[index + 1:index + 2] == "(" and text[index + 2:index + 3] != "(":
            end = closing(text, index + 2)
            found.append(text[index + 2:end])
            index = end
        elif char == "`":
            end = text.find("`", index + 1)
            end = len(text) if end < 0 else end
            found.append(text[index + 1:end])
            index = end
        index += 1
    return found


def config_options(source, variables):
    """Return the -c options the environment sets: GIT_CONFIG_PARAMETERS, and GIT_CONFIG_COUNT with KEY_n, VALUE_n."""
    given = []
    if source.get("GIT_CONFIG_PARAMETERS"):
        text = expand(source["GIT_CONFIG_PARAMETERS"], variables)
        try:
            given += shlex.split(text)
        except ValueError:
            given += text.split()
    try:
        count = min(int(expand(source.get("GIT_CONFIG_COUNT") or "0", variables)), 64)
    except ValueError:
        count = 0
    for number in range(count):
        key = source.get(f"GIT_CONFIG_KEY_{number}")
        if key:
            given.append(f"{expand(key, variables)}={expand(source.get(f'GIT_CONFIG_VALUE_{number}', ''), variables)}")
    return [word for item in given if item for word in ("-c", item)]


def with_git_env(tokens, env, variables):
    """Return a git command's words with its GIT_WORK_TREE, GIT_DIR and git config variables as the options they are."""
    given = [f"{flag}={expand(env.get(name) or variables.get(name), variables)}"
             for name, flag in GIT_ENV if env.get(name) or variables.get(name)]
    sets = [word for name in CONFIG_ENV if env.get(name) or variables.get(name)
            for word in ("-c", f"engineeringloop.envset={name}")]
    values = [word for name in gate_layout2.GLOBAL_NAMES if env.get(name)
              for word in ("-c", f"engineeringloop.envvalue={name}={env[name]}")]  # read by account_git_config
    return [tokens[0], *given, *config_options({**variables, **env}, variables), *sets, *values, *tokens[1:]]


def moved_to(cwd, target):
    """Return the folder a cd or pushd leads to; the same folder when the target holds a variable that is not set.

    A target with a glob goes where the glob leads when it matches one folder (bash hands cd the matches: two or more
    are an error and it stays where it is)."""
    path = drive_path(os.path.expanduser(os.path.expandvars(target)))
    if "$" in path:
        return cwd
    where = os.path.join(cwd, path)
    if gate_layout2.GLOB.search(path):
        matches = glob.glob(where)
        return matches[0] if len(matches) == 1 else cwd
    return where


def stdin_push(run):
    """Say whether a command that xargs or parallel runs is a git push, or git with no subcommand written out."""
    program = program_name(run[0])
    if program in ("git-push", "git-send-pack", "git-http-push"):
        return True
    return program == "git" and subcommand(run[1:], GIT_VALUE_FLAGS)[1] in (None, "push", "send-pack", "http-push")


PREVIOUS_FOLDER = re.compile(r"\$\{OLDPWD(?::?[-=+?][^}]*)?\}|\$OLDPWD\b|(?<![^\s=:'\"(])~-(?=[/\s'\")]|$)")


CD_SEARCH = re.compile(r"""\bCDPATH=(?:"([^"]*)"|'([^']*)'|([^\s;&|)]*))""")


def cd_search_path(command, variables):
    """Return the CDPATH a cd may search: the line's own assignments, the environment's, as one list of folders."""
    found = [value for value in (variables.get("CDPATH"), os.environ.get("CDPATH")) if value]
    found += [next(part for part in match.groups() if part is not None) for match in CD_SEARCH.finditer(command)]
    return [entry for value in found for entry in value.split(os.pathsep)] if found else []


def cd_destinations(cwd, target, cdpath):
    """Return the folders a cd to target may reach: where it points from cwd, and, when CDPATH is set and the target is
    a plain relative name (not /x, ./x, ../x or ~), the same name under every CDPATH entry (an empty one is cwd)."""
    first = moved_to(cwd, target)
    if not cdpath or target.startswith(("/", "~", "./", "../")) or target in (".", ".."):
        return [first]
    places = [first]
    for entry in cdpath:
        base = os.path.join(cwd, os.path.expanduser(entry)) if entry else cwd
        places.append(moved_to(base, target))
    return list(dict.fromkeys(places))


def programs(command, cwd, variables=None, moves=None):
    """Return (words, folder, text) for each simple command, following cd, pushd, subshells, shell -c and launchers.

    The files an output redirection writes come as a command of their own: REDIRECTED followed by the files.
    A cd whose folder a command substitution builds is returned too, with its words, so the caller can say it lost the
    folder. A command substitution inside a piece is read as a command of its own, in the folder the piece runs in.
    `moves`, when a list is given, gets (["cd", target], folder it runs in, text) of every cd and pushd (nested ones
    too), so their words are judged where they are written, not from the folder the line began in.
    """
    found, stack = [], []
    variables = {} if variables is None else variables
    tick()
    command = gate_lines.joined(command)

    def add(tokens, folder, text):
        """Record a command, or the commands it runs: a shell -c, an eval, a trap, xargs, parallel, find -exec."""
        if program_name(tokens[0]) == "trap" and tokens[1:2] and not tokens[1].startswith("-"):
            found.append(([SCRIPT, tokens[1]], folder, text))  # a trap's string is a script, run later
            if only_expansions(tokens[1]):
                found.append(([BUILT, tokens[1]], folder, text))
            found.extend(programs(tokens[1], folder, variables, moves))
        inner = inner_command(tokens)
        if inner:
            if gate_unread.positional(tokens, program_name):
                found.append(([POSITIONAL, program_name(tokens[0])], folder, text))
            found.append(([SCRIPT, inner], folder, text))
            if only_expansions(inner):
                found.append(([BUILT, inner], folder, text))
            found.extend(programs(inner, folder, variables, moves))
        elif program_name(tokens[0]) == "parallel" and ":::" in tokens:
            for line in gate_wrappers.parallel_commands(tokens[1:], PARALLEL_VALUES):
                found.extend(programs(line, folder, variables, moves))
        elif carried(tokens):
            if program_name(tokens[0]) == "find":
                found.append((tokens, folder, text))  # its own words still name what -exec or -delete acts on
            for run in carried(tokens):
                run = settled(run, variables)
                if run and program_name(tokens[0]) in ("xargs", "parallel"):
                    found.append(([CARRIED, *run], folder, text))
                if run and program_name(tokens[0]) in ("xargs", "parallel") and stdin_push(run):
                    found.append(([STDIN_PUSH], folder, text))
                if run and program_name(tokens[0]) in ("xargs", "parallel") and stdin_config(run):
                    found.append(([STDIN_CONFIG], folder, text))
                if run and program_name(tokens[0]) == "xargs" and xargs_git_unreadable(tokens[1:], run):
                    found.append(([STDIN_GIT], folder, text))
                if run and program_name(tokens[0]) == "xargs" and gate_unread.runs_shell(run, program_name):
                    found.append(([XARGS_SHELL], folder, text))
                if run:
                    add(run, folder, text)
        else:
            found.append((tokens, folder, text))

    held_text = run_time_bindings(command)  # the here-string of a read is cut from a simple command's text
    states, seen = {cwd: None}, [cwd]  # folder -> the folder before it (OLDPWD) or None; every folder visited
    cdpath = cd_search_path(command, variables)

    def previous(old):
        """Return the folders OLDPWD may be: the one tracked, else every folder the line has been in and the
        environment's own OLDPWD."""
        listed = [os.environ["OLDPWD"]] if os.environ.get("OLDPWD") else []
        return [old] if old else list(dict.fromkeys([*seen, *listed]))

    def step(cwd, old, text, written):
        """Judge one simple command run in one folder; return the (folder, previous folder) pairs it leaves behind."""
        tick()
        if PREVIOUS_FOLDER.search(text) or any(PREVIOUS_FOLDER.search(name) for name in written):
            left = []  # ~-, $OLDPWD, ${OLDPWD} and ${OLDPWD:?}: the folder before (in a redirect's target too)
            for place in previous(old):
                left += step(cwd, old, PREVIOUS_FOLDER.sub(lambda _: place, text),
                             [PREVIOUS_FOLDER.sub(lambda _: place, name) for name in written])
            return left
        variables["PWD"] = cwd  # $PWD and ${PWD} are the command's own folder, never the hook process's
        if written:
            found.append(([REDIRECTED, *(expand(name, variables, home=True) for name in written)], cwd, text))
        for inside in substitutions(text):
            found.extend(programs(inside, cwd, dict(variables), moves))
        try:
            raw = split_words(text)
        except ValueError:
            raw = text.split()
            found.append(([UNPARSED, text], cwd, text))
        if raw[:1] and raw[0] in DECLARING and any(GIT_CONFIG_VARIABLE.match(word) for word in raw[1:]):
            found.append(([ENV_SET], cwd, text))  # GIT_CONFIG_* set by export, declare, typeset, readonly or local
        setting = assigned(raw)
        if setting:
            found.extend([([COMMAND_ENV, name, value], cwd, text) for name, value in setting.items()
                          if gate_commands.env_refusal(name, value)])
            variables.update({name: value for name, value in setting.items() if not EXPANSION.search(value)})
            gate_step_env.noted(variables, setting)
            return [(cwd, old)]
        if program_name(raw[0] if raw else "") in ("read", "printf"):  # printf -v NAME 'lit', read NAME <<< lit
            variables.update({name: value for name, value in held_text.items() if re.search(rf"\b{name}\b", text)})
        env = {}
        tokens = settled(raw, variables, env)
        if tokens[:1] == ["unset"]:
            gate_step_env.noted(variables, unset=tokens[1:])
        stepped = gate_step_env.changed(raw, tokens, env, variables)
        if stepped:
            found.append(([STEP_ENV, *stepped], cwd, text))
        found.extend([([COMMAND_ENV, name, value], cwd, text) for name, value in env.items()
                      if gate_commands.env_refusal(name, value)])
        target = cd_target(tokens) if tokens[:1] in (["cd"], ["pushd"]) else None
        if tokens[:1] == ["popd"] or (tokens[:1] == ["pushd"] and target is None):
            return [(place, None) for place in seen]  # the directory stack is not tracked: any folder visited
        if target is None and tokens[:1] == ["cd"]:
            found.append((tokens, cwd, text))  # a bare cd goes to the home folder; it still counts as a cd
            return [(moved_to(cwd, "~"), cwd)]
        if target is not None:
            built = "$(" in target or "`" in target
            if built:
                found.append((tokens, cwd, text))
                return [(cwd, old)]
            if moves is not None:
                moves.append((["cd", target], cwd, text))
            if target == "-":
                return [(place, cwd) for place in previous(old)]
            return [(place, cwd) for place in cd_destinations(cwd, target, cdpath)]
        if tokens:
            if program_name(tokens[0]) == "git":
                moves_global = bool(env) and set(env) <= set(gate_layout2.GLOBAL_NAMES) and "--global" in tokens[1:] \
                    and "config" in tokens[1:]  # HOME= or GIT_CONFIG_GLOBAL= on `git config --global`: judged by file
                if (not moves_global and any(name not in PLAIN_ENV and not gate_commands.quiet(name, value)
                                             for name, value in env.items())) \
                        or any(name.startswith("GIT_") and name not in PLAIN_ENV
                               and not gate_commands.quiet(name, value) for name, value in variables.items()):
                    found.append(([ENV_SET], cwd, text))
                tokens = with_git_env(tokens, env, variables)
            elif program_name(tokens[0]) == "gh" and gh_repo(tokens) is None:
                named = env.get("GH_REPO") or variables.get("GH_REPO") or os.environ.get("GH_REPO")
                tokens = [tokens[0], "-R", named, *tokens[1:]] if named else tokens
            add(tokens, cwd, text)
        return [(cwd, old)]

    for depth, text, written in simple_commands(without_heredocs(command)):
        if depth == 1:
            stack.append(dict(states))
            continue
        if depth == -1:
            states = stack.pop() if stack else states
            continue
        moved = {}
        for here, before in list(states.items()):
            for place, last in step(here, before, text, written):
                moved[place] = last if moved.get(place, last) == last else None
                if place not in seen:
                    seen.append(place)
        states = moved
    return found


def placeholders(options):
    """Return what xargs replaces in its command: -I X, -IX, -i (the {} default), -iX, --replace[=X]."""
    found, at = set(), 0
    while at < len(options):
        token = options[at]
        if token == "-I" and at + 1 < len(options):
            found.add(options[at + 1])
            at += 1
        elif token.startswith("-I") and len(token) > 2:
            found.add(token[2:])
        elif token == "-i" or token == "--replace":
            found.add("{}")
        elif token.startswith(("-i", "--replace=")) and len(token) > 2:
            found.add(token.partition("=")[2] if token.startswith("--") else token[2:])
        at += 1
    return found


def xargs_git_unreadable(options, run):
    """Say whether a git that xargs runs has no subcommand written out, or a -I placeholder in (or as) its subcommand
    word, or sits in a shell -c string whose git subcommand holds the placeholder."""
    marks = placeholders(options)
    if program_name(run[0]) in ("sh", "bash", "dash", "zsh", "ksh") and "-c" in run:
        text = " ".join(run[run.index("-c") + 1:])
        return any(re.search(rf"\bgit\s+(?:-\S+\s+)*\S*{re.escape(mark)}", text) for mark in marks) or bool(
            re.search(r"\bgit\s*(?:$|[;|&])", text))
    if program_name(run[0]) != "git":
        return False
    word = subcommand(run[1:], GIT_VALUE_FLAGS)[1]
    return word is None or any(mark in word for mark in marks)


GIT_CONFIG_VARIABLE = re.compile(r"GIT_CONFIG_(?:COUNT|PARAMETERS|KEY_|VALUE_)")


DECLARING = ("export", "declare", "typeset", "readonly", "local")


def run_time_bindings(source):
    """Return {name: text} for the variables a command line sets to a literal text with `printf -v NAME 'text'` (a
    format with no % or backslash) or `read [-r] NAME <<< text`; other forms (stdin, a substitution) are not here."""
    found = {}
    word = r"((?:\"[^\"]*\"|'[^']*'|[^\s;|&\"'])+)"
    for match in re.finditer(rf"(?<![\w./$-])printf\s+-v\s+([A-Za-z_]\w*)\s+{word}\s*(?=[;|&\n]|$)", source):
        if not re.search(r"[%\\$`]", match.group(2)):
            found[match.group(1)] = re.sub(r"[\"']", "", match.group(2))
    for match in re.finditer(rf"(?<![\w./$-])read\s+(?:-[a-zA-Z]+\s+)*([A-Za-z_]\w*)\s*<<<\s*{word}", source):
        if not re.search(r"[$`\\]", match.group(2)):
            found[match.group(1)] = re.sub(r"[\"']", "", match.group(2))
    return found


def shell_words(source, at):
    """Return the words of the simple command that starts at `at` in a command text, up to its ; | & or newline: a
    $(...) or a backtick span is one `$`, quotes are dropped, a ${...} stays. The words the gate's own reading drops
    after a substitution are all here."""
    words, word, started, quote = [], [], False, ""
    while at < len(source):
        char = source[at]
        if quote == "'":
            quote, word = ("", word) if char == "'" else (quote, [*word, char])
        elif char == "\\" and at + 1 < len(source):
            word, started, at = [*word, source[at + 1]], True, at + 1
        elif char == "$" and source[at + 1:at + 2] == "(" or char == "`":
            depth, close, end = 0, ")" if char == "$" else "`", len(source) - 1
            for end in range(at + (2 if char == "$" else 1), len(source)):
                depth += (source[end] == "(") - (source[end] == ")" and depth > 0)
                if source[end] == close and (close == "`" or depth == 0 and source[end] == ")"):
                    break
            word, started, at = [*word, "$"], True, end
        elif char == '"':
            quote, started = ("" if quote == '"' else '"'), True
        elif char == "'" and quote != '"':
            quote, started = "'", True
        elif quote != '"' and char in ";|&\n)":
            break
        elif quote != '"' and char.isspace():
            if started:
                words.append("".join(word))
            word, started = [], False
        else:
            word, started = [*word, char], True
        at += 1
    return [*words, "".join(word)] if started else words


def words_after_a_built_subcommand(source):
    """Return, for each `git` of a command text whose subcommand word is built at run time (a substitution, a variable,
    a brace), the words that follow that word: the gate reads them as if the subcommand were config."""
    found = []
    for match in re.finditer(r"(?<![\w./$-])git(?=\s)", source):
        words, at = shell_words(source, match.end()), 0
        while at < len(words) and words[at].startswith("-"):
            at += 2 if words[at] in ("-c", "-C", "--git-dir", "--work-tree", "--namespace", "--config-env") else 1
        if at < len(words) and UNREAD_WORD.search(words[at]):
            found.append(words[at + 1:])
    return found


def stdin_config(run):
    """Say whether a command that xargs or parallel runs is a git config that may write, its words from stdin."""
    if program_name(run[0]) != "git":
        return False
    index, word = subcommand(run[1:], GIT_VALUE_FLAGS)
    return word == "config" and gate_config.parse(run[2 + index:]).action not in ("get", "list")
