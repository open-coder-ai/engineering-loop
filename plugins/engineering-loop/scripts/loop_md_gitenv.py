"""The environment and switches loop_md puts on a git read: no lazy fetch, no program the repo names."""
import os
import re
import subprocess

import interpreter
from loop_md_base import GIT_SECONDS, NO_GIT, GitMissing, git_failed, shown, stop

# a repo's core.fsmonitor names a command git would run on a read, and so does a hook under core.hooksPath (status
# runs post-index-change); an empty folder that is no repo has no hook
READ = ["git", "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}"]
# where the repo is: kept from the caller, unless GIT_DIR names another repo than the folder's own
KEPT_LOCATION = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                 "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES",
                 "GIT_DISCOVERY_ACROSS_FILESYSTEM")
# kept only beside a GIT_DIR that names the folder's own repo: alone they would point git at another folder. Not
# GIT_OBJECT_DIRECTORY: objects kept elsewhere are a plain setup (it moves where objects are read, never which files are
# listed), and a read that has them still works
NEEDS_GIT_DIR = ("GIT_WORK_TREE", "GIT_COMMON_DIR")
# how git is configured and reads paths (GIT_CONFIG_KEY_n and GIT_CONFIG_VALUE_n too); git -c and the variables
# read_env sets override what these configure
KEPT_SETTINGS = ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_COUNT",
                 "GIT_CONFIG_PARAMETERS", "GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS",
                 "GIT_ICASE_PATHSPECS", "GIT_TEST_ASSUME_DIFFERENT_OWNER")


def read_env(repo):
    """Return the environment for a git read in a folder: the caller's own environment, lazy fetch and transports off.

    In a partial clone a missing object makes git fetch it from the promisor remote, and the repo's own config names
    the command that fetch runs (remote.<name>.uploadpack, an ext:: URL), so a read would run it. GIT_NO_LAZY_FETCH=1
    stops the fetch on a git that knows it (upstream 2.45.0 on); an empty GIT_ALLOW_PROTOCOL allows no transport, which
    older gits honour too. Of the caller's GIT_* only where the repo is (KEPT_LOCATION) and how git is configured or
    reads paths (KEPT_SETTINGS) are kept, never one that names a program; a GIT_DIR that names another repo than the
    one the folder holds is dropped with the other location variables, as is a GIT_INDEX_FILE outside that repo's git
    folder (another repo's index would list its files); a GIT_CEILING_DIRECTORIES that hides the folder's own repo is
    dropped alone.
    """
    own = {name: value for name, value in os.environ.items()
           if not name.startswith("GIT_") or name in KEPT_LOCATION or kept_setting(name)}
    if "GIT_DIR" not in own:  # a work tree or common dir with no GIT_DIR names no repo of this folder
        own = {name: value for name, value in own.items() if name not in NEEDS_GIT_DIR}
    safe = {**own, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}
    if not any(name in own for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_CEILING_DIRECTORIES")):
        return safe
    bare = {name: value for name, value in safe.items() if name not in KEPT_LOCATION}
    try:
        argv = [*READ, "-C", repo, "rev-parse", "--absolute-git-dir"]
        found = subprocess.run(argv, executable=interpreter.started(argv), capture_output=True, check=False,
                               timeout=GIT_SECONDS, env=bare)
    except FileNotFoundError:
        raise GitMissing(NO_GIT) from None
    held = os.path.realpath(found.stdout.decode("utf-8", "surrogateescape").strip()) if found.returncode == 0 else None
    if not held:
        return safe
    if "GIT_DIR" in own and os.path.normcase(held) != os.path.normcase(
            os.path.realpath(os.path.join(repo, own["GIT_DIR"]))):
        return bare
    if "GIT_INDEX_FILE" in own and not inside(held, os.path.realpath(os.path.join(repo, own["GIT_INDEX_FILE"]))):
        return bare
    if "GIT_CEILING_DIRECTORIES" in own and subprocess.run(
            argv, executable=interpreter.started(argv), capture_output=True, check=False,
            timeout=GIT_SECONDS, env={**bare, "GIT_CEILING_DIRECTORIES": own["GIT_CEILING_DIRECTORIES"]}).returncode:
        return {name: value for name, value in safe.items() if name != "GIT_CEILING_DIRECTORIES"}
    return safe


def inside(folder, path):
    """Say whether a path lies in a folder (both real paths)."""
    folder, path = os.path.normcase(folder), os.path.normcase(path)
    return path.startswith(folder.rstrip(os.sep) + os.sep)


def kept_setting(name):
    """Say whether a caller's GIT_* variable only configures git or how it reads paths (kept), naming no program."""
    return name in KEPT_SETTINGS or name.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))


