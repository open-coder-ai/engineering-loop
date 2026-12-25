"""The known repos, the lost folder and the verdict in the loop gate judge."""
import loop_paths
import os
import re
from gate_base import CannotCheck, UNREADABLE
from gate_gitrepo import dry_run_sandbox, known
from gate_rules import check


class JudgeCoreRoots:
    """The known repos, the lost folder and the verdict of the loop gate's judge."""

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

    def verdict(self, event, folder, text, target=None, message_known=True, staged=False, only=None):
        """Return what the loop's rules say about an event in a folder; target is the pull request's base branch."""
        try:
            return check(folder, event, text, target=target, agent=True, message_known=message_known, staged=staged,
                         only=only)
        except CannotCheck as error:
            return [f"the gate could not check this {event}: {error}"]
