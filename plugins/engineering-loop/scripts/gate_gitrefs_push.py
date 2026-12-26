"""Read the refs a git push sends and the settings that decide them, for the loop gate."""
import fnmatch
import gate_options
import re
from gate_base import CURRENT, LOOP_PREFIX, git
from gate_shell import option_pairs
from gate_gitrepo import default_names


HEADS = re.compile(r"^(?:refs/heads/|heads/)")  # git reads a partial ref heads/x as refs/heads/x


CURRENT_BRANCH = re.compile(rf"\$\(\s*{CURRENT}\s*\)|`\s*{CURRENT}\s*`")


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
    flags = push_flags(args)
    if {"delete", "all", "branches", "mirror"} & flags or "tags" in flags and not push_operands(args):
        return []  # --tags alone sends no branch; beside a refspec it only adds the tags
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


def fetched_onto(word, args, where):
    """Return the refusal for a git fetch or pull whose refspec writes the default branch, or a loop branch, here.

    Fetching a remote's own default branch onto it (origin main:main) only fast-forwards it and passes; from this
    repo itself (.), from another branch or with a leading + the default branch moves to what the agent chose.
    """
    found = []
    operands = gate_options.read(word, args)[1]
    for spec in operands[1:]:
        source, _, destination = spec.lstrip("+").partition(":")
        source, destination = (HEADS.sub("", name) for name in (source, destination))
        moved = destination in default_names(where) and (
            operands[0] == "." or spec.startswith("+") or source != destination)
        if destination and (moved or LOOP_PREFIX.match(destination)):
            found.append(f"git {word} {spec} writes the branch {destination} here: the default branch and a loop "
                         "branch move only by commits the gate judges, and a person merges into the default branch.")
    return found


SUBTREE_VALUES = ("--prefix", "--message", "--annotate", "--branch", "--onto")


def subtree_push(word, args):
    """Return the push a `git subtree push` ends in, as [repository, refspec]: it sends a history it makes of HEAD,
    which is no branch's own. None for every other command, and for one that names no branch."""
    if word != "subtree":
        return None
    operands, index = [], 0
    while index < len(args):
        token = args[index]
        index += 1
        if not token.startswith("-") or token == "-":
            operands.append(token)
        elif token in ("-P", "-m", "-b") or token.startswith("--") and len(token) > 2 and "=" not in token and any(
                name.startswith(token) for name in SUBTREE_VALUES):
            index += 1
    if operands[:1] != ["push"] or len(operands) != 3:
        return None
    return [operands[1], "HEAD^0:refs/heads/" + HEADS.sub("", operands[2].lstrip("+").rpartition(":")[2])]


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
