"""Refuse every agent call that would move a project/ branch, here or on the remote: only project_step.py run does.

The driver and `project_step.py run` move it in their own process, which no hook sees. Given a git command the
gate has already parsed (subcommand, arguments, git's own options) and the repo's State, return the refusals; reads
(log, diff, fetch into remote-tracking refs, checkout) pass. gate_project_gh reads gh commands the same way.
"""
import re

import gate_gitargs
import gate_options
from gate_project_names import (STEP, UNREAD, State, is_project, moves_project, on_branch,  # noqa: F401
                                refusal, words)
from gate_project_state import state_of  # noqa: F401

# Settings on git's command line that change where a push or fetch lands; includes may set any of them.
BARE_PUSH = re.compile(r"^(?:remote\..+\.(?:push|mirror)|remote\.pushdefault|push\.default|"
                       r"branch\..+\.(?:merge|remote|pushremote))$", re.IGNORECASE)
ANYWHERE = re.compile(r"^(?:remote\..+\.fetch|rebase\.updaterefs|include\.path|includeif\..+\.path)$", re.IGNORECASE)
FALSE = ("false", "no", "off", "0")
ON_CURRENT = ("commit", "merge", "cherry-pick", "revert", "am", "pull", "rebase")
LEAVES = {"merge": ("--abort", "--quit"), "rebase": ("abort", "quit", "show-current-patch", "edit-todo")}
REWRITERS = ("filter-branch", "filter-repo", "fast-import", "replay", "receive-pack", "http-fetch", "svn", "p4",
             "cvsimport", "archimport", "quiltimport")
PUSHES = ("push", "send-pack", "http-push")
STRICT = ("branch", "checkout", "switch", "worktree", "rebase")
LISTS = ("list", "show-current", "set-upstream-to", "unset-upstream", "edit-description", "contains", "no-contains",
         "merged", "no-merged", "points-at", "remotes", "all")  # git 2.43: -v, --sort, --format still create one


def settings(options, bare):
    """Return the settings git's -c or --config-env set on the command line that change where a branch goes.

    Push settings count only for a push with no refspec (bare); a false rebase.updateRefs changes nothing.
    """
    found = []
    for at, token in enumerate(options):
        value = options[at + 1] if token in ("-c", "--config-env") and at + 1 < len(options) else None
        value = token.partition("=")[2] if token.startswith("--config-env=") else value
        value = token[2:] if token.startswith("-c") and len(token) > 2 else value
        key, _, given = (value or "").partition("=")
        off = key.lower() == "rebase.updaterefs" and given.lower() in FALSE and not token.startswith("--config-env")
        found += [key] if value is not None and not off and (ANYWHERE.match(key) or bare and BARE_PUSH.match(key)) \
            else []
    return found


def git_refusals(word, args, state, options=()):
    """Return the refusals for a git command that would move a project branch, else an empty list."""
    bare = word not in PUSHES or not push_specs(args)  # beside a named refspec, push settings change nothing
    if word in ("fetch", "pull", "rebase", "remote", *PUSHES) and settings(options, bare):
        return refusal(UNREAD.format(what=f"git -c {settings(options, bare)[0]} {word}") + " from the repo's config")
    if word in REWRITERS:
        return refusal(f"git {word} rewrites or writes branches from input the gate does not read")
    if word in STRICT and gate_gitargs.unreadable(word, args):
        return refusal(UNREAD.format(what=f"git {word} with the option {gate_gitargs.unreadable(word, args)[0]}"))
    moved = push_moves(args, state) if word in PUSHES else ref_moves(word, args, state) or other_moves(word, args,
                                                                                                         state)
    if not moved and word in ("fetch", "pull"):
        moved = fetch_moves(word, args, state)
    if not moved and word in ON_CURRENT:
        moved = current_moves(word, args, state)
    if not moved and word == "reset" and reset_moves(args, state):
        moved = on_branch(state.current, state)
    return refusal(f"git {word} {moved}") if moved else []


def current_moves(word, args, state):
    """Return how a commit, merge, pick, revert, am, pull or rebase moves the branch it lands on, else None."""
    if word == "merge" and set(args) & set(LEAVES["merge"]):
        return None
    if word == "pull" and state.update_refs:
        return "with rebase.updateRefs on, which moves every branch that points into what a rebase rewrites"
    if word != "rebase":
        return on_branch(state.current, state)
    found = gate_gitargs.read("rebase", args)
    names = {name for name, _ in found.options}
    if names & set(LEAVES["rebase"]):
        return None
    if "update-refs" in names or state.update_refs and "no-update-refs" not in names:
        return "--update-refs (rebase.updateRefs), which moves every branch that points into what it rebases"
    if names & {"continue", "skip"}:
        return on_branch(state.rebasing or "", state)
    named = found.operands[:1] if "root" in names else found.operands[1:2]
    return on_branch(named[0] if named else state.current, state)


def reset_moves(args, state):
    """Say whether a git reset moves HEAD's branch: a commit named before any --, other than HEAD; -p moves none.

    A word that names no commit is a path (git reset f.txt); without a way to tell (state.commit) it is a commit.
    """
    before = args[:args.index("--")] if "--" in args else args
    if {"-p", "--patch"} & set(before):
        return False
    named = words(before, ("--pathspec-from-file",))
    return bool(named) and named[0] not in ("HEAD", "@") and (state.commit is None or state.commit(named[0]))


