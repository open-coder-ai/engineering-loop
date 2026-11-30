"""Read a git config command once, as git reads it: the 2.46 subcommands and the older option forms alike.

`git config set core.hooksPath x`, `git config --add core.hooksPath x` and `git config core.hooksPath x` all come
back as a write of core.hooksPath; `unset`, `--unset`, `remove-section` and `--remove-s` as the change they are. Every
config rule reads this, never the raw words.
"""
import collections

from gate_options import resolve

# git 2.46's subcommands, each with whether it writes. Read when it is the first word that is not an option; an old
# form's key never takes one of these names, as a key needs a section and a dot.
SUBCOMMANDS = {"set": True, "unset": True, "rename-section": True, "remove-section": True, "edit": True,
               "get": False, "list": False}
# The older forms' action options, each as the action it is.
ACTIONS = {"get": "get", "get-all": "get", "get-regexp": "get", "get-urlmatch": "get", "get-color": "get",
           "get-colorbool": "get", "list": "list", "replace-all": "set", "add": "set", "unset": "unset",
           "unset-all": "unset", "rename-section": "rename-section", "remove-section": "remove-section",
           "edit": "edit"}
# Every long option of git config, old forms and subcommands alike: "" no value, "=" a value, "?" a value after "=".
LONG = {**{name: "" for name in ACTIONS}, "global": "", "system": "", "local": "", "worktree": "", "file": "=",
        "blob": "=", "fixed-value": "", "type": "=", "bool": "", "int": "", "bool-or-int": "", "bool-or-str": "",
        "path": "", "expiry-date": "", "null": "", "name-only": "", "includes": "", "show-origin": "",
        "show-scope": "", "default": "=", "comment": "=", "all": "", "regexp": "", "value": "=", "url": "=",
        "append": ""}
SHORT = {"f": "file", "t": "type", "l": "list", "e": "edit", "z": "null"}
SCOPES = ("global", "system", "local", "worktree", "file", "blob")

Config = collections.namedtuple("Config", "action names files scopes unreadable")


def parse(args):
    """Return Config(action, names, files, scopes, unreadable) of a git config command's arguments.

    action is "set", "unset", "rename-section", "remove-section", "edit", "get", "list", or None for the old form
    with no action option; names are the key and values after it; files each --file given, in order; scopes the
    location options given (global, system, ...); unreadable each option as typed that git config has not.
    """
    action, names, files, scopes, unreadable, index = None, [], [], [], [], 0
    while index < len(args):
        token = args[index]
        index += 1
        if token == "--":
            names += args[index:]
            break
        if token.startswith("--"):
            flag, equals, value = token.partition("=")
            name = resolve(flag, LONG)
            kind = LONG.get(name, "")
            if name is None or equals and kind == "":
                unreadable.append(token)
                continue
            if kind == "=" and not equals:
                value, index = (args[index] if index < len(args) else ""), index + 1
            action, files, scopes = taken(name, value, action, files, scopes)
        elif token.startswith("-") and len(token) > 1:
            for position, letter in enumerate(token[1:], 1):
                name = SHORT.get(letter)
                if name is None:
                    unreadable.append(token)
                    break
                value = None
                if LONG[name] == "=":
                    value = token[position + 1:] or (args[index] if index < len(args) else "")
                    index += 0 if token[position + 1:] else 1
                action, files, scopes = taken(name, value, action, files, scopes)
                if value is not None:
                    break
        elif not names and action is None and token in SUBCOMMANDS:
            action = token
        else:
            names.append(token)
    return Config(action, names, files, scopes, unreadable)


def taken(name, value, action, files, scopes):
    """Return (action, files, scopes) after one option: an action option, a location, or neither."""
    if name in ACTIONS:
        action = ACTIONS[name]
    elif name.startswith("no-") and name[3:] in ACTIONS and action == ACTIONS[name[3:]]:
        action = None
    if name == "file":
        files = [*files, value]
    if name in SCOPES:
        scopes = [*scopes, name]
    return action, files, scopes


def writes(config):
    """Say whether a parsed git config command writes: a write action, or the old form's key and value."""
    if config.action is None:
        return len(config.names) >= 2
    return SUBCOMMANDS.get(config.action, False)


def key(config):
    """Return the key (or the section of a section change) a git config command names, else ""."""
    return config.names[0] if config.names else ""


def reading(config):
    """Say whether a git config command only reads."""
    return config.action in ("get", "list") or config.action is None and len(config.names) < 2
