"""Refuse every agent call that would move a project/ branch, here or on the remote: only project_step.py deliver does.

The driver and `project_step.py deliver` move it in their own process, which no hook sees. Given a git command the
gate has already parsed (subcommand, arguments, git's own options) and the repo's State, return the refusals; reads
(log, diff, fetch into remote-tracking refs, checkout) pass. gate_project_gh reads gh commands the same way.
"""
import collections
import fnmatch
import os
import re
import subprocess

import gate_gitargs
import gate_options

STEP = "project_step.py deliver"
REFUSAL = ("{what}: a project branch (project/*) moves only through `" + STEP + "`, which checks the item before it "
           "merges and pushes it. An agent never commits, merges, rewrites, deletes or pushes one any other way.")
UNREAD = "{what}, which the gate cannot read"
HEADS = re.compile(r"^(?:refs/heads/|heads/)")
BUILT = re.compile(r"[$`\\]")
GLOB = re.compile(r"[*?\[]")
SETTING = re.compile(r"^(?:remote\..+\.(?:push|mirror|fetch)|remote\.pushdefault|push\.default|"
                     r"branch\..+\.(?:merge|remote|pushremote)|rebase\.updaterefs)$", re.IGNORECASE)
ON_CURRENT = ("commit", "merge", "cherry-pick", "revert", "am", "pull", "rebase")
LEAVES = {"merge": ("--abort", "--quit"), "rebase": ("abort", "quit", "show-current-patch", "edit-todo")}
REWRITERS = ("filter-branch", "filter-repo", "fast-import", "replay", "receive-pack", "http-fetch", "svn", "p4",
             "cvsimport", "archimport", "quiltimport")
PUSHES = ("push", "send-pack", "http-push")
STRICT = ("branch", "checkout", "switch", "worktree", "rebase")
LISTS = ("list", "show-current", "set-upstream-to", "unset-upstream", "edit-description", "contains", "no-contains",
         "merged", "no-merged", "points-at", "remotes", "all", "verbose", "format", "sort", "column")

# current: the branch checked out ("" detached, None unread); rebasing: what a rebase in progress moves; projects: the
# local project/ branches; bare, fetched: what a push or fetch with no refspec uses (None unread); rebase.updateRefs.
State = collections.namedtuple("State", "current rebasing projects bare fetched update_refs")


def is_project(name):
    """Say whether a ref word may name a project branch: by name, by a glob that matches one, or built at run time."""
    if name is None or BUILT.search(name):
        return True
    bare = HEADS.sub("", name.lstrip("+").lower())  # a ref file on a case-blind disk: Project/x is project/x
    if GLOB.search(name):
        return any(fnmatch.fnmatchcase(probe, pattern) for pattern in (name.lstrip("+").lower(), bare)
                   for probe in ("refs/heads/project/x", "project/x"))
    return bare.startswith("project/")


def refusal(what):
    """Return the one refusal for a move, as a list."""
    return [REFUSAL.format(what=what)]


def words(args, values=()):
    """Return the operands of a git command, skipping the value of each option named in values."""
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


def settings(options):
    """Return the settings git's -c or --config-env set on the command line that change where a branch goes."""
    found = []
    for at, token in enumerate(options):
        value = options[at + 1] if token in ("-c", "--config-env") and at + 1 < len(options) else None
        value = token.partition("=")[2] if token.startswith("--config-env=") else value
        value = token[2:] if token.startswith("-c") and len(token) > 2 else value
        key = (value or "").partition("=")[0]
        found += [key] if value is not None and SETTING.match(key) else []
    return found


def git_refusals(word, args, state, options=()):
    """Return the refusals for a git command that would move a project branch, else an empty list."""
    if word in ("fetch", "pull", "rebase", *PUSHES) and settings(options):
        return refusal(UNREAD.format(what=f"git -c {settings(options)[0]} {word}") + " from the repo's own config")
    if word in REWRITERS:
        return refusal(f"git {word} rewrites or writes branches from input the gate does not read")
    if word in STRICT and gate_gitargs.unreadable(word, args):
        return refusal(UNREAD.format(what=f"git {word} with the option {gate_gitargs.unreadable(word, args)[0]}"))
    moved = push_moves(args, state) if word in PUSHES else ref_moves(word, args, state)
    if not moved and word in ("fetch", "pull"):
        moved = fetch_moves(word, args, state)
    if not moved and word in ON_CURRENT:
        moved = current_moves(word, args, state)
    if not moved and word == "reset" and reset_moves(args):
        moved = on_branch(state.current)
    return refusal(f"git {word} {moved}") if moved else []


