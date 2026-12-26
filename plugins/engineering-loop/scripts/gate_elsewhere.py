"""A push typed in a repo the loop has no link for: is what it sends the branch of a run made in a project linked here?

A second clone, a copy or a bare clone has no notes of its own, so nothing in it says what the run still owes. The push
is refused with the place it belongs to. Every other push of such a repo is the person's own, and nothing the loop
fails to read holds it up."""
import os

import interpreter
import loop_paths
import records_place
from gate_base import BRANCH, OutOfTime, git, head_branch
from gate_elsewhere_runs import FAILURES, Runs, lines
from gate_gitrefs import (
    HEADS, bare_specs, branch_switch, push_config, push_flags, push_operands, reaches_default, subtree_push,
)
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


def globbed(source, destination, refs):
    """Return the pairs of a glob refspec that lead to a branch: git holds it against the full names of the refs, and a
    short one is read as a branch's."""
    before, _, after = source.partition("*")
    found = []
    for ref in refs:
        name = next((name for name in (ref, HEADS.sub("", ref)) if len(name) >= len(before) + len(after)
                     and name.startswith(before) and name.endswith(after)), None)
        if name is None:
            continue
        aim = destination.replace("*", name[len(before):len(name) - len(after)], 1) if destination else ref
        if HEADS.match(aim) or not aim.startswith("refs/"):
            found.append((HEADS.sub("", ref), HEADS.sub("", aim)))
    return found


def mapped(spec, heads, refs):
    """Return the (source, destination) pairs of one refspec, its glob or a lone colon written out over the refs."""
    source, colon, destination = spec.lstrip("+").partition(":")
    if spec.lstrip("+") in (":", "--mirror"):
        return [(head, head) for head in heads]
    if "*" in source:
        return globbed(source, destination, refs)
    return [(HEADS.sub("", source), HEADS.sub("", destination) if colon else None)]


def sent(args, options, where, current):
    """Return {(source, destination)} of every branch a push would send or delete; a deleted one has no source."""
    flags, refs, specs = push_flags(args), lines(where, "for-each-ref", "--format=%(refname)"), push_operands(args)
    heads = [HEADS.sub("", ref) for ref in refs if ref.startswith("refs/heads/")]
    found = {(head, head) for head in heads} if EVERY & flags else set()
    if not specs and (EVERY | {"tags"}) & flags:  # --tags alone sends no branch
        return found
    specs = specs or bare_specs(args, options, where, current) or ([current] if current else [])
    if "delete" in flags:
        return found | {("", HEADS.sub("", spec)) for spec in specs}
    upstream = (push_config(where, options, "push.default") or [""])[-1].lower() in ("upstream", "tracking")
    for source, destination in (pair for spec in specs for pair in mapped(spec, heads, refs)):
        source = current or "HEAD" if source in ("HEAD", "@") else source
        found.add((source, destination or source))
        if upstream and not destination:
            found |= {(source, HEADS.sub("", name)) for name in push_config(where, options, f"branch.{source}.merge")}
    return found


def words(text, branch, run, root):
    """Return a refusal that names the place a push belongs to."""
    return text.format(branch=clean_text(branch), run=clean_text(run), root=clean_text(root),
                       at=interpreter.path_word(root))


def unlinked(on):
    """Return the refusal every git command typed in a repo on a loop branch gets where the gate has no link; this one
    was typed elsewhere. [] on any other branch."""
    said = UNLINKED_REFUSAL.format(branch=clean_text(on), step=link_step()).partition("refused. ")[2]
    return [said] if BRANCH.match(on) else []


def copied(where):
    """Return why the notes a repo holds can't be told from a copy of a lost project's, or ''."""
    main = records_place.main_root(loop_paths.production_root(where) or "")
    projects = loop_paths.load()["projects"] if main else {}
    if not main or records_place.standing(projects, main)[0] != records_place.DOUBT:
        return ""
    return clean_text(records_place.stranger(os.path.join(main, records_place.FOLDER), main, projects))


def looped(runs, source, names, where, args, options):
    """Return the refusal for a loop branch, by the names it is sent from and to; '' when no run of it is known here,
    None when that run is finished and exactly its commits are sent."""
    for run in (BRANCH.match(name).group(1) for name in names):
        for root in runs.made_in(run):
            if runs.same_project(root, where, args, options, run):
                return None if runs.finished_as(root, run, where, source) else words(
                    THERE if os.path.isdir(root) else GONE, names[0], run, root)
    return ""


