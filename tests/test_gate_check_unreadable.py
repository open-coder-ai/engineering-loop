"""`check commit` and `check push` by hand say "cannot check" (exit 2) where git cannot read the repository."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS

GATE = os.path.join(SCRIPTS, "loop_gate.py")
IDENTITY = ("-c", "user.name=t", "-c", "user.email=t@example.com")


def git(folder, *args):
    """Run git in a folder and return the completed process."""
    return subprocess.run(["git", *IDENTITY, *args], cwd=folder, capture_output=True, text=True, check=True)


def gate(folder, event, *extra, env=None):
    """Run `loop_gate.py check <event> --repo <folder>` by hand; return the completed process."""
    environment = {**os.environ, **(env or {})}
    environment.pop("GIT_DIR", None)
    return subprocess.run([sys.executable, GATE, "check", event, "--repo", folder, *extra],
                          capture_output=True, text=True, env=environment,
                          cwd=folder if os.path.isdir(folder) else None)


class Unreadable(unittest.TestCase):
    """Each state review-195 lists gives exit 2 and one line naming the repository, by hand, for commit and push."""

    def setUp(self):
        """Make a scratch folder and clean it up."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)

    def repo(self, name="r"):
        """Return a new healthy repository with one commit."""
        path = os.path.join(self.root, name)
        os.makedirs(path)
        git(path, "init", "-q", "-b", "main")
        git(path, "commit", "-q", "--allow-empty", "-m", "x")
        return path

    def refused(self, path, name):
        """Assert both events exit 2 with one error line that names the repository."""
        for event in ("commit", "push"):
            done = gate(path, event)
            self.assertEqual(done.returncode, 2, f"{name} {event}: {done.stdout!r} {done.stderr!r}")
            lines = done.stderr.strip().splitlines()
            self.assertEqual(len(lines), 1, f"{name} {event}: {done.stderr!r}")
            self.assertTrue(lines[0].startswith("error: cannot check"), lines[0])
            self.assertIn(path, lines[0])

    def test_corrupt_config(self):
        """A .git/config git cannot parse."""
        path = self.repo()
        with open(os.path.join(path, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write("[broken\n")
        self.refused(path, "corrupt config")

    def test_git_file_to_missing_folder(self):
        """A .git file naming a gitdir that is gone."""
        path = os.path.join(self.root, "w")
        os.makedirs(path)
        with open(os.path.join(path, ".git"), "w", encoding="utf-8") as handle:
            handle.write("gitdir: ../gone/.git/worktrees/w\n")
        self.refused(path, ".git file")

    def test_link_loop(self):
        """A .git that is a symlink to itself."""
        path = os.path.join(self.root, "l")
        os.makedirs(path)
        os.symlink(".git", os.path.join(path, ".git"))
        self.refused(path, "link loop")

    def test_empty_git(self):
        """An empty .git folder."""
        path = os.path.join(self.root, "e")
        os.makedirs(os.path.join(path, ".git"))
        self.refused(path, "empty .git")

    def test_reason_stays_one_line(self):
        """A .git file or a folder name holding a newline cannot add a second line, a fake ok line included."""
        path = os.path.join(self.root, "f")
        os.makedirs(path)
        with open(os.path.join(path, ".git"), "w", encoding="utf-8") as handle:
            handle.write("gitdir: /nonexist\nFAKE: loop rules: pass before commit\n")
        self.refused(path, "fake line")
        if os.name == "nt":
            return  # Windows cannot name a folder with a line feed: only the .git file above can hold one there
        odd = os.path.join(self.root, "a\nloop rules: pass before commit")
        os.makedirs(os.path.join(odd, ".git"))
        for event in ("commit", "push"):
            done = gate(odd, event)
            self.assertEqual(done.returncode, 2, done.stderr)
            self.assertEqual(len(done.stderr.strip().splitlines()), 1, done.stderr)
            self.assertNotIn("pass before", done.stdout)

    def test_head_a_folder(self):
        """A .git/HEAD that is a folder."""
        path = self.repo()
        os.remove(os.path.join(path, ".git", "HEAD"))
        os.makedirs(os.path.join(path, ".git", "HEAD"))
        self.refused(path, "HEAD folder")

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() == 0, "needs root to chown")
    def test_dubious_ownership(self):
        """A repository another user owns."""
        path = self.repo()
        for top, folders, files in os.walk(path):
            for entry in [top, *[os.path.join(top, name) for name in folders + files]]:
                os.chown(entry, 1234, 1234, follow_symlinks=False)
        env = {"HOME": self.root, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        for event in ("commit", "push"):
            done = gate(path, event, env=env)
            self.assertEqual(done.returncode, 2, f"{event}: {done.stdout!r} {done.stderr!r}")
            self.assertEqual(len(done.stderr.strip().splitlines()), 1)
            self.assertIn(path, done.stderr)

    def test_healthy_and_plain_unchanged(self):
        """A healthy repository and a folder with no .git still say ok (exit 0)."""
        path = self.repo()
        plain = os.path.join(self.root, "plain")
        os.makedirs(plain)
        for folder in (path, plain):
            for event in ("commit", "push"):
                done = gate(folder, event)
                self.assertEqual(done.returncode, 0, f"{folder} {event}: {done.stdout!r} {done.stderr!r}")
                self.assertIn(f"loop rules: pass before {event}", done.stdout)

    def test_subfolder_of_healthy_unchanged(self):
        """A subfolder of a healthy repository is still ok."""
        path = self.repo()
        sub = os.path.join(path, "a", "b")
        os.makedirs(sub)
        done = gate(sub, "commit")
        self.assertEqual(done.returncode, 0, done.stderr)
        shutil.rmtree(sub)


if __name__ == "__main__":
    unittest.main()
