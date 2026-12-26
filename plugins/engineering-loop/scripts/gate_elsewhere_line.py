"""What one command line makes before it pushes: a branch that is not there yet when the line is judged, and a folder
that will be a copy, a clone or a worktree of one that is there. The push is then judged by what they are made of."""
import os

import gate_gitargs
from gate_base import BRANCH, git, head_branch
from gate_gitrefs import HEADS
from gate_shell import program_name

CLONE_VALUES = ("--branch", "--origin", "--depth", "--config", "--reference", "--reference-if-able", "--upload-pack",
                "--template", "--filter", "--jobs", "--separate-git-dir", "--bundle-uri", "--shallow-since",
                "--shallow-exclude", "--revision", "--server-option", "--ref-format")
CLONE_LETTERS, TREE_LETTERS = "bocuj", "bB"
BRANCH_READS = {"-d", "-D", "-r", "-l", "-u", "-a", "-v", "-vv", "--delete", "--list", "--all", "--remotes",
                "--contains", "--merged", "--no-merged", "--points-at", "--show-current", "--unset-upstream",
                "--set-upstream-to", "--edit-description"}
RENAMES = {"-m", "-M", "-c", "-C", "--move", "--copy"}
COPIERS = {"cp": True, "rsync": True, "mv": False, "ln": False}  # program: whether it makes a second one


def split(args, values, letters):
    """Return ({option: value}, operands) of a command's words; a letter of `letters` takes a value, joined or next."""
    given, operands, index = {}, [], 0
    while index < len(args):
        token = args[index]
        index += 1
        if token == "--":
            return given, operands + args[index:]
        if not token.startswith("-") or token == "-":
            operands.append(token)
            continue
        name, joined, value = token.partition("=")
        takes = name in values
        if not token.startswith("--"):
            at = next((place for place, letter in enumerate(token[1:], 1) if letter in letters), None)
            name, joined = (token, "") if at is None else ("-" + token[at], token[at + 1:])
            value, takes = joined, at is not None
        if takes and not joined and index < len(args):
            value, index = args[index], index + 1
        given[name] = value
    return given, operands


def has_git(folder):
    """Say whether a folder holds a git folder or is one."""
    return os.path.lexists(os.path.join(folder, ".git")) or os.path.isfile(os.path.join(folder, "HEAD"))


class Place:
    """A folder a git command is judged in: `branch` is the one it is on when that is not the folder's own, `second`
    says that it is another copy of the project and not the project itself."""

    def __init__(self, folder, branch=None, second=False):
        self.folder, self.branch, self.second = folder, branch, second


