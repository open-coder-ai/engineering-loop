"""The git rules of the loop gate's judge: the git command."""
import gate_lean_taken
import gate_address
import gate_commands
import gate_config
import gate_elsewhere
import gate_folders
import gate_layout2
import gate_options
import gate_has_project
import gate_trust
import gate_unread
import os
import re
import shlex
from gate_base import (
    ALIAS_DEPTH, BARE_REFUSAL, BRACES, EVAL_WORD, EXPANSION, GIT_VALUE_FLAGS, HOOKS_REFUSAL, loop_branch, LOOP_PREFIX,
    secret_refusal, UNREADABLE,
)
from gate_shell import git_folder, option_pairs, subcommand, words, words_after_a_built_subcommand
from gate_gitconfig import (
    bare_write, builtins, config_alias, config_key_problem, config_pairs, config_unread_word, could_name, ifs_touched,
    not_resolved, only_held_literals, plain_config_read, plain_text, resolved_word, resplit, sets_hooks_path,
    skips_hooks, standalone, unquoted_expansions, widens_config, writes_config,
)
from gate_gitrepo import (
    alias_of, commit_subject, index_only, item_branch_known, judges_config, known, refusable, remote_names, sweep,
)
from gate_gitrefs import (
    commit_event, fetched_onto, foreign_tree, reaches_default, reads_head, rewritten_ref, subtree_push,
)
from gate_judge_git_names import (
    CONFIG_ENV_REFUSAL, CONFIG_IFS_REFUSAL, CONFIG_SCOPE_ENV, CONFIG_UNREAD_REFUSAL, FETCH_CONFIG,
    FETCH_CONFIG_REFUSAL, forged_fetch, NOT_RESOLVED_REFUSAL, PUSH_CONFIG, PUSH_CONFIG_REFUSAL, SETTINGS_REFUSAL,
    SUBCOMMAND_REFUSAL,
)


STAND_IN_REV = "a revision written by a command substitution, which the gate cannot resolve"


