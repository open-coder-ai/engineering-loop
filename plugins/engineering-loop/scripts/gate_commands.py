"""The git settings and environment variables whose value is a command git (or a program it starts) runs.

Such a value is a script the gate does not read, so wherever the config rules judge a folder, setting one is refused
whatever its value: by `git -c`, `--config-env`, GIT_CONFIG_COUNT/KEY_n, a `git config` write in any form, or, for the
environment forms, a `VAR=` prefix, `env VAR=…` or an assignment or `export`. The one exception: an editor or pager
given exactly `true`, `:` or `cat`, or nothing, which runs nothing of the agent's (`git -c core.editor=true rebase
--continue`, `GIT_EDITOR=true git commit --amend --no-edit`); and core.fsmonitor given a boolean, which is git's own
daemon, not a command.
"""
import re

# Checked against `git help --config` (git 2.43); beyond the review's list it adds core.alternateRefsCommand,
# gpg.ssh.defaultKeyCommand, gc.recentObjectsHook, guitool.*.cmd, man.*.cmd, help.browser, instaweb.browser and the
# tool paths git runs (browser.*.path, difftool.*.path, mergetool.*.path). ssh.variant names how core.sshCommand is
# called, not a command, and is kept: refusing it costs nothing.
COMMAND_KEYS = re.compile(
    r"^(?:core\.(?:fsmonitor|pager|editor|sshcommand|askpass|gitproxy|hookspath|alternaterefscommand)|pager\..+|"
    r"sequence\.editor|diff\.external|diff\..+\.(?:command|textconv)|merge\..+\.driver|"
    r"filter\..+\.(?:clean|smudge|process)|ssh\.variant|credential(?:\..+)?\.helper|gpg(?:\..+)?\.program|"
    r"gpg\.ssh\.defaultkeycommand|interactive\.difffilter|uploadpack\.packobjectshook|"
    r"remote\..+\.(?:uploadpack|receivepack)|(?:diff|merge)tool\..+\.(?:cmd|path)|(?:web|help|instaweb)\.browser|"
    r"browser\..+\.(?:cmd|path)|sendemail\..+|guitool\..+\.cmd|man\..+\.cmd|gc\.recentobjectshook)$", re.IGNORECASE)
ALIAS = re.compile(r"^alias\..+$", re.IGNORECASE)
COMMAND_ENV = ("GIT_EDITOR", "GIT_SEQUENCE_EDITOR", "GIT_PAGER", "PAGER", "EDITOR", "VISUAL", "GIT_SSH",
               "GIT_SSH_COMMAND", "GIT_EXTERNAL_DIFF", "GIT_ASKPASS", "SSH_ASKPASS", "GIT_PROXY_COMMAND")
# The editors and pagers that may be given a value that runs nothing: exactly one of INERT.
QUIET_KEYS = re.compile(r"^(?:core\.(?:editor|pager)|pager\..+|sequence\.editor)$", re.IGNORECASE)
QUIET_ENV = ("GIT_EDITOR", "GIT_SEQUENCE_EDITOR", "GIT_PAGER", "PAGER", "EDITOR", "VISUAL")
HOOK_FREE = ("status", "log", "diff", "show", "rev-parse", "ls-files", "cat-file", "blame", "grep", "ls-tree", "branch",
             "tag", "remote", "describe", "shortlog", "config", "help", "version", "fetch", "ls-remote", "show-ref",
             "clone", "init")  # the git commands that run no hook
INERT = ("", "true", ":", "cat")
BOOLEAN = ("true", "false", "yes", "no", "on", "off", "1", "0", "")
KEY_REFUSAL = ("git setting {key} names a command git runs, a script the gate does not read: where the loop judges "
               "git's settings an agent does not set it (an editor or pager may be true, : or cat).")
ENV_REFUSAL = ("{name} names a command git or a program runs, a script the gate does not read: where the loop judges "
               "git's settings an agent does not set it (an editor or pager may be true, : or cat).")


def runs(key, value):
    """Say whether setting a git config key to this value (None when unknown) names a command git runs."""
    if ALIAS.match(key):
        return value is None or value.lstrip().startswith("!")
    if not COMMAND_KEYS.match(key):
        return False
    if key.lower() == "core.fsmonitor" and value is not None and value.strip().lower() in BOOLEAN:
        return False  # a boolean is git's own daemon, not a command
    return not (QUIET_KEYS.match(key) and value is not None and value.strip() in INERT)


def key_refusal(key, value):
    """Return the refusal for setting a git config key to this value, else None."""
    return KEY_REFUSAL.format(key=key) if runs(key, value) else None


def env_refusal(name, value):
    """Return the refusal for setting an environment variable that names a command, else None."""
    return ENV_REFUSAL.format(name=name) if name in COMMAND_ENV and not quiet(name, value) else None


def setting_refusals(pairs):
    """Return the refusals for git's own options: -c key=value (no "=" is true) and --config-env key=VAR."""
    found = []
    for flag, setting in pairs:
        key, equals, value = setting.partition("=")
        if flag == "-c" and key.lower() == "diff.external" and equals and not value:
            continue  # empty names no program: the reviewer's text switches an external diff off this way
        if flag == "-c":
            found.append(key_refusal(key, value if equals else "true"))
        elif flag == "--config-env":
            found.append(key_refusal(key, None))
    return [item for item in found if item]


