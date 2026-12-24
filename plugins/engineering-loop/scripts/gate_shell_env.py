"""Shell environment: wrappers, assignments, env settings and the folder a command runs in."""
import os
import re
import shlex
import gate_folders
import gate_layout2
import gate_wrappers
from gate_base import GIT_VALUE_FLAGS, WRAPPED, OutOfTime
from gate_readings import git_bash_word
from gate_shell_words import ASSIGN, program_name, words, expand, subcommand, drive_path


WRAPPERS = tuple(gate_wrappers.SPECS)


CONFIG_ENV = ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM", "HOME", "XDG_CONFIG_HOME", "GIT_DIR")


GIT_ENV = (("GIT_WORK_TREE", "--work-tree"), ("GIT_DIR", "--git-dir"))


XARGS_VALUES = ("-I", "-n", "-P", "-L", "-d", "-E", "-s", "-a", "-J", "--max-args", "--max-procs", "--delimiter",
                "--arg-file", "--max-lines", "--replace", "--eof", "--max-chars")


PARALLEL_VALUES = ("-j", "-n", "-N", "-S", "-a", "-I", "--jobs", "--max-args", "--sshlogin", "--arg-file", "--colsep")


FIND_RUNS = ("-exec", "-execdir", "-ok", "-okdir")


KEYWORDS = ("if", "then", "else", "elif", "do", "while", "until", "!", "{", "}")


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
    return git_bash_words([expand(token, variables) for token in tokens])


def git_bash_words(tokens):
    """Return a command's words as git_bash_word reads each, but the program of awk or sed and the pattern of grep or rg
    stay as written: the /d/ of awk '/d/' or grep /d/ is a pattern, no path."""
    text = pattern_word(tokens) if tokens else None
    return [token if at == text else git_bash_word(token) for at, token in enumerate(tokens)]


def pattern_word(tokens):
    """Return the index of the word a command reads as a program or a pattern, or None when it takes none as a word
    (another command, or one that reads it from a file)."""
    values = PATTERN_VALUES.get(program_name(tokens[0]))
    if values is None:
        return None
    at = 1
    while at < len(tokens) and tokens[at].startswith("-") and tokens[at] != "--":
        if tokens[at].startswith(("-f", "-e", "--file", "--expression", "--regexp")):
            return at + 1 if tokens[at] in ("-e", "--expression", "--regexp") else None
        at += 2 if tokens[at] in values else 1
    return at + 1 if tokens[at:at + 1] == ["--"] else at


# the programs that take a program or a pattern as a word, with their options whose next word is a value
PATTERN_VALUES = {name: values for names, values in (
    (("awk", "gawk", "mawk", "nawk"), ("-v", "-F")), (("sed",), ()),
    (("grep", "egrep", "fgrep", "rg"), ("-m", "-A", "-B", "-C", "-d", "-D"))) for name in names}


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
    are an error and it stays where it is). One that cannot be listed in time may lead anywhere: OutOfTime."""
    path = drive_path(os.path.expanduser(os.path.expandvars(target)))
    if "$" in path:
        return cwd
    where = os.path.join(cwd, path)
    if gate_layout2.GLOB.search(path):
        try:
            matches = gate_folders.listing(where, 1)
        except gate_folders.TooMany:
            return cwd
        except gate_folders.Unlisted:
            raise OutOfTime(f"the folder `cd {target}` leads to could not be listed in time") from None
        return matches[0] if matches else cwd
    return where


def stdin_push(run):
    """Say whether a command that xargs or parallel runs is a git push, or git with no subcommand written out."""
    program = program_name(run[0])
    if program in ("git-push", "git-send-pack", "git-http-push"):
        return True
    return program == "git" and subcommand(run[1:], GIT_VALUE_FLAGS)[1] in (None, "push", "send-pack", "http-push")


PREVIOUS_FOLDER = re.compile(r"\$\{OLDPWD(?::?[-=+?][^}]*)?\}|\$OLDPWD\b|(?<![^\s=:'\"(])~-(?=[/\s'\")]|$)")


CD_SEARCH = re.compile(r"""\bCDPATH=(?:"([^"]*)"|'([^']*)'|([^\s;&|)]*))""")


DRIVE = re.compile(r"[A-Za-z]\Z")


def bash_path_list(value, windows=os.name == "nt"):
    """Split a path list as bash does, at each colon; on Windows a drive letter keeps its colon (`C:/x:D:\\y` is two
    folders, not `C`, `/x`, `D` and `\\y`), since the folders there are Windows paths."""
    entries = []
    for entry in value.split(":"):
        if windows and entries and DRIVE.match(entries[-1]) and entry[:1] in ("/", "\\"):
            entries[-1] += ":" + entry
        else:
            entries.append(entry)
    return entries


def cd_search_path(command, variables):
    """Return the CDPATH a cd may search: the line's own assignments (bash's list, split at colons), the
    environment's (the system's list, split at os.pathsep), as one list of folders."""
    found = [part for part in os.environ.get("CDPATH", "").split(os.pathsep)] if os.environ.get("CDPATH") else []
    texts = [variables.get("CDPATH")] + [next(part for part in match.groups() if part is not None)
                                         for match in CD_SEARCH.finditer(command)]
    return found + [entry for text in texts if text for entry in bash_path_list(text)]


def cd_destinations(cwd, target, cdpath):
    """Return the folders a cd to target may reach: where it points from cwd, and, when CDPATH is set and the target is
    a plain relative name (not /x, ./x, ../x or ~), the same name under every CDPATH entry (an empty one is cwd)."""
    first = moved_to(cwd, target)
    if not cdpath or target.startswith(("/", "~", "./", "../")) or os.path.isabs(target) or target in (".", ".."):
        return [first]
    places = [first]
    for entry in cdpath:
        base = os.path.join(cwd, os.path.expanduser(entry)) if entry else cwd
        places.append(moved_to(base, target))
    return list(dict.fromkeys(places))


DECLARING = ("export", "declare", "typeset", "readonly", "local")
