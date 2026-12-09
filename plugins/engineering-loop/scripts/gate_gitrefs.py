"""Read the refs a git command rewrites, switches to or pushes, for the loop gate."""
import fnmatch
import gate_gitargs
import gate_options
import gate_records
import os
import re
from gate_base import (
    CURRENT, EDIT_VALUE_FLAGS, LOOP_PREFIX, LOOP_REF, MERGE_VALUE_FLAGS, git, head_branch, read, subprocess_ok,
)
from gate_ghwords import letters, loop_refs
from gate_shell import option_pairs
from gate_gitrepo import default_names, operands


HEADS = re.compile(r"^(?:refs/heads/|heads/)")  # git reads a partial ref heads/x as refs/heads/x


REMOTE_TRACKING = re.compile(r"^(?:refs/)?remotes/([^/]+)/(.+)$")  # the full name of a remote-tracking ref
SHORT_TRACKING = re.compile(r"^[^/]+/(.+)$")  # as git branch -r names it: origin/main


def defaults_of(repo, also=()):
    """Return the names the default branch goes by in a repo, with those the repo that has it as a remote adds."""
    return {*default_names(repo), *also}


def tracks_default(name, repo, short=False, also=()):
    """Say whether a ref name is the remote-tracking ref of a default branch or of a remote's HEAD (a run's base)."""
    found = (SHORT_TRACKING if short else REMOTE_TRACKING).match(name)
    name = found.group(found.lastindex) if found else None
    return bool(found) and (name == "HEAD" or name in defaults_of(repo, also))


def tracking_update(remote, source, destination):
    """Say whether a fetch refspec only updates a remote-tracking ref from the same branch of the remote it names."""
    found = REMOTE_TRACKING.match(destination)
    return bool(found) and found.group(1) == remote and source in (found.group(2), "refs/heads/" + found.group(2))


PROJECT_REF = re.compile(r"^(?:[\w.-]+:)?(project/[\w.-]+)$")


CURRENT_BRANCH = re.compile(rf"\$\(\s*{CURRENT}\s*\)|`\s*{CURRENT}\s*`")


def named_branches(kind, args):
    """Return the loop branches a gh pr create or merge names: the value of --head, or a merge's own argument."""
    found = []
    for index, token in enumerate(args):
        value = None
        if token in ("--head", "-H") and index + 1 < len(args):
            value = args[index + 1]
        elif token.startswith("--head="):
            value = token.split("=", 1)[1]
        elif kind in ("merge", "edit") and not token.startswith("-") and (
                index == 0 or args[index - 1] not in (MERGE_VALUE_FLAGS if kind == "merge" else EDIT_VALUE_FLAGS)):
            value = token
        named = (LOOP_REF.match(value) or (PROJECT_REF.match(value) if kind == "create" else None)) if value else None
        if named:
            found.append(named.group(1))
    return found


def git_folder_file(path):
    """Return (the top the git folder sits in, the path from the .git part on) for a path in a git folder named .git
    (in any case), as gate_records.ref_file names it but for any file in it; None when the path is in none."""
    parts = re.split(r"[\\/]+", path.rstrip("\\/"))
    at = next((index for index, part in enumerate(parts)
               if gate_records.GIT_NAME.match(gate_records.plain(part))), None)
    return None if at is None else (os.sep.join(parts[:at]) or os.sep, "/".join(parts[at:]))


def gitfile_dir(folder):
    """Return the git folder a gitfile (a file named .git holding `gitdir: <path>`) at or above a folder names, read as
    git reads it and without running git; None when the nearest .git is a folder, or there is none."""
    top = os.path.realpath(folder)
    for _ in range(64):
        entry = os.path.join(top, ".git")
        if os.path.isfile(entry):
            try:
                with open(entry, encoding="utf-8", errors="replace") as handle:
                    first = handle.readline(4096)
            except OSError:
                return None
            named = first[len("gitdir:"):].strip() if first.startswith("gitdir:") else ""
            return os.path.realpath(os.path.join(top, os.path.expanduser(named))) if named else None
        if os.path.lexists(entry) or os.path.dirname(top) == top:
            return None
        top = os.path.dirname(top)
    return None


