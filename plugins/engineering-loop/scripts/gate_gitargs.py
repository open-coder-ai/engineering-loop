"""Read a git subcommand's options as git's parse-options reads them: bundled short flags, unambiguous long prefixes.

One reader for every rule that reads a git flag (a value, a switch or the operands left over), so `-qB main`,
`-yx cmd`, `--force-creat main` and `--exe=cmd` are read as `-q -B main`, `-y -x cmd`, `--force-create main` and
`--exec=cmd`. Tables follow git 2.46's `git <command> -h`.
"""
import collections

from gate_options import resolve

# Each command: (short letters, long options), hidden ones included (git <command> --help-all), and those of a
# newer git than the tests run with, named in NEWER. A long option's kind is "" (no value), "=" (a value, attached or
# the next word) or "?" (a value only after "="). A short letter maps to (name, kind); a letter git has no long name
# for is its own name ("B", "D"), which no long prefix reaches.
TRACK = {"t": ("track", "?")}
CHECKOUT_LONG = {"guess": "", "overlay": "", "quiet": "", "recurse-submodules": "?", "progress": "", "merge": "",
                 "conflict": "=", "detach": "", "track": "?", "force": "", "orphan": "=", "overwrite-ignore": "",
                 "ignore-other-worktrees": ""}
PATHSPEC = {"pathspec-from-file": "=", "pathspec-file-nul": ""}
UNIFIED = {"U": ("unified", "=")}  # git 2.56: hunk context for --patch (OPT_DIFF_UNIFIED)
PATCH_CONTEXT = {"unified": "=", "inter-hunk-context": "="}
TABLES = {
    "checkout": ({"b": ("b", "="), "B": ("B", "="), "l": ("l", ""), "q": ("quiet", ""), "m": ("merge", ""),
                  "d": ("detach", ""), "f": ("force", ""), "2": ("ours", ""), "3": ("theirs", ""),
                  "p": ("patch", ""), **UNIFIED, **TRACK},
                 {**CHECKOUT_LONG, **PATHSPEC, **PATCH_CONTEXT, "ours": "", "theirs": "", "patch": "",
                  "ignore-skip-worktree-bits": "", "auto-advance": ""}),
    "switch": ({"c": ("create", "="), "C": ("force-create", "="), "q": ("quiet", ""), "m": ("merge", ""),
                "d": ("detach", ""), "f": ("force", ""), **TRACK},
               {**CHECKOUT_LONG, "create": "=", "force-create": "=", "discard-changes": ""}),
    "restore": ({"s": ("source", "="), "S": ("staged", ""), "W": ("worktree", ""), "q": ("quiet", ""),
                 "m": ("merge", ""), "2": ("ours", ""), "3": ("theirs", ""), "p": ("patch", ""), **UNIFIED},
                {"source": "=", "staged": "", "worktree": "", "ignore-unmerged": "", "overlay": "", "quiet": "",
                 "recurse-submodules": "?", "progress": "", "merge": "", "conflict": "=", "ours": "", "theirs": "",
                 "patch": "", "ignore-skip-worktree-bits": "", **PATCH_CONTEXT, **PATHSPEC}),
    "branch": ({"v": ("verbose", ""), "q": ("quiet", ""), "u": ("set-upstream-to", "="), "r": ("remotes", ""),
                "a": ("all", ""), "d": ("delete", ""), "D": ("D", ""), "m": ("move", ""), "M": ("M", ""),
                "c": ("copy", ""), "C": ("C", ""), "l": ("list", ""), "f": ("force", ""), "i": ("ignore-case", ""),
                **TRACK},
               {"verbose": "", "quiet": "", "track": "?", "set-upstream-to": "=", "unset-upstream": "", "color": "?",
                "remotes": "", "contains": "=", "no-contains": "=", "abbrev": "?", "all": "", "delete": "",
                "move": "", "omit-empty": "", "copy": "", "list": "", "show-current": "", "create-reflog": "",
                "edit-description": "", "force": "", "merged": "=", "no-merged": "=", "column": "?", "sort": "=",
                "points-at": "=", "ignore-case": "", "recurse-submodules": "", "format": "=", "with": "=",
                "without": "=", "set-upstream": "", "delete-merged": "=", "dry-run": "", "forked": "="}),
    "worktree add": ({"f": ("force", ""), "b": ("b", "="), "B": ("B", "="), "d": ("detach", ""),
                      "q": ("quiet", "")},
                     {"force": "", "orphan": "", "detach": "", "checkout": "", "lock": "", "reason": "=", "quiet": "",
                      "track": "", "guess-remote": "", "relative-paths": ""}),
    "rebase": ({"q": ("quiet", ""), "v": ("verbose", ""), "n": ("no-stat", ""), "C": ("C", "="),
                "f": ("force-rebase", ""), "m": ("merge", ""), "i": ("interactive", ""), "S": ("gpg-sign", "?"),
                "x": ("exec", "="), "r": ("rebase-merges", "?"), "s": ("strategy", "="),
                "X": ("strategy-option", "="), "k": ("keep-empty", ""), "p": ("preserve-merges", "")},
               {"onto": "=", "keep-base": "", "no-verify": "", "verify": "", "quiet": "", "verbose": "",
                "no-stat": "", "stat": "", "signoff": "", "committer-date-is-author-date": "",
                "reset-author-date": "", "ignore-whitespace": "", "whitespace": "=", "force-rebase": "", "no-ff": "",
                "ff": "", "continue": "", "skip": "", "abort": "", "quit": "", "edit-todo": "",
                "show-current-patch": "", "apply": "", "merge": "", "interactive": "", "rerere-autoupdate": "",
                "empty": "=", "autosquash": "", "update-refs": "", "gpg-sign": "?", "autostash": "", "exec": "=",
                "rebase-merges": "?", "fork-point": "", "strategy": "=", "strategy-option": "=", "root": "",
                "reschedule-failed-exec": "", "reapply-cherry-picks": "", "keep-empty": "", "preserve-merges": "",
                "allow-empty-message": "", "ignore-date": "", "trailer": "="}),
    # difftool hands the options it does not know to git diff, so a word it does not know is no error here
    "difftool": ({"g": ("gui", ""), "d": ("dir-diff", ""), "y": ("no-prompt", ""), "t": ("tool", "="),
                  "x": ("extcmd", "=")},
                 {"gui": "", "dir-diff": "", "no-prompt": "", "prompt": "", "symlinks": "", "tool": "=",
                  "tool-help": "", "trust-exit-code": "", "extcmd": "=", "no-index": "", "index": ""}),
    "add": ({"n": ("dry-run", ""), "v": ("verbose", ""), "i": ("interactive", ""), "p": ("patch", ""),
             "e": ("edit", ""), "f": ("force", ""), "u": ("update", ""), "N": ("intent-to-add", ""), "A": ("all", ""),
             **UNIFIED},
            {"dry-run": "", "verbose": "", "interactive": "", "patch": "", "edit": "", "force": "", "update": "",
             "renormalize": "", "intent-to-add": "", "all": "", "ignore-removal": "", "refresh": "",
             "ignore-errors": "", "ignore-missing": "", "sparse": "", "chmod": "=", "warn-embedded-repo": "",
             "auto-advance": "", "resolved": "", **PATCH_CONTEXT, **PATHSPEC}),
}
NEWER = {"rebase": ("trailer",), "worktree add": ("relative-paths",),  # git 2.46 and later
         # git 2.56.1, read from its builtin/checkout.c, branch.c and add.c against 2.43.0's
         "checkout": ("unified", "inter-hunk-context", "auto-advance"), "restore": ("unified", "inter-hunk-context"),
         "branch": ("delete-merged", "dry-run", "forked"),
         "add": ("unified", "inter-hunk-context", "auto-advance", "resolved")}
