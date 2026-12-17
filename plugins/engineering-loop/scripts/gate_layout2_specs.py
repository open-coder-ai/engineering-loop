"""Gate layout 2: git in a specs repo, which commands read and which write it (H5 split of gate_layout2.py)."""
import os
import re

import gate_option_words
import loop_paths

from gate_layout2_base import same, inside, program_of, work_folder


SPECS_READS = frozenset({"status", "log", "diff", "show", "ls-files", "ls-tree", "rev-parse", "rev-list", "blame",
                         "grep", "cat-file", "diff-tree", "diff-index", "diff-files", "describe", "shortlog",
                         "whatchanged", "show-ref", "for-each-ref", "merge-base", "name-rev", "check-ignore",
                         "count-objects", "version", "help", "ls-remote"})
SPECS_WRITES = frozenset({"add", "commit", "rm", "mv", "fetch", "push"})  # their paths and remotes are judged elsewhere
BRANCH_LISTING = frozenset({"-a", "-r", "-v", "-vv", "-l", "--list", "--show-current", "--all", "--remotes",
                            "--verbose"})


def is_specs_repo(folder, specs):
    """Say whether a folder is in a specs repo (the resolved paths of the specs repos the loop knows)."""
    top = loop_paths.production_root(folder)
    return top is not None and any(same(top, place) for place in specs)


def checkout_feature(root):
    """Return the feature a work checkout is (the loop home's work/<project>/<feature>), else None."""
    work = work_folder()
    if not root or not inside(root, work):
        return None
    below = os.path.relpath(os.path.realpath(root), work).split(os.sep)
    return below[1] if len(below) == 2 and below[0] != "." else None


SPECS_COMMAND_REFUSAL = ("specs repo: git {word} {does} in a specs repo; the remote, the config, the hooks and the "
                         "repositories under it decide what the driver's git runs on this machine, so no session "
                         "writes them (any session kind; reading with status, log, show, diff or grep stays allowed).")
CONFIG_READS = ("--get", "--get-all", "--get-regexp", "--list", "-l")
CONFIG_SHOWS = ("--show-origin", "--show-scope", "--null", "-z", "--name-only", "--includes", "--no-includes")
CONFIG_WRITES = ("--add", "--unset", "--unset-all", "--replace-all", "--edit", "-e", "--rename-section",
                 "--remove-section")


def letters_hold(flag, letters, takes=""):
    """Say whether a short option, or a cluster of them, holds one of the letters before one that takes a value."""
    if not re.match(r"-[A-Za-z0-9]", flag):
        return False
    for letter in flag[1:]:
        if letter in letters:
            return True
        if letter in takes:
            return False
    return False


def reads_config(args):
    """Say whether git config args are a read: a read flag first, after any flags that only change how it shows."""
    shown = [token for token in args if token not in CONFIG_SHOWS]
    if any(token in CONFIG_WRITES or token.startswith("-") and token not in CONFIG_READS + CONFIG_SHOWS
           for token in args):
        return False
    return bool(shown) and (shown[0] in CONFIG_READS or len(shown) == 1 or shown[0] == "get" and len(shown) <= 3)
INIT_WORDS = ("init", "clone")
MAKES_VALUES = {
    "init": ("initial-branch", "template", "separate-git-dir", "object-format", "ref-format"),
    "clone": ("branch", "origin", "config", "depth", "reference", "reference-if-able", "template", "separate-git-dir",
              "jobs", "filter", "shallow-since", "shallow-exclude", "upload-pack", "server-option", "bundle-uri",
              "revision", "ref-format", "object-format"),
}
MAKES_SHORT = {"init": "b", "clone": "boc" + "ju"}


def in_specs(path, specs):
    """Say whether a path is in a specs repo or is one, by where it resolves (never by asking git, which finds a nested
    repository first)."""
    real = os.path.realpath(path)
    return any(inside(real, place) for place in specs)


