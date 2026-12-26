"""A push typed in a repo the loop has no link for: is what it sends the branch of a run made in a project linked here?

A second clone, a copy or a bare clone has no notes of its own, so nothing in it says what the run still owes. The push
is refused with the place it belongs to. Every other push of such a repo is the person's own, and nothing the loop
fails to read holds it up."""
import fnmatch
import os

import interpreter
import loop_paths
import records_place
from gate_base import BRANCH, head_branch
from gate_elsewhere_runs import FAILURES, Runs, lines
from gate_gitrefs import HEADS, bare_specs, branch_switch, push_config, push_flags, push_operands
from gate_gitrepo import dry_run_sandbox, known
from gate_shell import git_folder, option_pairs
from gate_unlinked import UNLINKED_REFUSAL, link_step
from loop_md import clean_text

THERE = ("git push sends {branch}, the branch of the run {run} made in the project at {root}: only there the gate can "
         "judge what the run still owes. Push it from there: `git -C {at} push -u origin loop/{run}`.")
GONE = ("git push sends {branch}, the branch of the run {run} made in the project at {root}, which is not there now: "
        "only there the gate can judge what the run still owes. Bring that project back and push it from there, or a "
        "person pushes it in their own terminal.")
CARRIED = ("git push sends {branch}, which holds commits of the run {run} made in the project at {root}, and that run "
           "is not finished: only there the gate can judge what it still owes. Push it from there: "
           "`git -C {at} push -u origin loop/{run}`.")
UNTOLD = ("git push sends {branch}, a name the loop gives to its runs, and the gate can't tell whether that run was "
          "made on this machine: {why}. Push it from the project where the run was made, or a person pushes it in "
          "their own terminal.")
EVERY = {"all", "branches", "mirror"}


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
    specs = push_operands(args)
    found = {(head, head) for head in heads} if EVERY & flags else set()
    if not specs and (EVERY | {"tags"}) & flags:  # --tags alone sends no branch
        return found
    specs = specs or bare_specs(args, options, where, current) or ([current] if current else [])
    if "delete" in flags:
        return found | {("", HEADS.sub("", spec)) for spec in specs}
    upstream = (push_config(where, options, "push.default") or [""])[-1].lower() in ("upstream", "tracking")
    for source, destination in (pair for spec in specs for pair in mapped(spec, heads)):
        source = current or "HEAD" if source in ("HEAD", "@") else source
        found.add((source, destination or source))
        if upstream and not destination:
            found |= {(source, HEADS.sub("", name)) for name in push_config(where, options, f"branch.{source}.merge")}
    return found


def words(text, branch, run, root):
    """Return a refusal that names the place a push belongs to."""
    return text.format(branch=clean_text(branch), run=clean_text(run), root=clean_text(root),
                       at=interpreter.path_word(root))


def unlinked(on, where, start):
    """Return the refusal every git command typed in a repo on a loop branch gets where the gate has no link, when this
    one was typed elsewhere, else []."""
    if not BRANCH.match(on) or os.path.realpath(where) == os.path.realpath(start or where):
        return []
    return [UNLINKED_REFUSAL.format(branch=clean_text(on), step=link_step()).partition("refused. ")[2]]


def copied(where):
    """Return why the notes a repo holds can't be told from a copy of a lost project's, or ''."""
    main = records_place.main_root(loop_paths.production_root(where) or "")
    projects = loop_paths.load()["projects"] if main else {}
    if not main or records_place.standing(projects, main)[0] != records_place.DOUBT:
        return ""
    return clean_text(records_place.stranger(os.path.join(main, records_place.FOLDER), main, projects))


def looped(runs, names, where, args, options):
    """Return the refusal for a loop branch, by the names it is sent from and to, or ''."""
    if lost := copied(where):
        return f"git push sends {clean_text(names[0])}: {lost}."
    for run in (BRANCH.match(name).group(1) for name in names):
        for root in runs.made_in(run):
            if runs.same_project(root, where, args, options, run):
                return words(THERE if os.path.isdir(root) else GONE, names[0], run, root)
    return ""


def push_found(args, options, where, start, switched=None):
    """Return the refusals for a push in a repo without a link: a run's branch belongs to the project it was made in;
    a loop branch nobody here knows is judged as a git call typed in that repo is. What can't be read refuses a loop
    branch and lets any other pass. `switched`: the branch the same command moved to."""
    if known(where) or dry_run_sandbox(where) is not None:
        return []
    on = head_branch(where)
    pairs = sorted(sent(args, options, where, switched or on or None))
    named = [[name for name in dict.fromkeys((destination, source)) if BRANCH.match(name)]
             for source, destination in pairs]
    own = [source for (source, _), names in zip(pairs, named) if source and not names]
    found = []
    try:
        runs = Runs()
        if own and runs.places:
            found += [words(CARRIED, *one) for one in runs.carried(where, own)]
    except FAILURES:
        pass  # these are the person's own branches; a loop branch is asked about below
    for names in filter(None, named):
        try:
            said = looped(Runs(), names, where, args, options)
        except FAILURES as error:
            said = UNTOLD.format(branch=clean_text(names[0]), why=clean_text(str(error) or type(error).__name__))
        found += [said] if said else unlinked(on, where, start)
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
