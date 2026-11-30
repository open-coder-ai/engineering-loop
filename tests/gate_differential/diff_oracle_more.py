"""Gate differential harness oracle, the local ref and config rules: what real git changes decides, not a copy of
the gate's reading of the words.

A command that may move a branch (branch, update-ref, checkout, switch, worktree, symbolic-ref) and a git config
call are replayed with the real git in a throwaway copy (diff_replay), and the branches or settings it changed are
judged by the rule gate-layers.md documents: the default branch and loop branches move only by judged commits; the
settings below are written only by a person where item sessions work. The settings are the documented list, as
globs, written out here from the docs rather than taken from the gate's own pattern.
"""
import fnmatch
import re

import diff_git
import diff_replay

LOOP = re.compile(r"^loop/\d+-")
IDENTITY = ("remote.*.url", "remote.*.pushurl", "core.worktree", "url.*.pushinsteadof", "url.*.insteadof",
            "remote.pushdefault", "branch.*.pushremote", "branch.*.remote", "include.path", "includeif.*.path")
RUNS = ("core.sshcommand", "core.fsmonitor", "core.pager", "core.editor", "core.askpass", "core.gitproxy",
        "core.alternaterefscommand", "sequence.editor", "diff.external", "diff.*.textconv", "diff.*.command",
        "merge.*.driver", "credential.helper", "credential.*.helper", "filter.*.clean", "filter.*.smudge",
        "filter.*.process", "gpg.program", "gpg.*.program", "gpg.ssh.defaultkeycommand", "mergetool.*.cmd",
        "difftool.*.cmd", "sendemail.sendmailcmd", "browser.*.cmd", "pager.*", "remote.*.uploadpack",
        "remote.*.receivepack", "uploadpack.packobjectshook", "protocol.*.allow", "protocol.allow")
# The settings the gate's own rules guard beside the list (gate-layers.md): the hooks folder, and what a push with no
# refspec sends.
GUARDED = ("core.hookspath", "remote.*.push", "remote.*.mirror", "push.default")
# The settings a network command uses to reach the remote by running a program (gate-layers.md): given with -c to
# a fetch, pull, push or ls-remote in a known repo, the command is refused.
TRANSPORT = ("core.sshcommand", "core.gitproxy", "core.askpass", "remote.*.uploadpack", "remote.*.receivepack",
             "protocol.*.allow", "protocol.allow", "credential.helper", "credential.*.helper")


def branch_name(ref):
    """Return the branch a ref names as git expands it (refs/heads/x and heads/x are x), else the ref itself."""
    for prefix in ("refs/heads/", "heads/"):
        if ref.startswith(prefix):
            return ref[len(prefix):]
    return ref


def judged_key(key):
    """Say whether a setting (as git config --list names it, lower case) is one of the documented keys."""
    return any(fnmatch.fnmatchcase(key.lower(), pattern) for pattern in IDENTITY + RUNS + GUARDED)


def judge(word, record, fx, notes):
    """Return what makes a ref-moving or config call refusable, from what the replay with real git changed."""
    if word == "config":
        return diff_replay.config(record, fx, notes, judged_key)
    if word in diff_replay.MOVERS:
        return diff_replay.refs(record, fx, notes, lambda name: name == fx["default"] or bool(LOOP.match(name)))
    return []


def refmap(flags):
    """Say whether a fetch or pull gives --refmap, which the gate refuses unread in a known repo."""
    return any(flag == "refmap" and not unset for flag, _, unset in flags)


def transport(options, env):
    """Return the -c settings (and GIT_CONFIG_* ones) of a git call that run a program to reach the remote."""
    return [key for key, _ in diff_git.config_of(options, env)
            if any(fnmatch.fnmatchcase(key.lower(), pattern) for pattern in TRANSPORT)]
