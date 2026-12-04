"""Refuse every agent call that would move a project/ branch, here or on the remote: only project_step.py run does.

The driver and `project_step.py run` move it in their own process, which no hook sees. Given a git command the gate
has already parsed (subcommand, arguments, git's own options) and the repo's State, return the refusals. Every word
of a git command that can write a ref is read first (gate_project_read); a word it cannot read refuses the command.
Reads (log, diff, fetch into remote-tracking refs, checkout of a branch that exists) pass. gate_project_gh reads gh.
"""
from gate_project_names import (STEP, UNREAD, HEADS, State, is_project, moves_project, on_branch,  # noqa: F401
                                refusal)
from gate_project_read import Unread, boolean, overrides, read
from gate_project_state import bare_of, state_of  # noqa: F401

LEAVES = {"merge": ("abort", "quit"), "rebase": ("abort", "quit", "show-current-patch", "edit-todo"),
          "cherry-pick": ("abort", "quit"), "revert": ("abort", "quit"), "am": ("abort", "quit", "show-current-patch")}
LISTS = ("list", "show-current", "set-upstream-to", "unset-upstream", "edit-description", "contains", "no-contains",
         "merged", "no-merged", "points-at", "remotes", "all")  # git 2.43: -v, --sort, --format still create one


def git_refusals(word, args, state, options=()):
    """Return the refusals for a git command that would move a project branch, else an empty list."""
    try:
        found = read(word, args)
        if found is None:
            return []
        state = applied(state, overrides(options), found.key)
        moved = moves(found, state)
    except Unread as error:
        return refusal(UNREAD.format(what=str(error)))
    return refusal(f"git {found.key} {moved}") if moved else []


def applied(state, settings, key):
    """Return the State with the -c settings of the command applied: push and fetch settings, rebase.updateRefs.

    A setting the command does not use (a push setting on a fetch) is refused: the gate reads only what applies.
    """
    uses = {"push": ("push",), "fetch": ("fetch",), "pull": ("fetch", "rebase"), "rebase": ("rebase",),
            "remote update": ("fetch",), "remote prune": ("fetch",), "remote rename": ("fetch",)}.get(key, ())
    for name in settings:
        kind = "rebase" if name == "rebase.updaterefs" else "fetch" if name.endswith(".fetch") else "push"
        if kind not in uses:
            raise Unread(f"git -c {name} {key}, a setting git {key} does not use")
    pushing = {key: value for key, value in settings.items() if key == "push.default" or key.endswith(
        (".push", ".mirror")) or key == f"branch.{(state.current or '').lower()}.merge"}
    if pushing:
        if state.pushconf is None or state.current is None:
            raise Unread(f"git -c {next(iter(pushing))}, beside push settings the gate has not read")
        specs, mirror, default, merge = state.pushconf
        specs += tuple(value for key, value in pushing.items() if key.endswith(".push"))
        mirror = mirror or any(boolean(value) for key, value in pushing.items() if key.endswith(".mirror"))
        default = pushing.get("push.default", default)
        merge = next((value for key, value in pushing.items() if key.endswith(".merge")), merge)
        state = state._replace(pushconf=(specs, mirror, default, merge))
        state = state._replace(bare=bare_of(state.pushconf, state.current))
    fetched = tuple(value for key, value in settings.items() if key.endswith(".fetch"))
    if fetched:
        if state.fetched is None:
            raise Unread("git -c remote.<name>.fetch, beside fetch settings the gate has not read")
        state = state._replace(fetched=state.fetched + fetched)
    if "rebase.updaterefs" in settings:
        state = state._replace(update_refs=boolean(settings["rebase.updaterefs"]))
    return state


def moves(found, state):
    """Return how a read git command moves a project branch, else None."""
    key, names = found.key, {name for name, _ in found.options}
    words = found.operands + found.paths
    values = lambda *wanted: [value for name, value in found.options if name in wanted]  # noqa: E731
    if key in LEAVES and names & set(LEAVES[key]):
        return None
    if key == "push":
        return push_moves(found, names, state)
    if key in ("fetch", "pull"):
        moved = fetch_moves(found, names, state)
        if moved or key == "fetch":
            return moved
        merging = "no-rebase" in names or any(value in ("false", "no") for value in values("rebase"))
        return "with rebase.updateRefs on" if state.update_refs and not merging else on_branch(state.current, state)
    if key in ("commit", "merge", "cherry-pick", "revert", "am"):
        return on_branch(state.current, state)
    if key == "rebase":
        return rebase_moves(found, names, state)
    if key == "reset":
        named = found.operands[:1]
        moving = named and "patch" not in names and named[0] not in ("HEAD", "@") and (
            state.commit is None or state.commit(named[0]))
        return on_branch(state.current, state) if moving else None
    if key == "branch":
        return named_moves(branch_names(names, words, state), state)
    if key in ("checkout", "switch"):
        made = values("b", "B", "create", "force-create", "orphan")
        return named_moves(made, state) if made else created(found, names, state)
    if key == "worktree add":
        made = values("b", "B")
        return named_moves(made, state) if made else created(found._replace(operands=words[1:2], paths=[]), names,
                                                              state)
    if key == "update-ref":
        if "stdin" in names:
            raise Unread("git update-ref --stdin, refs from its input")
        named = [w for w in words if not w.startswith("-")][:1]
        hits = [state.current if w == "HEAD" and "no-deref" not in names else None if w.endswith("/HEAD") else w
                for w in named]  # main-worktree/HEAD, worktrees/<name>/HEAD: another worktree's branch
        return named_moves(hits, state)
    if key == "symbolic-ref":
        hits = words[:1] if "delete" in names else words[:2] if len(words) > 1 and words[0] != "HEAD" else []
        return named_moves(hits, state)
    if key == "stash branch":
        return named_moves(words[:1], state)
    if key == "remote add":
        mirror = values("mirror") + [None] * ("mirror" in names and not values("mirror"))
        return "--mirror, which writes every branch the remote has" if any(v != "push" for v in mirror) else None
    if key in ("remote update", "remote prune", "remote rename", "remote remove", "remote rm"):
        return configured_hit(state)
    return None


