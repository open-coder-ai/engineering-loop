"""Where a git push lands, for the project branch rule: each refspec's destination as git resolves it under the push
settings (remote.<name>.push, remote.<name>.mirror, push.default, each branch's upstream)."""
from gate_project_names import HEADS, Unread, is_project

UPSTREAM = ("upstream", "tracking")


def push_moves(found, names, state):
    """Return how a git push lands on a project branch on the remote, else None.

    The first word is the repository; --repo names it only when there is none, so it never makes a word a refspec.
    """
    if names & {"mirror", "prune"}:
        return "--mirror or --prune, which may rewrite or delete a project branch"
    if names & {"all", "branches"} and state.projects:
        return f"--all, which sends {state.projects[0]}"
    words = found.operands + found.paths
    if "repo" in names and words and is_project(words[0]):  # a repository, yet it reads as a project branch
        return f"onto {words[0]}"
    specs = words[1:] + (["refs/tags/*:refs/tags/*"] if "tags" in names else [])
    if not specs and state.bare is None:
        raise Unread("git push with no refspec, to where the push settings send it")
    for spec in specs or state.bare:
        raw = spec.lstrip("+")
        if raw == "--mirror":
            return "with remote.<name>.mirror, which may rewrite or delete a project branch"
        if raw == ":" and state.projects:
            return f"of the matching branches, which sends {state.projects[0]}"
        source, colon, destination = raw.partition(":")
        targets = [destination] if colon and destination else [source] + (named(source, state) if specs else [])
        targets = [state.current if t in ("HEAD", "@") or not t and "delete" not in names else t for t in targets]
        if None in targets:
            raise Unread("git push of HEAD, onto the branch checked out")
        hit = next((t for t in targets if is_project(t)), None)
        if hit:
            return f"onto {hit}"
    return None


def named(source, state):
    """Return where else git may send a source named with no destination: the destinations of remote.<name>.push
    (which map a branch they name), and under push.default=upstream the branch's upstream. Raises Unread when the
    push settings or the upstreams are unread: the destination cannot be resolved. HEAD goes to the branch checked
    out by its own name. (state_of reads bare and pushconf together; a State with only bare has neither setting.)"""
    if state.bare is None and source not in ("HEAD", "@"):
        raise Unread(f"git push of {source} by name, beside push settings the gate has not read")
    specs, _, default, _ = state.pushconf or ((), False, "", "")
    mapped = [spec.partition(":")[2] for spec in specs]
    if (default or "").lower() not in UPSTREAM or source in ("HEAD", "@"):
        return mapped
    if state.merges is None:
        raise Unread(f"git push of {source} with push.default=upstream, to an upstream the gate has not read")
    branches = {source.lower(), HEADS.sub("", source).lower()}
    return mapped + [merge for branch, merge in state.merges if branch.lower() in branches]
