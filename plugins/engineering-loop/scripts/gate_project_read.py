"""Read every word of a git command that can write a ref, or say it is unread; the project branch rule judges only
what it has read.

Each ref-writing command's options come from git's own table (gate_project_options.json, made from
`git <command> --help-all` by tools/gate_project_options.py). An option is read only by its exact spelling: an
abbreviation, an option the table does not have, a value where none is taken, or an option given beside its --no-
form is unread. Words after -- are operands too. A -c setting is read only when it is known not to change where
a ref goes, or is one the rule applies.
"""
import collections
import json
import os
import re

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "gate_project_options.json"),
          encoding="utf-8") as _handle:
    TABLES = json.load(_handle)["commands"]
TABLES.update({key: {"short": {}, "long": {}} for key in ("remote remove", "remote rm")})
# Subcommands that write no ref, or none the rule protects (tags, notes, the stash, remote-tracking refs, replace refs).
READ_ONLY = frozenset((
    "add", "rm", "mv", "restore", "status", "log", "show", "diff", "diff-tree", "diff-index", "diff-files", "blame",
    "annotate", "grep", "ls-files", "ls-tree", "ls-remote", "rev-parse", "rev-list", "cat-file", "describe",
    "shortlog", "reflog", "show-ref", "for-each-ref", "merge-base", "name-rev", "tag", "notes", "init", "clone", "gc",
    "fsck", "prune", "repack", "count-objects", "version", "help", "var", "check-ignore", "check-attr",
    "check-ref-format", "check-mailmap", "whatchanged", "range-diff", "format-patch", "archive", "apply", "config",
    "clean", "cherry", "request-pull", "show-branch", "verify-commit", "verify-tag", "sparse-checkout", "rerere",
    "commit-tree", "write-tree", "read-tree", "hash-object", "update-index", "checkout-index", "merge-tree",
    "merge-file", "mktag", "mktree", "interpret-trailers", "column", "bisect", "stripspace", "get-tar-commit-id",
    "mergetool", "difftool", "maintenance", "pack-refs"))
# Subcommands read by their own first word: the ones in the table are read strictly, the others write no branch.
NESTED = ("worktree", "remote", "stash", "submodule", "bundle", "lfs")
NESTED_REFUSED = {"submodule": ("foreach",), "bundle": ("unbundle",), "lfs": ("migrate",)}
# git lfs moves objects, never refs (lfs push, fetch and pull send or get LFS files only), except lfs migrate, which
# rewrites branches; a subcommand not listed here is not read.
LFS = ("checkout", "clean", "clone", "dedup", "env", "ext", "fetch", "fsck", "install", "lock", "locks", "logs",
       "ls-files", "merge-driver", "pointer", "post-checkout", "post-commit", "post-merge", "pre-push", "prune", "pull",
       "push", "smudge", "standalone-file", "status", "track", "uninstall", "unlock", "untrack", "update", "version")
# Options git takes a value for only when one follows (PARSE_OPT_LASTARG_DEFAULT): git branch --merged alone lists.
LASTARG = {"branch": ("merged", "no-merged", "contains", "no-contains", "with", "without")}
# Settings read on git's command line: safe ones change no ref's destination; applied ones the rule takes into State.
# Each SAFE key is checked against git-config(1): it sets how git shows, signs, authenticates, cleans up or
# reuses, never which ref a command writes. Keys that run a program (credential.helper, core.fsmonitor) are judged
# by loop_gate's own -c rules; here they move no branch. An editor may rewrite a rebase's todo list (an update-ref
# line moves any branch), so core.editor and sequence.editor are read only as an editor that changes nothing.
SAFE = re.compile(r"^(?:user|color|advice|i18n|log|format|status|column|versionsort|gpg|http|credential|rerere)\..+$|"
                  r"^(?:core\.(?:quotepath|abbrev|fsmonitor)|commit\.gpgsign|tag\.gpgsign|merge\.(?:conflictstyle|log)|"
                  r"pull\.(?:rebase|ff)|rebase\.(?:autostash|autosquash|abbreviatecommands)|init\.defaultbranch|"
                  r"protocol\.version|gc\.auto|fetch\.prune|push\.autosetupremote)$", re.I)
EDITORS = re.compile(r"^(?:core\.editor|sequence\.editor)$", re.I)
IDLE_EDITORS = ("true", ":")
APPLIED = re.compile(r"^(?:push\.default|remote\.(?P<remote>.+)\.(?P<what>push|mirror|fetch)|branch\.(?P<branch>.+)\."
                     r"merge|rebase\.updaterefs)$", re.I)
