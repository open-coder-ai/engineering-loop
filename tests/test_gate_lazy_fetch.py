"""The gate hook, run on a partial clone whose config names a remote, starts nothing that remote's config names (W2-44g).

The gate judges a commit, a push and a pull request by reading history: `merge-base`, `log base..head`, `diff`. In a
partial clone a missing object is fetched through the remote the repo's own config names, which can run a command (a
planted `uploadpack` or `sshCommand`) or start ssh. After W2-44e every git the gate starts goes through `run_in` or
`asked_git`, which set GIT_NO_LAZY_FETCH, so the read fails and the gate answers "cannot check". These tests run the
real hook in a fresh process and pin that it stays so: no marker, no ssh, and a refusal, never a silent allow.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import helpers
from helpers import run_script, write
from test_state_integrity import StateGateBase

POSIX = unittest.skipIf(os.name == "nt", "the planted commands are shell commands")
VARIANTS = ("U", "X", "S", "P")
READING = ("git commit -m x", "git push origin loop/001-export", "gh pr create --fill")
ORDINARY = ("git status", "git log --oneline -3", "git diff", "git branch", "ls", "python3 -m unittest", "git show HEAD",
            "git add -A", "git stash list", "cat README.md", "git remote -v", "git rev-parse HEAD", "git log -p -1",
            "git diff --stat HEAD", "git ls-files", "git blame README.md", "git commit --amend --no-edit",
            "git checkout -b scratch", "git push origin loop/001-export", "echo done")
KINDS = ("whole", "shallow", "blobless", "treeless")


def sha(repo, name):
    """Return the object name a revision resolves to in a repo."""
    return subprocess.run(["git", "-C", repo, "rev-parse", name], check=True, capture_output=True,
                          text=True).stdout.strip()


def drop(repo, *names):
    """Delete the loose objects of the named revisions, as a partial clone lacks them."""
    for found in [sha(repo, name) for name in names]:
        os.unlink(os.path.join(repo, ".git", "objects", found[:2], found[2:]))


def hooked(command, repo, env):
    """Run the gate hook, as a fresh process the way the agent runtime does, on a Bash command; return (the answer or
    None, exit code)."""
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}, "cwd": repo}
    code, out, err = run_script("loop_gate.py", "hook", env=env, stdin=json.dumps(payload))
    return (json.loads(out) if out.strip() else None), code, err


def reason(answer):
    """Return the text of a refusal, or "" when the hook allowed the command."""
    inner = (answer or {}).get("hookSpecificOutput", {})
    return inner.get("permissionDecisionReason", "") if inner.get("permissionDecision") == "deny" else ""


def attempted(answer, honours=True):
    """Say whether the refusal shows the gate tried the read that needs the missing object and was stopped at the
    first stop: git said lazy fetching is off or the tree is not there and named no transport. A git that ignores
    the variable (honours False) is stopped by the empty transport list instead, and says so."""
    text = reason(answer)
    if "could not check" not in text and "could not be read" not in text:
        return False
    if not honours:
        return True
    return any(said in text for said in ("lazy fetching disabled", "not a tree object", "unable to read tree")) \
        and "transport" not in text


@POSIX
class GateLazyFetch(StateGateBase):
    """A work checkout on a loop branch, linked to a specs repo, made a partial clone by each variant."""

    def setUp(self):
        """A marker folder and an ssh stand-in that notes the call; both found by the gate's own git."""
        super().setUp()
        self.marks = tempfile.mkdtemp(prefix="gatemarks")
        self.addCleanup(shutil.rmtree, self.marks, True)
        self.bare = os.path.join(self.marks, "bare.git")
        subprocess.run(["git", "init", "-q", "--bare", self.bare], check=True, capture_output=True)
        tools = os.path.join(self.marks, "bin")
        os.makedirs(tools)
        with open(os.path.join(tools, "ssh"), "w", encoding="utf-8") as handle:
            handle.write(f"#!/bin/sh\ntouch {self.marks}/ssh\nexit 1\n")
        os.chmod(os.path.join(tools, "ssh"), 0o755)
        self.env = {**self.env, "PATH": tools + os.pathsep + self.env["PATH"]}
        self.old = os.path.join(self.marks, "oldgit")  # a git that ignores GIT_NO_LAZY_FETCH, as git before 2.45 does
        os.makedirs(self.old)
        with open(os.path.join(self.old, "git"), "w", encoding="utf-8") as handle:
            handle.write(f"#!/bin/sh\nunset GIT_NO_LAZY_FETCH\nexec {shutil.which('git')} \"$@\"\n")
        os.chmod(os.path.join(self.old, "git"), 0o755)
        helpers.rmtree(os.path.join(self.specs, ".git"))  # one item, no project run, from the first commit
        self.git("init", "-q", "-b", "main", repo=self.specs)
        for name in ("item.json", "tests-lock.json"):
            os.unlink(os.path.join(self.spec, name))
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "state", repo=self.specs)
        write(self.folder, "notes.md", "notes\n")
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "one item", repo=self.specs)
        self.git("checkout", "-q", "main")  # main holds a tree, a blob and a file the branch changes
        with open(os.path.join(self.repo, "main.txt"), "w", encoding="utf-8") as handle:
            handle.write("main\n")
        self.commit("main work")
        self.git("checkout", "-q", "loop/001-export")
        self.git("merge", "-q", "--no-edit", "main")
        with open(os.path.join(self.repo, "branch.txt"), "w", encoding="utf-8") as handle:
            handle.write("branch\n")
        self.commit("branch work")

    def partial(self, repo, variant, gone=("main^{tree}", "main:README.md", "main:main.txt", "main~1^{tree}")):
        """Make a repo a partial clone of a promisor remote that the variant names (U: uploadpack, X: ext::, S:
        sshCommand, P: a clean ssh URL) and drop the objects of the commit the branch left (HEAD~2): its tree and
        blobs, which a diff against the base needs."""
        settings = [("core.repositoryformatversion", "1"), ("extensions.partialClone", "origin"),
                    ("remote.origin.promisor", "true"), ("remote.origin.partialclonefilter", "blob:none")]
        settings += {"U": [("remote.origin.url", self.bare),
                           ("remote.origin.uploadpack", f"touch {self.marks}/U; git-upload-pack")],
                     "X": [("remote.origin.url", f"ext::sh -c touch% {self.marks}/X"),
                           ("protocol.ext.allow", "always")],
                     "S": [("remote.origin.url", "ssh://loop.invalid/x.git"),
                           ("core.sshCommand", f"touch {self.marks}/S; false")],
                     "P": [("remote.origin.url", "ssh://loop.invalid/x.git")]}[variant]
        for key, value in settings:
            self.git("config", key, value, repo=repo)
        drop(repo, *gone)

    def marked(self):
        """Return and clear the marks the planted commands and the ssh stand-in left."""
        found = sorted(os.listdir(self.marks))
        for name in ("U", "X", "S", "ssh"):
            if name in found:
                os.unlink(os.path.join(self.marks, name))
        return [name for name in found if name in ("U", "X", "S", "ssh")]

    def test_the_hook_in_a_work_checkout_fetches_nothing(self):
        self.partial(self.repo, "S")
        for command in READING:
            with self.subTest(command=command):
                answer, code, err = hooked(command, self.repo, self.env)
                self.assertEqual(self.marked(), [], (command, answer, err))
                self.assertEqual(code, 0, err)
                if command != READING[0]:
                    self.assertTrue(attempted(answer), (command, answer, err))

    def work_partial(self, variant):
        """Run each command through the hook with the work checkout a partial clone by the variant."""
        self.partial(self.repo, variant)
        for command in READING:
            with self.subTest(variant=variant, command=command):
                answer, code, err = hooked(command, self.repo, self.env)
                self.assertEqual(self.marked(), [], (answer, err))
                if command != READING[0]:  # a commit reads HEAD only: no marker is all it can show
                    self.assertTrue(attempted(answer), (answer, err))

    def test_the_hook_in_a_work_checkout_holding_the_U_fixture(self):
        self.work_partial("U")

    def test_the_hook_in_a_work_checkout_holding_the_X_fixture(self):
        self.work_partial("X")

    def test_the_hook_in_a_work_checkout_holding_the_P_fixture(self):
        self.work_partial("P")

    def test_the_hook_in_a_work_checkout_refuses_what_it_could_not_read(self):
        self.partial(self.repo, "P")
        for command in READING[1:]:  # a push and a pull request read history across the base; a commit reads HEAD
            with self.subTest(command=command):
                answer, code, err = hooked(command, self.repo, self.env)
                self.assertEqual(self.marked(), [])
                self.assertTrue(attempted(answer), (answer, err))  # refused, never allowed silently

    def specs_partial(self, variant):
        """Run each command through the hook with the specs repo a partial clone by the variant."""
        self.partial(self.specs, variant, ("HEAD~1^{tree}", "HEAD~1:README.md"))
        for command in READING:
            with self.subTest(variant=variant, command=command):
                answer, code, err = hooked(command, self.repo, self.env)
                self.assertEqual(self.marked(), [], (command, answer, err))
                if command != READING[0]:  # P: the gate read the specs history and could not; S: the config check
                    # refuses core.sshCommand first, so no stop is tested there, only that nothing ran
                    self.assertIn("could not be read" if variant == "P" else "core.sshcommand", reason(answer),
                                  (answer, err))

    def test_the_hook_when_the_specs_repo_holds_the_P_fixture(self):
        self.specs_partial("P")

    def test_the_hook_when_the_specs_repo_holds_the_S_fixture(self):
        self.specs_partial("S")

    def test_a_git_that_ignores_the_variable_starts_no_ssh_either(self):
        env = {**self.env, "PATH": self.old + os.pathsep + self.env["PATH"]}
        self.partial(self.repo, "P")
        for command in READING:
            with self.subTest(command=command):
                answer, _, err = hooked(command, self.repo, env)
                self.assertEqual(self.marked(), [])
                if command != READING[0]:  # this git tried the fetch; the empty transport list stopped it
                    self.assertTrue(attempted(answer, honours=False), (answer, err))


if __name__ == "__main__":
    unittest.main()
