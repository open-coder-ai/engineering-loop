"""Split a shell command line into words and commands for the loop gate."""
import os
import re
import shlex
import gate_commands
import gate_layout2
import gate_lines
import gate_step_env
import gate_unread
import gate_wrappers
from gate_base import (
    BUILT, CARRIED, COMMAND_ENV, ENV_SET, EXPANSION, POSITIONAL, REDIRECTED, SCRIPT, STDIN_CONFIG, STDIN_GIT,
    STDIN_PUSH, STEP_ENV, UNPARSED, XARGS_SHELL, GIT_VALUE_FLAGS, tick,
)
from gate_ghwords import gh_repo, only_expansions
from gate_readings import git_bash_word
from gate_shell_words import (  # noqa: F401
    ASSIGN, VARIABLE, PROGRAM_SUFFIX, WINDOWS_PATH_CHAR, program_name, windows_word, keep_backslashes, split_words,
    words, comment_at, uncommented, expand, shell_arguments, inner_command, subcommand, option_pairs, drive_path,
    git_folder, cd_target, own_names,
)
from gate_shell_split import (  # noqa: F401
    REDIRECT, HEREDOC, PROCESS_FILE, ansi_quotes, redirect_end, simple_commands, split_heredocs,
    heredoc_substitutions, without_heredocs, closing, substitutions, read_again,
)
from gate_shell_env import (  # noqa: F401
    WRAPPERS, CONFIG_ENV, GIT_ENV, XARGS_VALUES, PARALLEL_VALUES, FIND_RUNS, KEYWORDS, assigned, unwrapped, settled,
    carried, config_options, with_git_env, moved_to, stdin_push, PREVIOUS_FOLDER, CD_SEARCH, cd_search_path,
    cd_destinations, DECLARING,
)
from gate_shell_config import (  # noqa: F401
    placeholders, xargs_git_unreadable, GIT_CONFIG_VARIABLE, run_time_bindings, shell_words,
    words_after_a_built_subcommand, stdin_config,
)


PLAIN_ENV = gate_commands.PASSED_ENV


