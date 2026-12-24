"""Say where a git push goes and whether it forces, and which push rules that breaks."""
import project_rules_act as act
import project_rules_git as source
from gate_gitrefs_push import HEADS, push_flags
from gate_options import push_beside_repo, push_refspecs, push_repository

FORCE_FLAGS = {"force", "force-with-lease", "mirror"}
EVERY = {"all", "branches", "mirror"}
PROJECT_REMOTES = ("origin", "upstream")
UNREAD = ("$", "`", "*", "?", "{")
OPENED = {}


def git(root, *args):
    """Return the output of one git read, or None when git says no."""
    try:
        if root not in OPENED:
            OPENED[root] = source.Commit(root)
        return OPENED[root].git(*args).decode("utf-8", "replace").strip()
    except source.Unreadable:
        return None


def setting(root, given, key):
    """Return a setting as the command sees it: its own -c values over the repository's."""
    return (git(root, *given, "config", "--get-all", key) or "").split("\n")[-1].strip()


def remote_of(root, args, given, current):
    """Return the remote a push sends to."""
    keys = [f"branch.{current}.pushRemote", "remote.pushDefault", f"branch.{current}.remote"]
    return push_repository(args) or next(filter(None, (setting(root, given, key) for key in keys)), "origin")


def of_project(root, remote):
    """Say whether a remote is the project's own: origin, upstream, or their address written out."""
    if remote in PROJECT_REMOTES:
        return True
    return any(git(root, "remote", "get-url", name) == remote for name in PROJECT_REMOTES)


def configured(root, given, remote, current):
    """Return (refspecs, mirror) a push that names none sends, or None when it cannot be told or sends nothing."""
    if setting(root, given, f"remote.{remote}.mirror").lower() == "true":
        return [], True
    listed = git(root, *given, "config", "--get-all", f"remote.{remote}.push")
    if listed:
        return listed.split("\n"), False
    if not current:
        return None
    mode = setting(root, given, "push.default").lower() or "simple"
    merge = HEADS.sub("", setting(root, given, f"branch.{current}.merge"))
    if mode in ("upstream", "tracking"):
        return ([f"{current}:{merge}"], False) if merge else None
    if mode == "nothing":
        return None
    upstream = setting(root, given, f"branch.{current}.remote")
    if mode == "simple" and merge and merge != current and upstream == remote:
        return None  # git refuses this push
    return [current], False


def destinations(specs, current):
    """Return (branch written, forced, deleted) for each refspec that can be read."""
    found = []
    for spec in specs:
        source, colon, destination = spec.lstrip("+").partition(":")
        if not colon:
            destination = source
        if destination in ("HEAD", "@"):
            destination = current or ""
        if not destination or any(mark in spec for mark in UNREAD):
            continue
        found.append((HEADS.sub("", destination), spec.startswith("+"), bool(colon) and not source))
    return found


def ahead(root, remote, branch):
    """Say whether pushing every branch would move this one: it is here and differs from what the remote last showed."""
    local = git(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}")
    return bool(local) and local != git(root, "rev-parse", "--verify", "--quiet", f"refs/remotes/{remote}/{branch}")


def hits(root, args, given, current, rules, grown=False):
    """Return the push and force rules this push breaks; current is None when the line did not move HEAD.

    grown: the line commits before it pushes, so the checked-out branch will be ahead when the push runs.
    """
    wanted = [rule for rule in rules if rule["kind"] in ("push", "force")]
    flags = push_flags(args)
    if not wanted or {"dry-run", "help"} & flags or "-h" in args:
        return []
    if current is None:
        current = git(root, "symbolic-ref", "--quiet", "--short", "HEAD") or ""
    remote = remote_of(root, args, given, current)
    specs = push_refspecs(args) + push_beside_repo(args)
    mirror = "mirror" in flags
    if not specs and not flags & (EVERY | {"tags", "delete"}):
        sent = configured(root, given, remote, current)
        specs, mirror = sent if sent else ([], mirror)
    sent = destinations(specs, current)
    if "delete" in flags:
        sent = [(branch, False, True) for branch, _, _ in sent]
    forced = bool(flags & FORCE_FLAGS) or mirror or any(one for _, one, _ in sent)
    found = []
    for rule in wanted:
        branch = rule["names"][0] if rule["names"] else ""
        reaches = [one for one in sent if not branch or one[0] == branch]
        every = bool(branch) and (mirror or bool(flags & EVERY)) and (
            grown and current == branch or ahead(root, remote, branch))
        if rule["kind"] == "push" and (reaches or every) and of_project(root, remote):
            found.append(act.hit(rule, f"push to {branch}", branch))
        elif rule["kind"] == "force" and forced and (every or any(not gone for _, _, gone in reaches)
                                                 or not branch and not sent):
            found.append(act.hit(rule, "force push", branch or "force"))
    return found
