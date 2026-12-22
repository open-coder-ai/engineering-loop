"""Read git configuration words and options on a command line for the loop gate."""
import functools
import gate_commands
import gate_config
import gate_trust
import interpreter
import re
import subprocess
from gate_base import BARE_REFUSAL, UNREAD_WORD
from gate_gitconfig_dynamic import (  # noqa: F401
    BACKSTOP_REFUSAL, DYNAMIC, DYNAMIC_REFUSAL, PROTECTED_TEXT, SHELL_NAME, backstop, config_write_in,
    dynamic_execution, only_held_literals)
from gate_gitconfig_flags import (  # noqa: F401
    EXEC_OFF, NEW_REPO_CONFIG_REFUSAL, NEW_REPO_LONG, NEW_REPO_SHORT, NEW_REPO_TEMPLATE_REFUSAL, NEW_REPO_WORDS,
    abbreviates, edits_in_place, injects_config, long_flags, new_repo_options, removes_exec, skips_hooks)
from gate_gitconfig_runtime import (  # noqa: F401
    EXPANDED, IFS_WORD, INCLUDE_KEY, RUNTIME_PART, SUBSTITUTED, bare_write, could_name, config_unread_word,
    plain_config_read, resolved_word, resplit, standalone, unquoted_expansions)
from gate_gitconfig_text import (  # noqa: F401
    KEY_UNRESOLVED_REFUSAL, LITERAL_WORD, assigned_names, config_key_problem, ifs_touched, known_values, literal,
    not_resolved, plain_text)
from gate_shell import option_pairs


BARE_KEY = re.compile(r"core\.bare\Z", re.IGNORECASE)


INCLUDE_REFUSAL = ("git -c include.path (or includeIf) reads settings from a file the gate does not read, which can "
                   "set core.bare: in a loop repo only a person includes a file.")


CODE_OPTION_REFUSAL = ("git -c {key} (or --config-env) sets a key that runs a command or widens what git trusts, from "
                       "outside the files the gate reads: in a loop repo only a person sets it.")


def config_pairs(args):
    """Return the key and values a git config command names, its subcommand and options left out (gate_config)."""
    return gate_config.parse(args).names


def config_alias(args):
    """Return (name, expansion) when a git config command defines an alias, else None."""
    parsed = gate_config.parse(args)
    given = parsed.names if parsed.action in (None, "set") else []
    found = re.fullmatch(r"alias\.(.+)", given[0], re.IGNORECASE) if len(given) >= 2 else None
    return (found.group(1).lower(), given[1]) if found else None


def sets_hooks_path(args):
    """Say whether a git config command writes core.hooksPath: sets, adds, replaces or unsets it."""
    parsed = gate_config.parse(args)
    return gate_config.key(parsed).lower() == "core.hookspath" and gate_config.writes(parsed)


def writes_config(args):
    """Say whether a git config command writes: a key and a value, or an unset, add, replace, edit or section change."""
    return gate_config.writes(gate_config.parse(args))


def bare_option(options):
    """Return the refusal for a -c of git's own options (or GIT_CONFIG_*, which become one) that names core.bare or
    includes a file, which can set it; [] when there is none."""
    for flag, setting in option_pairs(options):
        key = setting.partition("=")[0].strip()
        if flag == "-c" and BARE_KEY.match(key):
            return [BARE_REFUSAL]
        if flag == "-c" and INCLUDE_KEY.match(key):
            return [INCLUDE_REFUSAL]
        value = setting.partition("=")[2] if "=" in setting else None
        if LOCAL_IGNORED.match(key):
            continue  # a -c safe.directory is a common CI command: git then reads a repo another user owns (a limit)
        if flag == "-c" and code_setting(key, value) or flag == "--config-env" and code_key(key):
            return [CODE_OPTION_REFUSAL.format(key=key)]
    return []


# The sections that hold a setting the loop guards (a remote, a command git runs, an include, an alias, the push
# settings, core): in --global or --system they reach every repo, the loop repo's own included.
GUARDED_SECTION = re.compile(
    r"^(?:core|remote|url|branch|include|includeif|credential|diff|merge|filter|gpg|sequence|difftool|mergetool|"
    r"sendemail|browser|pager|protocol|uploadpack|alias|push|extensions|interactive|gc|ssh|web|help|instaweb|guitool|"
    r"man|trailer|hook|lfs|init|safe|tar|imap)$", re.IGNORECASE)
