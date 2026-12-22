"""From `verify` to `done` honest work is not refused: caches, a push without -u, and no path of this computer in any
text for GitHub."""
import os
import subprocess
import sys
import types
import unittest

from helpers import SCRIPTS, RepoCase, write
from quick_walk import CHECKS_TEST, Walk, read

sys.path.insert(0, SCRIPTS)
import quick_ship  # noqa: E402


class NoIgnore(Walk):
    """A repo whose .gitignore does not list Python's caches."""

    def setUp(self):
        super().setUp()
        os.remove(os.path.join(self.repo, ".gitignore"))
        self.commit("no ignore file")
        self.git("push", "-q", "origin", "main")
        self.spec = self.approved()
        self.build(self.spec)
        self.commit_reviewed()
        subprocess.run([sys.executable, *CHECKS_TEST.split()[1:]], cwd=self.repo, capture_output=True, check=True)

    def test_caches_do_not_stop_verify_and_a_changed_tracked_file_does(self):
        self.assertIn("__pycache__", self.git("status", "--porcelain", "--untracked-files=all"))
        self.assertIn("Start engineering-loop:verifier-agent", self.q("verify"))
        write(self.repo, "slug.py", "def slugify(text):\n    return text\n")
        self.assertIn("not committed", self.q("verify", code=2))
        self.git("add", "slug.py")
        self.assertIn("not committed", self.q("verify", code=2))


class Ship(Walk):
    """A verified run."""

    def test_a_branch_pushed_without_u_is_pushed_and_a_commit_origin_lacks_is_not(self):
        spec = self.approved()
        self.build(spec)
        self.commit_reviewed()
        self.verified(spec)
        self.git("push", "-q", "origin", "loop/slug")
        self.assertIn("gh pr create", self.q("ship"))
        self.assertFalse(os.path.exists(os.path.join(spec, ".run", "prompts", "checkout")))
        self.git("commit", "-q", "--allow-empty", "-m", "later")
        self.assertIn("git push", self.q("ship"))


class Texts(RepoCase):
    """What goes into a text for GitHub."""

    def setUp(self):
        super().setUp()
        self.specs, _ = self.specs_repo()
        self.spec = os.path.join(self.specs, "project", "slug")

    def context(self):
        """Return what the pull request text is scrubbed with."""
        return types.SimpleNamespace(spec=self.spec, specs=self.specs, repo=self.repo)

    def test_no_path_of_this_computer_is_left_in_a_text(self):
        notes = os.path.join(os.path.expanduser("~"), "notes")
        for leak in (notes, "/home/somebody/x", "/Users/somebody/x", "C:\\Users\\somebody\\x",
                     "me@box:/home/me/specs.git", self.spec):
            with self.subTest(leak):
                said = quick_ship.scrub_paths(self.context(), f"see {leak} now")
                for word in ("somebody", "me@box", self.spec, notes):
                    self.assertNotIn(word, said)

    def test_a_specs_remote_on_a_machine_is_not_published(self):
        for address in ("me@box:/home/me/specs.git", "ssh://me@box/home/me/specs.git", "me@box.lan:~/specs.git",
                        "me@box.lan:/home/me/specs.git", "me@box:specs.git", "/srv/specs.git"):
            with self.subTest(address):
                self.git("remote", "add", "origin", address, repo=self.specs)
                self.assertIn("not published", quick_ship.spec_link(self.context()))
                self.git("remote", "remove", "origin", repo=self.specs)
        self.git("remote", "add", "origin", "git@github.com:org/specs.git", repo=self.specs)
        self.assertIn("github.com/org/specs.git", quick_ship.spec_link(self.context()))


if __name__ == "__main__":
    unittest.main()
