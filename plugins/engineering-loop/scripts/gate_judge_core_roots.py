"""The known repos, the lost folder and the verdict in the loop gate judge."""
import loop_paths
import os
import re
from gate_base import CannotCheck, UNREADABLE
from gate_gitrepo import dry_run_sandbox, known
from gate_gitrepo_known import on_named_branch, reaches, saved_repos
from gate_rules import check


class JudgeCoreRoots:
    """The known repos, the lost folder and the verdict of the loop gate's judge."""

    def known_roots(self, folder):
        """Return the known production repos a command here might act on: this one, the session's, and, when the line
        reaches from here into a linked one (reached), every saved one."""
        asked = folder, self.reached(folder)
        if asked not in self.roots:
            found = []
            saved = [root for root, _ in saved_repos()] if asked[1] else []
            for place in (folder, self.start, os.environ.get("CLAUDE_PROJECT_DIR"), *saved):
                root = loop_paths.production_root(place) if place and os.path.isdir(place) else None
                if root and root not in found and known(root):
                    found.append(root)
            self.roots[asked] = found
        return self.roots[asked]

    def reached(self, folder):
        """Say whether a command in a folder the loop does not know may be the loop's all the same: on a branch named
        loop/* or project/*, run in a known folder, or naming a linked repo from outside."""
        if self.unplaced:
            return True
        asked = folder, len(self.seen)
        if asked not in self.reach:
            folders = dict.fromkeys([folder, *(place for place in (self.start,) if place), *self.places])
            self.reach[asked] = on_named_branch(folder) or any(known(place) for place in folders) \
                or reaches(self.seen, folders, saved_repos())
        return self.reach[asked]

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

    def verdict(self, event, folder, text, target=None, message_known=True, staged=False, only=None):
        """Return what the loop's rules say about an event in a folder; target is the pull request's base branch."""
        try:
            return check(folder, event, text, target=target, agent=True, message_known=message_known, staged=staged,
                         only=only)
        except CannotCheck as error:
            return [f"the gate could not check this {event}: {error}"]