# Keys whose value is code git or git-lfs runs (a trailer or hook command, an lfs transfer agent, a template folder
# whose hooks every new repo copies) or a folder git trusts (safe.directory). Section and key are case-insensitive, the
# subsection (which may hold dots) is not read as a name.
CODE_KEY = re.compile(
    r"^(?:trailer\..+\.(?:command|cmd)|hook\..+\.(?:command|event)|lfs\.customtransfer\..+\.path|"
    r"lfs\.standalonetransferagent|init\.templatedir|safe\.directory|tar\..+\.command|imap\.tunnel|"
    r"core\.attributesfile)$", re.IGNORECASE)  # an attributes file binds paths to a filter or diff driver git runs
SUBMODULE_SECTION = re.compile(r"^submodule(?:\..*)?$", re.IGNORECASE)  # a rename into it can carry an update command
SUBMODULE_UPDATE = re.compile(r"^submodule\..+\.update$", re.IGNORECASE)  # a value starting with ! is a command
# The sections only the new keys put in GUARDED_SECTION: removing or renaming one away only narrows it.
CODE_SECTION = re.compile(r"^(?:trailer|hook|lfs|init|safe|tar|imap)$", re.IGNORECASE)
LOCAL_IGNORED = re.compile(r"^safe\.directory$", re.IGNORECASE)
GUARDED_KEY = re.compile(
    r"^(?:core\.(?:bare|hookspath|worktree)|extensions\..+|remote\..+\.(?:push|mirror)|push\.default)$|"
    + CODE_KEY.pattern, re.IGNORECASE)


def guarded_key(key):
    """Say whether a key written to the person's global or system config can change what the loop guards in a repo:
    core.bare, a hooks path, an include, a remote or url rewrite, a command git runs, an alias, the push settings. A
    key with run-time parts is one when its section is guarded and its last word is built, or the key with each part
    read as a plain name is; `user.${K}` and `branch.$b.rebase` are not."""
    key = key.strip()
    section = key.partition(".")[0]
    if "." not in key or UNREAD_WORD.search(section):
        return True
    if UNREAD_WORD.search(key):
        if GUARDED_SECTION.match(section) and UNREAD_WORD.search(key.rpartition(".")[2]):
            return True
        key = RUNTIME_PART.sub("x", key)
    return bool(GUARDED_KEY.match(key) or INCLUDE_KEY.match(key) or gate_trust.IDENTITY_KEY.match(key)
                or gate_trust.RUNS_KEY.match(key) or gate_commands.runs(key, None))


def code_key(key):
    """Say whether a key is one that runs code or widens trust (CODE_KEY), in any scope. A run-time part of the key is
    read as a plain name: `trailer.$n.command` is one, `user.${K}` is not."""
    key = key.strip()
    return bool(CODE_KEY.match(RUNTIME_PART.sub("x", key) if UNREAD_WORD.search(key) else key))


def code_setting(key, value):
    """Say whether setting a key to a value runs code or widens trust: a CODE_KEY, or a submodule update that begins
    with ! (a command; a mode like rebase is not one). No value (an unset, a -c without =) is no command."""
    key = key.strip()
    if code_key(key):
        return True
    plain = RUNTIME_PART.sub("x", key) if UNREAD_WORD.search(key) else key
    return bool(SUBMODULE_UPDATE.match(plain)) and value is not None and value.lstrip().startswith("!")


def guarded_section(name, away=False):
    """Say whether renaming or removing a section of the global or system config can touch a guarded setting. away: the
    name is only removed or renamed away from, which cannot add a code key, so the sections of CODE_SECTION pass."""
    first = name.strip().partition(".")[0]
    return bool(UNREAD_WORD.search(first) or GUARDED_SECTION.match(first) and not (away and CODE_SECTION.match(first)))


