"""The run of one command text, and its file rules in the loop gate judge."""
import gate_commands
import gate_folders
import gate_layout2
import gate_lines
import gate_push
import gate_records
import gate_step_env
import gate_unread
import gate_wrappers
import loop_paths
import os
import re
import shlex
from gate_base import (
    BUILT, CARRIED, COMMAND_ENV, ENV_SET, GITWORD, GIT_VALUE_FLAGS, POSITIONAL, REDIRECTED, SCRIPT, SCRIPT_DEPTH,
    STDIN_CONFIG, STDIN_GIT, STDIN_PUSH, STEP_ENV, UNPARSED, UNREADABLE, WRAPPED, XARGS_SHELL,
)
from gate_gitconfig import backstop
from gate_gitrefs import current_branch_pushes
from gate_gitrepo import feeds_writer, item_branch_known, judges, judges_config, known
from gate_judge_core_names import READ_BY_WORDS, WRAPPER_REFUSAL
from gate_judge_core_texts import ENV_REFUSAL, STDIN_CONFIG_REFUSAL, STDIN_GIT_REFUSAL
from gate_shell import git_folder, inner_command, program_name, programs, subcommand, words

DEFINES = re.compile(r"(?<![\w$.-])[\w.-]+\s*\(\s*\)\s*[{(]|(?<![\w.-])function[ \t]+[\w.-]+")
BEFORE_EVAL = ("then", "do", "else", "if", "while", "until", "time", "command", "builtin", "!", "{")


def defines_by_eval(tokens, text):
    """Say whether a listed command is an eval whose own words define a function."""
    if tokens[0] != SCRIPT:
        return False
    program = next((word for word in words(text) if word not in BEFORE_EVAL), "")
    return program == "eval" and bool(DEFINES.search(tokens[1]))


