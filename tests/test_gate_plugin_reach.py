"""Security review round 1 addendum (H8, M9): what takes the gate down, judged by where the write lands.

Any word of cp, mv, rm, ln, install, rsync, chmod, chown, truncate or tar (-C, -f) that names the plugin root, a path
under it or a folder above it counts as writing it, and so does a git command that rewrites its work tree; the cwd
the command starts in does not matter. The plugin's own development (its root inside the repo, off an item branch)
is left alone, and reading or running the plugin passes from anywhere.
"""
import os
import sys
import tempfile
from unittest import mock

from helpers import SCRIPTS, write
from test_gate_source_checkout import make_source
from test_gate_trust import TrustBase

sys.path.insert(0, SCRIPTS)
import gate_trust  # noqa: E402
import loop_gate  # noqa: E402

MARK = "engineering-loop plugin this gate runs from"


class PluginReach(TrustBase):
    """A plugin root in a checkout of its own (a git repo on main), and the known repo on its loop branch."""

    def setUp(self):
        """Make the checkout, with the plugin root at plugins/engineering-loop, and a folder outside every repo."""
        super().setUp()
        checkout = tempfile.TemporaryDirectory()
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(checkout.cleanup)
        self.addCleanup(outside.cleanup)
        self.checkout, self.outside = os.path.realpath(checkout.name), os.path.realpath(outside.name)
        self.root = os.path.join(self.checkout, "plugins", "engineering-loop")
        self.script = os.path.join(self.root, "scripts", "loop_gate.py")
        write(self.root, "scripts/loop_gate.py", "print('gate')\n")
        make_source(self.checkout)
        self.git("init", "-q", "-b", "main", repo=self.checkout)
        self.git("add", "-A", repo=self.checkout)
        self.git("commit", "-q", "-m", "plugin", repo=self.checkout)
        patch = mock.patch.object(gate_trust, "PLUGIN_ROOT", self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def refused(self, command, cwd=None):
        """Say whether the gate refuses a command as a write to the plugin."""
        return any(MARK in item for item in self.refusals(command, cwd))

    def test_a_word_that_names_the_root_a_path_under_it_or_a_folder_above_it_writes_it(self):
        for command in (f"mv {self.checkout}/plugins /tmp/gone", f"mv {self.checkout} /tmp/gone",
                        f"chmod 000 {self.script}", f"chmod -R a-w {self.checkout}", f"chown -R nobody {self.root}",
                        f"tar -xf /tmp/a.tar -C {self.root}", f"tar xf /tmp/a.tar --directory={self.root}/scripts",
                        f"tar -cf {self.root}/x.tar README.md", f"truncate -s 0 {self.script}",
                        f"rm -rf {self.checkout}/plugins", f"rm -r {self.root}/*", f"ln -sf /tmp/x {self.script}",
                        f"install -m 755 README.md {self.script}", f"rsync -a README.md {self.root}/scripts/",
                        f"cp -r somewhere/plugins {self.checkout}/", f"cp README.md --target-directory={self.root}"):
            self.assertTrue(self.refused(command), command)

    def test_a_git_command_that_rewrites_the_roots_files_is_refused(self):
        for command in (f"git -C {self.checkout} checkout HEAD -- plugins/engineering-loop/scripts/loop_gate.py",
                        f"git -C {self.checkout} restore plugins", f"git -C {self.checkout} reset --hard HEAD",
                        f"git -C {self.checkout} stash", f"git -C {self.root} checkout -- ."):
            self.assertTrue(self.refused(command), command)

    def test_any_cwd_is_judged_by_where_the_write_lands(self):
        for cwd in (self.outside, self.repo):
            for command in (f"cd /tmp && echo x > {self.script}", f"env -C /tmp sh -c 'echo x > {self.script}'",
                            f"echo x >> {self.script}", f"sed -i s/gate/x/ {self.script}"):
                self.assertTrue(self.refused(command, cwd), (cwd, command))
            loop_gate.known.cache_clear()
            with mock.patch.dict(os.environ, self.env):
                self.assertIn(MARK, loop_gate.file_judged("Write", self.script, cwd), cwd)

    def test_reading_running_and_writing_elsewhere_stay_silent_from_anywhere(self):
        for cwd in (self.outside, self.repo, self.checkout):
            for command in (f"cat {self.script}", f"python3 {self.script} --help", f"cp {self.script} /tmp/copy.py",
                            f"tar -cf /tmp/out.tar -C {self.root} .", f"cp README.md {self.checkout}/",
                            f"git -C {self.checkout} log -1", f"git -C {self.checkout} status", "echo x > notes.txt",
                            f"grep -n gate {self.script}", f"rsync -a {self.root}/ /tmp/backup/"):
                self.assertFalse(self.refused(command, cwd), (cwd, command))

    def test_developing_the_plugin_on_a_feature_branch_or_main_stays_silent(self):
        for branch in ("main", "feature"):
            self.git("checkout", "-q", "-B", branch, repo=self.checkout)
            for command in (f"echo x >> {self.script}", f"sed -i s/gate/x/ {self.script}", "git checkout -- .",
                            "git stash", f"chmod +x {self.script}", "rm -rf plugins/engineering-loop/scripts/x",
                            "git restore plugins/engineering-loop", "mv plugins/engineering-loop/a plugins/b"):
                self.assertFalse(self.refused(command, self.checkout), (branch, command))
            loop_gate.known.cache_clear()
            with mock.patch.dict(os.environ, self.env):
                self.assertEqual(loop_gate.file_judged("Write", self.script, self.checkout), "", branch)
        self.git("checkout", "-q", "-B", "loop/001-x", repo=self.checkout)
        self.assertTrue(self.refused(f"echo x >> {self.script}", self.checkout))


if __name__ == "__main__":
    import unittest
    unittest.main()
