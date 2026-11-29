"""Gate differential harness: how git 2.43 reads its own argv (git.c handle_options and parse-options).

Models only what the gate's rules depend on: git's global options, aliases from -c and GIT_CONFIG_*, and the option
tables of push, send-pack, fetch and ls-remote (builtin/push.c, send-pack.c, fetch.c, ls-remote.c at v2.43).
"""
import re
import shlex


class GitError(Exception):
    """git would refuse this argv before doing anything (unknown option, ambiguous abbreviation, missing value)."""


class Exits(Exception):
    """git prints something and exits without running a subcommand (--version, --exec-path, --html-path, -h)."""


# git.c handle_options at 2.43: value options take the next word, some also =value; -C and -c only apart.
GLOBAL_FLAGS = ("-p", "--paginate", "-P", "--no-pager", "--no-replace-objects", "--literal-pathspecs",
                "--glob-pathspecs", "--noglob-pathspecs", "--icase-pathspecs", "--no-optional-locks", "--bare")
GLOBAL_VALUES = ("--git-dir", "--work-tree", "--namespace", "--config-env", "--attr-source")
GLOBAL_EXITS = ("--html-path", "--man-path", "--info-path", "-v", "--version", "-h", "--help")


def parse_globals(argv):
    """Return (globals as (name, value) pairs, index of the subcommand word, or None when git runs none)."""
    found, index = [], 0
    while index < len(argv):
        word = argv[index]
        if not word.startswith("-"):
            return found, index
        if word in ("-C", "-c", "--shallow-file"):
            if index + 1 >= len(argv):
                raise GitError(f"no directory given for {word}")
            found.append((word, argv[index + 1]))
            index += 2
            continue
        name, eq, value = word.partition("=")
        if word == "--exec-path" or word in GLOBAL_EXITS or word.startswith("--list-cmds="):
            raise Exits(word)
        if name == "--exec-path" and eq:
            found.append((name, value))
        elif name in GLOBAL_VALUES:
            if name == "--config-env" and not eq and index + 1 >= len(argv):
                raise GitError("no config key given for --config-env")
            if eq:
                found.append((name, value))
            else:
                if index + 1 >= len(argv):
                    raise GitError(f"no value given for {name}")
                found.append((name, argv[index + 1]))
                index += 1
        elif word in GLOBAL_FLAGS:
            found.append((word, None))
        else:
            raise GitError(f"unknown option: {word}")
        index += 1
    return found, None


class Opt:
    """One parse-options entry: short letter, long name, and 'none', 'required' or 'optional' argument."""

    def __init__(self, short, long, arg="none", noneg=False):
        self.short, self.long, self.arg, self.noneg = short, long, arg, noneg


def parse_options(args, table, stop_at_non_option=False):
    """Return ([(long-or-short name, value, unset)], positionals) the way parse-options reads them, or raise."""
    found, positional, index = [], [], 0
    shorts = {opt.short: opt for opt in table if opt.short}
    while index < len(args):
        word = args[index]
        index += 1
        if word in ("--", "--end-of-options"):
            positional += args[index:]
            break
        if word.startswith("--"):
            name, eq, value = word[2:].partition("=")
            opt, unset = long_match(name, table)
            if opt.arg == "none":
                if eq:
                    raise GitError(f"option `{opt.long}' takes no value")
                value = None
            elif unset:
                if eq:
                    raise GitError(f"option `no-{opt.long}' takes no value")
                value = None
            elif opt.arg == "required" and not eq:
                if index >= len(args):
                    raise GitError(f"option `{opt.long}' requires a value")
                value, index = args[index], index + 1
            elif opt.arg == "optional" and not eq:
                value = None
            found.append((opt.long, value, unset))
        elif word.startswith("-") and len(word) > 1:
            at = 1
            while at < len(word):
                letter = word[at]
                if letter == "h" and "h" not in shorts:
                    raise Exits("-h")
                opt = shorts.get(letter)
                if opt is None:
                    raise GitError(f"unknown switch `{letter}'")
                rest = word[at + 1:]
                if opt.arg == "required":
                    if rest:
                        value = rest
                    elif index < len(args):
                        value, index = args[index], index + 1
                    else:
                        raise GitError(f"switch `{letter}' requires a value")
                    found.append((opt.long or letter, value, False))
                    break
                if opt.arg == "optional":
                    found.append((opt.long or letter, rest or None, False))
                    break
                found.append((opt.long or letter, None, False))
                at += 1
        else:
            positional.append(word)
            if stop_at_non_option:
                positional += args[index:]
                break
    return found, positional


