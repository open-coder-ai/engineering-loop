"""The git rules of the loop gate's judge."""
import fnmatch
import gate_address
import gate_commands
import gate_config
import gate_folders
import gate_gitargs
import gate_layout2
import gate_options
import gate_project_wire
import gate_push
import gate_records
import gate_session
import gate_trust
import gate_unread
import loop_paths
import os
import person_step
import re
import shlex
from gate_base import (
    ALIAS_DEPTH, BARE_REFUSAL, BRACES, BRANCH, CannotCheck, DryRun, EVAL_WORD, EXPANSION, GIT_VALUE_FLAGS,
    HOOKS_REFUSAL, LOOP_PREFIX, SPECS_FILES, SPEC_STATE_FILES, STATE_FILES, STATE_REFUSAL, UNREADABLE, WRITE_VALUES,
    git, head_branch, loop_branch, secret_refusal,
)
from gate_shell import drive_path, git_folder, option_pairs, subcommand, words, words_after_a_built_subcommand
from gate_gitconfig import (
    bare_write, builtins, config_alias, config_key_problem, config_pairs, config_unread_word, could_name,
    ifs_touched, not_resolved, only_held_literals, plain_config_read, plain_text, removes_exec, resolved_word,
    resplit, sets_hooks_path, skips_hooks, standalone, unquoted_expansions, widens_config, writes_config,
)
from gate_gitrepo import (
    alias_of, commit_subject, default_names,
    directory_sources, dry_run_sandbox, hooks_folders, inside, item_branch_known,
    judges_config, known, local_remotes, nearest_folder, operands, pushed_to, refusable, remote_names, sweep, watching,
    written_paths,
)
from gate_gitrepo import MODE_WORD
from gate_gitrefs import (
    bare_specs, commit_event, defaults_of, fetched_onto, gitfile_dir, foreign_tree, named_specs, push_operands,
    pushed_refs, reaches_default, reads_head, rewritten_ref,
)
from gate_rules import check


PERMISSION_PROGRAMS = ("chmod", "chattr", "chown", "chgrp", "setfacl")  # change who may read or write a file
HOME_PERMISSION_REFUSAL = ("loop settings: {how} {word} can change, remove or make unreadable the loop's home or a "
                           "file in it: its records, the baseline of protected git settings, its lock and the "
                           "marker folder are not changed, removed or made immutable by a session.")
HOME_GIT_REFUSAL = ("loop settings: git {word} in the loop's home ({place}) is refused: the home holds the driver's "
                    "records and the person's links, it is not a repository, and a git command run in it or on a "
                    "path in it (init, clean, checkout, reset, stash) can remove them. A specs repo kept in the "
                    "home (its specs folder, or one loop_paths.py set saved) is a repository, and git there passes.")


LINK_TO_REFUSAL = ("loop settings: ln {name} makes a second name for {what}. The gate judges a path by the file it "
                   "names when the command is read, so a removal or a write through a link made in the same line "
                   "would not be seen: a link to the loop's home, a driver's record, a project's folder in the specs "
                   "repo or the files git keeps its refs in is refused.")


PUSH_CONFIG = re.compile(r"^(?:remote\..+\.(?:push|mirror)|push\.default)$", re.IGNORECASE)


FETCH_CONFIG = re.compile(r"^remote\.(.+)\.fetch$", re.IGNORECASE)


FETCH_CONFIG_REFUSAL = ("git config or git -c of remote.<name>.fetch to a refspec that is not the remote's own "
                        "branches into refs/remotes/<name>/: it could write the base of a run (origin/main) from "
                        "another ref, so only a person sets it.")


def forged_fetch(key, value):
    """Say whether remote.<name>.fetch set to value could write a remote-tracking ref from other than its own branch.

    The honest forms are refs/heads/*:refs/remotes/<name>/* and refs/heads/<b>:refs/remotes/<name>/<b>; a refspec that
    writes elsewhere than refs/remotes/ is no remote-tracking ref (other rules judge it). A value that is not text
    (None: set from the environment, or built at run time) cannot be read, so it counts."""
    found = FETCH_CONFIG.match(key)
    if not found:
        return False
    if value is None:
        return True
    source, colon, destination = value.lstrip("+").partition(":")
    wanted = f"refs/remotes/{found.group(1)}/"
    branch = destination[len(wanted):]
    if destination.startswith(wanted) and source == f"refs/heads/{branch}" and (branch == "*" or "*" not in branch):
        return False  # the remote's own branches, written as the key itself names the remote
    return bool(re.search(r"[$`\\]", value) or colon and destination.startswith(("refs/remotes/", "remotes/")))


