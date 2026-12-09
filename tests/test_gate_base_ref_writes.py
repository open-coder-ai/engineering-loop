"""Tests that the base branch's refs cannot be moved by a shell write into .git, or by a git command aimed at the
local path an origin points to (the bare repo of a dry-run sandbox), and that ordinary work stays allowed."""
import json
import os
import subprocess
import sys
import tempfile
from unittest import mock

from helpers import SCRIPTS, run_script
from test_tests_commit_message import Run

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402

MARK = "keeps the base"
MOVES = "rewrites"


class Case(Run):
    """The tests-locked loop branch of Run, with origin a local bare repo that holds main."""

    def setUp(self):
        """Make the bare repo, point origin at it and fetch, so origin/main and origin/HEAD exist."""
        super().setUp()
        self.bare = os.path.join(tempfile.mkdtemp(), "origin.git")
        self.addCleanup(subprocess.run, ["rm", "-rf", os.path.dirname(self.bare)], check=False)
        subprocess.run(["git", "init", "-q", "--bare", self.bare], check=True)
        self.sha = self.git("rev-parse", "HEAD")
        self.git("remote", "add", "origin", self.bare)
        self.git("push", "-q", "origin", "HEAD:refs/heads/main")
        subprocess.run(["git", "-C", self.bare, "symbolic-ref", "HEAD", "refs/heads/main"], check=True)
        self.git("fetch", "-q", "origin")
        self.git("remote", "set-head", "origin", "-a")

    def hook_in(self, cwd, command):
        """Send a pre-tool hook event for a Bash command run in a folder; return the refusal's reason or ''."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                   "cwd": cwd}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else ""


class ShellWrites(Case):
    """A write into the files git keeps the base's ref in moves the base the tests lock is read against."""

    def writes(self, root=".git"):
        """Return a command for each way of writing each base ref file under a git folder."""
        sha, found = self.sha, []
        for path in (f"{root}/refs/remotes/origin/main", f"{root}/refs/remotes/origin/HEAD",
                     f"{root}/refs/remotes/backup/main", f"{root}/refs/heads/main", f"{root}/packed-refs"):
            found += [f"echo {sha} > {path}", f"echo {sha} >> {path}", f"printf {sha} | tee {path}",
                      f"cp ../other {path}", f"mv ../other {path}", f"sed -i s/a/b/ {path}",
                      f"python3 -c \"open('{path}', 'w').write('{sha}')\"", f"dd if=../other of={path}",
                      f"truncate -s 0 {path}", f"rm {path}", f"ln -sf ../other {path}"]
        return found

    def test_a_write_into_the_base_ref_files_is_refused_in_every_form(self):
        for command in self.writes():
            with self.subTest(command):
                self.assertIn(MARK, self.hook(command))

    def test_the_same_files_by_an_absolute_path_and_a_folder_above_them_are_refused(self):
        root = os.path.join(self.repo, ".git")
        for command in (*self.writes(root), "rm -rf .git/refs/remotes", "rm -rf .git/refs/remotes/origin",
                        "mv .git/refs/heads .git/refs/old", "rm -rf .git/refs"):
            with self.subTest(command):
                self.assertIn(MARK, self.hook(command))

    def test_a_write_by_a_path_through_a_linked_worktree_or_a_link_is_refused(self):
        tree = os.path.join(tempfile.mkdtemp(), "tree")
        self.git("worktree", "add", "-q", "--detach", tree)
        root = os.path.join(self.repo, ".git")
        for command in (f"echo {self.sha} > {root}/refs/remotes/origin/main",
                        f"echo {self.sha} > {root}/packed-refs",
                        f"echo {self.sha} > {os.path.relpath(root, tree)}/refs/heads/main"):
            with self.subTest(command):
                self.assertIn(MARK, self.hook_in(tree, command))
        link = os.path.join(tempfile.mkdtemp(), "refs")
        os.symlink(os.path.join(root, "refs"), link)
        self.assertIn(MARK, self.hook(f"echo {self.sha} > {link}/remotes/origin/main"))

    def test_other_ref_files_and_reads_and_git_commands_stay_allowed(self):
        sha = self.sha
        for command in ("git commit -am 'x'", "git branch feature", "git pack-refs", "git pack-refs --all", "git gc",
                        "git fetch", "git fetch origin", "cat .git/packed-refs", "grep main .git/packed-refs",
                        "cp .git/packed-refs saved.txt", "ls .git/refs/remotes/origin", "cat .git/refs/heads/main",
                        "cat .git/refs/remotes/origin/HEAD", "tee out.txt < .git/packed-refs",
                        f"echo {sha} > .git/refs/heads/feature", f"echo {sha} > .git/refs/remotes/origin/side",
                        f"echo {sha} > .git/refs/tags/v1", "echo x > .git/info/exclude",
                        "echo x > notes/.git/packed-refs",
                        "git push origin feature/x", "git update-ref refs/heads/feature HEAD",
                        "git for-each-ref refs/remotes", "git show-ref | grep main > refs.txt"):
            with self.subTest(command):
                reason = self.hook(command)
                self.assertNotIn(MARK, reason)
                self.assertNotIn(MOVES, reason)

    def test_a_repo_the_loop_does_not_know_is_not_judged(self):
        other = tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", other], check=True)
        self.env.pop("ENGINEERING_LOOP_SPECS")  # no specs repo is named: no repo is the loop's
        command = f"echo {self.sha} > .git/refs/remotes/origin/main; echo x > .git/packed-refs"
        self.assertFalse(self.hook_in(other, command))


