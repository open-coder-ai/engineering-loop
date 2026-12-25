"""Refuse the git options and arguments that run a program, write a file or reach outside the repo."""
import gate_options
import os
import re
import shlex
from gate_base import BRACES, NETWORK_WORDS, git
from gate_gitconfig import abbreviates, injects_config, long_flags, new_repo_refusals
from gate_gitrepo_known import dry_run_sandbox, known, machine_linked
from gate_shell import drive_path, option_pairs


SUBSTITUTION = re.compile(r"[$`]")


OUTPUT_REFUSAL = "git diff, log or show with --output writes a file; a look at the changes writes none."


EXTERNAL_REFUSAL = "git diff, log or show with --ext-diff or --no-index runs a configured program or leaves the repo."


CONFIG_OPTION_REFUSAL = ("git -C with -c, --config-env or --exec-path can make git run a command (core.fsmonitor, "
                         "diff.external) under a rule that allows git -C: no agent passes them together.")


OUTPUT_WORDS = ("diff", "log", "show")


PACK_REFUSAL = "git network commands with --upload-pack, --receive-pack or --exec runs the program it names."


REMOTE_REFUSAL = ("git fetch, pull, push or ls-remote of a URL or a path: name a remote the repo has (origin), "
                  "never an address. A remote a script adds itself cannot be read: name it origin, or push in a "
                  "command of its own.")


FILE_REFUSAL = "git commit -F, --file or --template of a file outside the repo reads a file git does not track."


GIT_DIR_REFUSAL = "git -C of a .git folder or a path inside one acts on no work tree: use git -C of the repo."


REPO_OPTION_REFUSAL = ("git --git-dir, --work-tree or --namespace (or GIT_DIR, GIT_WORK_TREE, GIT_NAMESPACE) "
                       "moves the repo the command acts on: use git -C.")


BUILT_REFUSAL = ("git -C with a $, a backtick or a {a,b} outside the -C folder: the command is built at run time."
                 " Write the folder out, or set it on the same line as fixed text:"
                 " D=/path/to/folder; git -C \"$D\" status.")


OUTSIDE_REFUSAL = ("git diff, log or show of a path outside the repo reads a file git does not track "
                   "(an absolute, ~ or .. path, or two paths in a folder that is no repo).")


# a word that only reads as a revision (before the folder it is cloned into is there, a diff of two is no diff of files)
REVISION = re.compile(r"^(?:HEAD(?:[~^]\d*)*|[0-9a-f]{40})$")


def moves_repo(options):
    """Say whether git's own options carry --git-dir, --work-tree or --namespace, or an abbreviation of one."""
    names = ("--git-dir", "--work-tree", "--namespace")
    return any(token.startswith("--") and len(token.split("=")[0]) >= 4 and any(
        name.startswith(token.split("=")[0]) for name in names) for token in options)


def in_git_dir(options, where):
    """Say whether a git command with a -C acts on a .git folder or inside one, which the gate cannot tie to a repo."""
    parts = os.path.realpath(where).replace("\\", "/").lower().split("/")
    return any(token.startswith("-C") for token in options) and ".git" in parts


def work_tree_top(where):
    """Return the real top of the git work tree a folder is in, or "" when it is in none."""
    top = (git(where, "rev-parse", "--show-toplevel", check=False) or "").strip() if os.path.isdir(where) else ""
    return os.path.realpath(top) if top else ""


def path_arguments(args):
    """Return the arguments of a git diff, log or show that name a path: all after --, else each non-option."""
    found, paths = [], False
    for token in args:
        if token == "--":
            paths = True
        elif paths or not token.startswith("-"):
            found.append(token)
    return found


def outside_paths(args, where):
    """Return the path arguments of a git diff, log or show that are absolute, start with ~ or climb with .., and
    that do not resolve inside the repo the command acts on (its top included)."""
    top = work_tree_top(where)
    found = []
    for token in path_arguments(args):
        plain = drive_path(os.path.expanduser(token))
        reaches = os.path.isabs(plain) or token.startswith("~") or ".." in re.split(r"[\\/]", token)
        real = os.path.realpath(os.path.join(where, plain))
        if reaches and not (top and (real == top or real.startswith(top + os.sep))):
            found.append(token)
    return found


def two_paths_outside_a_repo(word, args, where):
    """Say whether a git diff names two or more paths in a folder that is in no work tree (an implicit --no-index)."""
    if word != "diff" or len(path_arguments(args)) < 2 or work_tree_top(where):
        return False
    return not all(REVISION.match(token) and not os.path.lexists(os.path.join(where, token))  # HEAD~6 HEAD: no files
                   for token in path_arguments(args))