def on_branch(name):
    """Return the move's description when the branch is a project branch, or one the gate cannot read, else None."""
    if name is None:
        return UNREAD.format(what="on the branch checked out")
    return f"on {name}" if name and is_project(name) else None


def current_moves(word, args, state):
    """Return how a commit, merge, pick, revert, am, pull or rebase moves the branch it lands on, else None."""
    if word == "merge" and set(args) & set(LEAVES["merge"]):
        return None
    if word == "pull" and state.update_refs:
        return "with rebase.updateRefs on, which moves every branch that points into what a rebase rewrites"
    if word != "rebase":
        return on_branch(state.current)
    found = gate_gitargs.read("rebase", args)
    names = {name for name, _ in found.options}
    if names & set(LEAVES["rebase"]):
        return None
    if "update-refs" in names or state.update_refs and "no-update-refs" not in names:
        return "--update-refs (rebase.updateRefs), which moves every branch that points into what it rebases"
    if names & {"continue", "skip"}:
        return on_branch(state.rebasing or "")
    named = found.operands[:1] if "root" in names else found.operands[1:2]
    return on_branch(named[0] if named else state.current)


def reset_moves(args):
    """Say whether a git reset moves HEAD's branch: a commit named before any --, other than HEAD; -p moves none."""
    before = args[:args.index("--")] if "--" in args else args
    if {"-p", "--patch"} & set(before):
        return False
    named = words(before, ("--pathspec-from-file",))
    return bool(named) and named[0] not in ("HEAD", "@")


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
        hits = [state.current if named == ["HEAD"] and "--no-deref" not in args else name for name in named]
    elif word == "symbolic-ref":
        named = words(args, ("-m",))
        hits = named[:1] if len(named) > 1 or {"-d", "--delete"} & set(args) else []
    if None in hits:
        return UNREAD.format(what="on the branch checked out")
    hit = next((name for name in hits if is_project(name)), None)
    return f"moves {hit}" if hit else None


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
    specs = gate_options.push_refspecs(args)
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
    if not specs and state.fetched is None:
        return UNREAD.format(what="with no refspec, to where the fetch settings write")
    hit = next((spec for spec in specs or state.fetched if spec.lstrip("+").partition(":")[2]
                and is_project(spec.lstrip("+").partition(":")[2])), None)
    return f"writes {hit}" if hit else None


def state_of(repo, run=subprocess.run):
    """Read a repo's State with git: what is checked out, its project branches and the push and fetch settings."""
    def git(*args):
        """Return (exit code, output) of a git command in the repo."""
        try:
            done = run(["git", "-C", repo, *args], capture_output=True, text=True, check=False, timeout=20)
        except (OSError, subprocess.SubprocessError):
            return 128, ""
        return done.returncode, done.stdout.strip()

    code, head = git("symbolic-ref", "--quiet", "HEAD")
    current = HEADS.sub("", head) if code == 0 else "" if git("rev-parse", "--verify", "--quiet", "HEAD")[0] == 0 \
        else None
    rebasing = None
    for folder in ("rebase-merge", "rebase-apply"):
        code, path = git("rev-parse", "--git-path", f"{folder}/head-name")
        try:
            with open(path if os.path.isabs(path) else os.path.join(repo, path), encoding="utf-8") as handle:
                rebasing = HEADS.sub("", handle.read().strip()) if code == 0 else rebasing
        except OSError:
            pass
    code, listed = git("for-each-ref", "--format=%(refname:short)", "refs/heads/project/")
    projects = tuple(listed.split()) if code == 0 else ("a branch the gate cannot list",)
    read = [git("config", *args) for args in (("--get-regexp", r"^remote\..*\.push$"), ("push.default",),
                                               ("--type=bool", "--get-regexp", r"^remote\..*\.mirror$"),
                                               ("--get-regexp", r"^remote\..*\.fetch$"),
                                               ("--type=bool", "rebase.updateRefs"),
                                               ("branch.{}.merge".format(current or "."),))]
    (pushes, mode, mirrors, fetches, updates, merge), bare = read, None
    if current is not None and all(code <= 1 for code, _ in read):  # git config exits 1 when nothing is set
        derived = {"nothing": "", "matching": ":", "upstream": merge[1], "tracking": merge[1]}.get(
            mode[1] or "simple", current) if current else ""
        bare = tuple(line.split(None, 1)[-1] for line in pushes[1].splitlines()) + tuple(
            "--mirror" for line in mirrors[1].splitlines() if line.split()[-1] == "true") + ((derived,) if derived
                                                                                              else ())
    fetched = tuple(line.split(None, 1)[-1] for line in fetches[1].splitlines()) if fetches[0] <= 1 else None
    return State(current, rebasing, projects, bare, fetched, updates[1] == "true" or updates[0] > 1)
