"""A git hook of the loop whose guard is gone (the plugin was removed or moved) lets git go on, on every branch, with
one line that says how to remove it; a plugin that is there and cannot run its guard still refuses (gate_hooks.py)."""
import os
import shutil
import subprocess
import tempfile
import unittest

from helpers import SCRIPTS, SH

import sys
sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402

POSIX_ONLY = unittest.skipIf(os.name == "nt", "the git hook is a POSIX shell script")
BRANCHES = ("main", "feature/x", "loop/001-x", "loop/csv-export", "project/big")


def put(path, text=""):
    """Write a file, its folders made; return the path."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return path


@POSIX_ONLY
class GuardGone(unittest.TestCase):
    """The hook run by sh in a repo, naming a guard that is not at its path."""

    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.top, True)
        self.home = os.path.join(self.top, "home")
        os.mkdir(self.home)
        self.cache = os.path.join(self.home, ".claude", "plugins", "cache", "market", "engineering-loop")
        self.gone = os.path.join(self.top, "was", "plugin", "scripts", "loop_gate.py")

    def version(self, number, code=1, cache=None, age=0):
        """Make one installed version in a plugin cache whose guard prints its number and exits code; return it."""
        root = os.path.join(cache or self.cache, number)
        put(os.path.join(root, ".claude-plugin", "plugin.json"), "{}")
        gate = put(os.path.join(root, "scripts", "loop_gate.py"),
                   f"import sys\nprint('guard {number}')\nsys.exit({code})\n")
        os.utime(gate, (1000000 + age, 1000000 + age))
        return gate

    def run_hook(self, gate, branch="loop/001-x", name="pre-commit", env=None):
        """Run the hook text for this gate path, as git runs it, in a new repo; return (exit code, stderr lines)."""
        repo = tempfile.mkdtemp(dir=self.top)
        subprocess.run(["git", "init", "-q", repo], check=True)
        subprocess.run(["git", "-C", repo, "symbolic-ref", "HEAD", f"refs/heads/{branch}"], check=True)
        text = loop_gate.HOOK_SCRIPT.replace("__MARK__", loop_gate.HOOK_MARK).replace("__GATE__", f"'{gate}'")
        text = text.replace("__VERSION__", str(loop_gate.HOOK_VERSION)).replace("__ARGS__", "check")
        put(os.path.join(repo, ".git", "hooks", name), text)
        run_env = {**os.environ, "HOME": self.home, **(env or {})}
        if not env or "CLAUDE_CONFIG_DIR" not in env:
            run_env = {key: value for key, value in run_env.items() if key != "CLAUDE_CONFIG_DIR"}
        done = subprocess.run([SH, f".git/hooks/{name}"], cwd=repo, env=run_env, capture_output=True, text=True,
                              check=False)
        return done.returncode, (done.stdout + done.stderr).splitlines()

    def test_a_gone_guard_lets_every_branch_through_with_one_line_that_says_how_to_remove_the_hook(self):
        for branch in BRANCHES:
            with self.subTest(branch=branch):
                code, lines = self.run_hook(self.gone, branch)
                self.assertEqual((code, len(lines)), (0, 1), lines)
                self.assertIn("guard is gone", lines[0])
                self.assertIn("delete pre-commit, commit-msg, pre-merge-commit and pre-push in .git/hooks", lines[0])

    def test_the_commit_message_hook_says_nothing_after_the_commit_hook_said_it(self):
        repo = tempfile.mkdtemp(dir=self.top)
        subprocess.run(["git", "init", "-q", repo], check=True)
        text = loop_gate.HOOK_SCRIPT.replace("__MARK__", loop_gate.HOOK_MARK).replace("__GATE__", f"'{self.gone}'")
        for name in ("pre-commit", "commit-msg"):
            put(os.path.join(repo, ".git", "hooks", name), text.replace("__ARGS__", "check"))
        done = subprocess.run([SH, ".git/hooks/commit-msg"], cwd=repo, env={**os.environ, "HOME": self.home},
                              capture_output=True, text=True, check=False)
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    def test_a_commit_message_hook_on_its_own_prints_the_one_line_and_nothing_else(self):
        code, lines = self.run_hook(self.gone, name="commit-msg")
        self.assertEqual((code, len(lines)), (0, 1), lines)
        self.assertNotIn("grep", lines[0])

    def test_a_guard_in_another_version_of_the_same_cache_runs_instead(self):
        cache = os.path.join(self.top, "elsewhere", "plugins", "cache", "market", "engineering-loop")
        self.version("0.4.9", code=7, cache=cache, age=1)
        self.version("0.4.10", code=1, cache=cache, age=2)
        code, lines = self.run_hook(os.path.join(cache, "0.4.8", "scripts", "loop_gate.py"), "main")
        self.assertEqual((code, lines), (1, ["guard 0.4.10"]))

    def test_a_windows_spelling_of_the_cache_path_finds_it_too(self):
        cache = os.path.join(self.top, "elsewhere", "plugins", "cache", "market", "engineering-loop")
        self.version("0.4.9", cache=cache)
        gone = os.path.join(cache, "0.4.8", "scripts", "loop_gate.py").replace("/", "\\")
        self.assertEqual(self.run_hook(gone)[1], ["guard 0.4.9"])

    def test_the_accounts_plugin_cache_is_looked_in_when_the_path_was_no_cache(self):
        self.version("0.4.9")
        self.assertEqual(self.run_hook(self.gone), (1, ["guard 0.4.9"]))

    def test_the_cache_of_a_moved_settings_folder_is_looked_in(self):
        settings = os.path.join(self.top, "settings")
        self.version("0.5.0", cache=os.path.join(settings, "plugins", "cache", "market", "engineering-loop"))
        code, lines = self.run_hook(self.gone, env={"CLAUDE_CONFIG_DIR": settings})
        self.assertEqual(lines, ["guard 0.5.0"])

    def test_a_version_left_behind_by_an_uninstall_is_not_the_present_place(self):
        self.version("0.4.9")
        put(os.path.join(self.cache, "0.4.9", ".orphaned_at"), "1")
        code, lines = self.run_hook(self.gone)
        self.assertEqual(code, 0, lines)
        self.assertIn("guard is gone", lines[0])

    def test_a_plugin_that_is_there_without_a_guard_that_can_run_still_refuses(self):
        root = os.path.join(self.top, "plugin")
        put(os.path.join(root, ".claude-plugin", "plugin.json"), "{}")
        missing = os.path.join(root, "scripts", "loop_gate.py")
        folder_in_place = os.path.join(self.top, "other", "scripts", "loop_gate.py")
        os.makedirs(folder_in_place)
        for gate in (missing, folder_in_place):
            for branch, expected in (("main", 0), ("loop/001-x", 1), ("project/big", 1)):
                with self.subTest(gate=gate, branch=branch):
                    code, lines = self.run_hook(gate, branch)
                    self.assertEqual(code, expected, lines)
                    self.assertIn("git-hooks install", "\n".join(lines))


if __name__ == "__main__":
    unittest.main()