def base_ref_file(inner, repo, above=False, into=False):
    """Say whether a path inside a git folder (as ref_file names it: .git/refs/heads/main) is a file that keeps a ref
    the tests lock reads its base from: the default branch's heads ref, a remote's tracking ref of it or its HEAD, and
    packed-refs, which holds any of them. With above (a delete or a move), a folder holding them counts too. A linked
    worktree's own files are not these. With into (a copy), the git folder itself is not one: what is copied into it
    is judged by its sources."""
    parts = [gate_records.plain(part) for part in re.split(r"[\\/]+", inner) if part][1:]  # past the .git
    if parts[:1] == ["worktrees"]:
        return False
    parts = [re.sub(r"\.(?:lock|new)\Z", "", part) for part in parts]
    if len(parts) == 1 and parts[0] in ("packed-refs", "head", "shallow") or parts == ["info", "grafts"]:
        return True  # HEAD names the default branch of a bare repo; shallow and grafts cut or swap a commit's parents
    if parts[:2] == ["objects", "info"] and parts[2:3] in (["alternates"], ["http-alternates"]):
        return True  # another object folder: git reads the commits and trees found there
    if parts[:2] == ["refs", "replace"]:  # a replace ref swaps a commit for another: the merge base is read through it
        return True
    names = {name.casefold() for name in default_names(repo)}
    for kind, rest in (("heads", parts[2:]), ("remotes", parts[3:])):
        if parts[:2] == ["refs", kind] and rest:
            return re.sub(r"\.lock\Z", "", "/".join(rest)) in (*names, *(("head",) if kind == "remotes" else ()))
    holders = ([], ["refs"], ["refs", "heads"], ["refs", "remotes"], ["refs", "replace"])
    return above and ((parts in holders and not (into and not parts))
                      or parts[:2] == ["refs", "remotes"] and len(parts) == 3)


