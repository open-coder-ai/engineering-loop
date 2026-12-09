"""The core of the loop gate's judge of one shell command text."""
import glob
import gate_commands
import gate_folders
import gate_gitargs
import gate_layout2
import gate_lines
import gate_options
import gate_push
import gate_records
import gate_session
import gate_step_env
import gate_trust
import gate_unread
import gate_wrappers
import loop_paths
import os
import person_step
import re
import shlex
from gate_base import (
    ALIAS_DEPTH, BRACES, BUILT, CARRIED, COMMAND_ENV, CannotCheck, ENV_SET, EXPANSION, GITWORD, GIT_VALUE_FLAGS,
    HOOKS_REFUSAL, NETWORK_WORDS, POSITIONAL, REDIRECTED, SCRIPT, SCRIPT_DEPTH, STDIN_CONFIG, STDIN_GIT, STDIN_PUSH,
    STEP_ENV, UNPARSED, UNREADABLE, UNREAD_REF, WRAPPED, XARGS_SHELL, head_branch, loop_branch,
)
from gate_ghwords import allowed_ansi, flag_values, only_expansions
from gate_shell import (
    ansi_quotes, drive_path, git_folder, inner_command, option_pairs, program_name, programs, subcommand, words,
)
from gate_gitconfig import backstop, bare_option, builtins
from gate_gitrepo import (
    amends, default_names, dry_run_sandbox, feeds_writer, git_attacks, item_branch_known, judges, judges_config,
    known, moves_head, refusable, script_of, stuck_refusal, stuck_repo,
)
from gate_gitrefs import branch_switch, creates_from, current_branch_pushes, rewritten_ref
from gate_rules import check, rule_no_secret_files


DEFAULT_REF = re.compile(r"^(?:refs/)?(?:heads/|remotes/[^/]+/)?(?:origin/)?")  # a ref name as git expands it


HOOK_CALL_REFUSAL = ("loop_gate.py hook is run by the app before a tool call, with the call as its input: a command "
                     "that runs it could record a call that was never made (hook-seen.json). To judge a command, "
                     "use loop_gate.py check.")


LINK_REFUSAL = ("loop settings: loop_paths.py set changes which specs folder, or which folder name in it, this repo's "
                "project is read from, and this repo has a project (its project/approval.json or status.json in the "
                "specs folder, or the driver's record in the loop's home). While a repo has a project its link is "
                "not changed by an agent's command: a person runs loop_paths.py set.")


WRAPPER_REFUSAL = ("a wrapper word the gate cannot read ({word} after {wrapper}): not an option, duration, mask or "
                   "priority it knows, so the command after it is not read. Write the wrapper's words out plainly, "
                   "or none.")


HIDDEN_PUSH = ("{program} runs a git push through a word the gate cannot read (a substitution or a variable): run "
               "the git push itself, written out.")


REF_WRITERS = ("push", "send-pack", "http-push", "fetch", "pull", "branch", "checkout", "switch", "symbolic-ref",
               "update-ref", "worktree", "config", "tag")


AFTER_SWITCH = ("merge", "commit", "cherry-pick", "pull", "rebase", "am")


FILTERS = ("env-filter", "tree-filter", "index-filter", "parent-filter", "msg-filter", "commit-filter",
           "tag-name-filter")


WRITERS = ("cp", "ln", "install", "tee", "truncate", "touch", "mkdir", "mkfifo", "mknod")


EDITORS = ("sed", "perl", "ruby", "dd", "rsync")


READ_BY_WORDS = ("rm", "unlink", "rmdir", "mv", "chmod", "chattr", "chown", "chgrp", "setfacl", *WRITERS,
                 *EDITORS)  # judged by their own words (hook_files)


STDIN_GIT_REFUSAL = ("git run by xargs with its subcommand taken from stdin or from a -I placeholder, or with none "
                     "written out, could be git config, which the gate cannot read: write the subcommand out.")


