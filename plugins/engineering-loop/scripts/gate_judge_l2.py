"""The layout-2 rules of the loop gate's judge."""
import gate_folders
import gate_gitargs
import gate_layout2
import gate_records
import gate_records_carried
import gate_records_find
import gate_records_inside
import loop_paths
import os
from gate_base import COMMIT_LONG_VALUES, COMMIT_VALUES, CannotCheck, REDIRECTED, STATE_REFUSAL, spec_folder
from gate_programtext import operators_blanked, program_text
from gate_pull import merges_the_remote
from gate_shell import program_name, split_words, unwrapped
from gate_gitrepo import amends, known, operands, short_flags
from gate_gitrefs import branch_switch


class JudgeL2:
    """The layout-2 rules of the loop gate's judge."""

    def feature_session(self):
        """Return the checkout of a layout-2 feature session, else None: the app's CLAUDE_PROJECT_DIR repo when it is
        a work checkout of a feature (work/<project>/<feature>) of a layout-2 project, on whatever branch. Read once
        for each hook call."""
        if self.session is None:
            self.session = ""
            root = gate_layout2.own_root(self.start)
            try:
                if root and gate_layout2.checkout_feature(root) and known(root) \
                        and loop_paths.locate(root, owners=False)["layout"] == 2:
                    self.session = root
            except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError, AttributeError, CannotCheck):
                self.session = ""
        return self.session or None

    def layout2_words(self, tokens, folder, text):
        """Return the refusals of the words of one simple command (or a redirect's files) for the folder of per-line
        grants, which no session reads, and for another feature's work checkout, which a feature session never
        reaches."""
        if tokens[0].startswith("<") and tokens[0] != REDIRECTED:
            return []
        words = tokens[1:] if tokens[0] == REDIRECTED else tokens
        assigned = {}
        real = unwrapped(words, assigned) or words if words else []
        data = program_text(program_name(real[0]), real[1:]) if real else set()  # sed, awk, grep: not paths
        if data:
            blanked = {word: operators_blanked(program_name(real[0]), word) for word in data}
            words, real = [blanked.get(word, word) for word in words], [blanked.get(word, word) for word in real]
            data = set(blanked.values())
        found = gate_layout2.grant_words(words, text, folder, "a command", data=data)
        found += gate_layout2.recursion_words(real, folder, "a command") if words else []
        found += gate_layout2.home_named(real, folder, "a command", data=data) if words else []
        specs = gate_folders.known_specs()
        if real and program_name(real[0]) == "find":
            wide, specs = gate_records_find.after_find(real, folder, specs)
            found += wide
        found += gate_records_carried.carried(real, folder, self.source or text) if real else []
        found += gate_records_inside.taken(program_name(real[0]), real[1:], folder) if real else []
        found += gate_records_carried.line_dropped(tokens, folder, self.source or text)
        found += gate_layout2.specs_git_named(real, text, folder, specs, "a command", data=data) if words else []
        found += gate_layout2.account_named(real, text, folder, "a command", data=data) if words else []
        found += gate_layout2.verify_refusal(real, folder, specs, "a command") if words else []
        found += gate_layout2.account_git_config(real, folder, "a command", assigned) if words else []
        if real and program_name(real[0]) == "find" and any(token in gate_layout2.FIND_ACTS for token in real[1:]):
            for root in gate_layout2.find_roots(real):  # a find that deletes or runs a command acts on what it searches
                place = os.path.realpath(os.path.join(folder, os.path.expanduser(root)))
                if gate_records.holds_records(place, loop_paths.home()):
                    refusal = STATE_REFUSAL.format(name=root, how="find")
                    found.append(refusal.replace("specs repo: ", "driver record: ", 1))
                found += gate_layout2.specs_git_refusal(place, specs, "find")
                found += gate_layout2.account_refusal(place, "find")
            root = gate_layout2.find_reaches_git(real, folder, specs)
            found += [gate_layout2.SPECS_GIT_NAMED.format(word=root, program="find", how="a command")] if root else []
        own = self.feature_session()
        return found + (gate_layout2.reach_findings(words, text, folder, own, "a command", data=data) if own else [])

    def records_inside(self, word, args, target):
        """Return the refusals of a git command that would take the records inside a project, or put a file there."""
        return gate_records_inside.git_refusals(word, args, target) + gate_records_carried.moved_in(word, args, target)

    def protected_line(self, folder):
        """Say whether the line being judged is in, or names, a specs repo, the loop's home or the grant folder: its
        start, a folder any of its commands runs in, or any of its words (a feature session's own checkout in the home
        is no such place)."""
        places = [*gate_folders.known_specs(), *gate_layout2.homes(), gate_layout2.grant_folder()]
        work = gate_layout2.work_folder()

        def wanted(path):
            """Say whether a resolved path is in a protected place and not in a feature checkout."""
            return not gate_layout2.inside(path, work) and any(gate_layout2.inside(path, place) for place in places)
        folders = {os.path.realpath(place) for place in (folder, self.start or folder, *self.visited)}
        if any(wanted(place) for place in folders):
            return True
        try:
            words = split_words(self.source or "")
        except ValueError:
            words = (self.source or "").split()
        return bool(gate_layout2.words_reaching(words, self.source or "", folder, wanted, contains=places))

    @staticmethod
    def run_folder(paths, name):
        """Return the folder the run on loop/[name] writes in; one not there yet is still its path, so it refuses."""
        try:
            return spec_folder(paths, name) or os.path.join(paths["folder"], name)
        except (CannotCheck, loop_paths.NotSet):
            return os.path.join(paths["folder"], name)

    @staticmethod
    def specs_allowed(word, args, where, owned):
        """Return the refusal for a git command in the specs repo that a feature session (layout 2) may not run.

        An allow-list: the reads, fetch and push, add, commit, rm and mv (their paths are judged by specs_rules), a
        branch listing, and an unstage of its own files. Anything else writes the tree, the index or a ref the
        sessions share (checkout, restore of files, apply, cherry-pick, merge, pull, rebase, clean, update-index,
        read-tree, revert, am, update-ref, symbolic-ref, worktree, a branch made or deleted) and is refused.
        """
        if not owned:
            return []
        if word in ("fetch", "push", "grep"):
            return gate_layout2.network_or_pager(word, args)
        if word in gate_layout2.SPECS_READS or word in gate_layout2.SPECS_WRITES:
            return []
        plain = [token for token in args if not token.startswith("-")]
        if word == "branch" and not plain and all(token in gate_layout2.BRANCH_LISTING for token in args):
            return []
        if word == "remote" and (args in ([], ["-v"]) or args[:1] in (["show"], ["get-url"])):
            return []
        if word == "config" and gate_layout2.reads_config(args):
            return []
        if word == "pull" and merges_the_remote(args):
            return []  # what the rules tell a session to run when its push is refused because the remote moved
        if word == "restore" and "--staged" in args and "--" in args and not {"--worktree", "-W"} & set(args) \
                and not any(token.startswith("--source") for token in args) and all(
                    any(gate_layout2.inside(os.path.realpath(os.path.join(where, token)), run) for run in owned)
                    for token in args[args.index("--") + 1:]) and args[args.index("--") + 1:]:
            return []
        if word in ("stash", "reset"):
            return []  # shared_index judges them
        return [f"specs repo: git {word} writes the work tree, the index or a ref that every session shares; a "
                "feature session reads, stages and commits its own files by name, and pushes."]

    def checkout_rules(self, word, args, target):
        """Return the refusal for a git command in a feature session's own checkout that moves it off its branch or
        writes a ref: a feature's checkout stays that feature's, whatever it is told (checkout or switch of a branch,
        -b, -c, --detach, update-ref, symbolic-ref with a value, branch -m/-M/-c/-C)."""
        own = self.feature_session()
        if not own or not gate_layout2.inside(os.path.realpath(target), os.path.realpath(own)):
            return []
        moves = word in ("update-ref",) or word == "symbolic-ref" and len(
            [token for token in args if not token.startswith("-")]) > 1 or word == "symbolic-ref" and "-d" in args \
            or word == "branch" and gate_gitargs.given(word, args, "move", "M", "copy", "C", "set-upstream-to", "u") \
            or word in ("checkout", "switch") and branch_switch(word, args, target) is not None
        if not moves:
            return []
        return [f"feature checkout: git {word} here changes the branch or a ref of this feature's checkout; a feature "
                "session stays on its own branch (restore files with git restore, or checkout -- <paths>)."]

    @staticmethod
    def shared_index(word, args, where, owned):
        """Return the refusals for a feature session's git command on the specs index, which every session shares.

        A commit without a pathspec would carry what another session staged, so a commit names its files (git then
        commits only those and leaves the rest staged); commit -a and -i, a commit --amend, a stash, and a reset that is
        not `reset -- <paths of the session's own folder>` are refused. Layout 2 only (owned: the run folders).
        """
        if not owned:
            return []
        if word == "stash":
            return ["specs repo: git stash sets aside what every session staged in the one index; a feature session "
                    "stages and commits its own files by name."]
        if word == "reset":
            before = args[:args.index("--")] if "--" in args else args
            after = args[args.index("--") + 1:] if "--" in args else []
            inside_run = bool(after) and all(any(gate_layout2.inside(
                os.path.realpath(os.path.join(where, token)), run) for run in owned) for token in after)
            if before and any(not token.startswith("-q") and token not in ("--quiet",) for token in before) \
                    or not inside_run:
                return ["specs repo: git reset changes the index every session shares; a feature session unstages "
                        "only its own files: git reset -- <files in your feature folder>."]
            return []
        if word != "commit":
            return []
        paths = operands(args, COMMIT_VALUES, COMMIT_LONG_VALUES)
        if "--all" in args or "--include" in args or {"a", "i"} & set(short_flags(args)):
            return ["specs repo: git commit -a or -i takes in what another session staged or changed; name the "
                    "files: git commit -m <message> -- <files in your feature folder>."]
        if amends(args):
            return ["specs repo: git commit --amend replaces a commit that may not be this run's; make a new commit."]
        if not paths:
            return ["specs repo: git commit with no files named commits what every session staged in the one index; "
                    "name the files: git commit -m <message> -- <files in your feature folder>."]
        return []
