"""The git rules of the loop gate's judge: a dry run's containment and a push."""
import gate_address
import gate_bootstrap
import gate_config
import gate_elsewhere
import gate_elsewhere_line
import gate_layout2
import gate_options
import gate_push
import gate_records
import gate_session
import gate_unread
import loop_paths
import os
import person_step
import re
from gate_base import (
    BRANCH, CannotCheck, DryRun, git, GIT_VALUE_FLAGS, head_branch, LOOP_PREFIX, SPEC_STATE_FILES, SPECS_FILES,
    STATE_FILES, UNREADABLE,
)
from gate_shell import git_folder, option_pairs, subcommand
from gate_gitrepo import default_names, dry_run_sandbox, inside, known, pushed_to
from gate_gitrefs import bare_specs, named_specs, push_operands, pushed_refs, reaches_default, reads_head
from gate_rules import check
from gate_judge_git_names import (
    BOUNDARY_KEY, PUSH_CONFIG,
)


class JudgeGitPush:
    """The git rules of the loop gate's judge: a dry run's containment and a push."""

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
        A folder this line makes is judged as what it is made of (gate_elsewhere_line).
        """
        made = self.line.place(where)
        where, at = made.folder, self.moved.get(os.path.realpath(where)) or made.branch
        if made.second or not known(where):
            try:
                away = gate_elsewhere.push_found(args, options, where, self.start, at, self.line)
            except CannotCheck as error:
                away = [f"the gate could not check this push: {error}"]
            if away or not gate_unread.item_session():
                return away
            current = head_branch(where) or None
            configured = [] if named_specs(args) else bare_specs(args, options, where, current)
            onto = [target for _, target in pushed_refs(args, current, configured) if target in default_names(where)
                    and not gate_session.is_own_specs(where, self.start)]
            return gate_push.refusal(args, configured) + [
                f"default-merge: git push sends onto the default branch {onto[0]}: in an item session only a "
                "person's merge moves it, in any repo."] if onto else gate_push.refusal(args, configured)
        current = head_branch(where) or None
        found = []
        switched = at or self.switched.get(os.path.realpath(where))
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
        pairs, own = gate_elsewhere_line.spread(
            where, self.line.pairs(where, pushed_refs(args, current, configured)), default_names(where))
        found += gate_elsewhere.carried_found(where, own)
        for source, destination in pairs:
            if source and LOOP_PREFIX.match(destination) and source != destination:
                found.append(f"git push sends {source} onto {destination}: a loop branch is pushed only from its own "
                             "branch, so the gate judges what is sent.")
                continue
            if source and destination in default_names(where) and not BRANCH.match(source):
                if gate_bootstrap.allows(where, source, destination):
                    continue  # the person's prompt follows (loop_gate_hookio.bootstrap_answer), never an allow
                found.append(f"default-merge: git push sends {source} onto the default branch {destination}. Only a "
                             "person pushes or merges into it.")
                continue
            if not source:
                continue
            if not BRANCH.match(source):  # no run's branch: only what a lean run made of it is judged
                try:
                    found += check(where, "push", head=source, branch=source, agent=True)
                except CannotCheck as error:
                    found.append(f"the gate could not check this push: {error}")
                continue
            if destination in default_names(where):
                found.append(f"git push sends {source} onto the default branch {destination}. A loop branch reaches "
                             "the default branch only through a pull request that is merged.")
                continue
            commit = (git(where, "rev-parse", "--verify", "--quiet", f"refs/heads/{source}^{{commit}}",
                          check=False) or "").strip()
            try:
                judged = check(where, "push", head=commit, branch=source, agent=True) if commit else []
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
        for name in ("repos.json", loop_paths.FOLDER_MODE, gate_records.SANDBOXES, loop_paths.LOCAL_REMOTES,
                     loop_paths.CHECKOUT_RECORD, gate_records.SEEN, gate_records.BASELINE,
                     gate_records.ACCEPT_RECORD, *person_step.GRANT_NAMES):
            try:
                stat = os.stat(os.path.join(loop_paths.home(), name))
                found.add((stat.st_dev, stat.st_ino))
            except OSError:
                pass
        return found
