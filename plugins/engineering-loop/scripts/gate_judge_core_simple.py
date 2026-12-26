"""The rules for one simple command and for a git command in the loop gate judge."""
import gate_judge_lean
import gate_commands
import gate_gitargs
import gate_installs
import gate_launchers
import gate_names
import gate_options
import gate_outbound
import gate_named_targets
import gate_person_settings
import gate_program_writes
import gate_programtext
import gate_push
import gate_script_words
import gate_sed
import gate_trust
import gate_trust_develop
import gate_unread
import gate_wrappers
import person_step
import os
import re
import shlex
from gate_base import BRACES, EXPANSION, GITWORD, GIT_VALUE_FLAGS, NETWORK_WORDS, SCRIPT_DEPTH, SHELLS
from gate_gitconfig import bare_option, builtins
from gate_gitrepo import (
    dry_run_sandbox, git_attacks, item_branch_known, judges_config, known, script_of, stuck_refusal, stuck_repo,
)
from gate_judge_core_names import AGENT_HOOK_REFUSAL, EDITORS, HOOK_CALL_REFUSAL, LINK_REFUSAL, WRITERS
from gate_judge_core_texts import PREFLIGHT_REPO_REFUSAL
from gate_shell import git_folder, option_pairs, program_name, shell_arguments, subcommand


LOOKALIKE_REFUSAL = ("person step: {word} is not this plugin's own {script}. A person's step is sent to the person's "
                     "prompt only when it runs the plugin's own file (a look-alike of the same name is the agent's "
                     "code, which the prompt's text would vouch for); run it by the plugin's own scripts path.")


def stuck_read(rest, index):
    """Say whether the words are the one git command guardrails.md has a sub-agent run in a repo git cannot read:
    `git [-C <path>] rev-parse --git-dir`, which writes nothing and prints git's own reason on stderr."""
    pairs = option_pairs(rest[:index])
    return rest[index:] == ["rev-parse", "--git-dir"] and len(rest[:index]) == 2 * len(pairs) \
        and all(flag == "-C" for flag, _ in pairs) and all(token == "-C" for token in rest[:index][::2])