def long_match(name, table):
    """Return (option, unset) for a long option word as parse-options matches it: exact, else a unique abbreviation."""
    if name in ("help-all", "git-completion-helper") or name == "help":
        raise Exits("--" + name)
    exact, candidates = None, {}
    for opt in table:
        if not opt.long:
            continue
        forms = [(opt.long, False)]
        if opt.long.startswith("no-"):
            forms.append((opt.long[3:], True))
        if not opt.noneg:
            forms.append(("no-" + opt.long, True))
        for form, unset in forms:
            if name == form:
                exact = exact or (opt, unset)
            elif form.startswith(name) and name:
                candidates.setdefault(opt.long, (opt, unset))
    if exact:
        return exact
    if len(candidates) == 1:
        return next(iter(candidates.values()))
    if candidates:
        raise GitError(f"ambiguous option: {name}")
    raise GitError(f"unknown option `{name}'")



def config_of(argv_globals, env):
    """Return [(key lowercased in section and name, value)] from -c and the GIT_CONFIG_* environment, in order."""
    pairs = []
    for key in range(int(env.get("GIT_CONFIG_COUNT", "0") or 0)):
        if f"GIT_CONFIG_KEY_{key}" in env:
            pairs.append((env[f"GIT_CONFIG_KEY_{key}"], env.get(f"GIT_CONFIG_VALUE_{key}", "")))
    for spec in shlex.split(env.get("GIT_CONFIG_PARAMETERS", "")):
        key, _, value = spec.partition("=")
        pairs.append((key, value))
    for name, value in argv_globals:
        if name == "-c":
            key, eq, rest = value.partition("=")
            pairs.append((key, rest if eq else True))
        elif name == "--config-env":
            key, _, var = value.partition("=")
            pairs.append((key, env.get(var, "")))
    return [(normal_key(key), value) for key, value in pairs]


def normal_key(key):
    """Lowercase a config key's section and name, keeping a subsection's case, as git does."""
    parts = key.split(".")
    if len(parts) >= 3:
        return ".".join([parts[0].lower(), *parts[1:-1], parts[-1].lower()])
    return key.lower()


def get(config, key, default=None):
    """Return the last value of a key, or default."""
    values = [value for name, value in config if name == normal_key(key)]
    return values[-1] if values else default


def get_all(config, key):
    """Return every value of a key, in order."""
    return [value for name, value in config if name == normal_key(key)]


def split_cmdline(text):
    """Split an alias value the way git's split_cmdline does: quotes and backslashes, no expansion."""
    words, word, quote, index, started = [], "", None, 0, False
    while index < len(text):
        char = text[index]
        if quote:
            if char == quote:
                quote = None
            elif char == "\\" and quote == '"' and index + 1 < len(text):
                index += 1
                word += text[index]
            else:
                word += char
        elif char in " \t\n":
            if started:
                words.append(word)
            word, started = "", False
        elif char in "'\"":
            quote, started = char, True
        elif char == "\\" and index + 1 < len(text):
            index += 1
            word += text[index]
            started = True
        else:
            word += char
            started = True
        index += 1
    if quote:
        raise GitError("unclosed quote in alias")
    if started:
        words.append(word)
    return words


BUILTINS = None


def is_alias(config, word):
    """Return the alias value for a subcommand word from config, or None."""
    value = get(config, f"alias.{word}")
    return value if isinstance(value, str) else None


def dashed(name):
    """Return the subcommand a dashed program name runs (git-push -> push), or None."""
    match = re.match(r"^git-([a-z][a-z-]*)$", name)
    return match.group(1) if match else None
