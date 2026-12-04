"""The names the project branch rule reads: which ref words may name a project/ branch, and the repo's State.

Shared by gate_project (git), gate_project_gh (gh) and gate_project_state (reading State from a repo).
"""
import collections
import re

STEP = "project_step.py run"
REFUSAL = ("{what}: a project branch (project/*) moves only through `" + STEP + "`, which checks the item before it "
           "merges and pushes it. An agent never commits, merges, rewrites, deletes or pushes one any other way.")
UNREAD = "{what}, which the gate cannot read"
HEADS = re.compile(r"^(?:refs/heads/|heads/)")
BUILT = re.compile(r"[$`\\]|@\{|^@$|^-$")  # a variable, a substitution, an escape, or @{-1}, @{u}, @ and - forms
GLOB = re.compile(r"[*?\[]")
PREFIXES = ("project/", "heads/project/", "refs/heads/project/")

# current: the branch checked out ("" detached, None unread); rebasing: what a rebase in progress moves; projects: the
# local project/ branches; bare, fetched: what a push or fetch with no refspec uses (None unread); update_refs:
# rebase.updateRefs; aliases: local branches that are symbolic refs to a project branch (or ones the gate cannot
# read); commit: says whether a word names a commit (None: unknown, so a git reset word is taken as one); pushconf:
# (remote.<name>.push refspecs, remote.<name>.mirror, push.default, branch.<current>.merge), None when unread;
# merges: every local branch's upstream, ((branch, branch.<branch>.merge), ...), None when unread. state_of reads
# bare and pushconf together; a State given bare alone says no remote.<name>.push and no push.default are set.
# where: (the command's folder, the git folder, the common git folder), resolved, None when unread; template: the
# stored init.templateDir ("" none, None unread); stored: the settings a rebase reads from a config file, ((key,
# value), ...), None when unread (gate_project_stored).
State = collections.namedtuple("State", "current rebasing projects bare fetched update_refs aliases commit pushconf "
                               "merges where template stored", defaults=((), None, None, None, None, None, ()))


class Unread(Exception):
    """A word the gate cannot read with certainty; the command is refused."""


def is_project(name):
    """Say whether a ref word may name a project branch: by name, by a glob that may match one, or unreadable."""
    if name is None or BUILT.search(name):
        return True
    word = name.lstrip("+").lower()  # a ref file on a case-blind disk: Project/x is project/x
    glob = GLOB.search(word)
    if glob:  # the literal text before the glob: a pattern that may grow into a project branch name
        start = word[:glob.start()]
        return any(prefix.startswith(start) or start.startswith(prefix) for prefix in PREFIXES)
    return HEADS.sub("", word).startswith("project/")


def moves_project(name, state):
    """Say whether moving the named local branch moves a project branch: by name, or through a symbolic ref."""
    return is_project(name) or HEADS.sub("", name or "") in state.aliases or "*" in state.aliases


def refusal(what):
    """Return the one refusal for a move, as a list."""
    return [REFUSAL.format(what=what)]


def on_branch(name, state=None):
    """Return the move's description when the branch is a project branch, or one the gate cannot read, else None."""
    if name is None:
        return UNREAD.format(what="on the branch checked out")
    hit = name and (moves_project(name, state) if state else is_project(name))
    return f"on {name}" if hit else None


def words(args, values=()):
    """Return the operands of a command, skipping the value of each option named in values."""
    found, skip = [], False
    for at, token in enumerate(args):
        if skip:
            skip = False
        elif token == "--":
            return found + args[at + 1:]
        elif token.startswith("-"):
            skip = token in values
        else:
            found.append(token)
    return found