KEEPS_UNKNOWN = ("difftool",)
# The commands whose rules read their operands: an option the reader does not know might take the next word, so in a
# repo the loop judges it is refused, not guessed (git itself refuses an option it does not have).
STRICT = ("checkout", "switch", "restore", "branch", "worktree add", "rebase")
UNREAD_REFUSAL = ("git {word} with an option the gate cannot read ({flags}): not one git {word} has, or an "
                  "abbreviation of more than one. Write the option out in full.")
ITEM_REFUSED = ("difftool", "mergetool", "filter-branch")
ITEM_REFUSAL = ("git {word} runs commands or rewrites history from options and settings the gate does not read: an "
                "item session does not run it. Use git diff, or ask a person.")

Read = collections.namedtuple("Read", "options operands paths unreadable")


def older(key):
    """Return the long options of a table that a git older than its NEWER names has: an abbreviation ambiguous only
    because of a newer option is read as the older one, as that git reads it."""
    return {name: kind for name, kind in TABLES[key][1].items() if name not in NEWER.get(key, ())}


def table_word(word, args):
    """Return the key of the table that reads a git command's arguments ("worktree add"), and those arguments."""
    if word == "worktree":
        return ("worktree add", args[1:]) if args[:1] == ["add"] else (None, args)
    return (word if word in TABLES else None), args


