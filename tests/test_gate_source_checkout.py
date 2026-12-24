"""The exception for work on the plugin's own source holds only in its source checkout."""
import os
import sys
import tempfile
from unittest import mock

from helpers import SCRIPTS, write
from test_gate_trust import TrustBase

sys.path.insert(0, SCRIPTS)
import gate_trust  # noqa: E402
import loop_gate  # noqa: E402

MARK = "engineering-loop plugin this gate runs from"
SOURCE = (".claude-plugin/marketplace.json", "plugins/engineering-loop/.claude-plugin/plugin.json")


def make_source(top):
    """Write what makes a repository top the plugin's source checkout; the caller commits it."""
    for name in SOURCE:
        write(top, name, "{}\n")


class SourceCheckout(TrustBase):
    """A plugin root and the repository around it, made new for each case."""

    def fresh(self):
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        return os.path.realpath(made.name)

    def checkout(self, top=None, committed=SOURCE):
        """Make a repository with the plugin at plugins/engineering-loop; commit the named source files."""
        top = top or self.fresh()
        root = os.path.join(top, "plugins", "engineering-loop")
        write(root, "scripts/loop_gate.py", "print('gate')\n")
        make_source(top)
        self.git("init", "-q", "-b", "main", repo=top)
        self.git("add", "--", "plugins/engineering-loop/scripts", *committed, repo=top)
        self.git("commit", "-q", "-m", "plugin", repo=top)
        return top, root

    def refused(self, command, root, cwd):
        with mock.patch.object(gate_trust, "PLUGIN_ROOT", root):
            return any(MARK in item for item in self.refusals(command, cwd))

    def refused_write(self, path, root, cwd):
        loop_gate.known.cache_clear()
        with mock.patch.object(gate_trust, "PLUGIN_ROOT", root), mock.patch.dict(os.environ, self.env):
            return MARK in loop_gate.file_judged("Write", path, cwd)

    def writes(self, root):
        script = os.path.join(root, "scripts", "loop_gate.py")
        return f"echo x > {script}", f"rm {script}"

    def test_in_the_source_checkout_the_plugin_is_developed(self):
        top, root = self.checkout()
        for command in (*self.writes(root), "git status"):
            self.assertFalse(self.refused(command, root, top), command)

    def test_every_part_of_it_is_needed(self):
        for committed in ((), SOURCE[:1], SOURCE[1:]):
            top, root = self.checkout(committed=committed)
            for command in self.writes(root):
                self.assertTrue(self.refused(command, root, top), (committed, command))

    def test_it_never_holds_under_a_clients_folder(self):
        for inner in (".claude/kept", ".codex/kept", "plugins/marketplaces/m", "plugins/cache/m"):
            top, root = self.checkout(os.path.join(self.fresh(), *inner.split("/")))
            for command in self.writes(root):
                self.assertTrue(self.refused(command, root, top), (inner, command))

    def test_it_never_holds_under_the_folder_the_environment_names_for_a_client(self):
        home = self.fresh()
        top, root = self.checkout(os.path.join(home, "settings", "kept"))
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": os.path.join(home, "settings")}):
            for command in self.writes(root):
                self.assertTrue(self.refused(command, root, top), command)

    def installed(self):
        """Return (home, its client folder, the root) of an installed copy."""
        home = self.fresh()
        root = os.path.join(home, ".claude", "plugins", "cache", "engineering-loop", "engineering-loop", "1.0.0")
        write(root, "scripts/loop_gate.py", "print('gate')\n")
        return home, os.path.join(home, ".claude"), root

    def test_an_installed_copy_has_no_exception(self):
        for at in (0, 1):
            made = self.installed()
            home, client, root = made
            self.git("init", "-q", "-b", "main", repo=made[at])
            script = os.path.join(root, "scripts", "loop_gate.py")
            for command in (*self.writes(root), f"cd {client} && rm {script}", f"cd {home} && rm {script}"):
                for cwd in (home, client):
                    self.assertTrue(self.refused(command, root, cwd), (at, cwd, command))
            self.assertFalse(self.refused("echo note >> notes.md", root, client))
            self.assertFalse(self.refused("git status", root, client))

    def test_the_surroundings_of_an_installed_copy_are_kept(self):
        home, client, root = self.installed()
        other = self.fresh()
        for command in (f"git init {client}", f"git init {home}", f"cd {client} && git init",
                        f"git -C {client} init", f"git init -q -b main {home}", f"git init --bare {client}",
                        f"git --git-dir={client}/.git init", f"git --work-tree={client} init",
                        f"git --git-dir {other}/g --work-tree {home} init",
                        f"git init --separate-git-dir {other}/g {home}",
                        f"git init --separate-git-dir={client}/.git {other}/w", f"git init {root}",
                        f"cd {client}/plugins && git init", f"git clone https://example.invalid/x.git {client}",
                        f"cd {home} && git clone -q --depth 1 https://example.invalid/x.git .",
                        f"echo 'gitdir: {other}' > {client}/.git", f"mkdir {home}/.git"):
            self.assertTrue(self.refused(command, root, other), command)
        for path in (os.path.join(client, ".git"), os.path.join(home, ".git", "HEAD")):
            self.assertTrue(self.refused_write(path, root, other), path)
        with mock.patch.object(gate_trust, "PLUGIN_ROOT", root):
            said = " ".join(self.refusals(f"git init {home}", other))
        self.assertIn("make the repository in a folder of its own", said)

    def test_other_folders_are_as_before(self):
        home, client, root = self.installed()
        other = self.fresh()
        for command in (f"git init {other}/new", f"cd {other} && git init", f"git -C {other} init -q",
                        f"cd {home} && git init work", f"git clone https://example.invalid/x.git {other}/x",
                        f"cd {home} && git clone https://example.invalid/x.git", f"mkdir {other}/.git",
                        f"git init --separate-git-dir {other}/g {other}/w"):
            self.assertFalse(self.refused(command, root, other), command)


if __name__ == "__main__":
    import unittest
    unittest.main()