TRUE, FALSE = ("true", "yes", "on", "1"), ("false", "no", "off", "0")

Read = collections.namedtuple("Read", "key options operands paths")


class Unread(Exception):
    """A word the gate cannot read with certainty; the command is refused."""


def table_key(word, args):
    """Return (the table key, the arguments after it), or (None, args) for a command that writes no branch.

    A nested command is read by its first word that is no option (git remote -v add). Raises Unread for a subcommand
    the gate does not read at all.
    """
    if word in NESTED:
        at = next((at for at, token in enumerate(args) if not token.startswith("-")), len(args))
        sub = args[at] if at < len(args) else None
        if sub in NESTED_REFUSED.get(word, ()) or word == "lfs" and sub not in (None, *LFS) or word in (
                "remote", "worktree") and any(
                token not in ("-v", "--verbose") for token in args[:at]):
            raise Unread(f"git {word} {' '.join(args[:at + 1])}")
        return (f"{word} {sub}", args[at + 1:]) if f"{word} {sub}" in TABLES else (None, args)
    if word in TABLES:
        return word, args
    if word in READ_ONLY:
        return None, args
    raise Unread(f"git {word}, a subcommand the gate does not read")


def read(word, args):
    """Return Read(key, options [(name, value)], operands, paths) of a git command, or None when it writes no branch.

    paths are the words after --; operands those before it. Raises Unread for any word not read with certainty.
    """
    key, args = table_key(word, args)
    if key is None:
        return None
    letters, names = TABLES[key]["short"], TABLES[key]["long"]
    options, operands, index = [], [], 0
    while index < len(args):
        token = args[index]
        index += 1
        if token == "--":
            return finish(key, options, operands, args[index:])
        if token.startswith("--"):
            name, equals, value = token[2:].partition("=")
            kind = names.get(name)
            if kind is None or equals and kind == "":
                raise Unread(f"git {key} {token}")
            if kind == "=" and not equals and index >= len(args) and name in LASTARG.get(key, ()):
                options.append((name, None))
                continue
            if kind == "=" and not equals:
                if index >= len(args):
                    raise Unread(f"git {key} {token} with no value")
                value, index = args[index], index + 1
            options.append((name, value if equals or kind == "=" else None))
        elif token.startswith("-") and len(token) > 1:
            index = bundle(key, token, args, index, letters, options)
        else:
            operands.append(token)
    return finish(key, options, operands, [])


def bundle(key, token, args, index, letters, options):
    """Read one bundle of short options (-qf, -mmsg, -m msg) into options; return the index of the next word."""
    for at, letter in enumerate(token[1:], 1):
        if letter not in letters:
            raise Unread(f"git {key} {token}")
        name, kind = letters[letter]
        rest = token[at + 1:]
        if kind == "=":
            if not rest and index >= len(args):
                raise Unread(f"git {key} {token} with no value")
            options.append((name, rest or args[index]))
            return index + (0 if rest else 1)
        if kind == "?" and rest:
            options.append((name, rest))
            return index
        options.append((name, None))
    return index


def finish(key, options, operands, paths):
    """Return the Read, refusing an option given beside its --no- form (the last would win, the gate reads both)."""
    names = {name for name, _ in options}
    clash = next((name for name in names if f"no-{name}" in names), None)
    if clash:
        raise Unread(f"git {key} --{clash} beside --no-{clash}")
    return Read(key, options, operands, paths)


def overrides(options):
    """Return {key: value} of the -c and --config-env settings before a git subcommand; raises Unread for any setting
    that is neither safe nor applied, and for --config-env (its value is in the environment)."""
    found = {}
    for at, token in enumerate(options):
        if token == "--config-env" or token.startswith("--config-env="):
            raise Unread("git --config-env, a setting from the environment")
        value = options[at + 1] if token == "-c" and at + 1 < len(options) else token[2:] if token.startswith(
            "-c") and len(token) > 2 else None
        if value is None:
            continue
        name, _, given = value.partition("=")
        if EDITORS.match(name) and given in IDLE_EDITORS:
            continue
        if APPLIED.match(name):
            found[name.lower()] = given
        elif not SAFE.match(name):
            raise Unread(f"git -c {name}, a setting that may change where a ref goes")
    return found


def boolean(value):
    """Return a git boolean setting's value, or raise Unread."""
    if value.lower() in TRUE or value == "":
        return True
    if value.lower() in FALSE:
        return False
    raise Unread(f"the setting value {value}")