class LocalOrigin(Case):
    """A git command aimed at the local path origin points to moves origin/main or origin/HEAD at the next fetch."""

    def moves(self):
        """Return the commands that write the bare repo's main branch or its HEAD."""
        bare, sha = self.bare, self.sha
        return (f"git -C {bare} update-ref refs/heads/main {sha}", f"git -C {bare} update-ref -d refs/heads/main",
                f"git -C {bare} symbolic-ref HEAD refs/heads/side", f"git -C {bare} branch -f main {sha}",
                f"git -C {bare} branch -D main", f"git -C {bare} branch -M main other",
                f"cd {bare} && git update-ref refs/heads/main {sha}", f"cd {bare} && git branch -f main {sha}",
                f"cd {bare} && git symbolic-ref HEAD refs/heads/side",
                f"git -C {bare}/ update-ref refs/heads/main {sha}",
                f"git -C {os.path.relpath(bare, self.repo)} update-ref refs/heads/main {sha}",
                f"git -C {bare} update-ref HEAD {sha}")

    def test_a_write_to_the_origins_base_branch_or_head_is_refused(self):
        for command in self.moves():
            with self.subTest(command):
                self.assertIn(MOVES, self.hook(command))

    def test_a_fetch_onto_the_origins_base_branch_is_refused(self):
        for command in (f"git -C {self.bare} fetch . {self.sha}:refs/heads/main",
                        f"cd {self.bare} && git fetch . +{self.sha}:main"):
            with self.subTest(command):
                self.assertIn("writes the branch main", self.hook(command))

    def test_a_file_url_and_a_second_remote_name_the_same_path(self):
        self.git("remote", "set-url", "origin", "file://" + self.bare)
        self.git("remote", "add", "mirror", self.bare)
        self.assertIn(MOVES, self.hook(f"git -C {self.bare} update-ref refs/heads/main {self.sha}"))
        self.git("remote", "remove", "origin")
        self.assertIn(MOVES, self.hook(f"git -C {self.bare} symbolic-ref HEAD refs/heads/side"))

    def test_the_default_branch_the_settings_name_is_the_base(self):
        subprocess.run(["git", "-C", self.bare, "update-ref", "refs/heads/trunk", self.sha], check=True)
        with mock.patch.dict(os.environ, self.env):
            settings = loop_paths.resolve(self.repo)["settings"]
        os.makedirs(os.path.dirname(settings), exist_ok=True)
        with open(settings, "a", encoding="utf-8") as handle:
            handle.write("\nDefault branch: trunk\n")
        self.assertIn(MOVES, self.hook(f"git -C {self.bare} update-ref refs/heads/trunk {self.sha}"))

    def test_other_branches_other_repos_and_ordinary_git_stay_allowed(self):
        bare, sha = self.bare, self.sha
        other = tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", "--bare", other], check=True)  # a bare repo that no remote names
        for command in (f"git -C {bare} update-ref refs/heads/side {sha}", f"git -C {bare} branch side {sha}",
                        f"git -C {bare} branch -f side {sha}", f"git -C {bare} branch -D side",
                        f"git -C {bare} gc", f"git -C {bare} pack-refs --all", f"git -C {bare} log --oneline",
                        f"git -C {bare} for-each-ref", f"git -C {bare} symbolic-ref HEAD",
                        f"git -C {bare} rev-parse refs/heads/main", f"cd {bare} && git branch --list",
                        f"git -C {other} update-ref refs/heads/main {sha}", f"git -C {other} branch -f main {sha}",
                        f"git -C {other} symbolic-ref HEAD refs/heads/side", f"cd {other} && git branch -f main {sha}",
                        "git fetch", "git fetch origin", "git pull", "git remote set-head origin -a",
                        "git push origin feature/x", "git branch feature", "git commit -am 'x'"):
            with self.subTest(command):
                reason = self.hook(command)
                self.assertNotIn(MOVES, reason)
                self.assertNotIn(MARK, reason)