def programs(command, cwd, variables=None, moves=None):
    """Return (words, folder, text) for each simple command, following cd, pushd, subshells, shell -c and launchers.

    The files an output redirection writes come as a command of their own: REDIRECTED followed by the files.
    A cd whose folder a command substitution builds is returned too, with its words, so the caller can say it lost the
    folder. A command substitution inside a piece is read as a command of its own, in the folder the piece runs in.
    `moves`, when a list is given, gets (["cd", target], folder it runs in, text) of every cd and pushd (nested ones
    too), so their words are judged where they are written, not from the folder the line began in.
    """
    found, stack = [], []
    variables = {} if variables is None else variables
    tick()
    command = gate_lines.joined(command)
    for name in own_names(command):  # as a name the environment does not hold: what it is given is not known here
        variables.setdefault(name, f"${name}")

    def add(tokens, folder, text):
        """Record a command, or the commands it runs: a shell -c, an eval, a trap, xargs, parallel, find -exec."""
        if program_name(tokens[0]) == "trap" and tokens[1:2] and not tokens[1].startswith("-"):
            found.append(([SCRIPT, tokens[1]], folder, text))  # a trap's string is a script, run later
            if only_expansions(tokens[1]):
                found.append(([BUILT, tokens[1]], folder, text))
            found.extend(programs(tokens[1], folder, variables, moves))
        inner = inner_command(tokens)
        if inner:
            if gate_unread.positional(tokens, program_name):
                found.append(([POSITIONAL, program_name(tokens[0]), shlex.join(tokens)], folder, text))
            found.append(([SCRIPT, inner], folder, text))
            if only_expansions(inner):
                found.append(([BUILT, inner], folder, text))
            found.extend(programs(inner, folder, variables, moves))
        elif program_name(tokens[0]) == "parallel" and ":::" in tokens:
            for line in gate_wrappers.parallel_commands(tokens[1:], PARALLEL_VALUES):
                found.extend(programs(line, folder, variables, moves))
        elif carried(tokens):
            if program_name(tokens[0]) == "find":
                found.append((tokens, folder, text))  # its own words still name what -exec or -delete acts on
            for run in carried(tokens):
                run = settled(run, variables)
                if run and program_name(tokens[0]) in ("xargs", "parallel"):
                    found.append(([CARRIED, *run], folder, text))
                if run and program_name(tokens[0]) in ("xargs", "parallel") and stdin_push(run):
                    found.append(([STDIN_PUSH], folder, text))
                if run and program_name(tokens[0]) in ("xargs", "parallel") and stdin_config(run):
                    found.append(([STDIN_CONFIG], folder, text))
                if run and program_name(tokens[0]) == "xargs" and xargs_git_unreadable(tokens[1:], run):
                    found.append(([STDIN_GIT], folder, text))
                if run and program_name(tokens[0]) == "xargs" and gate_unread.runs_shell(run, program_name):
                    found.append(([XARGS_SHELL], folder, text))
                if run:
                    add(run, folder, text)
        else:
            found.append((tokens, folder, text))

    held_text = run_time_bindings(command)  # the here-string of a read is cut from a simple command's text
    states, seen = {cwd: None}, [cwd]  # folder -> the folder before it (OLDPWD) or None; every folder visited
    cdpath = cd_search_path(command, variables)

    def previous(old):
        """Return the folders OLDPWD may be: the one tracked, else every folder the line has been in and the
        environment's own OLDPWD."""
        listed = [os.environ["OLDPWD"]] if os.environ.get("OLDPWD") else []
        return [old] if old else list(dict.fromkeys([*seen, *listed]))

    def step(cwd, old, text, written):
        """Judge one simple command run in one folder; return the (folder, previous folder) pairs it leaves behind."""
        tick()
        if PREVIOUS_FOLDER.search(text) or any(PREVIOUS_FOLDER.search(name) for name in written):
            left = []  # ~-, $OLDPWD, ${OLDPWD} and ${OLDPWD:?}: the folder before (in a redirect's target too)
            for place in previous(old):
                left += step(cwd, old, PREVIOUS_FOLDER.sub(lambda _: place, text),
                             [PREVIOUS_FOLDER.sub(lambda _: place, name) for name in written])
            return left
        variables["PWD"] = cwd  # $PWD and ${PWD} are the command's own folder, never the hook process's
        if written:
            found.append(([REDIRECTED, *(git_bash_word(expand(name, variables, home=True)) for name in written)], cwd,
                          text))
        for inside in substitutions(text):
            found.extend(programs(read_again(inside), cwd, dict(variables), moves))
        try:
            raw = split_words(text)
        except ValueError:
            raw = text.split()
            found.append(([UNPARSED, text], cwd, text))
        if raw[:1] and raw[0] in DECLARING and any(GIT_CONFIG_VARIABLE.match(word) for word in raw[1:]):
            found.append(([ENV_SET], cwd, text))  # GIT_CONFIG_* set by export, declare, typeset, readonly or local
        setting = assigned(raw)
        if setting:
            found.extend([([COMMAND_ENV, name, value], cwd, text) for name, value in setting.items()
                          if gate_commands.env_refusal(name, value)])
            variables.update({name: value for name, value in setting.items() if not EXPANSION.search(value)})
            gate_step_env.noted(variables, setting)
            return [(cwd, old)]
        if program_name(raw[0] if raw else "") in ("read", "printf"):  # printf -v NAME 'lit', read NAME <<< lit
            variables.update({name: value for name, value in held_text.items() if re.search(rf"\b{name}\b", text)})
        env = {}
        held = variables  # a find with no action reads an empty name as unset: the gate reads branches in line order,
        if "find" in [program_name(word) for word in raw[:3]] and not set(gate_layout2.FIND_ACTS) & set(raw):
            held = {name: value for name, value in variables.items() if value != ""}  # so it may not be in force
        tokens = settled(raw, held, env)
        if tokens[:1] == ["unset"]:
            gate_step_env.noted(variables, unset=tokens[1:])
        stepped = gate_step_env.changed(raw, tokens, env, variables)
        if stepped:
            found.append(([STEP_ENV, *stepped], cwd, text))
        found.extend([([COMMAND_ENV, name, value], cwd, text) for name, value in env.items()
                      if gate_commands.env_refusal(name, value)])
        target = cd_target(tokens) if tokens[:1] in (["cd"], ["pushd"]) else None
        if tokens[:1] == ["popd"] or (tokens[:1] == ["pushd"] and target is None):
            return [(place, None) for place in seen]  # the directory stack is not tracked: any folder visited
        if target is None and tokens[:1] == ["cd"]:
            found.append((tokens, cwd, text))  # a bare cd goes to the home folder; it still counts as a cd
            return [(moved_to(cwd, "~"), cwd)]
        if target is not None:
            built = "$(" in target or "`" in target
            if built:
                found.append((tokens, cwd, text))
                return [(cwd, old)]
            if moves is not None:
                moves.append((["cd", target], cwd, text))
            if target == "-":
                return [(place, cwd) for place in previous(old)]
            return [(place, cwd) for place in cd_destinations(cwd, target, cdpath)]
        if tokens:
            if program_name(tokens[0]) == "git":
                moves_global = bool(env) and set(env) <= set(gate_layout2.GLOBAL_NAMES) and "--global" in tokens[1:] \
                    and "config" in tokens[1:]  # HOME= or GIT_CONFIG_GLOBAL= on `git config --global`: judged by file
                at, verb = subcommand(tokens[1:], GIT_VALUE_FLAGS)
                reads = verb is not None and gate_commands.only_reads(verb, tokens[at + 2:])
                if (not moves_global and any(not gate_commands.passed(name, value) and not (
                        reads and gate_commands.NO_REACH.get(name) == value) for name, value in env.items())) \
                        or any(name.startswith("GIT_") and not gate_commands.passed(name, value)
                               for name, value in variables.items()):
                    found.append(([ENV_SET], cwd, text))
                tokens = with_git_env(tokens, env, variables)
            elif program_name(tokens[0]) == "gh" and gh_repo(tokens) is None:
                named = env.get("GH_REPO") or variables.get("GH_REPO") or os.environ.get("GH_REPO")
                tokens = [tokens[0], "-R", named, *tokens[1:]] if named else tokens
            add(tokens, cwd, text)
        return [(cwd, old)]

    for depth, text, written in simple_commands(without_heredocs(command)):
        if depth == 1:
            stack.append(dict(states))
            continue
        if depth == -1:
            states = stack.pop() if stack else states
            continue
        moved = {}
        for here, before in list(states.items()):
            for place, last in step(here, before, text, written):
                moved[place] = last if moved.get(place, last) == last else None
                if place not in seen:
                    seen.append(place)
        states = moved
    return found
