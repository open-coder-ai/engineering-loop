"""Read git's own options, and those of git push, fetch, pull and ls-remote, as git's option parser reads them."""
import re

# git's options before its subcommand (git 2.45): each one exactly, as git takes no abbreviation there.
GLOBAL_FLAGS = ("-v", "--version", "-h", "--help", "-p", "--paginate", "-P", "--no-pager", "--no-replace-objects",
                "--no-lazy-fetch", "--no-optional-locks", "--no-advice", "--bare", "--literal-pathspecs",
                "--glob-pathspecs", "--noglob-pathspecs", "--icase-pathspecs", "--html-path", "--man-path",
                "--info-path", "--exec-path")
GLOBAL_VALUES = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--attr-source")
GLOBAL_JOINED = ("--git-dir=", "--work-tree=", "--namespace=", "--config-env=", "--attr-source=", "--exec-path=",
                 "--list-cmds=")
# Long options of each network command: "" takes no value, "=" a value (attached or the next word), "?" one only
# after "=". Short letters map to the long option they are.
LONG = {
    "push": {"verbose": "", "quiet": "", "repo": "=", "all": "", "branches": "", "mirror": "", "delete": "",
             "tags": "", "dry-run": "", "porcelain": "", "force": "", "force-with-lease": "?",
             "force-if-includes": "", "recurse-submodules": "=", "thin": "", "receive-pack": "=", "exec": "=",
             "set-upstream": "", "progress": "", "prune": "", "verify": "", "follow-tags": "", "signed": "?",
             "atomic": "", "push-option": "=", "ipv4": "", "ipv6": ""},
    "fetch": {"verbose": "", "quiet": "", "all": "", "set-upstream": "", "append": "", "atomic": "",
              "upload-pack": "=", "force": "", "multiple": "", "tags": "", "jobs": "=", "prefetch": "", "prune": "",
              "prune-tags": "", "recurse-submodules": "?", "dry-run": "", "porcelain": "", "write-fetch-head": "",
              "keep": "", "update-head-ok": "", "progress": "", "depth": "=", "shallow-since": "=",
              "shallow-exclude": "=", "deepen": "=", "unshallow": "", "refetch": "", "submodule-prefix": "=",
              "recurse-submodules-default": "=", "update-shallow": "", "refmap": "=", "server-option": "=",
              "ipv4": "", "ipv6": "", "negotiation-tip": "=", "negotiate-only": "", "filter": "=",
              "auto-maintenance": "", "auto-gc": "", "show-forced-updates": "", "write-commit-graph": "",
              "stdin": ""},
    "ls-remote": {"quiet": "", "upload-pack": "=", "exec": "=", "tags": "", "heads": "", "refs": "",
                  "get-url": "", "sort": "=", "exit-code": "", "symref": "", "server-option": "="},
}
MERGE = {"stat": "", "summary": "", "log": "?", "signoff": "", "squash": "", "commit": "", "edit": "", "cleanup": "=",
         "ff": "", "ff-only": "", "verify": "", "verify-signatures": "", "autostash": "", "strategy": "=",
         "strategy-option": "=", "gpg-sign": "?", "rebase": "?", "allow-unrelated-histories": ""}
PULL_DROPS = ("multiple", "prefetch", "prune-tags", "porcelain", "write-fetch-head", "update-head-ok", "refetch",
              "submodule-prefix", "recurse-submodules-default", "negotiate-only", "filter", "auto-maintenance",
              "auto-gc", "write-commit-graph", "stdin")
SHORT = {
    "push": {"v": "verbose", "q": "quiet", "d": "delete", "n": "dry-run", "f": "force", "u": "set-upstream",
             "o": "push-option", "4": "ipv4", "6": "ipv6"},
    "fetch": {"v": "verbose", "q": "quiet", "a": "append", "f": "force", "m": "multiple", "t": "tags", "j": "jobs",
              "p": "prune", "P": "prune-tags", "k": "keep", "u": "update-head-ok", "o": "server-option",
              "4": "ipv4", "6": "ipv6", "n": "no-tags"},
    "pull": {"v": "verbose", "q": "quiet", "r": "rebase", "s": "strategy", "X": "strategy-option", "S": "gpg-sign",
             "a": "append", "f": "force", "t": "tags", "p": "prune", "j": "jobs", "k": "keep", "o": "server-option",
             "4": "ipv4", "6": "ipv6", "n": "no-stat"},
    "ls-remote": {"q": "quiet", "t": "tags", "h": "heads", "o": "server-option"},
}
NETWORK_REFUSAL = ("git push, fetch, pull or ls-remote with an option the gate cannot read ({flags}): not one git has, "
                   "or an abbreviation of more than one. Write the option out in full.")
GLOBAL_REFUSAL = ("git with an option the gate cannot read before its subcommand ({flags}): not one of git's own. "
                  "Write git's options out in full, or none.")


def long_options(word):
    """Return {name: kind} of a network command's long options; pull has most of fetch's and the merge options."""
    if word != "pull":
        return LONG.get(word, {})
    fetch = {name: kind for name, kind in LONG["fetch"].items() if name not in PULL_DROPS}
    return {**fetch, "jobs": "?", **MERGE}