def widens_config(args):
    """Say whether a git config command writes an include path or a key that runs code or widens trust (CODE_KEY, in any
    scope), or writes the person's global or system settings in a
    way that can reach what the loop guards in a repo: a guarded key, a section that holds one, an edit of the file, a
    word the gate cannot read. Another key (user.name, color.ui) there cannot change what the loop guards."""
    parsed = gate_config.parse(args)
    if not gate_config.writes(parsed) and parsed.action != "edit":
        return False
    if INCLUDE_KEY.match(gate_config.key(parsed)):
        return True
    key = gate_config.key(parsed)
    if parsed.action == "rename-section":
        target = parsed.names[1].strip() if len(parsed.names) > 1 else ""
        into_core = re.fullmatch(r"core(?:\..*)?", target, re.IGNORECASE)
        if (guarded_section(target) or SUBMODULE_SECTION.match(target)) and not into_core:
            return True  # a key written to a harmless section moves into one that runs it (core: bare_write's)
    elif parsed.action == "unset" and code_key(key) and not parsed.unreadable:
        return False  # removing a code key only narrows what git runs
    elif code_setting(key, parsed.names[1] if len(parsed.names) > 1 else None) and not (
            LOCAL_IGNORED.match(key.strip()) and not {"global", "system"} & set(parsed.scopes) and not parsed.files):
        return True  # git ignores safe.directory in a repo's own config, so only a wider write of it is refused
    if not {"global", "system"} & set(parsed.scopes):
        return False
    if parsed.action == "edit" or parsed.unreadable or parsed.files or not parsed.names:
        return True
    if parsed.action in ("rename-section", "remove-section"):
        return any(guarded_section(name, away=True) for name in parsed.names[:2])
    return guarded_key(parsed.names[0])


@functools.lru_cache(maxsize=None)
def builtins():
    """Return the names of git's own commands, which no alias can replace."""
    argv = ["git", "--list-cmds=builtins"]
    result = subprocess.run(argv, executable=interpreter.started(argv), capture_output=True, text=True,
                            encoding="utf-8", errors="replace", check=False, timeout=30)
    listed = result.stdout.split() if result.returncode == 0 else []
    return frozenset(listed) | {"commit", "push", "status", "add", "diff", "log", "checkout", "branch", "merge", "pull"}


HELPER_KEY = re.compile(r"^credential(?:\..+)?\.helper$", re.IGNORECASE)
HOOKS_KEY = re.compile(r"^core\.hookspath$", re.IGNORECASE)
HELPER_NAME = re.compile(r"[A-Za-z0-9_-]+\Z")  # git runs git-credential-<name> from its own folder or the PATH


def inert_value(key, value):
    """Say whether a -c value of a code key runs nothing of the agent's: an empty value resets the key, /dev/null as a
    hooks path turns hooks off, and a credential helper that is a bare name (no !, no path, no space) is a plain helper
    git ships. core.editor=vim is not one of these: it persists in the new repo's config and runs when git opens an
    editor, so it stays refused (gate_commands lets only true, : and cat through)."""
    value = value.strip()
    return (not value or HOOKS_KEY.match(key) is not None and value == "/dev/null"
            or HELPER_KEY.match(key) is not None and HELPER_NAME.match(value) is not None)


def code_pair(flag, setting):
    """Say whether a -c (or --config-env) setting of a new repo runs code or widens trust: a key of the code-key list
    (code_setting), a command key the gate refuses to set (gate_commands.runs), or an include. safe.directory is ignored
    in a repo's own config, as bare_option reads it."""
    key, equals, value = setting.partition("=")
    key = key.strip()
    if LOCAL_IGNORED.match(key) or flag == "-c" and equals and inert_value(key, value):
        return False
    return bool(INCLUDE_KEY.match(key) or code_setting(key, value if equals and flag == "-c" else None)
                or gate_commands.setting_refusals([(flag, setting)]))


def new_repo_refusals(word, options, args):
    """Return the refusals for a git clone or git init that puts code in the new repo: a -c or --config of a code key
    (on the command or before it, init.templateDir included) or a --template folder. Read with the same code-key list as
    the config write rules; a plain clone, --depth, --branch, a -c of another key and a plain init pass."""
    if word not in NEW_REPO_WORDS:
        return []
    settings, templates = new_repo_options(word, args)
    given = [("-c", setting) for setting in settings] + [(flag, setting) for flag, setting in option_pairs(options)
                                                           if flag in ("-c", "--config-env")]
    for flag, setting in given:
        if code_pair(flag, setting):
            return [NEW_REPO_CONFIG_REFUSAL.format(word=word, key=setting.partition("=")[0].strip())]
    return [NEW_REPO_TEMPLATE_REFUSAL.format(word=word)] if any(templates) else []