class JudgeCoreSimple:
    """The rules for one simple command and for a git command in the loop gate's judge."""

    def simple(self, tokens, folder, text, depth, hops, source, outer=False):
        """Return the findings for one simple command: whether its words reach the plugin root, then its rules.

        A program that runs another (outer: hidden()'s answer) is judged by what it runs, and by its own words
        where gate_launchers.own_words says they are its own.
        """
        program = program_name(tokens[0])
        git_word = subcommand(tokens[1:], GIT_VALUE_FLAGS)[1] if program == "git" else None
        words = gate_launchers.own_words(tokens, program_name, outer) if outer else tokens[1:]
        lines, refusals, reached = [], [], []
        if program == "busybox" and words and not outer:
            program, words = program_name(words[0]), words[1:]  # an applet: judged as the program it stands for
        if program == "find" and words:
            words, found = gate_launchers.split_exec(words)  # each -exec command is judged as a command of its own
            lines = [shlex.join(child) for child, _ in found]
            for _, start in found:  # {} the start
                reads = bool(start) and gate_trust.reads_only(program_name(start[0]), start[1:])
                if start and (not reads or self.renamed(start[0], True, source)):
                    sentence = gate_names.RENAMED if reads else gate_trust.PLUGIN_REFUSAL
                    reached.append(gate_trust.plugin_words(program_name(start[0]), start[1:], folder, source,
                                                           sentence=sentence))
        if program == "git":  # a setting or variable that names a command git runs: judged as that command
            lines, unread = gate_commands.command_values(tokens[1:], source)
            if judges_config(folder):  # an item session, or a known repo: a person's own repo is left alone
                refusals = [gate_commands.KEY_REFUSAL.format(key=key) for key in unread]
                refusals += self.hooks_path_refusals(git_word, tokens[1:], folder, source)
        inner = refusals + [finding for found in reached for finding in found]
        inner += [finding for line in lines if depth < SCRIPT_DEPTH
                  for finding in self.run(line, folder, depth + 1, hops)]
        listed = program == "for" and gate_sed.READ_LOOP.fullmatch(source)  # its files are only read
        awk = gate_programtext.kind(program) == "awk" and words is not None
        reader = words is not None and gate_trust.reads_only(program, words, git_word)
        given = reader and program == "git" and gate_names.git_given(git_word, tokens[1:], source)
        silent = words is None or listed or not self.feeds and (
            reader or awk and gate_programtext.awk_reads(words, source)) \
            and not (program == "sed" and gate_sed.unread_operand(words, source))
        named = gate_program_writes.named_words(words, source) if awk else words
        reach = [] if silent else gate_trust.plugin_words(program, named, folder, source)
        if not reach and words is not None:  # a word that names the plugin, left alone because the program reads it
            why = gate_names.GIVEN if given else gate_names.RENAMED \
                if self.renamed(tokens[0], reader, source) else None
            if why:
                reach = gate_trust.plugin_words(program, words, folder, source, every=True, sentence=why)
        if given:  # the program runs on the repo's files, named or not
            reach += self.given_tree(tokens[1:], folder)
        handed = []
        if awk and not silent:
            handed = gate_names.awk_handed(words, source)
            reach += gate_trust.plugin_words(program, handed, folder, source, sentence=gate_names.HANDED)
        if awk and not silent and any(gate_trust.PLUGIN_ROOT in word and gate_programtext.awk_sends(word)
                                      for word in words):  # a program that writes, with the plugin's path in it
            reach += gate_trust.plugin_refusal([gate_trust.PLUGIN_ROOT], folder, program)
        if words is not None and not (silent or reach) and depth < SCRIPT_DEPTH:  # its text writes as `>` would
            for target in gate_program_writes.write_targets(program, words, source, handed):
                reach += self.run(f": > {shlex.quote(target)}", folder, depth + 1, hops)
        reach += gate_named_targets.refusal(program_name(tokens[0]), tokens[1:], folder, self.start)
        return list(dict.fromkeys(reach + inner + self.simple_rules(tokens, folder, text, depth, hops, source)))

    def renamed(self, word, reader, source):
        """Say whether the program word may mean another thing here, in this command's line or the whole one."""
        lines = dict.fromkeys((source, self.source or source))
        return any(gate_names.another_meaning(word, reader, line) for line in lines)

    @staticmethod
    def given_tree(args, folder):
        """Return the refusal for a git command given a program, run in a repo inside the plugin or holding it."""
        target, resolved = git_folder(folder, args[:subcommand(args, GIT_VALUE_FLAGS)[0]])
        top = gate_trust.git_places(target)[2] if resolved else None
        if not top or not gate_trust.in_plugin(top, above=True):
            return []
        return gate_trust.plugin_refusal([top], folder, "git", gate_names.GIVEN)

    @staticmethod
    def hooks_path_refusals(word, args, folder, source):
        """Return the refusal for a git command that runs hooks with a core.hooksPath other than the repo's own."""
        if word is None or word in gate_commands.HOOK_FREE:
            return []
        own = gate_trust.git_places(folder)[1]
        own = os.path.realpath(os.path.join(own, "hooks")) if own else None
        return [f"git setting core.hooksPath={value} runs the scripts of a folder other than the repo's own hooks, as "
                f"the person; it is not set by an agent (git {word})." for value in gate_commands.hooks_values(
                    args, source) if value is None or value.strip() not in ("", os.devnull, "NUL")
                and os.path.realpath(os.path.join(folder, value)) != own]

    def simple_rules(self, tokens, folder, text, depth, hops, source):
        """Return the findings of the loop's rules for one simple command."""
        step = person_step.step_of(tokens)
        if step:
            word = person_step.script_word(tokens, person_step.STEPS)
            if not person_step.LIVE.search(word or "") and not person_step.own_script(word, step[0], folder):
                return [LOOKALIKE_REFUSAL.format(script=step[0], word=word or "-m")]
            self.steps.append((*step, folder))
        lean = gate_judge_lean.lookalike(tokens, folder, self.guarded) \
            or gate_judge_lean.interpreter_findings(source, folder, self.guarded)
        if lean:
            return lean
        preflight = person_step.script_call(tokens, ("preflight.py",))
        if preflight and "repo" in preflight[1] and gate_unread.item_session():
            return [PREFLIGHT_REPO_REFUSAL]
        gate_call = person_step.script_call(tokens, ("loop_gate.py",))
        if gate_call and "hook" in gate_call[1]:
            return [HOOK_CALL_REFUSAL]
        if person_step.script_call(tokens, ("run_log_hook.py",)):
            return [AGENT_HOOK_REFUSAL]
        link = person_step.script_call(tokens, ("loop_paths.py",))
        if link and "set" in link[1] and self.linked_project(link[1], folder):
            return [LINK_REFUSAL]
        program = program_name(tokens[0])
        leaked = gate_outbound.refusal(program, tokens[1:], folder, self.source or source)
        if leaked and self.guarded(folder):
            return leaked
        named = gate_installs.named_packages(program, tokens[1:], folder)
        added = gate_installs.refusal(named, folder) if named and self.guarded(folder) else []
        if added:
            return added
        program = "rm" if program in ("unlink", "rmdir") else program  # each removes what it names, as rm does
        if program.startswith("git-") and len(program) > 4:
            return self.git([program[4:], *tokens[1:]], folder, text, depth, hops, ())
        if program == "git":
            return self.git(tokens[1:], folder, text, depth, hops, ())
        if program == "gh":
            return self.gh(tokens[1:], folder, text, depth, hops)
        if program in ("sed", "gsed"):
            written, commands, unread = gate_sed.acts(tokens[1:])
            found = self.hook_files("redirect", written, folder) if written else []
            found += [finding for line in commands if depth < SCRIPT_DEPTH
                      for finding in self.run(line, folder, depth + 1, hops)]
            found += self.unreadable(folder, "a sed script runs what it reads") if unread else []
            if found:
                return list(dict.fromkeys(found))
        kind = gate_trust.language(program)
        if kind:
            found = self.inline_writes(source, folder)
            if program in EDITORS or kind == "ruby":
                args = gate_sed.literal_dollars(tokens[1:], source) if program == "sed" else tokens[1:]
                return list(dict.fromkeys(found + self.hook_files("ruby" if kind == "ruby" else program, args, folder)))
            if found or (kind == "python" and any(re.fullmatch(r"-[A-Za-z]*c.*", token) for token in tokens[1:])):
                return found
        if program in ("rm", "mv", "chmod", "chattr", "chown", "chgrp", "setfacl", *WRITERS, *EDITORS):
            args = gate_sed.literal_dollars(tokens[1:], source) if program == "sed" else tokens[1:]
            return self.hook_files(program, args, folder)
        swept = gate_person_settings.folder_refusal(program, tokens[1:], folder, self.start) \
            if program == "find" else []
        if swept:
            return swept
        if program in ("trap", "coproc") and any(GITWORD.search(token) for token in tokens[1:]):
            return self.unreadable(folder, f"{program} runs a command later")
        if gate_wrappers.runs_later(tokens, program_name):
            return self.unreadable(folder, f"{program} runs a script later, outside this hook")
        if BRACES.search(tokens[0]) and GITWORD.search(tokens[0]):
            return self.unreadable(folder, "a brace list builds the program")
        if EXPANSION.search(tokens[0]) and "\n" not in tokens[0]:
            args = [token for token in tokens[1:] if not token.startswith("-")]
            shaped = args[:1] == ["commit"] or args[:1] == ["pr"] and args[1:2] in (["create"], ["merge"])
            shaped = shaped or args[:1] == ["push"] and dry_run_sandbox(folder) is not None
            cut = (tokens[0].endswith("$") or tokens[0].startswith("`")) and GITWORD.search(source)
            if shaped or cut or GITWORD.search(tokens[0]) or GITWORD.search(text.strip().split("\n")[0]):
                return self.unreadable(folder, "the program is named by a variable or a substitution")
            return []
        script = script_of(tokens)
        if not script:
            return []
        args = gate_script_words.script_args(tokens, program, shell_arguments, SHELLS, source)
        return self.script(script, text, folder, depth, hops, source, args)

    def git(self, rest, folder, text, depth, hops, trail):
        """Return the findings for a git command: a dry run's containment, then the loop's rules."""
        index, word = subcommand(rest, GIT_VALUE_FLAGS)
        target, resolved = git_folder(folder, rest[:index])
        risky = any(flag == "--config-env" or flag == "-c" and gate_push.RISKY_KEY.match(setting.partition("=")[0])
                    for flag, setting in option_pairs(rest[:index]))
        hidden = [gate_push.UNREADABLE_OPTIONS] if not trail and (risky or word in gate_push.PUSHES
                                                                    or word not in builtins()) \
            and judges_config(target if resolved else folder) \
            and gate_push.options_unreadable(text, rest[:index], word) else []
        where = target if resolved else folder
        if stuck_repo(where) and "." not in (subcommand(rest, GIT_VALUE_FLAGS)[1] or ""):  # git-x.sh is no command
            return [] if stuck_read(rest, index) else [stuck_refusal(stuck_repo(where))]
        strange = gate_options.global_unknown(rest[:index])
        if strange and (known(where) or dry_run_sandbox(where) is not None):
            hidden.append(gate_options.GLOBAL_REFUSAL.format(flags=" ".join(strange)))
        transport = [setting.partition("=")[0] for flag, setting in option_pairs(rest[:index])
                     if flag == "-c" and gate_trust.TRANSPORT_KEY.match(setting.partition("=")[0])]
        if transport and word in NETWORK_WORDS and (judges_config(where) or dry_run_sandbox(where) is not None):
            hidden.append(gate_trust.TRANSPORT_REFUSAL.format(word=word, key=transport[0]))
        unread = gate_options.read(word, rest[index + 1:])[2] if word in NETWORK_WORDS else []
        if unread and (known(where) or dry_run_sandbox(where) is not None):
            hidden.append(gate_options.NETWORK_REFUSAL.format(flags=" ".join(unread)))
        hidden += gate_commands.setting_refusals(option_pairs(rest[:index])) \
            if judges_config(where, item_branch_known) else []
        hidden += bare_option(rest[:index]) if judges_config(where) else []
        unread = gate_gitargs.unreadable(word, rest[index + 1:])
        if unread and (known(where) or dry_run_sandbox(where) is not None):
            hidden.append(gate_gitargs.UNREAD_REFUSAL.format(word=word, flags=" ".join(unread)))
        hidden += gate_trust.plugin_tree(word, rest[index + 1:], target, folder) if resolved else []
        hidden += gate_trust_develop.new_repo(word, rest[:index], rest[index + 1:], folder)
        hidden += self.home_git(rest, index, folder, where, word)
        return (hidden + self.contain_git(rest, folder) + self.git_rules(rest, folder, text, depth, hops, trail)
                + git_attacks(word, rest[:index], rest[index + 1:], git_folder(folder, rest[:index])[0],
                              self.source or text))
