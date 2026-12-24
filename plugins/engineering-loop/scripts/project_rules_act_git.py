"""Judge the git and package commands of a command line, split as the loop gate splits it."""
import os

import gate_gitargs
import project_rules_act as act
import project_rules_act_commit as commit_rules
import project_rules_act_deps as deps
import project_rules_act_push as push_rules
from gate_base import GIT_VALUE_FLAGS
from gate_gitrefs_push import current_branch_pushes
from gate_shell import git_folder, option_pairs, program_name, programs, subcommand

MOVES_HEAD = ("rebase", "bisect", "symbolic-ref", "worktree")
MAKES_COMMIT = ("commit", "merge", "cherry-pick", "revert")


def split(command, cwd):
    """Return (program, words, folder, git verb, git options, arguments) of each simple command of the line."""
    found = []
    for tokens, folder, _ in programs(current_branch_pushes(command), cwd):
        name = program_name(tokens[0])
        if name != "git":
            found.append((name, tokens, folder, None, [], tokens[1:]))
            continue
        at, verb = subcommand(tokens[1:], GIT_VALUE_FLAGS)
        options = tokens[1:at + 1]
        folder, readable = git_folder(folder, options)
        if readable:
            found.append((name, tokens, folder, verb, options, tokens[at + 2:]))
    return found


def switched(verb, args, root):
    """Return the branch a checkout or switch leaves checked out, "" when it cannot be told, None when none moves."""
    if verb in MOVES_HEAD or (verb == "branch" and gate_gitargs.given(verb, args, "move", "M")):
        return ""
    if verb not in ("checkout", "switch"):
        return None
    for flag, value in zip(args, args[1:]):
        if flag in ("-b", "-B", "-c", "-C", "--create", "--force-create", "--orphan"):
            return value
    if "--" in args or "-p" in args or "--patch" in args:
        return None
    words = [word for word in args if not word.startswith("-") or word == "-"]
    if len(words) == 1 and words[0] != "-":
        if push_rules.git(root, "show-ref", "--verify", "--quiet", f"refs/heads/{words[0]}") is not None:
            return words[0]
        return None if os.path.exists(os.path.join(root, words[0])) else ""
    return ""


def hits(command, cwd, rules_of):
    """Return the hits of the whole line, in order, each rule and subject once."""
    parts = split(command, cwd)
    if any(verb in ("init", "clone") for _, _, _, verb, _, _ in parts):
        return []  # the folder a later command acts in does not exist yet
    found, branches, moved_by_gh, grown = {}, {}, False, set()
    for index, (name, tokens, folder, verb, options, args) in enumerate(parts):
        root = act.find_root(folder) if os.path.isdir(folder) else None
        moved_by_gh = moved_by_gh or (name == "gh" and "checkout" in tokens)
        if not root:
            continue
        rules = rules_of(root)
        new = []
        if name == "git":
            branch = switched(verb, args, root)
            if branch is not None:
                branches[root] = branch
            if verb == "push" and rules:
                current = "" if moved_by_gh else branches.get(root)
                settings = [word for flag, value in option_pairs(options) if flag == "-c" for word in ("-c", value)]
                new = push_rules.hits(root, args, settings, current, rules, root in grown)
            elif verb == "commit":
                new = commit_rules.hits(command, root, args, parts[index + 1:], rules)
            if verb in MAKES_COMMIT:
                grown.add(root)
        elif os.path.realpath(folder) == root:
            new = deps.commanded(name, args, root, rules)
        for one in new:
            found.setdefault(one["key"], one)
    return list(found.values())
