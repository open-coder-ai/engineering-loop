"""Wire the project branch rule into loop_gate: read the State of the folder a command runs in, once for each hook
call, and judge a git or gh command with it.

loop_gate has already resolved the folder (git -C), git's own options and every alias. A command after a checkout
or switch in the same command line is judged twice: with the branch checked out now, and with the branch the switch
moves to, because the gate cannot tell whether the switch will work. `git <name>` for a name that is neither git's
own command nor one the rule reads runs a program called git-<name> from PATH, which the gate does not read.
"""
import os
import re

import gate_layout2
import gate_project
import gate_project_gh
import gate_project_read
import gate_project_stored
import gate_records
import loop_paths
from gate_project_names import HEADS, State, refusal
from gate_project_state import bare_of

EXTERNAL = ("git {word} runs git-{word}, a program outside git (an external subcommand on PATH), which the gate "
            "does not read")
# Every field unread, or read as the widest it can be: no command the real State refuses passes under this one.
UNREAD = State(None, None, ("a branch the gate cannot list",), None, None, True, ("*",), None, None, None, None, None,
               None)
REMOTE = "git remote {word} changes where a later push or fetch of this repo goes"
REMOTE_WORDS = ("set-url", "rename")  # a remote under a new name (remote add) is an ordinary command, and passes
# Commands that only read the paths after `--`: a pathspec there names what to show, and writes no file.
READERS = ("log", "show", "diff", "blame", "grep", "status", "shortlog", "whatchanged", "ls-files", "ls-tree",
           "rev-list", "diff-tree", "diff-index", "diff-files")
ITEM_PR = ("item base: in project mode an item opens no pull request: `project_step.py run` checks the item and "
           "merges it into the project branch {base}.")


def project_mode(where, git):
    """Say whether a repo has a project: its specs folder holds project/approval.json or project/status.json, or
    the loop's home holds the driver's hash record or lock for it (gate_records.project_records), which stays when
    the specs files are removed, moved or checked out of the working tree. A file the gate cannot look at counts as
    there. Without any of them a branch named project/x is a branch like any other, and the rule judges nothing.
    Where the specs folder cannot be found, a project/ branch here, or on a remote as last fetched, counts instead
    (and so does a repo whose branches cannot be listed)."""
    try:
        base = loop_paths.locate(where, owners=False)["folder"]
        files = [os.path.join(base, "project", name) for name in ("approval.json", "status.json")]
        files += gate_layout2.project_files(base) + gate_layout2.split_records(base, loop_paths.home())
        return any(gate_records.present(path) for path in files + gate_records.project_records(base, loop_paths.home()))
    except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    listed = git(where, "for-each-ref", "--format=%(refname)", "refs/heads/project/", "refs/remotes/", check=False)
    return listed is None or any(re.match(r"refs/(?:heads|remotes/[^/]+)/project/", line, re.I)
                                 for line in listed.splitlines())


def linked(root):
    """Say whether a repo has a project under any name its link is saved by: each specs repo the environment, the
    saved entries for this folder or this key and the saved default name, with each folder name those entries and
    the key give. loop_paths.py set replaces the entry, so the project is looked for before it runs."""
    try:
        saved, key = loop_paths.load(), loop_paths.project_key(root)
    except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError, AttributeError):
        return True  # links the gate cannot read may hold one
    entries = [entry for name, entry in saved["projects"].items() if name == key or entry.get("root") == root]
    specs = [os.environ.get(loop_paths.ENV_SPECS), saved.get("default"), *(entry.get("specs") for entry in entries)]
    names = [os.path.basename(key), *(entry.get("name") for entry in entries)]
    home = loop_paths.home()
    for path in dict.fromkeys(os.path.realpath(os.path.expanduser(str(value))) for value in specs if value):
        for name in dict.fromkeys(str(name) for name in names if name):
            base = os.path.join(path, name)
            files = [os.path.join(base, "project", name) for name in ("approval.json", "status.json")]
            files += gate_layout2.project_files(base) + gate_layout2.split_records(base, home)
            if any(gate_records.present(file) for file in files + gate_records.project_records(base, home)):
                return True
    return False


def asked(argv, **_):
    """Run one of state_of's git questions as the gate asks its own: once for each hook call, inside its time."""
    return loop_paths.asked_git(argv[2], *argv[3:])