STDIN_CONFIG_REFUSAL = ("git config run by xargs or parallel takes its key and value from stdin, where the gate cannot "
                        "read them (core.bare is one a loop repo's agent does not set): write the command out.")


ENV_REFUSAL = ("a git command with a VAR=value assignment before it (GIT_SSH_COMMAND, GIT_DIR, HOME, GIT_CONFIG_* and "
               "the like can run a program or move the repo); only GIT_TERMINAL_PROMPT is let through.")


PREFLIGHT_REPO_REFUSAL = ("preflight.py repo runs the commands a preflight.md names with no approval: it is for "
                          "intake, in the person's own session, never in an item session.")


class JudgeCore:
    """The core of the loop gate's judge of one shell command text."""

    def __init__(self):
        """Keep what gh already said about each pull request, the aliases a command defines, and a lost folder."""
        self.heads = {}
        self.git_aliases, self.gh_aliases = {}, {}
        self.lost = False
        self.start = None
        self.roots, self.swept = {}, {}
        self.switched, self.worktree, self.started = {}, None, set()
        self.addressed = False
        self.source, self.unseen_files, self.feeds = None, [], False
        self.shadowed = False  # the outer command shadows a name: no substitution in a script it runs is read
        self.modes = {}  # whether a folder's repo has a project (project_mode)
        self.project = {}  # the project branch rule's State of each folder, read once (gate_project_wire)
        self.steps = []  # (script, words, folder) of each person's step the command runs (person_step)
        self.session = None  # the checkout of a layout-2 feature session ("" when this is none), read once
        self.visited = set()  # every folder the line's commands run in (the start, each cd's folder)

    def run(self, command, cwd, depth=0, hops=0):
        """Return the findings for every simple command in a command text."""
        found = []
        command = current_branch_pushes(gate_lines.joined(command))
        first = self.source is None
        self.start = self.start or cwd
        if first:
            found += gate_step_env.clearing(command)
        if first and backstop(command):
            found.append(backstop(command))
        if self.source is None and any(mark in command for mark in ("$(", "`", "<(", ">(")):
            self.shadowed = gate_unread.shadowed(command)
        self.source = self.source or command
        self.feeds = self.feeds or feeds_writer(command)
        moves = []
        listing = programs(command, cwd, moves=moves)
        if first:
            self.visited = {cwd, *(folder for _, folder, _ in [*listing, *moves])}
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
                found += [f"{UNREADABLE} (xargs runs a shell or eval on input the gate does not read)."] if judges(
                    folder) else []
            elif tokens[0] == SCRIPT:
                found += self.script_text(tokens[1], folder)
            elif tokens[0] == POSITIONAL:
                found += [gate_unread.POSITIONAL_REFUSAL.format(shell=tokens[1])] if judges(folder) else []
            elif tokens[0] == ENV_SET:
                found.append(ENV_REFUSAL)
            elif tokens[0] == STEP_ENV:
                found.append(gate_step_env.REFUSAL.format(script=tokens[1], name=tokens[2]))
            elif tokens[0] == COMMAND_ENV:
                found += [gate_commands.env_refusal(tokens[1], tokens[2])] \
                    if judges_config(folder, item_branch_known) else []
            elif tokens[0] == WRAPPED:
                word = tokens[2] if len(tokens) > 2 else ""
                found += [WRAPPER_REFUSAL.format(word=word, wrapper=tokens[1])] if self.watched(tokens, folder) else []
            else:
                hidden = gate_wrappers.hidden(tokens, program_name, command)
                found += self.hidden_run(tokens, folder, text, depth, hops, command) if hidden else []
                found += self.ledger_git(tokens, folder)
                found += self.quoting(tokens, folder, text) + self.simple(tokens, folder, text, depth, hops, command,
                                                                          outer=bool(hidden))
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
                hidden = None if tokens[0].startswith("<") else gate_wrappers.hidden(tokens, program_name, command)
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

    LEDGER_GIT = ("checkout", "restore", "apply", "checkout-index")  # git forms that write a named file back
    WHOLE_TREE = ("-f", "--force", "-a", "--all", "--pathspec-from-file")  # a form with no pathspec that covers all

    @staticmethod
    def near_specs(path, known_specs, above=True):
        """Say whether a resolved path is in a specs repo, or (above) a folder that holds one."""
        here = os.path.normcase(path).rstrip(os.sep) + os.sep
        tops = [os.path.normcase(top).rstrip(os.sep) + os.sep for top in known_specs]
        return any(here.startswith(top) or above and top.startswith(here) for top in tops)

    def covers_ledger(self, path, known_specs):
        """Say whether a resolved path is the retro ledger, or a folder that holds one (searched to a bounded size)."""
        if gate_records.ledger_file(path, known_specs):
            return True
        if not os.path.isdir(path) or not self.near_specs(path, known_specs):
            return False
        seen = 0
        for folder, names, files in os.walk(path):
            names[:] = [name for name in names if name.casefold() != ".git"]
            seen += len(files) + len(names)
            if seen > 5000:
                return False  # past the bound nothing is claimed: the append-only check holds
            if any(gate_records.ledger_file(os.path.join(folder, name), known_specs) for name in files):
                return True
        return False

    def ledger_git(self, tokens, folder):
        """Return the refusal for a git checkout, restore, apply or checkout-index, or a patch, that reverts or
        replaces the retro ledger in a specs repo: one that names it, one whose pathspec (a folder, `.`, a glob) covers
        it, and one that names no pathspec but acts on the whole tree (`checkout -f`, `-a`, `--pathspec-from-file`)
        inside a specs repo. The same commands on files elsewhere, and a reset, stash or clean, are not read here:
        the append-only check retro_counts.py makes when it reads the ledger holds for those."""
        name, word = program_name(tokens[0]), ""
        if name == "git":
            index, word = subcommand(tokens[1:], GIT_VALUE_FLAGS)
            if word not in self.LEDGER_GIT:
                return []
            where, rest = git_folder(folder, tokens[1:][:index])[0], tokens[1:][index + 1:]
        elif name == "patch":
            where, rest = folder, tokens[1:]
        else:
            return []
        known_specs = gate_folders.known_specs()
        refusal = [f"retro ledger: git {word or name} here would revert or replace a retro ledger, which an agent "
                   "never edits; a person restores it."]
        after = rest[rest.index("--") + 1:] if "--" in rest else []
        given = bool(after) or word != "checkout" and any(not token.startswith("-") for token in rest)
        flagged = any(token.partition("=")[0] == "--pathspec-from-file" for token in rest) \
            or not given and any(token in self.WHOLE_TREE for token in rest)
        holds = any(self.near_specs(os.path.realpath(where), [top], above=False)
                    and self.covers_ledger(top, known_specs) for top in known_specs)
        if holds and (flagged or any(token.startswith(":") for token in rest)):
            return refusal  # a pathspec with magic (:(glob), :(top), :(icase), :!) is not read: fail closed
        words = [part for token in rest if not token.startswith("-") or "=" in token
                 for part in (token, token.partition("=")[2]) if part]
        for token in words:
            token = re.sub(r"^:(?:/|\(top\))", "", os.path.expanduser(token))
            for place in dict.fromkeys((where, folder)):
                full = os.path.join(place, token)
                hits = glob.glob(full, recursive=True) if gate_folders.GLOB.search(token) else []
                if any(self.covers_ledger(os.path.realpath(path), known_specs) for path in [full, *hits]):
                    return refusal
        return []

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

    def script_text(self, script, folder):
        """Return the refusal for a construct the gate does not read in a script a shell -c, an eval or a trap runs."""
        if not any(mark in script for mark in ("$(", "`", "<(", ">(")) or not judges(folder):
            return []
        return gate_unread.refusals(gate_unread.judged(script, folder, self.shadowed)[0])

    @staticmethod
    def watched(tokens, folder):
        """Say whether the loop judges the folder a command runs in or any folder its words name for it to run in."""
        places = [folder] + [os.path.join(folder, drive_path(os.path.expanduser(place)))
                             for place in gate_wrappers.named_folders(tokens) if not EXPANSION.search(place)]
        return any(known(place) or dry_run_sandbox(place) is not None for place in places)

    def hidden_run(self, tokens, folder, text, depth, hops, command):
        """Return the findings for what a program the gate does not read runs: a git command, a shell, or unread.

        A git command or a shell is judged wherever it runs, as if typed alone, so the folder its own git -C or cd
        names is the one judged; a word the gate cannot read is refused where the loop judges a folder it names.
        """
        kind, at = gate_wrappers.hidden(tokens, program_name, command)
        rest = tokens[at:]
        name = program_name(tokens[0])
        if name in gate_wrappers.FOLDER_PROGRAMS:
            moved = gate_wrappers.working_folder(name, tokens[1:at])
            if moved is None or moved and EXPANSION.search(moved):
                return [f"{UNREADABLE} ({name} runs the command in a folder the gate cannot tell)."] \
                    if self.guarded(folder) else []
            folder = os.path.join(folder, drive_path(os.path.expanduser(moved))) if moved else folder
        if kind == "wrapper":
            return self.run(shlex.join(rest), folder, depth + 1, hops) if depth < SCRIPT_DEPTH else self.unreadable(
                folder, "wrappers nest too deep")
        if kind == "git":
            return self.quoting(rest, folder, text) + self.simple(rest, folder, text, depth, hops, command)
        inner = inner_command(rest) if kind == "shell" else None
        shell = gate_unread.positional(rest, program_name) if inner is not None and judges(folder) else None
        if shell:
            return [gate_unread.POSITIONAL_REFUSAL.format(shell=shell)]
        if inner is not None and depth < SCRIPT_DEPTH:
            return self.script_text(inner, folder) + self.run(inner, folder, depth + 1, hops)
        if kind == "shell":
            return self.simple(rest, folder, text, depth, hops, command)
        return [HIDDEN_PUSH.format(program=program_name(tokens[0]))] if self.watched(tokens, folder) else []

    def quoting(self, tokens, folder, text):
        """Return the refusal for $'...' or $"..." in a git or gh command: the gate cannot read what the word says."""
        program = program_name(tokens[0])
        if program not in ("git", "gh") and not program.startswith("git-"):
            return []
        if not [spot for spot in ansi_quotes(text) if not allowed_ansi(text, spot)]:
            return []
        word = subcommand(tokens[1:], GIT_VALUE_FLAGS)[1] if program == "git" else program[4:]
        watched = self.guarded(folder) if program == "gh" else refusable(folder) or (
            known(folder) and word in REF_WRITERS)
        if watched or dry_run_sandbox(folder) is not None:
            return [f"{UNREADABLE} (ANSI-C $'...' and locale $\"...\" quoting is not read)."]
        return []

    def known_roots(self, folder):
        """Return the production repos the loop knows that a command here might name: this one, the session's, saved."""
        if folder not in self.roots:
            try:
                saved = [entry.get("root") for entry in loop_paths.load()["projects"].values()
                         if isinstance(entry, dict)]
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                saved = []
            found = []
            for place in (folder, self.start, os.environ.get("CLAUDE_PROJECT_DIR"), *saved):
                root = loop_paths.production_root(place) if place and os.path.isdir(place) else None
                if root and root not in found and known(root):
                    found.append(root)
            self.roots[folder] = found
        return self.roots[folder]

    def guarded(self, folder):
        """Say whether the loop knows this folder, or any production repo a command here might name."""
        return known(folder) or bool(self.known_roots(folder))

    def repo_home(self, slug, folder):
        """Return the known production repo that a gh repository name (OWNER/NAME or HOST/OWNER/NAME) is, else None."""
        wanted = re.sub(r"\.git$", "", slug.lower())
        for root in self.known_roots(folder):
            key = loop_paths.project_key(root)
            if key == wanted or key.endswith("/" + wanted):
                return root
        return None

    def lost_folder(self, folder, word):
        """Return the refusal for a commit, push or pull request after a cd the gate could not follow."""
        if self.lost:
            return self.unreadable(folder, f"{word} runs after a cd to a folder that a command substitution builds")
        return []

    def unreadable(self, folder, why):
        """Return the refusal for a command the gate cannot read, in a folder the loop judges or a dry run holds."""
        return [f"{UNREADABLE} ({why})."] if known(folder) or dry_run_sandbox(folder) is not None else []

    def verdict(self, event, folder, text, target=None, message_known=True, tree=True):
        """Return what the loop's rules say about an event in a folder; target is the pull request's base branch."""
        try:
            return check(folder, event, text, target=target, agent=True, message_known=message_known, tree=tree)
        except CannotCheck as error:
            return [f"the gate could not check this {event}: {error}"]

    def simple(self, tokens, folder, text, depth, hops, source, outer=False):
        """Return the findings for one simple command: whether its words reach the plugin root, then its rules.

        A program the gate does not read (outer) is judged by what it runs, not by its own words.
        """
        program = program_name(tokens[0])
        git_word = subcommand(tokens[1:], GIT_VALUE_FLAGS)[1] if program == "git" else None
        reach = [] if outer or not self.feeds and gate_trust.reads_only(program, tokens[1:], git_word) else \
            gate_trust.plugin_words(program, tokens[1:], folder)
        return list(dict.fromkeys(reach + self.simple_rules(tokens, folder, text, depth, hops, source)))

    def simple_rules(self, tokens, folder, text, depth, hops, source):
        """Return the findings of the loop's rules for one simple command."""
        step = person_step.step_of(tokens)
        if step:
            self.steps.append((*step, folder))
        preflight = person_step.script_call(tokens, ("preflight.py",))
        if preflight and "repo" in preflight[1] and gate_unread.item_session():
            return [PREFLIGHT_REPO_REFUSAL]
        gate_call = person_step.script_call(tokens, ("loop_gate.py",))
        if gate_call and "hook" in gate_call[1]:
            return [HOOK_CALL_REFUSAL]
        link = person_step.script_call(tokens, ("loop_paths.py",))
        if link and "set" in link[1] and self.linked_project(link[1], folder):
            return [LINK_REFUSAL]
        program = program_name(tokens[0])
        program = "rm" if program in ("unlink", "rmdir") else program  # each removes what it names, as rm does
        if program.startswith("git-") and len(program) > 4:
            return self.git([program[4:], *tokens[1:]], folder, text, depth, hops, ())
        if program == "git":
            return self.git(tokens[1:], folder, text, depth, hops, ())
        if program == "gh":
            return self.gh(tokens[1:], folder, text, depth, hops)
        kind = gate_trust.language(program)
        if kind:
            found = self.inline_writes(source, folder)
            if program in EDITORS or kind == "ruby":
                return list(dict.fromkeys(found + self.hook_files("ruby" if kind == "ruby" else program,
                                                                  tokens[1:], folder)))
            if found or (kind == "python" and any(re.fullmatch(r"-[A-Za-z]*c.*", token) for token in tokens[1:])):
                return found
        if program in ("rm", "mv", "chmod", "chattr", "chown", "chgrp", "setfacl", *WRITERS, *EDITORS):
            return self.hook_files(program, tokens[1:], folder)
        if program in ("trap", "coproc") and any(GITWORD.search(token) for token in tokens[1:]):
            return self.unreadable(folder, f"{program} runs a command later")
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
        return self.script(script, text, folder, depth, hops, source) if script else []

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
            return [stuck_refusal(stuck_repo(where))]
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
        hidden += self.home_git(rest, index, folder, where, word)
        return (hidden + self.contain_git(rest, folder) + self.git_rules(rest, folder, text, depth, hops, trail)
                + git_attacks(word, rest[:index], rest[index + 1:], git_folder(folder, rest[:index])[0]))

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
            return [f"{UNREADABLE} (in an item session git {word} names a ref the gate cannot read)."]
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