class JudgeGitRules:
    """The git rules of the loop gate's judge: the git command."""

    def git_rules(self, rest, folder, text, depth, hops, trail):
        """Return the findings for a git command: its alias, its commit, a push, and a bypass of git hooks."""
        index, word = subcommand(rest, GIT_VALUE_FLAGS)
        options, args = rest[:index], rest[index + 1:]
        target, resolved = git_folder(folder, options)
        if word is None:
            return []
        expanded = unquoted_expansions(text)
        loose = [token for token in (*options, word) if re.search(r"\s", token)
                 and (token == word or re.match(r"--?[a-z][\w-]*\s", token) and not token.startswith(("-c", "-C")))
                 and not re.search(rf"(?<![=\w])([\"']){re.escape(token)}\1", text)]
        if loose:  # a variable of several words among git's options or in the subcommand place
            if ifs_touched(self.source or text):
                return [SUBCOMMAND_REFUSAL.format(word=loose[0].split()[0])]
            pieces = [part for token in (*options, word) for part in (token.split() if token in loose else [token])]
            return self.git(pieces + args, folder, text, depth, hops, trail)
        if expanded and ifs_touched(self.source or text) and not standalone(word, text):
            return [SUBCOMMAND_REFUSAL.format(word=word)]  # an expansion in the subcommand place, with IFS changed
        if (EXPANSION.search(word) or BRACES.search(word) or re.search(r"[?*\[]", word)) and not_resolved(
                word, self.source or text):
            return [NOT_RESOLVED_REFUSAL.format(word=word)]
        if EXPANSION.search(word) or BRACES.search(word):
            for rest_words in [*words_after_a_built_subcommand(self.source or text), args] if could_name(
                    word, "config", expanded) else ():  # a subcommand that may be config: judge the words as config's
                found_bare, filed_bare = bare_write(rest_words, expanded)
                if config_unread_word(rest_words, expanded, hypothetical=True) or found_bare and (
                        filed_bare or judges_config(target if resolved else folder)) or (
                        expanded and ifs_touched(self.source or text) and not plain_config_read(rest_words)):
                    return [SUBCOMMAND_REFUSAL.format(word=word)]
            return self.unreadable(target if resolved else folder, "git's subcommand is built at run time")
        sent = word if word in ("send-pack", "http-push") else None
        word = "push" if sent else word
        args = resplit(args, text) if word == "config" else args
        line = self.source or text
        if word == "config":
            key_problem = config_key_problem(line, judges_config(target if resolved else folder))
            if key_problem:
                return [key_problem]
        under_eval = bool(EVAL_WORD.search(plain_text(line)))  # a variable inside an eval is split, quoted or not
        if word == "config" and ifs_touched(line) and not plain_config_read(args, line) and (
                expanded or any(resolved_word(token, line, under_eval) for token in args)) \
                and not only_held_literals(line):
            return [CONFIG_IFS_REFUSAL]
        if word in ("config", "remote") and (word == "remote" or writes_config(args)):
            self.addressed = self.addressed or gate_address.sets_address(word, args, config_pairs(args))
        if word in ("config", "remote") and judges_config(target if resolved else folder, item_branch_known):
            found = gate_trust.config_refusal(args, target if resolved else folder) if word == "config" \
                else gate_trust.remote_refusal(args)
            if found:
                return found
        bare = []
        if word == "config":
            unread_word = config_unread_word(args, expanded)
            if unread_word:
                return [CONFIG_UNREAD_REFUSAL.format(word=unread_word)]
            keys = config_pairs(args)
            if writes_config(args) and keys and PUSH_CONFIG.match(keys[0]) \
                    and judges_config(target if resolved else folder):
                return [PUSH_CONFIG_REFUSAL]
            if writes_config(args) and keys and FETCH_CONFIG.match(keys[0]) \
                    and judges_config(target if resolved else folder):
                at = args.index(keys[0]) + 1 if keys[0] in args else len(args)
                if forged_fetch(keys[0], args[at] if at < len(args) else "x"):
                    bare.append(FETCH_CONFIG_REFUSAL)
            found_bare, filed_bare = bare_write(args, expanded)
            if found_bare and (judges_config(target if resolved else folder) or filed_bare):
                bare = [BARE_REFUSAL]  # added to what the other rules find, so the project rule still answers too
            set_here = {setting.partition("=")[2] for flag, setting in option_pairs(options)
                        if flag == "-c" and setting.startswith("engineeringloop.envset=")}
            for scope in gate_config.parse(args).scopes:  # GIT_CONFIG_GLOBAL=f git config --global core.bare true
                if found_bare and CONFIG_SCOPE_ENV.get(scope) in set_here:
                    return [CONFIG_ENV_REFUSAL.format(scope=f"--{scope}", name=CONFIG_SCOPE_ENV[scope])]
            defined = config_alias(args)
            if defined:
                self.git_aliases[defined[0]] = defined[1]
            if sets_hooks_path(args) and judges_config(target if resolved else folder, refusable):
                return [HOOKS_REFUSAL + "."]
            if widens_config(args) and judges_config(target if resolved else folder, refusable):
                return [SETTINGS_REFUSAL + "."]
            if judges_config(target if resolved else folder, item_branch_known):  # as the settings list
                parsed = gate_config.parse(args)
                if parsed.action in (None, "set") and len(parsed.names) >= 2 \
                        and not gate_trust.other_file(parsed, target if resolved else folder):
                    refused = gate_commands.key_refusal(parsed.names[0], parsed.names[1])
                    if refused:
                        return [refused]
        alias = alias_of(target, options, word, self.git_aliases) if resolved and word not in trail else None
        if alias is not None:
            if hops >= ALIAS_DEPTH:
                return self.unreadable(target, "git aliases nest too deep")
            if alias.startswith("!"):
                return self.run(" ".join([alias[1:], *(shlex.quote(token) for token in args)]), target, depth, hops + 1)
            return self.git(options + words(alias) + args, folder, text, depth, hops + 1, (*trail, word))
        found = list(bare)
        event = commit_event(word, args)
        where = target if resolved else folder
        if resolved and self.project_mode(where):
            wire = gate_has_project.load("gate_project_wire")
            found += wire.git_found(sent or word, args, options, where, self.project, self.switched,
                                                 builtins, lambda parsed: gate_trust.other_file(parsed, where))
        if resolved:
            self.line.git(word, args, where, folder, self.switched.get(os.path.realpath(where))
                          or self.moved.get(os.path.realpath(where)))
        if known(where):
            named = [token for token in args if not token.startswith("-")][:1]
            found += [gate_address.SENT.format(word=sent)] if sent and not set(named) <= remote_names(where) else []
            moved = rewritten_ref(word, args, where)
            if moved:
                found.append(f"git {word} rewrites {moved}: a loop branch and the default branch move only by "
                             "commits the gate judges. Only a person rewrites or deletes them.")
            if word in ("fetch", "pull") and any(name == "refmap" for name, _ in gate_options.read(word, args)[0]):
                found.append(f"git {word} --refmap names where fetched branches are written, which the gate does "
                             "not read. Fetch without it, or name each refspec.")
            foreign = foreign_tree(word, args, where) if loop_branch(where) is not None else None
            if foreign:
                shown = re.sub(r"^0{40}\b", STAND_IN_REV, foreign)
                found.append(f"git {word} takes the tree of {shown} onto a loop branch, which is neither HEAD nor "
                             "behind it: the gate judges only commits made on the branch itself.")
            found += fetched_onto(word, args, where) if word in ("fetch", "pull") else []
            if (word in ("fetch", "pull") or word == "remote" and args[:1] == ["update"]) and any(
                    forged_fetch(value.partition("=")[0], value.partition("=")[2] if flag == "-c" else None)
                    for flag, value in option_pairs(options) if flag in ("-c", "--config-env")):
                found.append(FETCH_CONFIG_REFUSAL)
            found += self.git_runs(options, word, args, where, depth, hops)
            found += self.after_switch(word, args, where, folder)
        elif word in ("checkout", "switch"):
            self.moved[os.path.realpath(where)] = gate_elsewhere.moved_to(word, args, where) or self.moved.get(
                os.path.realpath(where))
        if not known(where) and judges_config(where):  # an item session: what git -c runs is judged in every repo
            found += self.git_runs(options, word, args, where, depth, hops)
        if (event or word == "push") and (refusable(target if resolved else folder) or gate_unread.item_session()):
            hooks_path = any(flag == "-c" and value.partition("=")[0].lower() == "core.hookspath"
                             for flag, value in option_pairs(options))
            if word in ("commit", "push", "merge", "am") and skips_hooks(word, args) or hooks_path:
                found.append(f"git {word} skips git hooks (--no-verify, -n or core.hooksPath). Run it without.")
            found += self.lost_folder(folder, f"git {word}")
        if word == "push" and self.worktree and reads_head(args) and known(self.worktree[0]) and os.path.realpath(
                target if resolved else folder) != self.worktree[1]:
            found.append(f"{UNREADABLE} (a push of HEAD, or with no refspec, follows git worktree add and a cd in the "
                         "same command: the gate cannot tell which branch is sent. Push in its own command and name "
                         "the branch).")
        split = subtree_push(word, args)
        for place in gate_elsewhere.pushed_places(folder, target, options) if resolved and (
                split or word == "push") else ():
            if not split or LOOP_PREFIX.match(split[1].partition(":")[2]) or reaches_default(
                    split, None, place, options):  # a history split off for another branch is the person's own
                found += self.push_rules(split or args, place, options, text)
        if word == "push" and resolved:
            if self.worktree and not known(target) and known(self.worktree[0]):
                # the folder is the worktree this command adds: it does not exist yet, so judge the push as one of the
                # repo it was added to (a push of main from a worktree lands on the remote's main all the same)
                found += self.push_rules(args, self.worktree[0], options, text)
        if resolved:
            found += gate_layout2.specs_command_refusal(word, args, target, gate_folders.known_specs())
            found += self.records_inside(word, args, target)
        if resolved and (word in ("add", "commit", "rm", "mv", "stash", "reset")
                         or gate_layout2.is_specs_repo(target, gate_folders.known_specs())):
            found += self.specs_rules(word, args, target)
        if resolved:
            found += self.checkout_rules(word, args, target)
        if word == "add" and resolved and (refusable(target) or gate_unread.item_session()):
            self.swept[target] = sweep(args, target)
        if event and not resolved:
            return found + self.unreadable(folder, "git -C, --git-dir or --work-tree names a folder built at run time")
        if event and (refusable(target) or gate_unread.item_session()):
            found += secret_refusal(self.swept.get(target, []), "would be staged by the git add in this command")
        found += self.item_rules(word, args, event, where, self.start) if gate_unread.item_session() and resolved \
            else []
        if event and word == "commit":  # the subject is read from wherever this commit takes its message
            subject = commit_subject(args, self.source, target)
            return found + self.verdict("commit", target, subject or "", message_known=subject is not None,
                                        staged=index_only(args, self.source), only=gate_lean_taken.only_paths(args))
        return found + (self.verdict("commit", target, text) if event else [])