# Names git does not act on: a locale, a time zone, a colour switch, the author and committer it records, and its own
# tracing switched on or off (a trace given a file name writes to that file, so only a switch counts).
LOCALE_ENV = re.compile(r"^(?:LANG|LANGUAGE|LC_[A-Z]+|TZ|TERM|NO_COLOR|CLICOLOR|FORCE_COLOR)$")
RECORDED_ENV = re.compile(r"^GIT_(?:AUTHOR|COMMITTER)_(?:NAME|EMAIL|DATE)$")
SWITCH_ENV = re.compile(r"^GIT_(?:TRACE\w*|CURL_VERBOSE)$")
LOCALE_VALUE = re.compile(r"^[A-Za-z0-9_.@-]*$")  # a locale name: with a slash it would name a folder of locale files
ZONE_VALUE = re.compile(r"^(?!.*\.\.)[\w.@:/+-]*$")  # a zone name: America/New_York, UTC, Etc/GMT+1
SWITCH_VALUE = ("", "0", "1", "2", "true", "false", "yes", "no", "on", "off")
PASSED_ENV = ("GIT_TERMINAL_PROMPT",)
LFS_SKIP, PLAIN_SWITCH = "GIT_LFS_SKIP_SMUDGE", ("0", "1", "true", "false")  # git-lfs then leaves the pointer files


def passed(name, value):
    """Say whether a VAR=value before a git command is one the gate lets through: GIT_TERMINAL_PROMPT, a locale or
    time zone, NO_COLOR, the author and committer git records, a git trace or curl switch set to a plain on or off, or
    GIT_LFS_SKIP_SMUDGE set to 0, 1, true or false. GIT_SSH*, GIT_DIR, GIT_CONFIG_*, HOME, PATH, a trace given a file
    name and anything else that selects a program, a repo or a config file stays refused."""
    if name in PASSED_ENV or quiet(name, value) or RECORDED_ENV.match(name):
        return True
    text = (value or "").strip().lower()
    if LOCALE_ENV.match(name):
        return bool((ZONE_VALUE if name == "TZ" else LOCALE_VALUE).match(value or ""))
    if name == LFS_SKIP:
        return text in PLAIN_SWITCH
    return bool(SWITCH_ENV.match(name)) and text in SWITCH_VALUE


# the two settings the plugin's reviewer text puts before its git reads: they only take ways to a remote away, and pass
# with exactly these values, before a git command that reads
NO_REACH = {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}
READ_WORDS = frozenset({"diff", "log", "show", "status", "rev-parse", "rev-list", "cat-file", "ls-files", "ls-tree",
                        "blame", "grep", "merge-base", "for-each-ref", "show-ref"})
# the long options with which one of them writes a file or runs a program; git takes an abbreviation too
NOT_READS = ("--output", "--ext-diff", "--textconv", "--filters", "--open-files-in-pager")


def only_reads(word, args):
    """Say whether a git subcommand with these words reads and no more."""
    if word not in READ_WORDS:
        return False
    names = [arg.partition("=")[0] for arg in args if arg.startswith("--") and len(arg) > 3]
    if any(option.startswith(name) or name.startswith("--output") for name in names for option in NOT_READS):
        return False
    return word != "grep" or not any(re.match(r"-[A-Za-z0-9]*O", arg) for arg in args)


def quiet(name, value):
    """Say whether an environment variable names an editor or pager that runs nothing (true, :, cat or empty)."""
    return name in QUIET_ENV and value is not None and value.strip() in INERT


ENV_COMMAND = re.compile(r"""(?:^|[\s;&|(])(%s)=("[^"]*"|'[^']*'|[^\s;&|]*)""" % "|".join(COMMAND_ENV))


def unquoted(value):
    """Return the value without one pair of quotes around it."""
    return value[1:-1] if len(value) > 1 and value[:1] in "\"'" and value[-1:] == value[:1] else value


def given_settings(args, text):
    """Return [(key, value)] for git's -c key=value, -ckey=value and --config-env key=VAR (--config-env=key=VAR); the
    value of --config-env is VAR's assignment in the command's text, None when VAR is not assigned there."""
    found, index = [], 0
    while index < len(args):
        word = args[index]
        index += 1
        follow = args[index] if index < len(args) else ""
        if word in ("-c", "--config-env"):
            setting, index = follow, index + 1
        elif word.startswith(("-c", "--config-env=")) and not word.startswith("--"):
            setting = word[2:]
        elif word.startswith("--config-env="):
            setting = word[len("--config-env="):]
        else:
            continue
        key, equals, value = setting.partition("=")
        if word.startswith("--config-env"):
            assigned = re.search(r"""(?:^|[\s;&|(])%s=("[^"]*"|'[^']*'|[^\s;&|]*)""" % re.escape(value), text)
            value = assigned.group(1) if assigned and not re.search(r"[$`]", assigned.group(1)) else None
            value = unquoted(value) if value else value
        if equals:
            found.append((key, value))
    return found


def command_values(args, text):
    """Return (the command lines a git command runs through its settings, the keys whose command cannot be read): the
    value of each -c or --config-env key that names a command (runs), and each GIT_SSH_COMMAND=, GIT_PAGER= ... in the
    command's text. Each is judged as a command of its own; an alias is read elsewhere."""
    found, unreadable = [], []
    for key, value in given_settings(args, text):
        if not ALIAS.match(key) and runs(key, value if value is not None else "?"):
            (found if value is not None and value.strip() else unreadable if value is None else []).append(
                value if value is not None and value.strip() else key)
    for match in ENV_COMMAND.finditer(text):
        value = unquoted(match.group(2))
        if value.strip():
            found.append(value)
    return found, unreadable


def hooks_values(args, text):
    """Return the values the command gives core.hooksPath (None for one that cannot be read)."""
    return [value for key, value in given_settings(args, text) if key.lower() == "core.hookspath"]