class Line:
    """What the commands of one line have made so far."""

    def __init__(self):
        self.starts = {}  # {folder: {a branch made there: what it was made from}}
        self.places = {}  # {a new folder: the Place it is made of}

    def place(self, folder):
        """Return the Place of a folder: what it is made of when this line makes it, else the folder as it is."""
        real = os.path.realpath(folder)
        return next((made for new, made in self.places.items() if real == new or real.startswith(new + os.sep)),
                    None) or Place(folder)

    def git(self, word, args, where, folder, current):
        """Note what a git command makes. `current`: the branch the line has moved to there, or None."""
        if word == "clone":
            return self.clone(args, folder)
        at = self.place(where)
        on = current or at.branch or head_branch(at.folder) or None
        if word in ("checkout", "switch"):
            made = gate_gitargs.values(word, args, "create", "force-create", "b", "B", "orphan")
            self.branch(at.folder, made[:1], gate_gitargs.operands(word, args)[:1], on)
        elif word == "branch" and not {arg.partition("=")[0] for arg in args} & BRANCH_READS:
            names = [arg for arg in args if not arg.startswith("-")]
            new, old = (names[-1:], names[:-1]) if RENAMES & set(args) else (names[:1], names[1:2])
            self.branch(at.folder, new, old, on)
        elif word == "worktree" and args[:1] == ["add"]:
            given, operands = split(args[1:], ("--reason",), TREE_LETTERS)
            made = given.get("-b") or given.get("-B")
            if operands:
                name = made or (operands[1] if operands[1:] else os.path.basename(operands[0].rstrip("/\\")))
                if made or not operands[1:]:
                    self.branch(at.folder, [name], operands[1:2], on)
                new = os.path.realpath(os.path.join(folder, os.path.expanduser(operands[0])))
                self.places[new] = Place(at.folder, HEADS.sub("", name), at.second)
        return None

    def clone(self, args, folder):
        """Note a clone: of a folder that is there, or of an address, which only its branch is known of."""
        given, operands = split(args, CLONE_VALUES, CLONE_LETTERS)
        if not operands:
            return
        source = operands[0][len("file://"):] if operands[0].startswith("file://") else operands[0]
        name = os.path.basename(source.rstrip("/\\").removesuffix("/.git")).removesuffix(".git")
        new = os.path.realpath(os.path.join(folder, os.path.expanduser((operands[1:] or [name])[0])))
        path = os.path.join(folder, os.path.expanduser(source))
        of = self.place(path)
        there = of.folder if of.folder != path or has_git(path) else new
        self.places[new] = Place(there, given.get("--branch") or given.get("-b") or of.branch, True)

    def branch(self, where, made, start, on):
        """Note a new branch and what it is made from: the branch the folder is on when nothing is named."""
        source = start[0] if start and start[0] not in ("HEAD", "@") else on
        for name in made:
            self.starts.setdefault(os.path.realpath(where), {})[HEADS.sub("", name)] = HEADS.sub("", source or "HEAD")

    def program(self, tokens, folder):
        """Note a checkout that cp, rsync, mv or ln puts into a new folder."""
        word = program_name(tokens[0])
        if word not in COPIERS:
            return
        given, operands = split(tokens[1:], ("--target-directory",), "" if word == "rsync" else "t")
        into = given.get("-t") or given.get("--target-directory")
        sources, target = (operands, into) if into else (operands[:-1], operands[-1] if operands[1:] else "")
        target = os.path.join(folder, os.path.expanduser(target or "."))
        for source in sources:
            path = os.path.join(folder, os.path.expanduser(source))
            of = self.place(path)
            if of.folder == path and not has_git(path):
                continue
            whole = source.endswith("/.") or word == "rsync" and source.endswith("/")  # what is in it, not itself
            inner = (into or os.path.isdir(target)) and not whole
            new = os.path.realpath(os.path.join(target, os.path.basename(os.path.realpath(path))) if inner else target)
            there = of.folder
            if os.path.basename(new) == ".git":  # the git folder alone
                new, there = os.path.dirname(new), os.path.dirname(os.path.realpath(path))
            self.places[new] = Place(there, of.branch, of.second or COPIERS[word])

    def pairs(self, where, pairs):
        """Return the (source, destination) pairs of a push, and those of each branch this line makes once more, with
        what it is made from as the source. A loop branch the line begins is asked about by its own name alone."""
        made, found = self.starts.get(os.path.realpath(where), {}), list(pairs)
        for source, destination in pairs:
            seen = set()
            while source in made and source not in seen and not BRANCH.match(source):
                seen.add(source)
                source = made[source]
            found += [(source, destination)] if seen else []
        return list(dict.fromkeys(found))


def spread(where, pairs, defaults):
    """Return (the pairs to be judged one by one, the person's own branches among the rest): a glob's pairs are written
    out over the branches there are."""
    if not any(source and "*" in source for source, _ in pairs):
        return pairs, []
    heads = (git(where, "for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads", check=False) or "").split("\n")
    alone, own = [], []
    for source, destination in pairs:
        if not source or "*" not in source:
            alone.append((source, destination))
            continue
        for head, name in globbed(source, destination, heads):
            if BRANCH.match(head) or BRANCH.match(name) or name in defaults:
                alone.append((head, name))
            else:
                own.append(head)
    return alone, own


def globbed(source, destination, heads):
    """Return the pairs of a glob refspec: git holds it against the full names of the refs, and a short one is read as
    a branch's."""
    before, _, after = source.partition("*")
    found = []
    for head in filter(None, heads):
        name = next((name for name in ("refs/heads/" + head, head) if len(name) >= len(before) + len(after)
                     and name.startswith(before) and name.endswith(after)), None)
        if name is not None:
            middle = name[len(before):len(name) - len(after)]
            found.append((head, HEADS.sub("", destination.replace("*", middle, 1)) if destination else head))
    return found