def named_moves(hits, state):
    """Return "moves <name>" for the first named branch that is a project branch, or one the gate cannot read."""
    if None in hits:
        raise Unread("a branch it does not name")
    hit = next((name for name in hits if moves_project(name, state)), None)
    return f"moves {hit}" if hit else None


def branch_names(names, words, state):
    """Return the branches a git branch writes: deleted, renamed, copied onto, forced or created."""
    if names & {"delete", "D"}:
        return words
    if names & {"move", "M"}:
        return words + ([state.current] if len(words) == 1 else [])
    if names & {"copy", "C"}:
        return words[-1:]
    return words[:1] if "force" in names or not names & set(LISTS) else []


def created(found, names, state):
    """Return how a checkout, switch or worktree add of one name makes a local project branch (from a remote one)."""
    if "detach" in names or found.paths or len(found.operands) != 1 or found.key == "switch" and "no-guess" in names:
        return None
    name = found.operands[0]
    if name == "-" or name.startswith("@{-"):  # the branch checked out before: it exists
        return None
    made = tracked(name) if "track" in names else name
    local = {branch.lower() for branch in state.projects}
    exists = HEADS.sub("", made).lower() in local and "track" not in names
    return None if exists or not moves_project(made, state) else f"creates {made} (no such local branch)"


def tracked(name):
    """Return the local branch git makes for --track <name>, as builtin/checkout.c derives it: refs/ and remotes/
    off, then everything after the first / (the remote's name before it); raise Unread when there is none."""
    rest = name.removeprefix("refs/").removeprefix("remotes/").partition("/")[2]
    if not rest:
        raise Unread(f"--track {name}, a branch name git cannot derive")
    return rest


def rebase_moves(found, names, state):
    """Return how a rebase moves a project branch: the one named, the one checked out, or every one --update-refs."""
    if "update-refs" in names or state.update_refs and "no-update-refs" not in names:
        return "--update-refs (rebase.updateRefs), which moves every branch that points into what it rebases"
    if names & {"continue", "skip"}:
        return on_branch(state.rebasing or "", state)
    words = found.operands + found.paths
    named = words[:1] if "root" in names else words[1:2]
    return on_branch(named[0] if named else state.current, state)


def push_moves(found, names, state):
    """Return how a git push lands on a project branch on the remote, else None."""
    if names & {"mirror", "prune"}:
        return "--mirror or --prune, which may rewrite or delete a project branch"
    if names & {"all", "branches"} and state.projects:
        return f"--all, which sends {state.projects[0]}"
    words = found.operands + found.paths
    specs = (words if "repo" in names else words[1:]) + (["refs/tags/*:refs/tags/*"] if "tags" in names else [])
    if not specs and state.bare is None:
        raise Unread("git push with no refspec, to where the push settings send it")
    mapped = [spec.partition(":")[2] for spec in (state.pushconf or ((),))[0]]  # remote.<name>.push maps a bare src
    for spec in specs or state.bare:
        raw = spec.lstrip("+")
        if raw == "--mirror":
            return "with remote.<name>.mirror, which may rewrite or delete a project branch"
        if raw == ":" and state.projects:
            return f"of the matching branches, which sends {state.projects[0]}"
        source, colon, destination = raw.partition(":")
        targets = [destination] if colon and destination else [source] + (mapped if specs else [])
        targets = [state.current if t in ("HEAD", "@") or not t and "delete" not in names else t for t in targets]
        if None in targets:
            raise Unread("git push of HEAD, onto the branch checked out")
        hit = next((t for t in targets if is_project(t)), None)
        if hit:
            return f"onto {hit}"
    return None


def fetch_moves(found, names, state):
    """Return how a git fetch or pull writes a local project branch through its refspecs or the configured ones."""
    if "stdin" in names:
        raise Unread("git fetch --stdin, refspecs from its input")
    words = found.operands + found.paths
    specs = [] if names & {"all", "multiple"} else words[1:]
    hit = next((spec for spec in specs if fetched_onto(spec, state)), None)
    return f"writes {hit}" if hit else configured_hit(state)


def fetched_onto(spec, state):
    """Say whether a fetch refspec writes a local project branch, or a symbolic ref to one."""
    destination = spec.lstrip("+").partition(":")[2]
    return bool(destination) and not destination.startswith("^") and moves_project(destination, state)


def configured_hit(state):
    """Return how the configured fetch refspecs write a project branch (they apply to every fetch), else None."""
    if state.fetched is None:
        raise Unread("the fetch settings")
    hit = next((spec for spec in state.fetched if fetched_onto(spec, state)), None)
    return f"writes {hit} (remote.<name>.fetch)" if hit else None