def ref_moves(word, args, state):
    """Return how branch, checkout, switch, worktree add, update-ref or symbolic-ref moves a project branch."""
    hits = []
    if word == "branch":
        given = lambda *names: gate_gitargs.given(word, args, *names)  # noqa: E731
        named = gate_gitargs.operands(word, args)
        if given("delete-merged"):
            return "--delete-merged, which may delete a project branch"
        if given("delete", "D"):
            hits = named
        elif given("move", "M"):
            hits = named + ([state.current] if len(named) == 1 else [])
        elif given("copy", "C"):
            hits = named[-1:]
        elif given("force") or not given(*LISTS):
            hits = named[:1]
    elif word in ("checkout", "switch"):
        hits = gate_gitargs.values(word, args, "b", "B", "create", "force-create", "orphan")
    elif word == "worktree" and args[:1] == ["add"]:
        hits = gate_gitargs.values(word, args, "b", "B")
    elif word == "update-ref":
        if "--stdin" in args:
            return UNREAD.format(what="--stdin, refs from its input")
        named = words(args, ("-m",))[:1]
        hits = [state.current if named == ["HEAD"] and "--no-deref" not in args else None if name.endswith(
            "/HEAD") else name for name in named]  # main-worktree/HEAD, worktrees/<name>/HEAD: another worktree's
    elif word == "symbolic-ref":
        named = words(args, ("-m",))
        hits = named[:1] if {"-d", "--delete"} & set(args) else named[:2] if len(named) > 1 and named[0] != "HEAD" \
            else []
    if None in hits:
        return UNREAD.format(what="on a branch it does not name")
    hit = next((name for name in hits if moves_project(name, state)), None)
    return f"moves {hit}" if hit else None


def other_moves(word, args, state):
    """Return how git stash branch, remote add --mirror or remote update writes a local project branch, else None."""
    if word == "stash" and args[:1] == ["branch"]:
        named = words(args[1:])
        return f"branch {named[0]}" if named and moves_project(named[0], state) else None
    if word == "remote" and args[:1] == ["add"] and any(token.startswith("--mirror") and token != "--mirror=push"
                                                         for token in args):
        return "add --mirror, which writes every branch the remote has, project branches too"
    if word == "remote" and args[:1] == ["update"]:
        return configured_hit(state)
    return None


def push_specs(args):
    """Return the refspecs a git push sends: its own, and refs/tags/* for --tags."""
    tags = any(name == "tags" for name, _ in gate_options.read("push", args)[0])
    return gate_options.push_refspecs(args) + (["refs/tags/*:refs/tags/*"] if tags else [])


def push_moves(args, state):
    """Return how a git push lands on a project branch on the remote, else None."""
    options, _, _ = gate_options.read("push", args)
    names = {name for name, _ in options} | ({"stdin"} if "--stdin" in args else set())  # send-pack --stdin
    if "stdin" in names:
        return UNREAD.format(what="--stdin, refs from its input")
    if names & {"mirror", "prune"}:
        return "--mirror or --prune, which may rewrite or delete a project branch"
    if names & {"all", "branches"} and state.projects:
        return f"--all, which sends {state.projects[0]}"
    specs = push_specs(args)
    if not specs and state.bare is None:
        return UNREAD.format(what="with no refspec, to where the push settings send it")
    for spec in specs or state.bare:
        raw = spec.lstrip("+")
        if raw == "--mirror":
            return "with remote.<name>.mirror, which may rewrite or delete a project branch"
        if raw == ":" and state.projects:
            return f"of the matching branches, which sends {state.projects[0]}"
        source, colon, destination = raw.partition(":")
        target = destination if colon and destination else source
        if target in ("HEAD", "@") or not target and "delete" not in names:
            target = state.current
        if target is None:
            return UNREAD.format(what="of HEAD, onto the branch checked out")
        if is_project(target):
            return f"onto {target}"
    return None


def fetch_moves(word, args, state):
    """Return how a git fetch or pull writes a local project branch through its refspecs or the configured ones."""
    options, operands, _ = gate_options.read(word, args)
    names = {name for name, _ in options}
    if "stdin" in names:
        return UNREAD.format(what="--stdin, refspecs from its input")
    specs = [] if names & {"all", "multiple"} else operands[1:]
    hit = next((spec for spec in specs if fetched_onto(spec, state)), None)
    return f"writes {hit}" if hit else configured_hit(state)


def fetched_onto(spec, state):
    """Say whether a fetch refspec writes a local project branch, or a symbolic ref to one."""
    destination = spec.lstrip("+").partition(":")[2]
    return bool(destination) and not destination.startswith("^") and moves_project(destination, state)


def configured_hit(state):
    """Return how the configured fetch refspecs write a project branch (they apply to every fetch), else None."""
    if state.fetched is None:
        return UNREAD.format(what="with the fetch settings")
    hit = next((spec for spec in state.fetched if fetched_onto(spec, state)), None)
    return f"writes {hit} (remote.<name>.fetch)" if hit else None