def states(cache, where, switched):
    """Return the States a command in a folder is judged with: the repo's as read, kept for the hook call, and the
    same with the branch an earlier checkout or switch in the command line moves to."""
    key = os.path.realpath(where)
    if key not in cache:
        cache[key] = gate_project.state_of(where, asked)
    state = cache[key]
    held = switched.get(key)
    if held is None:
        return [state]
    name = HEADS.sub("", held)
    conf = state.pushconf and (*state.pushconf[:3], dict(state.merges or ()).get(name, ""))
    return [state, state._replace(current=name, pushconf=conf, bare=bare_of(conf, name))]


def known_word(word):
    """Say whether the rule reads a git subcommand: one in its option tables or its lists."""
    return word in gate_project_read.TABLES or word in gate_project_read.READ_ONLY or word in gate_project_read.NESTED


def placed(where):
    """Return State.where for a folder with one git question: (the folder, its git folder, the common git folder)."""
    done = asked(["git", "-C", where, "rev-parse", "--absolute-git-dir", "--git-common-dir"])
    lines = done.stdout.strip().splitlines() if done.returncode == 0 else []
    return (os.path.realpath(where), *(os.path.realpath(os.path.join(where, line)) for line in lines)) \
        if len(lines) == 2 else None


def first_look(word, args, where):
    """Return the State for a first look that asks git nothing about branches or settings: everything unread, so
    whatever the real State would refuse this one refuses too; only where the folders are is read, and only when a
    word of the command may be a path. A command it passes is passed; one it refuses is judged again, read."""
    paths = any(token.partition("=")[2] if token.startswith("-") else token for token in args)
    return UNREAD._replace(where=placed(where) if paths else None)


def last_file(args):
    """Return a git config command's words without each --file (or -f) but the last: git reads and writes only the
    last one it is given, so an earlier one names no file the command touches."""
    spots = [at for at, token in enumerate(args) if token in ("--file", "-f") or token.startswith("--file=")
             or token.startswith("-f") and not token.startswith("--") and len(token) > 2]
    dropped = {at for spot in spots[:-1] for at in ((spot, spot + 1) if args[spot] in ("--file", "-f") else (spot,))}
    return [token for at, token in enumerate(args) if at not in dropped]


def git_found(word, args, options, where, cache, switched, builtins, other_file):
    """Return the refusals of the project branch rule for a git command in a repo that has a project."""
    if not known_word(word) and word not in builtins():
        return refusal(EXTERNAL.format(word=word))
    found = gate_project_stored.config_write(args, other_file) if word == "config" else []
    args = last_file(args) if word == "config" else args
    named = [token for token in args if not token.startswith("-")][:1]
    found += refusal(REMOTE.format(word=named[0])) if word == "remote" and named and named[0] in REMOTE_WORDS else []
    args = args[:args.index("--")] if word in READERS and "--" in args else args
    if gate_project.git_refusals(word, args, first_look(word, args, where), options):
        for state in states(cache, where, switched):
            found += gate_project.git_refusals(word, args, state, options)
    return list(dict.fromkeys(found))


def gh_found(word, args, where, cache, switched, read_file):
    """Return the refusals of the project branch rule for a gh command in a repo that has a project."""
    found = []
    if gate_project_gh.gh_refusals(word, args, UNREAD, read_file):
        for state in states(cache, where, switched):
            named = args + ["--head", state.current] if word == "pr" and args[:1] == ["create"] and pushed(
                where, state.current) else args  # gh pushes nothing: the final pull request names its own branch
            found += gate_project_gh.gh_refusals(word, named, state, read_file)
    return list(dict.fromkeys(found))


def pushed(where, branch):
    """Say whether a branch's tip is the one origin has as last fetched, so a gh pr create with no --head pushes
    nothing."""
    if not branch:
        return False
    tips = [asked(["git", "-C", where, "rev-parse", "--verify", "--quiet", ref])
            for ref in (f"refs/heads/{branch}", f"refs/remotes/origin/{branch}")]
    return all(tip.returncode == 0 for tip in tips) and tips[0].stdout.strip() == tips[1].stdout.strip()


def reader(folder, before, read):
    """Return read_file for gh_refusals: the text of a file a gh api value names, read from the command's folder;
    None for stdin, a file that cannot be read, or one named earlier in the command line (it may be written first)."""
    def read_file(named):
        if named in ("", "-") or named in before:
            return None
        try:
            return read(os.path.join(folder, os.path.expanduser(named)))
        except (OSError, ValueError):
            return None
    return read_file