def signs_are_letters(line):
    """Say whether a whole line is only `git -C <folder> add` or `commit`, joined by &&, with every $ and backtick in
    single quotes: there they are letters of a name, and nothing on such a line reads them again (best effort: any
    other line is judged as before)."""
    quote = ""
    for char in line or "$":
        if quote:
            if quote == '"' and char in "$`\\":
                return False
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char in "$`\\;|<>()#{}\n":
            return False
    if quote:
        return False
    lexer = shlex.shlex(line, posix=True, punctuation_chars="&")
    lexer.whitespace_split, lexer.commenters = True, ""
    parts = [[]]
    for token in lexer:
        if token == "&&":
            parts.append([])
        else:
            parts[-1].append(token)
    return all(part[:2] == ["git", "-C"] and "&" not in part
               and [word for word in part[3:] if word != "--literal-pathspecs"][:1] in (["add"], ["commit"])
               for part in parts)


def built_at_run_time(options, args, word, line=""):
    """Say whether a git -C command has a $ or backtick anywhere (a -C value included), a brace in a -C value, or a
    {a,b} in any other word. A $ or backtick the whole line holds as a letter does not count."""
    folders = [value for flag, value in option_pairs(options) if flag == "-C"]
    values = [*options, word or "", *args]
    letters = signs_are_letters(line)
    return (any(not letters and SUBSTITUTION.search(token) or BRACES.search(token) for token in values)
            or any(char in value for value in folders for char in "{}"))


def remote_names(where):
    """Return the remotes the repo a git command acts on has, always with origin."""
    listed = (git(where, "remote", check=False) or "").split() if os.path.isdir(where) else []
    return {*listed, "origin"}


def file_options(args):
    """Return the files a git commit reads its message from: the values of -F, --file, -t and --template."""
    found, index = [], 0
    while index < len(args) and args[index] != "--":
        token, value = args[index], None
        flags = long_flags([token])
        if flags and any(abbreviates(flags[0], name, least) for name, least in (("--file", 5), ("--template", 4))):
            value = token.partition("=")[2] if "=" in token else (args[index + 1] if index + 1 < len(args) else "")
        elif token.startswith("-") and not token.startswith("--"):
            for at, letter in enumerate(token[1:], 1):
                if letter in "Ft":
                    value = token[at + 1:] or (args[index + 1] if index + 1 < len(args) else "")
                    break
                if letter in "mCcu":
                    break
        if value is not None:
            found.append(value)
        index += 1
    return found


def outside_repo(paths, where):
    """Return the paths that do not resolve inside the work tree a command acts on (a lone - is stdin, not a path)."""
    top = work_tree_top(where)
    found = []
    for token in paths:
        real = os.path.realpath(os.path.join(where, drive_path(os.path.expanduser(token))))
        if token != "-" and not (top and (real == top or real.startswith(top + os.sep))):
            found.append(token)
    return found


def network_attacks(word, args, where):
    """Return the refusals for a git fetch, pull, push or ls-remote that runs a program or goes to an address."""
    found = []
    packs = (("--upload-pack", 3), ("--receive-pack", 3), ("--exec", 3))
    if any(abbreviates(flag, name, least) for flag in long_flags(args) for name, least in packs):
        found.append(PACK_REFUSAL)
    beside = known(where) or dry_run_sandbox(where) is not None
    if any(name not in remote_names(where) for name in gate_options.repositories(word, args, beside)):
        found.append(REMOTE_REFUSAL)
    return found


def git_attacks(word, options, args, where, line=""):
    """Return the refusals for a git command that can run a program or write a file whatever repo it is in."""
    found = []
    built = any(token.startswith("-C") for token in options) and built_at_run_time(options, args, word, line)
    if built and machine_linked():
        found.append(BUILT_REFUSAL)
    if word in OUTPUT_WORDS and outside_paths(args, where) or two_paths_outside_a_repo(word, args, where):
        found.append(OUTSIDE_REFUSAL)
    if injects_config(options) and machine_linked():
        found.append(CONFIG_OPTION_REFUSAL)
    found += new_repo_refusals(word, options, args)
    if moves_repo(options):
        found.append(REPO_OPTION_REFUSAL)
    if in_git_dir(options, where):
        found.append(GIT_DIR_REFUSAL)
    if word in NETWORK_WORDS:
        found += network_attacks(word, args, where)
    if word == "commit" and outside_repo(file_options(args), where):
        found.append(FILE_REFUSAL)
    if word in OUTPUT_WORDS:
        flags = long_flags(args)
        if any(abbreviates(flag, "--output", 6) for flag in flags):
            found.append(OUTPUT_REFUSAL)
        if any(abbreviates(flag, "--ext-diff", 5) or flag == "--no-index" for flag in flags):
            found.append(EXTERNAL_REFUSAL)
    return found