def carried_found(where, sources, runs=None):
    """Return the refusals for the branches that hold commits of a small run which is not finished: what they hold is
    asked of all of them at once, whatever their names. What can't be read is no reason to refuse them."""
    try:
        runs = runs or Runs()
        return [words(CARRIED, *one) for one in runs.carried(where, sources)] if sources and runs.places else []
    except FAILURES:
        return []


def asked_too(judge, word, args, folder, target, options, text):
    """Return what this look adds to the gate's own judgement of a git command, which was made before and found nothing:
    [] or refusals, never a pass. A push is asked about where git sends it from, also when that is another folder than
    the one the command acts on; so is the push a `git subtree push` ends in, onto a loop branch or the default one."""
    try:
        if word in ("checkout", "switch") and not known(target):
            here = os.path.realpath(target)
            judge.moved[here] = moved_to(word, args, target) or judge.moved.get(here)
        split = subtree_push(word, args)
        if split and not (BRANCH.match(HEADS.sub("", split[1].partition(":")[2]))
                          or reaches_default(split, None, target, options)):
            return []  # a history split off for another branch is the person's own
        found = judge.push_rules(split, target, options, text) if split else []
        for place in pushed_places(folder, target, options) if split or word == "push" else ():
            if not known(place):
                at = judge.moved.get(os.path.realpath(place))
                found += push_found(split or args, options, place, judge.start, at)
            elif os.path.realpath(place) != os.path.realpath(target):
                found += judge.push_rules(split or args, place, options, text)
        return found
    except OutOfTime:
        raise
    except (Exception, SystemExit):  # noqa: BLE001 - whatever goes wrong here, the judgement made before stands
        return []


def push_found(args, options, where, start, at=None):
    """Return the refusals for a push in a repo without a link: a run's branch belongs to the project it was made in;
    a loop branch nobody here knows is judged as a git call typed in that repo is. What can't be read refuses a loop
    branch and lets any other pass. `at`: the branch the same line moved to."""
    on = head_branch(where)
    if dry_run_sandbox(where) is not None or BRANCH.match(on) and os.path.realpath(where) == os.path.realpath(start):
        return []  # typed in a repo on a loop branch: the hook refuses every git command there (gate_unlinked)
    pairs = sorted(sent(args, options, where, at or on or None))
    runs, why, lost, found, rest = None, "", None, [], []
    try:
        runs = Runs()
    except FAILURES as error:
        why = clean_text(str(error) or type(error).__name__)
    for source, destination in pairs:
        said, names = "", [name for name in dict.fromkeys((destination, source)) if BRANCH.match(name)]
        try:
            lost = copied(where) if names and lost is None else lost
            if names and lost:
                said = f"git push sends {clean_text(names[0])}: {lost}."
            elif names:
                said = looped(runs, source, names, where, args, options) if runs \
                    else UNTOLD.format(branch=clean_text(names[0]), why=why)
        except FAILURES as error:
            said = UNTOLD.format(branch=clean_text(names[0]), why=clean_text(str(error) or type(error).__name__))
        if said is None:  # what a finished run has on its branch, commit by commit
            continue
        found += [said] if said else unlinked(on) if names and not found else []
        rest += [source] if source and not said else []
    return list(dict.fromkeys(found + (carried_found(where, rest, runs) if runs else [])))


def worktree_of(path):
    """Return the checkout of a linked worktree when the path is its git folder, else the path itself. The file that
    names the checkout is anyone's to write, so git itself is asked there which git folder it uses."""
    held = os.path.join(path, "gitdir")
    if os.path.lexists(os.path.join(path, ".git")) or not os.path.isfile(os.path.join(path, "commondir")):
        return path
    try:
        with open(held, encoding="utf-8") as handle:
            tree = os.path.dirname(os.path.realpath(os.path.join(path, handle.read().strip())))
    except (OSError, UnicodeDecodeError, ValueError):
        return path
    own = (git(tree, "rev-parse", "--absolute-git-dir", check=False) or "").strip() if os.path.isdir(tree) else ""
    return tree if own and os.path.realpath(own) == os.path.realpath(path) else path


def pushed_places(folder, target, options):
    """Return the folders a push is judged in: the one git acts on, and beside a --work-tree the repo --git-dir names,
    since that repo's branches are sent. A folder the loop knows is never left out for another."""
    given, places = dict(option_pairs(options)), [target]
    if given.get("--git-dir") and given.get("--work-tree"):
        places = [git_folder(folder, [word for flag, value in option_pairs(options)
                                      if flag in ("-C", "--git-dir") for word in (flag, value)])[0]]
    places = [worktree_of(place) for place in places] + [place for place in (*places, target) if known(place)]
    return list({os.path.realpath(place): place for place in places}.values())