def specs_command_refusal(word, args, target, specs):
    """Return the refusal for a git command that changes what git runs in a specs repo, for any session (a person's own
    session included, a feature session too): config, remote, gc, maintenance, hook, submodule, worktree (other than
    list) and a repository created inside a specs repo (init, clone). The reads of config and remote stay allowed."""
    if word in INIT_WORDS:
        plain = gate_option_words.operands_of(args, MAKES_VALUES[word], MAKES_SHORT[word])
        place = plain[-1] if plain and (word == "init" or len(plain) > 1) else "."
        if in_specs(os.path.join(target, place), specs) or (word == "clone" and in_specs(target, specs)):
            return [SPECS_COMMAND_REFUSAL.format(word=word, does="would create a repository (a .git folder)")]
        return []
    if not in_specs(target, specs):
        return []
    plain = [token for token in args if not token.startswith("-")]
    if word == "config" and reads_config(args):
        return []
    if word == "remote" and (args in ([], ["-v"], ["--verbose"]) or args[:1] in (["show"], ["get-url"])):
        return []
    if word == "worktree" and plain[:1] == ["list"]:
        return []
    if word == "grep" and any(token == "--open-files-in-pager" or token.startswith(("-O", "--open-files-in-pager="))
                              or letters_hold(token, "O", "ABCefm") for token in args if token != "--"):
        return [SPECS_COMMAND_REFUSAL.format(word=word, does="-O runs a program on the matches")]
    if word in ("config", "remote", "gc", "maintenance", "hook", "submodule", "worktree"):
        return [SPECS_COMMAND_REFUSAL.format(word=word, does="changes the config, the remote or the hooks, or runs a "
                                                                "program,")]
    return []


GIT_FOLDER = re.compile(r"^(?:\.git|git~\d+)$", re.IGNORECASE)
GIT_REFUSAL = ("specs repo: {place} is in the .git folder of the specs repo: its hooks, config, index and refs decide "
               "what every git command there runs and records, and a session never writes them by hand ({how}).")
NESTED_REFUSAL = ("specs repo: {place} would be a git repository inside a specs repo; git there would run what its "
                  "config names (a filter, a hook, an fsmonitor) as the person, so no session creates or writes a "
                  ".git in a specs repo ({how}).")


def specs_git_refusal(path, specs, how):
    """Return the refusal for a write to the .git folder of a specs repo (a hook, the config, HEAD, the index, a ref,
    or the folder itself), as a list."""
    parts = os.path.realpath(path).split(os.sep)
    for index, part in enumerate(parts):
        if GIT_FOLDER.match(part.rstrip(" .")):
            top = os.sep.join(parts[:index]) or os.sep
            if any(same(top, place) for place in specs):
                return [GIT_REFUSAL.format(place=os.sep.join(parts[index:]) or ".git", how=how)]
            if any(inside(top, place) for place in specs):
                return [NESTED_REFUSAL.format(place=os.sep.join(parts[index:]) or ".git", how=how)]
    return []


SPECS_GIT_READERS = frozenset({
    "cat", "head", "tail", "ls", "stat", "wc", "file", "grep", "egrep", "fgrep", "rg", "diff", "cmp", "sha1sum",
    "sha256sum", "md5sum", "shasum", "du", "readlink", "realpath", "dirname", "basename", "test", "[", "[[", "echo",
    "printf", "pwd", "cd", "pushd", "popd", "which", "type", "true", "false", "od", "strings"})
SPECS_GIT_NAMED = (
    "specs repo: {word} is the .git folder of the specs repo or a path in it, and {program} is not one of the few "
    "commands that only read ({how}): what is unpacked, copied, patched, fetched or written there can plant a hook or "
    "change the config every git command runs.")
EXEC_ACTS = ("-exec", "-execdir", "-ok", "-okdir")
WRITING_ACTS = ("-delete", "-fprint", "-fprint0", "-fprintf", "-fls")


def reads_only(tokens):
    """Say whether a simple command is one that only reads (an allow-list of programs; rg without --pre; a find whose
    every action is such a program or none)."""
    program = program_of(tokens)
    if program == "find":
        if any(token in WRITING_ACTS for token in tokens[1:]):
            return False
        for index, token in enumerate(tokens):
            if token in EXEC_ACTS:
                run = [word for word in tokens[index + 1:index + 2] if word not in (";", "+")]
                if not run or not reads_only(run) or program_of(run) == "git":
                    return False
        return True
    return program in SPECS_GIT_READERS and not (program == "rg" and any(t.startswith("--pre") for t in tokens))
