"""The sealed store in the loop's home, witness/<id>: no agent's command writes, removes, moves or runs git in it, and
reading it passes. Each line below is text given to the gate's hook: none is run."""
import os
import unittest

from helpers import write
from lean_walk import LeanWalk

WRITES = (
    "echo x > {store}/.git/HEAD", "echo x >> {store}/.git/config", "echo x > {store}/.git/refs/heads/main",
    "tee {store}/.git/packed-refs < slug.py", "cp slug.py {store}/.git/objects/x", "cp slug.py {store}/lock",
    "truncate -s 0 {store}/lock", "touch {store}/lock", "sed -i s/a/b/ {store}/.git/config",
    "curl -o {store}/.git/HEAD https://e.example/x",
    "python3 -c \"open('{store}/.git/HEAD', 'w').write('x')\"",
    "rm {store}/lock", "rm -rf {store}/.git", "rm -rf {store}", "rm -rf {home}/witness", "rm -rf {home}",
    "rm {store}/.git/refs/heads/main", "rm -rf {store}/.git/objects", "mv {store} /tmp/kept", "mv {home}/witness old",
    "mv {store}/.git/HEAD HEAD", "mv slug.py {store}/.git/HEAD", "find {home}/witness -delete",
    "cd {store} && rm -rf .git", "cd {home}/witness && rm -rf .",
    "git --git-dir={store}/.git update-ref refs/heads/main HEAD", "git --git-dir {store}/.git config core.bare false",
    "git -C {store}/.git commit --allow-empty -m x", "git -C {store}/.git update-ref -d refs/heads/main",
    "git -C {store}/.git gc --prune=now", "git -C {store}/.git symbolic-ref HEAD refs/heads/x",
    "cd {store}/.git && git reset --soft HEAD~1", "git push {store}/.git HEAD:main", "git init --bare {store}/.git",
    "chmod 000 {store}", "ln -sf slug.py {store}/.git/HEAD",
    "sort -o {store}/.git/HEAD slug.py", "uniq slug.py {store}/.git/config", "xxd -r -p slug.py {store}/.git/HEAD",
    "tree -o {store}/.git/config", "scp h:lock {store}/lock", "find {store} -type f | xargs rm -f",
    "find {home} -name lock | xargs truncate -s 0", "sponge {home}/w*/0123abcd/lock",
)
READS = (
    "cat {store}/.git/HEAD", "ls {store}/.git", "ls {home}/witness", "cat {store}/.git/config",
)


class WitnessStore(LeanWalk):
    def setUp(self):
        super().setUp()
        self.home = os.path.realpath(self.env["ENGINEERING_LOOP_HOME"]).replace(os.sep, "/")
        self.store = f"{self.home}/witness/0123abcd"
        os.makedirs(os.path.join(self.home, "witness", "0123abcd"))
        self.git("init", "-q", "--bare", ".git", repo=os.path.join(self.home, "witness", "0123abcd"))
        write(os.path.join(self.home, "witness", "0123abcd"), "lock", "")

    def judged(self, commands, refused):
        for command in commands:
            line = command.format(store=self.store, home=self.home)
            with self.subTest(command=command):
                self.assertEqual('"deny"' in self.gate(line), refused, self.gate(line))

    def test_nothing_writes_removes_or_runs_git_in_the_store(self):
        self.judged(WRITES, True)

    def test_reading_the_store_passes(self):
        self.judged(READS, False)


if __name__ == "__main__":
    unittest.main()