def read(word, args):
    """Return Read(options, operands, paths, unreadable) of a git command's arguments, as git reads them.

    options is a list of (name, value or None); operands the words before --, paths those after it; unreadable each
    option as typed that the command has not, or that abbreviates more than one. None when no table reads the command.
    """
    key, args = table_word(word, args)
    if key is None:
        return None
    letters, names = TABLES[key]
    options, operands, unreadable, index = [], [], [], 0
    while index < len(args):
        token = args[index]
        index += 1
        if token == "--":
            return Read(options, operands, args[index:], unreadable)
        if token in ("-h", "--help", "--help-all"):  # git's parse-options answers these for every command
            options.append(("help", None))
        elif token.startswith("--"):
            flag, equals, value = token.partition("=")
            name = resolve(flag, names) or resolve(flag, older(key))  # git 2.56 refuses what is ambiguous only there
            kind = names.get(name, "")
            if name is None or equals and (name.startswith("no-") and name not in names or kind == ""):
                unreadable.append(token)
            elif equals:
                options.append((name, value))
            elif kind == "=":
                options.append((name, args[index] if index < len(args) else None))
                index += 1
            else:
                options.append((name, None))
        elif token.startswith("-") and len(token) > 1:
            index = read_bundle(token, args, index, letters, options, unreadable)
        else:
            operands.append(token)
    return Read(options, operands, [], unreadable)


def read_bundle(token, args, index, letters, options, unreadable):
    """Read one bundle of short flags (-qB name, -yxcmd) into options; return the index of the next word."""
    for position, letter in enumerate(token[1:], 1):
        name, kind = letters.get(letter, (None, ""))
        if name is None:
            unreadable.append(token)
            continue  # a letter git does not have: git refuses the bundle; read on, so a value letter is not missed
        rest = token[position + 1:]
        if kind == "=":
            options.append((name, rest or (args[index] if index < len(args) else None)))
            return index + (0 if rest else 1)
        if kind == "?" and rest:
            options.append((name, rest))
            return index
        options.append((name, None))
    return index


def values(word, args, *names):
    """Return the values given to any of the named options of a git command, in order."""
    found = read(word, args)
    return [value for name, value in (found.options if found else []) if name in names and value is not None]


def given(word, args, *names):
    """Say whether any of the named options is given to a git command."""
    found = read(word, args)
    return bool(found) and any(name in names for name, _ in found.options)


def operands(word, args):
    """Return the words of a git command that are not options or their values, before any --."""
    found = read(word, args)
    return found.operands if found else []


def unreadable(word, args):
    """Return the options of a git command the gate reads strictly that it cannot read, as typed."""
    key = table_word(word, args)[0]
    return read(word, args).unreadable if key in STRICT else []


def item_refusal(word):
    """Return the refusal for a git command an item session does not run, else None."""
    return ITEM_REFUSAL.format(word=word) if word in ITEM_REFUSED else None