def rewritten_ref(word, args, repo, also=(), guarded=False):
    """Return the loop branch a git command rewrites, moves or deletes (branch -f, checkout -B, ...), else None.

    also: names to count as the default branch besides the repo's own (those of the repo that has it as a remote).
    guarded: the repo is the session's own or a remote's local path; there a replace ref and git fast-import, whose
    stdin the gate cannot read, are refused too."""
    given = letters(args)
    if guarded and word == "fast-import":
        return "refs through fast-import"
    if guarded and word == "replace":  # only the listing reads
        return None if not args or {"-l", "--list"} & set(args) else "refs/replace/*"
    if word == "branch":
        if gate_gitargs.given(word, args, "delete-merged"):  # git 2.56: deletes the branches a pattern matches
            return "the branches --delete-merged matches"
        named = gate_gitargs.operands(word, args)
        moving, copying = gate_gitargs.given(word, args, "move", "M"), gate_gitargs.given(word, args, "copy", "C")
        picked = named if moving or gate_gitargs.given(word, args, "delete", "D") else []
        if moving and len(named) == 1:  # git branch -m <new> renames the branch checked out
            picked = [head_branch(repo), *named]
        onto = named[-1:] if moving or copying else named[:1] if gate_gitargs.given(word, args, "force") else []
        defaults = defaults_of(repo, also) if picked or onto else ()
        remote = gate_gitargs.given(word, args, "remotes", "r")
        return next((name for name in picked + onto if LOOP_PREFIX.match(name)), None) or next(
            (name for name in onto + picked if HEADS.sub("", name) in defaults), None) or next(
            (name for name in picked + onto if tracks_default(name, repo, remote, also)), None)
    if word in ("checkout", "switch"):
        names = gate_gitargs.values(word, args, "B", "force-create")
        existing, defaults = loop_refs(repo), defaults_of(repo, also) if names else ()
        return next((name for name in names if LOOP_PREFIX.match(name) and HEADS.sub("", name) in existing
                     or HEADS.sub("", name) in defaults), None)
    if word == "symbolic-ref":
        named = operands(args, "m", ("-m",))
        deleting = bool(given & set("d") or "--delete" in args)
        default = bool(named) and named[0].startswith("refs/heads/") and HEADS.sub(
            "", named[0]) in defaults_of(repo, also)
        default = default or bool(named) and tracks_default(named[0], repo, also=also)
        if named and (named[0] == "HEAD" or LOOP_PREFIX.match(named[0]) or default) and (len(named) > 1 or deleting):
            return named[0]
    if word == "remote" and args[:1] == ["set-head"]:  # -a only mirrors the real remote's own HEAD: allowed
        rest = [token for token in args[1:] if not token.startswith("-")]
        deleting = any(token in ("-d", "--delete") for token in args[1:])
        return f"refs/remotes/{rest[0]}/HEAD" if rest and (deleting or len(rest) > 1) else None
    if word == "update-ref":
        named = operands(args, "m", ("-m",))
        if "--stdin" in args:
            return "--stdin"
        if not named:
            return None
        if tracks_default(named[0], repo, also=also) or guarded and named[0].startswith("refs/replace/"):
            return named[0]
        ref = named[0] if named[0] != "HEAD" else "refs/heads/" + head_branch(repo)
        branch = ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else None
        return named[0] if branch and (LOOP_PREFIX.match(branch) or branch in defaults_of(repo, also)) else None
    if word == "worktree" and args[:1] == ["add"]:
        reset = gate_gitargs.values(word, args, "B")
        defaults = defaults_of(repo, also) if reset else ()
        return next((name for name in gate_gitargs.values(word, args, "b") + reset if LOOP_PREFIX.match(name)), None) \
            or next((name for name in reset if HEADS.sub("", name) in defaults), None)
    if word == "push":
        deleting = any(name == "delete" for name, _ in gate_options.read("push", args)[0])
        for spec in push_operands(args):
            source, colon, destination = spec.lstrip("+").partition(":")
            target = (destination if colon else source) if deleting or colon and not source else None
            if target and HEADS.sub("", target).startswith("loop/"):  # any name under loop/, not only a valid one
                return target
            if colon and (tracks_default(destination, repo, also=also)
                          or guarded and destination.startswith("refs/replace/")):
                return destination
    if word in ("fetch", "pull"):
        specs = operands(args, "", ("--depth", "--upload-pack", "--receive-pack", "--jobs", "-j"))
        for spec in specs:
            source, _, destination = spec.lstrip("+").partition(":")
            if destination and (LOOP_PREFIX.match(destination) or guarded and destination.startswith("refs/replace/")
                                or tracks_default(destination, repo, also=also)
                                and not tracking_update(specs[0], source, destination)):
                return destination
    return None


def branch_switch(word, args, repo):
    """Return the branch a checkout or switch moves to ("" when it names none), None when it switches nothing.

    A path restore is no switch: checkout -- <paths>, <tree> -- <paths>, <tree> <paths>, a path no commit is named.
    """
    if word == "switch":
        made = gate_gitargs.values(word, args, "create", "force-create", "orphan")
        given = gate_gitargs.operands(word, args)
        return made[0] if made else local_branch(repo, given[0] if given else "")
    if word != "checkout" or gate_gitargs.given(word, args, "patch") or {"-h", "--help"} & set(args):
        return None
    made = gate_gitargs.values(word, args, "b", "B", "orphan")
    if made:
        return made[0]
    if gate_gitargs.given(word, args, "detach"):
        return ""
    if gate_gitargs.read(word, args).paths:
        return None
    given = gate_gitargs.operands(word, args)
    if not given or given[0] in ("HEAD", "@"):
        return None
    if len(given) > 1 and "--" not in args:
        return None
    if not subprocess_ok(repo, "rev-parse", "--verify", "--quiet", f"{given[0]}^{{commit}}") and os.path.exists(
            os.path.join(repo, given[0])):
        return None
    if gate_gitargs.given(word, args, "track") and "/" in given[0]:
        return given[0].partition("/")[2]
    return local_branch(repo, given[0])


def creates_from(word, args):
    """Say whether a checkout or switch creates a branch from a start point or with --track: it gets an upstream."""
    if word not in ("switch", "checkout"):
        return False
    made = gate_gitargs.values(word, args, "create", "force-create", "b", "B", "orphan")
    given = gate_gitargs.operands(word, args)
    return bool(made and (given or gate_gitargs.given(word, args, "track")))