PUSH_CONFIG_REFUSAL = ("git config of remote.<name>.push, remote.<name>.mirror or push.default: what a push with no "
                       "refspec sends may only be changed by a person.")


BOUNDARY_KEY = re.compile(r"^(?:url\..*|remote\..*|include\..*|includeif\..*|branch\..*\.(?:push)?remote"
                          r"|core\.sshcommand|credential\..*|http\..*proxy)$", re.IGNORECASE)


UNRESOLVED_REFUSAL = ("{word} is written by {how}, and the gate cannot tell where it points (a variable, a "
                      "substitution "
                      "or a built word); this line is in, or names, a specs repo, the loop's home or the grants "
                      "folder, so it is refused. Write the path out plainly.")


CONFIG_UNREAD_REFUSAL = ("git config: the word {word} of its options or key is built at run time (a variable, a "
                         "substitution, a glob or a brace), so the gate cannot tell which setting it writes, core.bare "
                         "among them. Write the option and the key out; a variable in the value is fine.")


CONFIG_ENV_REFUSAL = ("git config {scope} core.bare with {name} set in the same command writes a file the gate does "
                      "not read, and may set core.bare in a loop repo: only a person sets it.")


CONFIG_SCOPE_ENV = {"global": "GIT_CONFIG_GLOBAL", "system": "GIT_CONFIG_SYSTEM"}


CONFIG_IFS_REFUSAL = ("git config could not be read: the command line changes IFS and expands a word without quotes, "
                      "so bash may split that word anywhere (core.bare among the keys it can name). Quote the "
                      "expansion or leave IFS alone; a plain read is not refused.")


SUBCOMMAND_REFUSAL = ("git {word} could not be read: its subcommand is built at run time and IFS is changed, or its "
                      "words name core.bare, so it may be a config write the gate guards. Write the subcommand out.")


NOT_RESOLVED_REFUSAL = ("git {word} could not be read: its subcommand is built from a variable this command line "
                        "assigns (an operator, an array, $@ or a glob the gate does not resolve), so it may be config. "
                        "Write the subcommand out.")


SETTINGS_REFUSAL = ("git config --global, --system or an include path: the loop's git settings may only be changed "
                    "by a person")


MOVES_BRANCH = ("reset", "rebase", "merge", "cherry-pick", "revert", "commit", "am", "pull")


CLONE_VALUES = ("--branch", "--depth", "--origin", "--reference", "--separate-git-dir", "--config", "--template",
                "--jobs", "--upload-pack", "--filter", "--shallow-since", "--shallow-exclude", "--reference-if-able")


REF_WORDS = ("branch", "checkout", "switch", "symbolic-ref", "update-ref", "worktree", "push", "fetch", "pull",
             "replace", "fast-import")


ORIGIN_OK = (  # in a local-path origin: reads, objects and housekeeping that move no branch and no HEAD
    "log", "show", "diff", "diff-tree", "rev-parse", "rev-list", "cat-file", "ls-tree", "ls-files", "for-each-ref",
    "show-ref", "status", "describe", "merge-base", "name-rev", "blame", "grep", "shortlog", "count-objects", "fsck",
    "verify-pack", "ls-remote", "remote", "config", "gc", "pack-refs", "prune", "repack", "maintenance", "tag",
    "reflog", "cherry", "range-diff", "archive", "bundle", "format-patch", "commit-tree", "hash-object", "mktree",
    "write-tree", "var", "version", "help", "notes", "verify-commit", "verify-tag", "unpack-objects", "index-pack",
    "pack-objects", "prune-packed", "update-server-info", "check-ref-format", "mailinfo", "get-tar-commit-id",
)