# git verbs that print refs, names or a tree listing and never read a blob's content: they need no switches
NO_CONTENT = ("ls-tree", "rev-parse", "symbolic-ref", "show-ref", "merge-base")
# what verifies a signature (log --show-signature, a %G format code) or opens an editor; no read needs one
NO_SIGNING = ("gpg.program=", "gpg.openpgp.program=", "gpg.x509.program=", "gpg.ssh.program=",
              "gpg.ssh.defaultKeyCommand=", "gpg.ssh.allowedSignersFile=", "log.showSignature=false",
              "core.editor=", "sequence.editor=")
PROGRAM_KEY = re.compile(r"^(?:(filter)\.(.+)\.(?:clean|smudge|process|required)|(diff)\.(.+)\.(?:textconv|command))$",
                         re.IGNORECASE | re.DOTALL)


def filters_off(repo, env, args, prefix=READ):
    """Return the `-c` pairs that stop every program the repo's config names from running on a blob, for one git call.

    `filter.<name>.clean`, `.smudge` and `.process` run on a file git compares or prints (diff, status, add,
    cat-file --filters), and `diff.<name>.textconv` and `.command` on a diff or a log -p, show, grep --textconv, so a
    read would run what a hostile repo's config says. Each name a config read finds gets its filter emptied (and
    required off) and its textconv and command emptied; diff.external is emptied too, and NO_SIGNING empties the
    programs that verify a signature or open an editor (log.showSignature off). Only a call whose first word is
    a verb of NO_CONTENT gets none; any other first word, an option as well, takes the config read. `prefix` is the git
    command and options the call itself uses. A name holding `=` cannot be given to `-c`, so it stops (cannot check).
    Failing to read the config stops too, never a read with the programs on.
    """
    if args and args[0] in NO_CONTENT:
        return []
    if args and args[0] == "config" and any(word in ("-e", "--edit") for word in args):
        stop(f"cannot check git {shown(' '.join(args))}: an editor is a program the repository's config names")
    try:
        argv = [*prefix, "-C", repo, "config", "-z", "--name-only", "--list"]
        done = subprocess.run(argv, executable=interpreter.started(argv), capture_output=True, check=False,
                              timeout=GIT_SECONDS, env=env)
    except subprocess.TimeoutExpired:
        stop(f"cannot check {shown('git ' + ' '.join(args))}: it took over {GIT_SECONDS} s")
    if done.returncode != 0:
        git_failed("git config --list", done.stderr.decode("utf-8", errors="replace"))
    pairs = ["diff.external=", *NO_SIGNING]
    for key in done.stdout.decode("utf-8", "surrogateescape").split("\0"):
        found = PROGRAM_KEY.match(key)
        if not found:
            continue
        section, name = (found.group(1), found.group(2)) if found.group(1) else (found.group(3), found.group(4))
        if "=" in name:
            stop(f"cannot check git {shown(' '.join(args))}: the repository names a {section} with `=` in its name "
                 f"({shown(name)}), which cannot be switched off for a read")
        if section.lower() == "filter":
            pairs += [f"filter.{name}.clean=", f"filter.{name}.smudge=", f"filter.{name}.process=",
                      f"filter.{name}.required=false"]
        else:
            pairs += [f"diff.{name}.textconv=", f"diff.{name}.command="]
    return [word for pair in dict.fromkeys(pairs) for word in ("-c", pair)]


PATCH_VERBS = ("diff", "log", "show", "diff-tree", "diff-index", "diff-files")


def no_programs(args):
    """Return the git arguments with --no-ext-diff and --no-textconv after the verb of a diff-like command.

    An empty `diff.<name>.command` or `.textconv` cannot switch a program off (git then tries to run ``), so a read
    that prints a patch says not to use them. The verb is the first word after any leading `-c key=value` pairs.
    """
    args = list(args)
    place = 0
    while place + 1 < len(args) and args[place] == "-c":
        place += 2
    if place < len(args) and args[place] in PATCH_VERBS:
        args[place + 1:place + 1] = [flag for flag in ("--no-ext-diff", "--no-textconv") if flag not in args]
    if place < len(args) and args[place] in ("log", "show") and "--no-show-signature" not in args:
        args.insert(place + 1, "--no-show-signature")
    return args
