"""The scripts, wrappers and quoting in the loop gate judge."""
import gate_trust_positional
import gate_unread
import gate_wrappers
import os
import shlex
from gate_base import EXPANSION, GIT_VALUE_FLAGS, SCRIPT_DEPTH, UNREADABLE, WRITE_OUT
from gate_ghwords import allowed_ansi
from gate_gitrepo import dry_run_sandbox, judges, known, refusable
from gate_judge_core_names import HIDDEN_PUSH, REF_WRITERS
from gate_shell import ansi_quotes, drive_path, inner_command, program_name, subcommand


class JudgeCoreHidden:
    """The scripts, wrappers and quoting the loop gate's judge reads in a command text."""

    def script_text(self, script, folder):
        """Return the refusal for a construct the gate does not read in a script a shell -c, an eval or a trap runs."""
        if not any(mark in script for mark in ("$(", "`", "<(", ">(")) or not judges(folder):
            return []
        return gate_unread.refusals(gate_unread.judged(script, folder, self.shadowed)[0])

    def positional(self, words, folder, depth, hops):
        """Return the findings for a shell -c script run with arguments: the script with them put where it uses them
        (gate_trust_positional), judged as any command where the loop judges, and for a write to the plugin anywhere;
        for a script that cannot be so read, its arguments against the writers it names."""
        script = gate_trust_positional.positional_script(words)
        if script is None or depth >= SCRIPT_DEPTH:  # not to be put in, or no depth left to judge it: the older reading
            return gate_trust_positional.positional_plugin(words, folder)
        found = self.run(script, folder, depth + 1, hops)
        return found if judges(folder) else gate_trust_positional.plugin_only(found)  # only the plugin rule is global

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
        kind, at = gate_wrappers.hidden(tokens, program_name, command, folder)
        rest = tokens[at:]
        name = program_name(tokens[0])
        if name in gate_wrappers.FOLDER_PROGRAMS:
            moved = gate_wrappers.working_folder(name, tokens[1:at])
            if moved is None or moved and EXPANSION.search(moved):
                self.unplaced = True  # it may run in a linked repo: judged as reaching one
                return [f"{UNREADABLE} ({name} runs the command in a folder the gate cannot tell).{WRITE_OUT}"] \
                    if self.guarded(folder) else []
            folder = os.path.join(folder, drive_path(os.path.expanduser(moved))) if moved else folder
        if kind == "wrapper":
            return self.run(shlex.join(rest), folder, depth + 1, hops) if depth < SCRIPT_DEPTH else self.unreadable(
                folder, "wrappers nest too deep")
        if kind == "git":
            return self.quoting(rest, folder, text) + self.simple(rest, folder, text, depth, hops, command)
        inner = inner_command(rest) if kind == "shell" else None
        shell = gate_unread.positional(rest, program_name) if inner is not None and judges(folder) else None
        reach = self.positional(rest, folder, depth, hops)
        if shell:
            return reach + [gate_unread.POSITIONAL_REFUSAL.format(shell=shell)]
        if inner is not None and depth < SCRIPT_DEPTH:
            return reach + self.script_text(inner, folder) + self.run(inner, folder, depth + 1, hops)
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
            return [f"{UNREADABLE} (ANSI-C $'...' and locale $\"...\" quoting is not read).{WRITE_OUT}"]
        return []
