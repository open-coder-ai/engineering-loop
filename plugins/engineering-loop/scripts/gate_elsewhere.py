"""A push typed in a repo the loop has no link for: is what it sends the branch of a run made in a project linked here?

A second clone, a copy or a bare clone has no notes of its own, so nothing in it says what the run still owes. The push
is refused with the place it belongs to. Every other push of such a repo is the person's own."""
import fnmatch
import os

import interpreter
import lean_record
import loop_paths
import records_place
from gate_base import BRANCH, CannotCheck, git, head_branch
from gate_gitrefs import HEADS, bare_specs, branch_switch, push_config, push_flags, push_operands
from gate_gitrepo import default_names, dry_run_sandbox, known, pushed_to
from gate_rules_lean import asked
from gate_rules_lean_carried import finished, listed
from gate_shell import git_folder, option_pairs
from gate_unlinked import UNLINKED_REFUSAL, link_step
from loop_md import clean_text
from loop_paths_records import origin_key

THERE = ("git push sends {branch}, the branch of the run {run} made in the project at {root}: only there the gate can "
         "judge what the run still owes. Push it from there: `git -C {at} push -u origin loop/{run}`.")
CARRIED = ("git push sends {branch}, which holds commits of the run {run} made in the project at {root}, and that run "
           "is not finished: only there the gate can judge what it still owes. Push it from there: "
           "`git -C {at} push -u origin loop/{run}`.")
EVERY = {"all", "branches", "mirror"}


def lines(where, *args):
    """Return the lines a git command prints that hold something, or [] when it fails."""
    return [line.strip() for line in listed(where, *args) if line.strip()]


def moved_to(word, args, where):
    """Return the branch a checkout or switch in a repo without a link moves to, None when it moves to none: a name
    with no branch yet is read as git reads it, as the remote's branch of that name."""
    found = branch_switch(word, args, where)
    if found == "":
        named = [token for token in args if not token.startswith("-")]
        return named[0] if named else ""
    return found


def mapped(spec, heads):
    """Return the (source, destination) pairs of one refspec, its glob or a lone colon written out over the branches."""
    source, colon, destination = (HEADS.sub("", part) for part in spec.lstrip("+").partition(":"))
    if spec.lstrip("+") in (":", "--mirror"):
        return [(head, head) for head in heads]
    if "*" not in source:
        return [(source, destination if colon else None)]
    before, _, after = source.partition("*")
    middles = [(head, head[len(before):len(head) - len(after)]) for head in heads if fnmatch.fnmatchcase(head, source)]
    return [(head, destination.replace("*", middle, 1) if colon else head) for head, middle in middles]


def sent(args, options, where, current):
    """Return {(source, destination)} of every branch a push would send or delete; a deleted one has no source."""
    flags, heads = push_flags(args), lines(where, "for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads")
    if EVERY & flags:
        return {(head, head) for head in heads}
    specs = push_operands(args) or bare_specs(args, options, where, current) or ([current] if current else [])
    if "delete" in flags:
        return {("", HEADS.sub("", spec)) for spec in specs}
    upstream = (push_config(where, options, "push.default") or [""])[-1].lower() in ("upstream", "tracking")
    found = set()
    for source, destination in (pair for spec in specs for pair in mapped(spec, heads)):
        source = current or "HEAD" if source in ("HEAD", "@") else source
        found.add((source, destination or source))
        if upstream and not destination:
            found |= {(source, HEADS.sub("", name)) for name in push_config(where, options, f"branch.{source}.merge")}
    return found


def roots():
    """Return the top folder of each linked project that is there."""
    held = {str(entry.get("root") or "") for entry in loop_paths.load()["projects"].values()}
    return sorted(root for root in held if root and os.path.isdir(root))


def small_runs(root, paths):
    """Return {run name: (its folder, its record)} of the small runs whose notes are this project's."""
    tops = {os.path.realpath(path) + os.sep for path in (paths and paths["folder"], os.path.join(
        root, records_place.FOLDER)) if path}
    return {os.path.basename(folder): (folder, record) for folder, record in asked(lean_record.runs).items()
            if folder.startswith(tuple(tops))}


def notes(root):
    """Return the paths of a linked project's notes, or None when they cannot be placed."""
    try:
        return loop_paths.locate(root, owners=False)
    except loop_paths.NotSet:
        return None


def made_in(root, run):
    """Say whether a run of this name was made in the project: a small run's record, or the folder of its feature."""
    paths = notes(root)
    if run in small_runs(root, paths):
        return True
    try:
        return bool(paths and loop_paths.feature_dir(paths, run))
    except loop_paths.Ambiguous:
        return True
    except loop_paths.NotSet:
        return False