class JudgeGit:
    """The git rules of the loop gate's judge."""

    def origin_refs(self, word, args, where):
        """Return the refusal for a git command that can move the default branch or HEAD of a repo that a remote of
        a session repo names by a local path (the bare repo of a dry-run sandbox): a fetch or set-head -a then moves
        the base the tests lock is read against. A command that names its refs is judged as rewritten_ref judges
        the session's repo, with that repo's default branch names; of the others only the reads, the object and
        housekeeping commands pass (ORIGIN_OK), so a reset, merge or rebase there is refused. Not read: a remote url
        that git rewrites, a git folder not named .git."""
        real = os.path.realpath(where)
        if not os.path.isdir(where) or not any(real == path or real.startswith(path + os.sep)
                                               for path in self.origins()):
            return []
        mine = next(top for path, top in self.origins().items() if real == path or real.startswith(path + os.sep))
        names = defaults_of(mine)
        if word in REF_WORDS:
            moved = rewritten_ref(word, args, where, names, guarded=True)
            if moved:
                return [f"git {word} rewrites {moved} in {where}, which a remote of {mine} points to: a fetch "
                        "then moves the base branch there, so it moves only by commits the gate judges. Only a "
                        "person rewrites or deletes it."]
            return [f"{line[:-1]} (in {where}, which a remote of {mine} points to)."
                    for line in fetched_onto(word, args, where, names)]
        if word in ORIGIN_OK:
            return []
        return [f"git {word} in {where}, which a remote of {mine} points to, can move its HEAD or its default branch: "
                "a fetch then moves the base the tests lock is read against. Only reads, objects and housekeeping "
                "(log, show, diff, rev-parse, gc, pack-refs, tag, ...) and commands the gate reads by their refs "
                "pass there."]

    def history_commands(self, word, args, options, where):
        """Return the refusal for a command that lets a push rewrite or delete history, or drops what a repo's reflogs
        and unreachable objects keep, in a session repo or a local-path origin: receive.deny* changes (also given
        with -c), reflog expire and delete, gc and prune with --prune=now or all."""
        if not self.protected(where):
            return []
        keys = [value.partition("=")[0].lower() for flag, value in option_pairs(options) if flag == "-c"]
        if word == "config" and writes_config(args):
            keys += [key.lower() for key in config_pairs(args)[:1]]
        denies = [key for key in keys if key.startswith("receive.deny")]
        now = any(token in ("--prune=now", "--prune=all", "--expire=now", "--expire=all") for token in args)
        if denies:
            return [f"{denies[0]} in {where}: it lets a push rewrite or delete history. Only a person changes it."]
        if word in ("gc", "prune") and now or word == "reflog" and args[:1] in (["expire"], ["delete"]):
            return [f"git {word} {' '.join(args[:2])} in {where} drops what the reflogs and unreachable objects keep. "
                    "Only a person does this."]
        return []

    def made_here(self, word, args, folder):
        """Note the folder a git clone of a session repo or of a local-path origin, or a git worktree add in a session
        repo, makes in this line: a later command in it is judged as the repo it stands for (git_rules)."""
        if word == "clone":
            named = operands(args, "bocju", CLONE_VALUES)
            source = os.path.realpath(os.path.join(folder, os.path.expanduser(named[0]))) if named else None
            top = self.origins().get(source) or (source if source in self.session_roots() else None)
            where = named[1] if len(named) > 1 else re.sub(r"\.git\Z", "", os.path.basename(named[0].rstrip("/"))) \
                if named else None
        elif word == "worktree" and args[:1] == ["add"]:
            made = gate_gitargs.operands(word, args)
            top = next((root for root in self.session_roots() if os.path.realpath(folder) == root
                        or os.path.realpath(folder).startswith(root + os.sep)), None)
            where = made[0] if made else None
        else:
            return
        if top and where:
            commitish = gate_gitargs.operands(word, args)[1:2] if word == "worktree" else []
            self.made[os.path.realpath(os.path.join(folder, os.path.expanduser(where)))] = (
                top, bool(commitish) and commitish[0] in defaults_of(top))  # whether it is on the default branch

    def git_rules(self, rest, folder, text, depth, hops, trail):
        """Return the findings for a git command, and, in a clone or worktree this line made, those of the repo it
        stands for (made_here)."""
        index, word = subcommand(rest, GIT_VALUE_FLAGS)
        options, args = rest[:index], rest[index + 1:]
        target, resolved = git_folder(folder, options)
        if word is None:
            return []
        self.made_here(word, args, target if resolved else folder)
        real = os.path.realpath(target if resolved else folder)
        stands, on_default = next((made for path, made in self.made.items()
                                   if real == path or real.startswith(path + os.sep)), (None, False))
        found = list(self.git_rules_here(rest, folder, text, depth, hops, trail))
        if stands and on_default and word in MOVES_BRANCH:
            found.append(f"git {word} in a worktree of {stands} made in this command on its default branch moves that "
                         "branch: it moves only by commits the gate judges. Only a person does that.")
        if stands and not self.standing:  # in a clone or worktree this line made: judged as the repo it stands for
            self.standing = True
            try:
                kept = [token for flag, value in option_pairs(options) if flag == "-c" for token in (flag, value)]
                found += self.git_rules_here(["-C", stands, *kept, word, *args], folder, text, depth, hops, trail)
            finally:
                self.standing = False
        return list(dict.fromkeys(found))

    def git_rules_here(self, rest, folder, text, depth, hops, trail):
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
            found += gate_project_wire.git_found(sent or word, args, options, where, self.project, self.switched,
                                                 builtins, lambda parsed: gate_trust.other_file(parsed, where))
        found += self.history_commands(word, args, options, where) if resolved else []
        named = gitfile_dir(where) if resolved else None  # a gitfile above: git runs on the folder it names
        for place in dict.fromkeys([where, named] if named else [where]):
            inside = self.inside_git(place) if resolved else None  # cd .git, or a folder in it: it is on the repo
            moved = rewritten_ref(word, args, inside, guarded=True) if inside else None
            found += [f"git {word} rewrites {moved} from inside the git folder of {inside}: a loop branch, the default "
                      "branch and the history the tests lock is read from move only by commits the gate judges."
                      ] if moved else []
            found += self.origin_refs(word, args, place) if place is named else []
        if known(where):
            named = [token for token in args if not token.startswith("-")][:1]
            found += [gate_address.SENT.format(word=sent)] if sent and not set(named) <= remote_names(where) else []
            moved = rewritten_ref(word, args, where, guarded=os.path.realpath(where) in self.session_roots())
            if moved:
                found.append(f"git {word} rewrites {moved}: a loop branch and the default branch move only by "
                             "commits the gate judges. Only a person rewrites or deletes them.")
            if word in ("fetch", "pull") and any(name == "refmap" for name, _ in gate_options.read(word, args)[0]):
                found.append(f"git {word} --refmap names where fetched branches are written, which the gate does "
                             "not read. Fetch without it, or name each refspec.")
            foreign = foreign_tree(word, args, where) if loop_branch(where) is not None else None
            if foreign:
                found.append(f"git {word} takes the tree of {foreign} onto a loop branch, which is neither HEAD nor "
                             "behind it: the gate judges only commits made on the branch itself.")
            found += fetched_onto(word, args, where) if word in ("fetch", "pull") else []
            if (word in ("fetch", "pull") or word == "remote" and args[:1] == ["update"]) and any(
                    forged_fetch(value.partition("=")[0], value.partition("=")[2] if flag == "-c" else None)
                    for flag, value in option_pairs(options) if flag in ("-c", "--config-env")):
                found.append(FETCH_CONFIG_REFUSAL)
            found += self.git_runs(options, word, args, where, depth, hops)
            found += self.after_switch(word, args, where, folder)
        elif judges_config(where):  # an item session: the commands git -c runs are judged in every repo
            found += self.git_runs(options, word, args, where, depth, hops)
        if resolved:
            found += self.origin_refs(word, args, where)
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
        if word == "push" and resolved:
            found += self.push_rules(args, target, options, text)
        if resolved:
            found += gate_layout2.specs_command_refusal(word, args, target, gate_folders.known_specs())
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
            return found + self.verdict("commit", target, subject or "", message_known=subject is not None)
        return found + (self.verdict("commit", target, text) if event else [])

    def linked_project(self, words, folder):
        """Say whether a loop_paths.py set would change the link of a repo that has a project: the repo the command
        runs in, or one a word of it names, looked at before the change, under every name its link is saved by."""
        if self.same_link(words, folder):
            return False
        places = [folder] + [os.path.join(folder, os.path.expanduser(value)) for word in words
                             for value in (word, word.partition("=")[2]) if value and not EXPANSION.search(value)]
        for place in dict.fromkeys(place for place in places if os.path.isdir(place)):
            root = loop_paths.production_root(place)
            if root and (self.project_mode(root) or gate_project_wire.linked(root)):
                return True
        return False

    @staticmethod
    def same_link(words, folder):
        """Say whether a loop_paths.py set leaves a repo's link as it is: the specs folder its words give is the one
        every source names now (the session's variable, the saved entry, the saved default), the folder name is the
        one the repo is read by, and no saved default changes. A word the gate cannot read, or a repo with no link
        yet, is not the same."""
        given, index = {}, 0
        while index < len(words):
            name, joined, value = words[index].partition("=")
            index += 1
            if name in ("--specs", "--name", "--repo") and not joined and index < len(words):
                value, index = words[index], index + 1
            if name in ("--init", "set") and not joined:
                continue
            if name not in ("--specs", "--name", "--repo") or name in given or not value or EXPANSION.search(value):
                return False  # --default, a word said twice, or one the gate does not read
            given[name] = value
        try:
            now = loop_paths.locate(os.path.join(folder, os.path.expanduser(given.get("--repo", "."))), owners=False)
            specs = os.path.realpath(os.path.join(folder, os.path.expanduser(given["--specs"])))
            saved = loop_paths.load()
            entry = saved["projects"].get(now["key"]) or loop_paths.saved_by_folder(saved, now["production"])
            named = [os.environ.get(loop_paths.ENV_SPECS), entry.get("specs"), saved.get("default")]
            named = [os.path.realpath(os.path.expanduser(str(value))) for value in named if value]
        except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError, AttributeError):
            return False
        return all(path == specs for path in named) and given.get("--name", now["project"]) == now["project"]

    def home_git(self, rest, index, folder, where, word):
        """Return the refusal for a git command run in the loop's home, or on a path in it: -C, --git-dir,
        --work-tree, the folder the command runs in, or any word of it."""
        home = loop_paths.home()
        values = [value for token in rest for value in (token, token.partition("=")[2])
                  if value and not value.startswith("-") and not EXPANSION.search(value) and "\0" not in value]
        places = [where, folder] + [os.path.join(folder, drive_path(os.path.expanduser(value))) for value in values]
        own = self.feature_session()  # a feature session's own work checkout is a repository in the home's work folder
        place = next((place for place in dict.fromkeys(places) if gate_records.inside(place, home)
                      and not gate_records.in_specs(place, home, gate_folders.known_specs())
                      and not (own and gate_layout2.inside(os.path.realpath(place), os.path.realpath(own)))), None)
        return [HOME_GIT_REFUSAL.format(word=word or "", place=place)] if place else []

    def link_targets(self, args, folder):
        """Return the refusal for an ln whose target is the loop's home or a folder of the driver's records, a
        protected record, a project's folder in a specs repo (or a folder above it in that repo), or a file or
        folder git keeps its refs in: a link made and used in one line is not there when the line is judged.

        A target is read from the folder the command runs in and from the folder the link goes in, as a symbolic
        link's own text is."""
        given = [made for token in operands(args, *WRITE_VALUES["ln"]) for made in gate_folders.braces(token)]
        aimed = any(token.startswith(("-t", "--target-directory")) for token in args)
        targets = given if aimed or len(given) < 2 else given[:-1]
        last = os.path.join(folder, os.path.expanduser(given[-1])) if given else folder
        beside = last if os.path.isdir(last) else os.path.dirname(last)
        bases = [folder] if aimed or len(given) < 2 else [folder, beside]
        home, found = loop_paths.home(), []
        for token in targets:
            if EXPANSION.search(token):
                continue
            for path in dict.fromkeys(os.path.abspath(match) for base in bases
                                      for match in gate_folders.named(os.path.expanduser(token), base)):
                real = os.path.realpath(path)
                what = "the loop's home or a folder of the driver's records" \
                    if gate_records.record_folder(real, home) else "a project's folder in the specs repo" \
                    if gate_records.project_folder(real, gate_folders.known_specs()) else "a file the loop protects" \
                    if self.specs_files([path], folder, "a link to it", above=True) else None
                found += [LINK_TO_REFUSAL.format(name=token, what=what)] if what else []
        return list(dict.fromkeys(found))

    def home_permissions(self, program, args, folder):
        """Return the refusal for a permission change (chmod, chattr, chown, chgrp, setfacl) on the loop's home, a file
        directly in it, or the folders of its records (the marker folder, project-run): they are not made unreadable or
        immutable by a session, as they are not removed or moved. A work checkout kept below the home is not one.
        With -R the folders above the home count too."""
        home, found = os.path.realpath(loop_paths.home()), []
        recursive = any(token in ("-R", "-r", "--recursive") or re.fullmatch(r"-[A-Za-z]*[Rr][A-Za-z]*", token)
                        for token in args)
        for token in args:
            if token[:1] == "-" or program == "chmod" and MODE_WORD.fullmatch(token):
                continue
            for made in gate_folders.braces(os.path.expanduser(token)):
                if "ENGINEERING_LOOP_HOME" in made:
                    found.append(HOME_PERMISSION_REFUSAL.format(word=token, how=program))
                    continue
                if EXPANSION.search(made):
                    continue
                for match in dict.fromkeys([made, *gate_folders.named(made, folder)[1:]]):
                    path = os.path.realpath(os.path.join(folder, match))
                    # the home, a file directly in it, and the folders of its records; not a work checkout kept below it
                    records = [os.path.join(home, name) for name in (gate_records.SEEN_DIR, "project-run")]
                    held = path == home or os.path.dirname(path) == home and not os.path.isdir(path) \
                        or any(path == folder_ or path.startswith(folder_ + os.sep) for folder_ in records)
                    if held or recursive and home.startswith(path.rstrip(os.sep) + os.sep):
                        found.append(HOME_PERMISSION_REFUSAL.format(word=token, how=program))
        return list(dict.fromkeys(found))

    def home_globs(self, program, args, folder):
        """Return the refusal for a glob that can name a record of the loop's home by its name, whether or not the file
        is there now: the lock of the baseline exists only while it is written, so the disk cannot say what a glob
        matches; the pattern is matched against the names the home keeps."""
        home, found = os.path.realpath(loop_paths.home()), []
        names = (gate_records.BASELINE, gate_records.BASELINE + ".lock", gate_records.SEEN, gate_records.SEEN + ".lock",
                 gate_records.SEEN_DIR)
        tokens = [token for token in args if token[:1] != "-"] if program in PERMISSION_PROGRAMS \
            else written_paths(program, args)  # written_paths knows the writers, not every permission program
        for token in tokens:
            for made in gate_folders.braces(os.path.expanduser(token)):
                base = os.path.basename(made.rstrip("/"))
                if not gate_folders.GLOB.search(base) or EXPANSION.search(made):
                    continue
                if os.path.realpath(os.path.join(folder, os.path.dirname(made))) == home \
                        and any(fnmatch.fnmatchcase(name, base) for name in names):
                    found.append(HOME_PERMISSION_REFUSAL.format(word=token, how=program))
        return found

    def hook_files(self, program, args, folder):
        """Return the refusals for a command that writes, removes or changes a protected file: the permission programs
        on the loop's home (home_permissions), a glob that can name a record of it (home_globs), and what
        hook_files_written finds for the others."""
        own = self.home_globs(program, args, folder)
        own += self.home_permissions(program, args, folder) if program in PERMISSION_PROGRAMS else []
        if program in PERMISSION_PROGRAMS and program != "chmod":
            return own
        return list(dict.fromkeys(own + self.hook_files_written(program, args, folder)))

    def hook_files_written(self, program, args, folder):
        """Return the refusal for a change to a file in the hooks folder of a repo the loop judges.

        Removing, moving or chmod -x, a copy, link, install, tee, truncate, dd of=, rsync or an in-place sed or perl
        onto it, a directory copy into the git folder that brings its own hooks folder, or a redirection into it. A
        run's engineering-loop.md and .production-key in the specs repo are not written either, nor the project's
        status.json, status.md, approval.json and tests-lock.json, a spec folder's item.json, tests-lock.json and
        .run/run-log.jsonl.
        """
        if program == "chmod" and not removes_exec(args):
            return []
        paths = [os.path.expanduser(made) for token in written_paths(program, args)
                 for made in gate_folders.braces(token)]  # as bash expands a brace word, before the paths are judged
        unresolved = [token for token in paths if EXPANSION.search(token) and not token.startswith("/dev/")]
        paths = [token for token in paths if not EXPANSION.search(token) and not token.startswith("/dev/")]
        paths += [match for token in paths if gate_folders.GLOB.search(token)
                  for match in gate_folders.named(token, folder)[1:]]  # what a glob among them names on disk now
        how = "a redirect" if program == "redirect" else program
        pending = [UNRESOLVED_REFUSAL.format(word=token, how=how) for token in unresolved[:1]
                   if program != "chmod" and self.protected_line(folder)]
        found = pending + self.specs_files(paths, folder, how) \
            + gate_trust.protected(paths, folder, how, known, hooks_folders) if program != "chmod" else []
        found += self.copied_refs(program, args, folder, paths) if program in ("cp", "rsync", "install") else []
        found += self.gitfile_writes(program, args, folder, paths)
        if program in ("cp", "mv", "ln", "install", "rsync", "rm"):
            found = list(dict.fromkeys(found + self.words_reach(program, args, folder)))
        found += self.link_targets(args, folder) if program == "ln" else []
        if program in ("rm", "mv"):
            found += [STATE_REFUSAL.format(name=token, how=how).replace("specs repo: ", "driver record: ", 1)
                      for token in paths
                      if gate_records.holds_records(os.path.realpath(os.path.join(folder, token)), loop_paths.home())]
        in_git = ".git" in os.path.realpath(folder).split(os.sep)
        near = [nearest_folder(folder, token) for token in paths if in_git or re.search(r"hooks|\.git", token)]
        repos = {folder, *near}
        copied = directory_sources(program, args, folder)
        for repo in sorted(repos):
            if not refusable(repo):
                continue
            for hooks in hooks_folders(repo):
                for token in paths:
                    path = os.path.realpath(os.path.join(folder, token))
                    below = path == hooks or path.startswith(hooks + os.sep)
                    above = program in ("rm", "mv", "chmod") and hooks.startswith(path.rstrip(os.sep) + os.sep)
                    into = path == os.path.dirname(hooks) and any(
                        os.path.basename(source) == os.path.basename(hooks)
                        or os.path.isdir(os.path.join(source, os.path.basename(hooks))) for source in copied)
                    if below or above or into:
                        return found + [HOOKS_REFUSAL + f" ({program} {token})."]
        return found

    def contain_git(self, rest, folder):
        """Return what a dry run refuses in a git command: a push or remote that leaves the machine, a lifted mark."""
        index, word = subcommand(rest, GIT_VALUE_FLAGS)
        options, args = rest[:index], rest[index + 1:]
        keys = [value.partition("=")[0] for flag, value in option_pairs(options) if flag in ("-c", "--config-env")]
        keys = [key for key in keys if BOUNDARY_KEY.match(key)]
        word = "push" if word in ("send-pack", "http-push") else word
        if word not in ("push", "remote", "config") and not keys:
            return []
        target, resolved = git_folder(folder, options)
        sandbox = dry_run_sandbox(target if resolved else folder)
        if sandbox is None:
            return []
        if not resolved:
            return [DryRun(f"git {word}: -C, --git-dir or --work-tree names a folder built at run time.")]
        found = [f"git -c {key}: a dry run's remotes, includes and network settings are not set by a command."
                 for key in keys]
        if word == "push":
            for address in pushed_to(target, args, options):
                if not inside(sandbox, address):
                    found.append(f"git push to {address}: a dry run pushes only to the sandbox's own origin.")
        elif word == "remote":
            action = subcommand(args, ())[1]
            if action in ("add", "set-url", "rename"):
                found.append(f"git remote {action}: a dry run keeps its one remote, the sandbox's own origin.")
        else:
            parsed = gate_config.parse(args)
            key = gate_config.key(parsed)
            if key and (re.match(r"^engineeringloop\b", key, re.IGNORECASE) or BOUNDARY_KEY.match(key)) \
                    and parsed.action not in ("get", "list"):
                found.append(f"git config {key}: a dry run's mark, remotes and network settings are not changed.")
            if gate_config.writes(parsed) and {"global", "system"} & set(parsed.scopes):
                found.append("git config --global or --system: a dry run does not write the person's own settings.")
            if parsed.action in ("remove-section", "rename-section", "edit"):
                found.append(f"git config {parsed.action}: a dry run's mark and its remote are not changed.")
        return [DryRun(item) for item in found]

    def push_rules(self, args, where, options=(), text=""):
        """Return the findings for a push: a loop branch judged where sent; any branch refused onto the default.

        In an item session a push from a repo the loop does not know is still refused if it forces, mirrors or deletes.
        """
        if not known(where):
            if not gate_unread.item_session():
                return []
            current = head_branch(where) or None
            configured = [] if named_specs(args) else bare_specs(args, options, where, current)
            onto = [target for _, target in pushed_refs(args, current, configured) if target in default_names(where)
                    and not gate_session.is_own_specs(where, self.start)]
            return gate_push.refusal(args, configured) + [
                f"default-merge: git push sends onto the default branch {onto[0]}: in an item session only a "
                "person's merge moves it, in any repo."] if onto else gate_push.refusal(args, configured)
        current = head_branch(where) or None
        found = []
        switched = self.switched.get(os.path.realpath(where))
        if switched is not None:
            current = switched or None
            follows = os.path.realpath(where) in self.started and reads_head(args) and not named_specs(args)
            if (not switched and reads_head(args)) or follows:
                return [f"{UNREADABLE} (a push of HEAD, or with no refspec, follows a git checkout or switch in the "
                        "same command that names no branch, or makes one from a start point and names no refspec: the "
                        "gate cannot tell which branch is sent. Push in its own command and name the branch)."]
        if any(flag == "--config-env" and PUSH_CONFIG.match(value.partition("=")[0]) for flag, value in
               option_pairs(options)):
            found.append(f"{UNREADABLE} (git --config-env sets a push setting from the environment).")
        if not named_specs(args) and any(flag == "-c" and value.startswith("engineeringloop.envset=")
                                           for flag, value in option_pairs(options)):
            found.append(f"{UNREADABLE} (a push with no refspec runs where the command sets the config files git "
                         "reads: GIT_CONFIG_GLOBAL, GIT_CONFIG_SYSTEM, HOME, XDG_CONFIG_HOME or GIT_DIR).")
        if any(re.search(r"\$\(|`", spec) or spec.endswith("$") for spec in push_operands(args)):
            found.append(f"{UNREADABLE} (a push names a refspec that a command substitution builds).")
        moved = reaches_default(args, current, where, options)
        if moved:
            found.append(f"default-merge: this git push moves the default branch ({moved}). Only a person pushes or "
                         "merges into it.")
        configured = [] if named_specs(args) else bare_specs(args, options, where, current)
        found += [gate_address.SET_EARLIER] if self.addressed else []
        found += gate_address.moved(git, where, gate_options.repositories("push", args), option_pairs(options), current)
        found += gate_push.refusal(args, configured)
        if gate_push.unreadable(args, text):
            found.append(gate_push.UNREADABLE)
        for source, destination in pushed_refs(args, current, configured):
            if source and LOOP_PREFIX.match(destination) and source != destination:
                found.append(f"git push sends {source} onto {destination}: a loop branch is pushed only from its own "
                             "branch, so the gate judges what is sent.")
                continue
            if source and destination in default_names(where) and not BRANCH.match(source):
                found.append(f"default-merge: git push sends {source} onto the default branch {destination}. Only a "
                             "person pushes or merges into it.")
                continue
            if not source or not BRANCH.match(source):
                continue
            if destination in default_names(where):
                found.append(f"git push sends {source} onto the default branch {destination}. A loop branch reaches "
                             "the default branch only through a pull request that is merged.")
                continue
            commit = (git(where, "rev-parse", "--verify", "--quiet", f"refs/heads/{source}^{{commit}}",
                          check=False) or "").strip()
            try:
                judged = check(where, "push", head=commit, branch=source) if commit else []
            except CannotCheck as error:
                judged = [f"the gate could not check this push: {error}"]
            found += [f"{source}: {item}" for item in judged]
        return found

    def protected_ids(self, where):
        """Return the (device, inode) of each existing state file of the runs at where, to catch a hard link."""
        found = set()
        runs = list(self.specs_runs(where, any_branch=True))
        try:
            root = loop_paths.production_root(self.start or where)
            if root and known(root):
                runs += self.specs_runs(loop_paths.locate(root, owners=False)["specs"], any_branch=True)
        except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError):
            pass
        for specs, project, _ in runs:
            names = [os.path.join(project, "project", name) for name in STATE_FILES] + gate_layout2.state_names(project)
            names += [os.path.join(specs, os.path.basename(project), name) for name in SPECS_FILES]
            try:
                for entry in os.listdir(project):
                    names += [os.path.join(project, entry, name) for name in SPEC_STATE_FILES]
                    names.append(os.path.join(project, entry, ".run", "run-log.jsonl"))
            except OSError:
                pass
            for name in names:
                try:
                    stat = os.stat(name)
                except OSError:
                    continue
                found.add((stat.st_dev, stat.st_ino))
        found |= gate_records.record_ids(loop_paths.home()) | gate_layout2.grant_ids()
        for name in ("repos.json", gate_records.SANDBOXES, loop_paths.LOCAL_REMOTES, loop_paths.CHECKOUT_RECORD,
                     gate_records.SEEN, gate_records.BASELINE, *person_step.GRANT_NAMES):
            try:
                stat = os.stat(os.path.join(loop_paths.home(), name))
                found.add((stat.st_dev, stat.st_ino))
            except OSError:
                pass
        return found
