"""The item session git rules, the switch notes and the commands git runs in the loop gate judge."""
import gate_gitargs
import gate_push
import gate_session
import os
import re
import shlex
from gate_base import (
    ALIAS_DEPTH, CannotCheck, EXPANSION, HOOKS_REFUSAL, UNREADABLE, UNREAD_REF, WRITE_OUT, head_branch, loop_branch,
)
from gate_ghwords import flag_values, only_expansions
from gate_gitrefs import branch_switch, creates_from, rewritten_ref
from gate_gitrepo import amends, default_names, judges_config, known, moves_head, refusable
from gate_judge_core_names import AFTER_SWITCH, DEFAULT_REF, FILTERS
from gate_rules import rule_no_secret_files
from gate_shell import option_pairs, subcommand


class JudgeCoreItem:
    """The item session's git rules, the switch notes and the commands git runs, in the judge."""

    @staticmethod
    def item_rules(word, args, event, where, start=None):
        """Return what an item session may not do in any repo: switch onto the default branch, or commit on it (except
        in its own specs repo, which the skills commit on its default branch: gate_session).

        Off a known repo's loop branch a commit is not judged by the loop's rules, so its secret files are. difftool,
        mergetool and filter-branch run commands from options and settings the gate does not read, so none runs.
        """
        if gate_gitargs.item_refusal(word):
            return [gate_gitargs.item_refusal(word)]
        guarded = word in ("commit", "reset", "rebase") and (loop_branch(where) is not None
                                                             or gate_session.is_own_specs(where, start))
        if guarded and word == "commit" and amends(args):
            return ["git commit --amend in an item session replaces a commit in the specs repo or on a loop branch, "
                    "which could drop a locked test or a record the driver reads. Make a new commit instead."]
        if guarded and (word == "rebase" and event or word == "reset" and moves_head(args, where)):
            return [f"git {word} in an item session moves HEAD off the commits already made in the specs repo or on "
                    "a loop branch, which could drop a locked test or a record the driver reads. Make a new commit "
                    "instead; `git reset -- <path>` and `git restore --staged <path>` unstage a file."]
        if not event and word not in ("checkout", "switch", "branch", "update-ref", "push", "worktree"):
            return []
        words = args[:args.index("--")] if "--" in args and word == "checkout" else args
        moving = word != "branch" or gate_gitargs.given(word, args, "force", "move", "M", "copy", "C")
        if moving and any(EXPANSION.search(token) or UNREAD_REF.search(token) for token in words):
            return [f"{UNREADABLE} (in an item session git {word} names a ref the gate cannot read).{WRITE_OUT}"]
        if word == "push":
            return []
        found, defaults = [], default_names(where)
        made = gate_gitargs.values(word, args, "b", "B") + gate_gitargs.operands(word, args)[1:2] \
            if word == "worktree" else []
        found += [f"default-merge: an item session does not make a worktree on the default branch ({name}): only a "
                  "person commits there." for name in made if DEFAULT_REF.sub("", name) in defaults][:1]
        rewritten = rewritten_ref(word, args, where) if word in ("branch", "update-ref") and not known(where) else None
        found += [f"default-merge: git {word} moves {rewritten}: in an item session the default branch moves only by "
                  "a person's merge."] if rewritten else []
        moved = branch_switch(word, args, where) if word in ("checkout", "switch") else None
        named = [DEFAULT_REF.sub("", value) for value in gate_gitargs.operands(word, args)[:1]] if moved == "" else []
        if moved is not None and (DEFAULT_REF.sub("", moved) in defaults or set(named) & defaults):
            found.append(f"default-merge: an item session does not switch or check out onto the default branch "
                         f"({moved or named[0]}): only a person commits there. Stay on the item's loop branch.")
        current = head_branch(where)
        if event and current in defaults and not gate_session.is_own_specs(where, start):
            found.append(f"default-merge: an item session does not commit on the default branch {current}. Only a "
                         "person commits there.")
        if event and not refusable(where):
            try:
                found += rule_no_secret_files(where)
            except CannotCheck as error:
                found.append(f"the gate could not check this commit: {error}")
        return found

    def after_switch(self, word, args, where, folder):
        """Return the refusal for a commit, merge or the like after a switch to a default-named branch in one command.

        Notes a switch, or a worktree add, for the push that may follow.
        """
        key, found = os.path.realpath(where), []
        held = self.switched.get(key)
        if word in AFTER_SWITCH and held and re.sub(r"^(?:refs/heads/|refs/remotes/)?(?:origin/)?", "", held) in (
                default_names(where)):
            found.append(f"default-merge: git {word} runs after a switch to the default branch {held} in the same "
                         "command. Only a person commits or merges into it.")
        if word == "worktree" and args[:1] == ["add"]:
            self.worktree = (where, os.path.realpath(folder))
        elif branch_switch(word, args, where) is not None:
            self.switched[key] = branch_switch(word, args, where)
            self.started.discard(key)
            if creates_from(word, args):
                self.started.add(key)
        return found

    def git_runs(self, options, word, args, where, depth, hops):
        """Return the findings for the commands a git command runs: bisect run, submodule foreach, difftool -x, -c."""
        commands = []
        for flag, setting in option_pairs(options):
            key, _, value = setting.partition("=")
            plain = value.lower() in ("", "true", "false", "0", "1")
            if flag == "-c" and (key.lower() == "core.fsmonitor" and not plain or value.lstrip().startswith("!")):
                commands.append(value.lstrip().lstrip("!"))
        if word == "bisect" and args[:1] == ["run"] and len(args) > 1:
            commands.append(" ".join(shlex.quote(token) if not EXPANSION.search(token) else token
                                     for token in args[1:]))
        if word == "submodule":
            at, kind = subcommand(args, ())
            if kind == "foreach":
                rest = [token for token in args[at + 1:] if token not in ("--recursive", "-q", "--quiet")]
                commands.append(" ".join(rest))
        if word in ("difftool", "mergetool"):  # mergetool has no -x; read as difftool's, so none slips past
            commands += gate_gitargs.values("difftool", args, "extcmd")
        if word == "rebase":
            commands += gate_gitargs.values(word, args, "exec")
        if word == "filter-branch":
            commands += [value for name in FILTERS for value in flag_values(args, "\0", name)]
        found = gate_push.program_settings(setting for flag, setting in option_pairs(options) if flag == "-c")
        found += [gate_push.CONFIG_ENV] if any(flag == "--config-env" for flag, _ in option_pairs(options)) else []
        for command in commands:
            if only_expansions(command):
                found += self.unreadable(where, f"git {word} runs a command built at run time")
            elif hops >= ALIAS_DEPTH:
                found += self.unreadable(where, f"git {word} runs commands nested too deep")
            else:
                found += self.run(command, where, depth, hops + 1)
        hooks_path = any(flag == "-c" and value.partition("=")[0].lower() == "core.hookspath"
                         for flag, value in option_pairs(options))
        if hooks_path and word not in ("commit", "push", "merge", "am") and judges_config(where, refusable):
            found.append(HOOKS_REFUSAL + ".")
        return found