def global_unknown(options):
    """Return git's own options before its subcommand that git does not have, as typed (-C and -c values skipped)."""
    found, index = [], 0
    while index < len(options):
        token = options[index]
        index += 1
        if token in GLOBAL_VALUES:
            index += 1
        elif token in GLOBAL_FLAGS or token.startswith(GLOBAL_JOINED) or re.match(r"^-[Cc].", token):
            continue
        elif token.startswith("-"):
            found.append(token)
    return found


def resolve(flag, names):
    """Return the long option a --flag is, exactly or as the only one it abbreviates (a --no- form too), else None.

    The name comes back with "no-" when the flag negates it; a negated option takes no value.
    """
    typed = flag[2:]
    every = [*names, *("no-" + name for name in names)]
    if typed in every:
        return typed
    found = [name for name in every if typed and name.startswith(typed)]
    return found[0] if len(found) == 1 else None


def read(word, args):
    """Return (options, operands, unreadable) of a network command's arguments as git reads them.

    options is a list of (long name, value or None); operands are the words that are not options or values, also
    after --; unreadable lists each option as typed that git has not, or that abbreviates more than one.
    """
    names, letters = long_options(word), SHORT.get(word, {})
    options, operands, unreadable, index = [], [], [], 0
    while index < len(args):
        token = args[index]
        index += 1
        if token == "--":
            operands += args[index:]
            break
        if token.startswith("--"):
            flag, equals, value = token.partition("=")
            name = resolve(flag, names)
            kind = names.get(name, "")
            if name is None or equals and (name.startswith("no-") or kind == ""):
                unreadable.append(token)
            elif equals:
                options.append((name, value))
            elif kind == "=":
                options.append((name, args[index] if index < len(args) else None))
                index += 1
            else:
                options.append((name, None))
        elif token.startswith("-") and len(token) > 1:
            for position, letter in enumerate(token[1:], 1):
                name = letters.get(letter)
                if name is None:
                    unreadable.append(token)
                    break
                kind = names.get(name, "")
                rest = token[position + 1:]
                if kind == "=":
                    value = rest or (args[index] if index < len(args) else None)
                    index += 0 if rest else 1
                    options.append((name, value))
                    break
                if kind == "?" and rest:
                    options.append((name, rest))
                    break
                options.append((name, None))
        else:
            operands.append(token)
    return options, operands, unreadable


def repositories(word, args, beside=True):
    """Return the repositories a network command names: its first operand, a push's --repo, fetch --multiple's all.

    git sends a push to its first operand even beside a --repo; without beside, that operand is left out there.
    """
    options, operands, _ = read(word, args)
    named = dict(options)
    repos = [value for name, value in options if word == "push" and name == "repo" and value is not None]
    if word == "fetch" and ("multiple" in named or "all" in named):
        found = list(operands) + repos
    elif word == "push" and operands and beside:
        found = operands[:1]  # git push.c: a first operand replaces any --repo
    else:
        found = (operands[:1] if beside or not repos else []) + repos
    return [name for name in found if name != "."]


def push_refspecs(args):
    """Return the refspecs a git push names, as git reads them: its operands after the first, which is the
    repository. A --repo names the repository only when no operand does, so it never makes the first a refspec."""
    return read("push", args)[1][1:]


def push_beside_repo(args):
    """Return the first operand of a git push beside a --repo, as a list: git takes it as the repository, and the
    gate judges it as a refspec too, so a word that reads as one is never passed unjudged."""
    options, operands, _ = read("push", args)
    return operands[:1] if any(name == "repo" for name, _ in options) else []


def push_repository(args):
    """Return the repository a git push sends to by its words: the first operand, else --repo, else None."""
    options, operands, _ = read("push", args)
    repos = [value for name, value in options if name == "repo" and value]
    return operands[0] if operands else repos[-1] if repos else None



# gh api's own flags (gh 2.x), read by pflag: a value flag takes -Xv, -X=v, -X v, --method=v or --method v, and
# boolean letters bundle before one (-iXPUT). pflag takes no abbreviation of a long flag.
GH_API_SHORT = {"X": "method", "F": "field", "f": "raw-field", "H": "header", "p": "preview", "q": "jq",
                "t": "template", "i": "include", "h": "help"}
GH_API_VALUES = ("method", "field", "raw-field", "header", "preview", "jq", "template", "input", "hostname", "cache")


def gh_api(args):
    """Return ([(long name, value)], operands) of gh api's arguments as pflag reads them; a flag gh api does not
    have comes back by its typed name with no value."""
    options, operands, index = [], [], 0
    while index < len(args):
        token = args[index]
        index += 1
        if token == "--":
            operands += args[index:]
            break
        if token.startswith("--"):
            name, equals, value = token[2:].partition("=")
            if name in GH_API_VALUES and not equals:
                value, index = (args[index] if index < len(args) else None), index + 1
            options.append((name, value if equals or name in GH_API_VALUES else None))
        elif token.startswith("-") and len(token) > 1:
            for position, letter in enumerate(token[1:], 1):
                name = GH_API_SHORT.get(letter, letter)
                if name not in GH_API_VALUES:
                    options.append((name, None))
                    continue
                rest = token[position + 1:]
                value = rest[1:] if rest.startswith("=") else rest
                if not rest:
                    value, index = (args[index] if index < len(args) else None), index + 1
                options.append((name, value))
                break
        else:
            operands.append(token)
    return options, operands