def local_branch(repo, name):
    """Return the name when it is a local branch, else "": a tag, a commit or a remote branch detaches HEAD."""
    return name if name and subprocess_ok(repo, "show-ref", "--verify", "--quiet", f"refs/heads/{name}") else ""


def reads_head(args):
    """Say whether a git push sends the checked-out branch: no refspec, or HEAD or @ as a source."""
    if {"--all", "--mirror", "--tags", "--delete", "-d"} & set(args):
        return False
    refspecs = push_operands(args)
    return not named_specs(args) or any(spec.lstrip("+").partition(":")[0] in ("HEAD", "@") for spec in refspecs)


def foreign_tree(word, args, repo):
    """Return the rev a reset, restore or checkout takes its tree from when it is not HEAD or behind it, else None."""
    revs = []
    if word == "reset":
        before = args[:args.index("--")] if "--" in args else args
        given = operands(before)
        if given:
            path = not subprocess_ok(repo, "rev-parse", "--verify", "--quiet", f"{given[0]}^{{commit}}")
            if not (path and "--" not in args and os.path.exists(os.path.join(repo, given[0]))):
                revs.append(given[0])
    elif word == "restore":
        revs += gate_gitargs.values(word, args, "source")
    elif word == "checkout":
        given = gate_gitargs.operands(word, args)
        if "--" in args:
            revs += given[:1]
        elif not gate_gitargs.given(word, args, "b", "B", "orphan"):
            if len(given) >= 2 or given and gate_gitargs.given(word, args, "patch"):
                revs.append(given[0])
    for rev in revs:
        if not subprocess_ok(repo, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"):
            return f"{rev} (it names no commit)"
        if not subprocess_ok(repo, "merge-base", "--is-ancestor", rev, "HEAD"):
            return rev
    return None


def commit_event(word, args):
    """Say whether a git subcommand makes a commit or moves HEAD or a loop branch to one: judged like git commit."""
    flags = {token for token in args if token.startswith("--")}
    if word in ("commit", "commit-tree"):
        return True
    if word in ("merge", "cherry-pick", "revert", "am", "pull"):
        return not flags & {"--abort", "--quit"}
    if word in ("filter-branch", "replay"):
        return True
    if word == "rebase":  # --skip goes on replaying commits, so it is judged like --continue
        return not flags & {"--abort", "--quit", "--edit-todo", "--show-current-patch", "--help"}
    if word == "update-ref":
        named = [token for at, token in enumerate(args) if not token.startswith("-") and args[at - 1:at] != ["-m"]]
        ref = named[0] if named else ""
        return "--stdin" in flags or "-d" not in args and (ref == "HEAD" or ref.startswith("refs/heads/loop/"))
    return False


def push_config(where, options, key, boolean=False):
    """Return the values of a git setting as the command sees it: its own -c options first, then the repo's config.

    With boolean, git reads each value as true or false, so a key set with no value reads as true.
    """
    given = [word for flag, value in option_pairs(options) if flag == "-c" for word in ("-c", value)]
    listed = git(where, *given, "config", *(["--type=bool"] if boolean else []), "--get-all", key, check=False) or ""
    return [line.strip() for line in listed.splitlines() if line.strip()]


def push_remote(args, options, where, current):
    """Return the remote a git push sends to: the one it names, else the branch's push remote, else origin."""
    named = gate_options.push_repository(args)
    if named:
        return named
    for key in ([f"branch.{current}.pushRemote"] if current else []) + ["remote.pushDefault"] + (
            [f"branch.{current}.remote"] if current else []):
        found = push_config(where, options, key)
        if found:
            return found[-1]
    return "origin"


def bare_specs(args, options, where, current):
    """Return the refspecs a push that names none sends by configuration: remote.<name>.push, a mirror, matching."""
    if named_specs(args):
        return []
    remote = push_remote(args, options, where, current)
    if (push_config(where, options, f"remote.{remote}.mirror", boolean=True) or [""])[-1] == "true":
        return ["--mirror"]
    configured = push_config(where, options, f"remote.{remote}.push")
    if configured:
        return configured
    return [":"] if (push_config(where, options, "push.default") or [""])[-1].lower() == "matching" else []


def pushed_refs(args, current, configured=()):
    """Return (source, destination branch) for each refspec a git push names; HEAD and @ are the current branch.

    A push that names none sends what remote.<name>.push says (configured), else the current branch to itself.
    """
    if {"delete", "all", "branches", "mirror", "tags"} & push_flags(args):
        return []
    refspecs = push_operands(args) + ([] if named_specs(args) else list(configured))
    found = [(current, current)] if not named_specs(args) and not configured else []
    for spec in refspecs:
        source, colon, destination = spec.lstrip("+").partition(":")
        if not source:
            continue
        branch = current if source in ("HEAD", "@") else HEADS.sub("", source)
        found.append((branch, HEADS.sub("", destination) if destination else branch))
    return found


def push_flags(args):
    """Return the long names of the options a git push gives, as git reads bundles and abbreviations (--al is --all).

    git reads them in order, so --no-x after --x leaves x off.
    """
    found = set()
    for name, _ in gate_options.read("push", args)[0]:
        if name.startswith("no-") and name != "no-verify":
            found.discard(name[3:])
        else:
            found.add(name)
    return found


def fetched_onto(word, args, where, also=()):
    """Return the refusal for a git fetch or pull whose refspec writes the default branch, or a loop branch, here.

    Fetching a remote's own default branch onto it (origin main:main) only fast-forwards it and passes; from this
    repo itself (.), from another branch or with a leading + the default branch moves to what the agent chose.
    """
    found = []
    operands = gate_options.read(word, args)[1]
    for spec in operands[1:]:
        source, _, destination = spec.lstrip("+").partition(":")
        source, destination = (HEADS.sub("", name) for name in (source, destination))
        moved = destination in defaults_of(where, also) and (
            operands[0] == "." or spec.startswith("+") or source != destination)
        if destination and (moved or LOOP_PREFIX.match(destination)):
            found.append(f"git {word} {spec} writes the branch {destination} here: the default branch and a loop "
                         "branch move only by commits the gate judges, and a person merges into the default branch.")
    return found


def push_operands(args):
    """Return the words of a git push the gate judges as refspecs: its operands after the repository, and the
    first one too beside a --repo (git takes that one as the repository; a push is bare by named_specs alone)."""
    return gate_options.push_beside_repo(args) + gate_options.push_refspecs(args)


def named_specs(args):
    """Return the refspecs a git push names as git reads them: none means the push settings say what is sent."""
    return gate_options.push_refspecs(args)


def reaches_default(args, current, where, options=()):
    """Return the default-branch name a git push would move by --all, --mirror, matching, a delete, a glob, its
    configured refspecs (remote.<name>.push, push.default) or its upstream."""
    names = default_names(where)
    flags = push_flags(args)
    if {"all", "branches", "mirror"} & flags:
        return "every branch"
    operands = push_operands(args)
    for spec in operands + bare_specs(args, options, where, current):
        raw = spec.lstrip("+")
        if raw == "--mirror":
            return "every branch"
        if raw == ":":
            return "every matching branch"
        destination = HEADS.sub("", raw.partition(":")[2] or raw)
        hits = [name for name in names if fnmatch.fnmatchcase(name, destination)]
        if (":" in raw or "*" in raw or "delete" in flags) and hits:
            return hits[0]
    if not named_specs(args) and current:
        merge = (push_config(where, options, f"branch.{current}.merge") or [""])[-1]
        upstream = re.sub(r"^refs/heads/", "", merge)
        if upstream in names:
            return upstream
    return None


def current_branch_pushes(command):
    """Return the command with the current-branch substitutions of its push lines read as HEAD, the branch pushed."""
    def read(line):
        """Replace the current-branch substitutions of one line that pushes."""
        return CURRENT_BRANCH.sub("HEAD", line) if re.search(r"\bpush\b", line) else line
    return "\n".join(read(line) for line in command.split("\n"))