def addresses(repo):
    """Return the address of every remote of a repo."""
    return [line.partition(" ")[2] for line in lines(repo, "config", "--get-regexp", r"^remote\..*\.(push)?url$")]


def keys(repo, found):
    """Return what tells each address apart from another; a folder is read from the repo it is named in."""
    known_as = set()
    for one in found:
        path = os.path.join(repo, one[len("file://"):] if one.startswith("file://") else os.path.expanduser(one))
        known_as.add(origin_key(os.path.realpath(path) if os.path.isdir(path) else one) or one)
    return known_as


def same_project(root, where, args, options, run):
    """Say whether a repo is another copy of the project: it shares a remote with it or holds the run's own commits,
    or it is not made yet and only the name can be asked."""
    if git(where, "rev-parse", "--git-dir", check=False) is None:
        return True
    theirs = keys(root, [*addresses(root), root, os.path.join(root, ".git")])
    if theirs & keys(where, [*addresses(where), *pushed_to(where, args, options)]):
        return True
    tip = lines(root, "rev-parse", "--verify", "--quiet", f"refs/heads/loop/{run}^{{commit}}")
    return bool(tip) and git(where, "cat-file", "-e", tip[0], check=False) is not None


def words(text, branch, run, root):
    """Return a refusal that names the place a push belongs to."""
    return text.format(branch=clean_text(branch), run=clean_text(run), root=clean_text(root),
                       at=interpreter.path_word(root))


def carried(where, source, projects):
    """Return the refusals for a branch of another name that holds commits of a small run not finished yet."""
    names = [f"--remotes=*/{name}" for name in sorted(default_names(where))]
    here = set(lines(where, "rev-list", source, "--not", *names))
    found = []
    for root in projects if here else ():
        paths = notes(root)
        try:
            runs = small_runs(root, paths)
        except CannotCheck:  # a branch of the person's own is not held up by a record nobody can read
            return found
        for run, (folder, record) in runs.items():
            held = here & set(lines(root, "rev-list", f"{record['base']}..refs/heads/loop/{run}"))
            if held and not finished(root, paths, folder, held):
                found.append(words(CARRIED, source, run, root))
    return found


def push_found(args, options, where, start, switched=None):
    """Return the refusals for a push in a repo without a link: a run's branch belongs to the project it was made in;
    a loop branch nobody here knows is judged as a git call typed in that repo is. `switched`: the branch the same
    command moved to."""
    if known(where) or dry_run_sandbox(where) is not None:
        return []
    projects, on = roots(), head_branch(where)
    main = records_place.main_root(loop_paths.production_root(where) or "")
    place = os.path.join(main, records_place.FOLDER) if main else ""
    lost = place and records_place.standing(loop_paths.load()["projects"], main)[0] == records_place.DOUBT
    found = []
    for source, destination in sorted(sent(args, options, where, switched or on or None)):
        looped = [name for name in dict.fromkeys((destination, source)) if BRANCH.match(name)]
        if not looped:
            found += carried(where, source, projects) if projects and source else []
            continue
        runs = [BRANCH.match(name).group(1) for name in looped]
        made = next(((run, root) for run in runs for root in projects
                     if made_in(root, run) and same_project(root, where, args, options, run)), None)
        if made:
            found.append(words(THERE, looped[0], *made))
        elif lost:
            found.append(f"git push sends {clean_text(looped[0])}: " + clean_text(
                records_place.stranger(place, main, loop_paths.load()["projects"])) + ".")
        elif BRANCH.match(on) and os.path.realpath(where) != os.path.realpath(start or where):
            found.append(UNLINKED_REFUSAL.format(branch=clean_text(on), step=link_step())
                         .partition("refused. ")[2])
    return list(dict.fromkeys(found))


def worktree_of(path):
    """Return the checkout of a linked worktree when the path is its git folder, else the path itself."""
    held = os.path.join(path, "gitdir")
    if os.path.lexists(os.path.join(path, ".git")) or not os.path.isfile(os.path.join(path, "commondir")):
        return path
    try:
        with open(held, encoding="utf-8") as handle:
            return os.path.dirname(os.path.realpath(os.path.join(path, handle.read().strip())))
    except (OSError, UnicodeDecodeError):
        return path


def pushed_places(folder, target, options):
    """Return the folders a push is judged in: the one git acts on, and beside a --work-tree the repo --git-dir names,
    since that repo's branches are sent."""
    given = dict(option_pairs(options))
    if not (given.get("--git-dir") and given.get("--work-tree")):
        return [worktree_of(target)]
    held = worktree_of(git_folder(folder, [word for flag, value in option_pairs(options)
                                           if flag in ("-C", "--git-dir") for word in (flag, value)])[0])
    return [held] + ([target] if os.path.realpath(held) != os.path.realpath(target) and known(target) else [])