class JudgeCoreRun:
    """The run of one command text, and its file rules, in the loop gate's judge."""

    def run(self, command, cwd, depth=0, hops=0):
        """Return the findings for every simple command in a command text."""
        found = []
        command = current_branch_pushes(gate_lines.joined(command))
        first = self.source is None
        self.start = self.start or cwd
        if first:
            gate_folders.look(cwd, command)
            found += gate_step_env.clearing(command)
        if first and backstop(command):
            found.append(backstop(command))
        if self.source is None and any(mark in command for mark in ("$(", "`", "<(", ">(")):
            self.shadowed = gate_unread.shadowed(command)
        self.source = self.source or command
        self.feeds = self.feeds or feeds_writer(command)
        moves = []
        listing = programs(command, cwd, moves=moves)
        if first and GITWORD.search(command) and any(defines_by_eval(*one[::2]) for one in listing) and judges(cwd):
            found.append(f"{UNREADABLE} (eval defines a function, so the words after it may not be what they read as).")
        if first:
            self.visited = {cwd, *(folder for _, folder, _ in [*listing, *moves])}
        self.seen.append((command, [tokens for tokens, _, _ in [*listing, *moves]]))
        self.places.update(dict.fromkeys(folder for _, folder, _ in [*listing, *moves]))
        reading = any(program_name(tokens[0]) == "read" for tokens, _, _ in listing)  # a loop that feeds on its input
        for tokens, folder, text in moves:  # the words of a cd, judged from the folder it runs in
            found += self.layout2_words(tokens, folder, text)
        for tokens, folder, text in listing:
            found += self.layout2_words(tokens, folder, text)
            if reading and tokens[0] not in (CARRIED, REDIRECTED) and not tokens[0].startswith("<") \
                    and program_name(tokens[0]) not in ("read", "while", "do", "done"):
                found += gate_layout2.carried_findings(tokens, folder, command, gate_folders.known_specs())
            if tokens[0] == CARRIED:
                found += gate_layout2.carried_findings(tokens[1:], folder, command, gate_folders.known_specs())
            elif tokens[0] in ("cd", "pushd"):
                self.lost = True
            elif tokens[0] == UNPARSED:
                found += self.unreadable(folder, "its quoting cannot be read") if GITWORD.search(tokens[1]) else []
            elif tokens[0] == BUILT:
                found += [f"{UNREADABLE} (eval, a trap or a shell -c runs a script built at run time)."] if judges(
                    folder) else []
            elif tokens[0] == REDIRECTED:
                found += self.hook_files("redirect", tokens[1:], folder)
            elif tokens[0] == STDIN_PUSH:
                found += [gate_push.STDIN] if known(folder) else []
            elif tokens[0] == STDIN_GIT:
                found += [STDIN_GIT_REFUSAL]
            elif tokens[0] == STDIN_CONFIG:
                found += [STDIN_CONFIG_REFUSAL]
            elif tokens[0] == XARGS_SHELL:
                found += [f"{UNREADABLE} (xargs runs a shell or eval on input the gate does not read)."
                          " Give xargs the program itself, with no sh -c: xargs grep, xargs wc, xargs head."] if judges(
                    folder) else []
            elif tokens[0] == SCRIPT:
                found += self.script_text(tokens[1], folder)
            elif tokens[0] == POSITIONAL:
                found += [gate_unread.POSITIONAL_REFUSAL.format(shell=tokens[1])] if judges(folder) else []
                found += self.positional(shlex.split(tokens[2]), folder, depth, hops)
            elif tokens[0] == ENV_SET:
                found.append(ENV_REFUSAL)
            elif tokens[0] == STEP_ENV:
                found.append(gate_step_env.refusal(tokens[1], tokens[2]))
            elif tokens[0] == COMMAND_ENV:
                found += [gate_commands.env_refusal(tokens[1], tokens[2])] \
                    if judges_config(folder, item_branch_known) else []
            elif tokens[0] == WRAPPED:
                word = tokens[2] if len(tokens) > 2 else ""
                found += [WRAPPER_REFUSAL.format(word=word, wrapper=tokens[1])] if self.watched(tokens, folder) else []
            else:
                hidden = gate_wrappers.hidden(tokens, program_name, command, folder)
                found += self.hidden_run(tokens, folder, text, depth, hops, command) if hidden else []
                found += self.quoting(tokens, folder, text) + self.simple(tokens, folder, text, depth, hops, command,
                                                                          outer=hidden)
        if not first:
            return found
        covered = {word for tokens, _, _ in [*moves, *listing] for word in tokens}  # judged where they are written
        found += gate_layout2.grant_words([], command, cwd, "a command", covered)  # a < file, a word no command holds
        found += gate_layout2.home_override(command)
        own = self.feature_session()
        found += gate_layout2.reach_findings([], command, cwd, own, "a command", covered) if own else []
        if gate_records.CODED_WORD.search(command):
            plain = gate_records.literal(command)
            found += self.literal_files(command, cwd) + (self.named_records(plain, cwd) if plain != command else [])
        return list(dict.fromkeys(found + self.named_records(command, cwd)))

    def literal_files(self, command, cwd, depth=0):
        """Return the file rules' refusals for a command line read with its $'...', $"..." and ${name:-word} words
        as the text they may name (gate_records.literal): what rm, mv, ln, a writer or a redirect names, and git in
        the loop's home, behind the wrappers and shells the gate reads."""
        found, command = [], gate_records.literal(command)
        for tokens, folder, text in programs(command, cwd):
            found += self.layout2_words(tokens, folder, text)  # the protected-path rules, with the defaults filled in
            if tokens[0] == REDIRECTED:
                found += self.hook_files("redirect", tokens[1:], folder)
            if tokens[0] == SCRIPT:  # the shell -c or eval itself, as the shell hands its text on
                tokens = words(text) or tokens
            hidden = None
            for _ in range(SCRIPT_DEPTH):
                marker = tokens[0].startswith("<")
                hidden = None if marker else gate_wrappers.hidden(tokens, program_name, command, folder)
                if not hidden or hidden[0] != "wrapper":
                    break
                tokens = tokens[hidden[1]:]
            program = program_name(tokens[0])
            program = "rm" if program in ("unlink", "rmdir") else program
            inner = None if tokens[0].startswith("<") else inner_command(
                tokens[hidden[1]:] if hidden and hidden[0] == "shell" else tokens)
            if inner is not None and depth < SCRIPT_DEPTH:  # with \$ as the $ a double-quoted script gives the shell
                for script in dict.fromkeys((inner, inner.replace("\\$", "$"))):
                    found += self.literal_files(script, folder, depth + 1)
            elif inner is not None:  # the walk is at its limit with a script left: the gate cannot read it
                found += self.unreadable(folder, "scripts nest too deep")
            elif program in READ_BY_WORDS:
                found += self.hook_files(program, tokens[1:], folder)
            elif program == "git":
                index, word = subcommand(tokens[1:], GIT_VALUE_FLAGS)
                target, resolved = git_folder(folder, tokens[1:][:index])
                found += self.home_git(tokens[1:], index, folder, target if resolved else folder, word)
        return found

    def named_records(self, command, cwd):
        """Return the refusal for a command line that names a protected file in any word and holds a remover or a
        writer anywhere (gate_records): the driver's records, the session markers and hook-seen.json in the loop's
        home, a project's approval.json and status.json, and the files git keeps its refs in where a project is.

        Each word is resolved from the folder the line starts in and from every folder a cd in it leads to.
        """
        words, built = gate_records.pieces(command)
        how = gate_records.changes(words, built)
        home = loop_paths.home()
        if not how or not any(gate_records.shaped(word, home) for word in gate_records.spread(words)):
            return []
        listed = programs(command, cwd)
        read = [token for tokens, _, _ in listed for token in tokens[1:]
                if tokens[0] == REDIRECTED or program_name(tokens[0]) in READ_BY_WORDS]
        spare = [word for word in gate_records.spread(gate_records.left(words, read))
                 if gate_records.shaped(word, home)]
        loose, own = gate_records.aim(command)
        if not loose:  # every remover and writer is given plain words: only those can be the file it gets
            spare = [word for word in spare if word in gate_records.spread(own)]
        removes = any(program_name(word) in gate_records.REMOVERS for word in words)
        found = []
        for folder in dict.fromkeys([cwd, *(folder for _, folder, _ in listed)]):
            for word in spare:
                for path in gate_folders.named(word, folder):
                    path = os.path.abspath(path)
                    ref = gate_records.ref_file(path, above=True)
                    if not gate_records.named(path, home) or ref and "/" not in ref[1]:
                        continue  # a glob's other matches, and the git folder itself, which a reader may name
                    real = os.path.realpath(path)
                    if removes and gate_records.record_folder(real, home) \
                            or self.specs_files([path], folder, "named", above=removes):
                        found.append(gate_records.NAMED_REFUSAL.format(name=word, how=how))
        return list(dict.fromkeys(found))
