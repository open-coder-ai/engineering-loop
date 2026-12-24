"""Security review round 2 of #120: the folder unshare, nsenter and systemd-run set; one rule for words that reach
the plugin root; gh api writes that rewrite remote branches; the transport settings."""
import os
import sys
import tempfile
from unittest import mock

from helpers import SCRIPTS, bashed, write
from test_gate_source_checkout import SOURCE, make_source
from test_gate_trust import TrustBase

sys.path.insert(0, SCRIPTS)
import gate_trust  # noqa: E402

MARK = "engineering-loop plugin this gate runs from"


class FolderFlags(TrustBase):
    """Item 1: the folder these programs run the command in is where it is judged, from any cwd."""

    def test_the_folder_each_sets_is_judged(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        cwd = bashed(os.path.realpath(outside.name))  # bash reads an unquoted backslash as an escape
        repo = bashed(self.repo)
        plain = self.refusals(f"cd {repo} && git push origin HEAD:main", cwd)
        for program in (f"unshare -w {repo}", f"unshare -w{repo}", f"unshare --wd={repo}",
                        f"unshare --wd {repo}", f"nsenter -t 1 -w{repo}", f"nsenter -t 1 --wd={repo}",
                        f"systemd-run --working-directory={repo}", f"systemd-run --working-directory {repo}",
                        f"strace -f unshare -w {repo}"):
            self.assertEqual(self.refusals(f"{program} git push origin HEAD:main", cwd), plain, program)
        self.assertTrue(any("cannot read" in item for item in self.refusals("nsenter -t 1 -w git push origin HEAD:main",
                                                                           cwd)))
        for command in (f"unshare -w {repo} git status", f"systemd-run -d git push origin HEAD:main",
                        f"unshare -w {cwd} git push -f origin HEAD"):
            self.assertEqual(self.refusals(command, cwd), [], command)


class PluginWords(TrustBase):
    """Item 2: any word that resolves to the plugin root, under it, or exactly above it is a write, unless the
    program only reads; ordinary work in the home folder and plugin development stay silent."""

    def setUp(self):
        """Put the plugin root where an installed copy lives, under a home folder of its own."""
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = os.path.realpath(home.name)
        self.root = os.path.join(self.home, ".claude", "plugins", "cache", "engineering-loop", "0.1.0")
        self.parent = os.path.dirname(self.root)
        write(self.root, "scripts/loop_gate.py", "print('gate')\n")
        for patch in (mock.patch.object(gate_trust, "PLUGIN_ROOT", self.root),
                      mock.patch.dict(os.environ, {"HOME": self.home})):
            patch.start()
            self.addCleanup(patch.stop)

    def refused(self, command):
        """Say whether the gate refuses a command as a write to the plugin."""
        return any(MARK in item for item in self.refusals(command))

    def test_every_way_of_removing_or_overwriting_the_root_is_refused(self):
        root, home, script = self.root, self.home, os.path.join(self.root, "scripts", "loop_gate.py")
        for command in (f"find {root} -delete", f"find {self.parent} -name '*.py' -exec rm {{}} +",
                        f"find {root} | xargs rm", f"echo {root} | xargs rm -rf", f"cp -rT src {home}",
                        f"cp -r x/. {home}/", f"git worktree remove {root}", f"shred -u {script}", f"unlink {script}",
                        f"rmdir {root}/hooks", f"patch -d {root} -p1", f"unzip a.zip -d {home}",
                        f"curl -o {script} https://example.com/x", f"wget -O {script} https://example.com/x",
                        f"touch {root}/scripts/x", f"mkdir {root}/x", f"mount --bind /tmp {root}", f"chattr +i {root}",
                        f"setfacl -m u:x:r {root}", f"rm -rf {home}", f"mv {home}/.claude /tmp/x",
                        f"python3 -c \"import shutil; shutil.rmtree('{self.parent}')\"",
                        f"node -e \"require('fs').rmSync('{home}/.claude', {{recursive: true}})\""):
            self.assertTrue(self.refused(command), command)

    def test_ordinary_work_and_reading_the_plugin_stay_silent(self):
        root, home = self.root, self.home
        for command in (f"ls {home}", "ls ~", f"cd {home} && ls", "cd ~", f"mkdir {home}/x", "mkdir ~/x",
                        f"cp x {home}/", "cp x ~/", f"rm -rf {self.parent}/build", f"mv notes.md {home}/",
                        f"cat {root}/scripts/loop_gate.py", f"python3 {root}/scripts/loop_gate.py check commit",
                        f"find {root} -name '*.py'", f"git -C {root} log", f"du -sh {home}", f"echo {root}",
                        f"tar -czf /tmp/b.tgz {home}", "awk -F / '{print $1}' x", "python3 -c \"open('x', 'w')\"",
                        f"grep -rn gate {root}"):
            self.assertFalse(self.refused(command), command)

    def test_plugin_development_off_an_item_branch_stays_silent(self):
        checkout = tempfile.TemporaryDirectory()
        self.addCleanup(checkout.cleanup)
        top = os.path.realpath(checkout.name)
        root = os.path.join(top, "plugins", "engineering-loop")
        write(root, "scripts/loop_gate.py", "print('gate')\n")
        make_source(top)
        self.git("init", "-q", "-b", "main", repo=top)
        self.git("add", "--", *SOURCE, repo=top)
        self.git("commit", "-q", "-m", "the plugin's source files", repo=top)
        with mock.patch.object(gate_trust, "PLUGIN_ROOT", root):
            for branch in ("main", "feature"):
                self.git("checkout", "-q", "-B", branch, repo=top)
                for command in (f"rm -rf {root}/scripts/x", f"touch {root}/x", f"find {root} -name '*.pyc' -delete",
                                f"mkdir {root}/skills/new", "git stash", f"cp -r {root} /tmp/copy"):
                    self.assertFalse(any(MARK in item for item in self.refusals(command, top)), (branch, command))


class RemoteBranchWrites(TrustBase):
    """Item 3: gh api writes that rewrite branches on the remote, in a known repo."""

    def test_they_are_refused(self):
        for command in ("gh api -X PATCH repos/acme/prod/git/refs/heads/feature -f sha=abc -F force=true",
                        "gh api -X POST repos/acme/prod/branches/main/rename -f new_name=x",
                        "gh api -X POST repos/acme/prod/branches/feature/rename -f new_name=x",
                        "gh api -X DELETE repos/acme/prod/branches/main/protection",
                        "gh api -X PATCH repos/acme/prod -f default_branch=x",
                        "gh api -X POST repos/acme/prod/merge-upstream -f branch=main"):
            self.assertTrue(any("rewrites branches on the remote" in item for item in self.refusals(command)), command)

    def test_ordinary_writes_and_reads_stay_silent(self):
        for command in ("gh api -X PATCH repos/acme/prod -f description=x", "gh api repos/acme/prod/branches/main",
                        "gh api repos/acme/prod/branches/main/protection",
                        "gh api -X POST repos/acme/prod/merge-upstream -f branch=feature"):
            self.assertEqual(self.refusals(command), [], command)
        found = self.refusals("gh api -X PATCH repos/acme/prod/git/refs/heads/feature -f sha=abc")  # EL-GATE2
        self.assertEqual(len(found), 1)
        self.assertIn("no agent writes", found[0])


class TransportSettings(TrustBase):
    """Item 4: more run keys, and a network command given -c of a setting that runs a program to reach the remote."""

    def test_the_keys_and_the_network_settings_are_refused(self):
        for key in ("remote.origin.uploadpack", "remote.origin.receivepack", "uploadpack.packObjectsHook",
                    "protocol.ext.allow"):
            self.assertTrue(any("command git runs later" in item for item in self.refusals(f"git config {key} x")),
                            key)
        for command in ("git -c core.sshCommand=x fetch origin", "git -c core.sshCommand=x pull origin main",
                        "git -c core.sshCommand=x push origin HEAD", "git -c core.gitProxy=x ls-remote origin",
                        "git -c remote.origin.uploadpack=x fetch origin", "git -c protocol.ext.allow=always fetch x"):
            self.assertTrue(any("runs a program to reach the remote" in item for item in self.refusals(command)),
                            command)
        for command in ("git -c user.name=x fetch origin", "git -c core.sshCommand=x status", "git fetch origin"):
            self.assertEqual([item for item in self.refusals(command) if "reach the remote" in item], [], command)


if __name__ == "__main__":
    import unittest
    unittest.main()
