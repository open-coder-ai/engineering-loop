"""Tests for the gate's speed on a large sourced script: what one hook call keeps must not change an answer, must not
outlive the call, and must not be asked for each word again."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from test_state_integrity import StateGateBase

sys.path.insert(0, SCRIPTS)
import gate_layout2  # noqa: E402
import gate_once  # noqa: E402
import gate_trust  # noqa: E402
import loop_gate  # noqa: E402
import loop_gate_hook  # noqa: E402
import loop_paths  # noqa: E402

LINES = 4000
MANY = 500  # enough commands that reading the whole file once for each would show
GIT_LIMIT = 40  # the most git processes a sourced file of LINES lines may cost
LONG = 2000  # a text longer than this is the sourced file, not one of its commands


class Kept(StateGateBase):
    """A linked repo on a loop branch, judged as the hook judges, with the per-call answers on or off."""

    def judged(self, command, cwd=None, kept=True, extra=None):
        """Return the hook's findings for a command; without `kept`, nothing gate_once covers is remembered."""
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, {**self.env, **(extra or {})}):
            gate_trust.CACHE, loop_paths.GIT_CACHE, gate_once.CACHE = {}, {}, {} if kept else None
            try:
                return loop_gate_hook.judged(command, cwd or self.repo)
            finally:
                gate_trust.CACHE = loop_paths.GIT_CACHE = gate_once.CACHE = None

    def same(self, command, cwd=None, extra=None):
        """Assert both ways give the same findings, and return them."""
        with_cache = self.judged(command, cwd, True, extra)
        self.assertEqual(with_cache, self.judged(command, cwd, False, extra), command)
        return with_cache


@unittest.skipIf(os.name == "nt", "needs symbolic links")
class SameAnswers(Kept):
    """One command that asks about the same words from different places gets the answers it got before."""

    def setUp(self):
        """Add links, a nested repo and a worktree."""
        super().setUp()
        os.symlink(self.inner, os.path.join(self.repo, "tostate"))
        os.symlink(os.path.join(self.repo, "nowhere"), os.path.join(self.repo, "dangling"))
        self.nested = os.path.join(self.repo, "nested")
        os.makedirs(self.nested)
        self.git("init", "-q", "-b", "feature/n", repo=self.nested)
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tree = os.path.join(os.path.realpath(holder.name), "wt")
        self.git("worktree", "add", "-q", "--detach", self.tree)
        self.addCleanup(self.git, "worktree", "remove", "--force", self.tree)

    def test_the_same_word_from_two_folders(self):
        plain, state = self.repo, self.inner
        for command in (f"cd {plain} && rm status.json && cd {state} && rm status.json",
                        f"cd {state} && rm status.json && cd {plain} && rm status.json",
                        f"(cd {plain}; rm status.json); (cd {state}; rm status.json)"):
            with self.subTest(command=command[:40]):
                self.assertIn("status.json", self.same(command))

    def test_links_dots_missing_folders_other_repos_and_case(self):
        words = ["tostate/status.json", "tostate/../project/status.json", "missing/../tostate/status.json",
                 "dangling/status.json", "nested/status.json", "nested/../tostate/approval.json",
                 os.path.join(self.tree, "tostate/status.json"), "TOSTATE/status.json", "tostate/STATUS.JSON",
                 os.path.join(self.spec, "..", "project", "status.json"), "C:\\work\\status.json", "D:/status.json",
                 "~/.gitconfig", "$HOME/.gitconfig", "$PWD/tostate/status.json"]
        for word in words:
            for command in (f"rm {word}", f"cat {word} | while read f; do rm $f; done", f"f() {{ rm \"{word}\"; }}; f",
                            f"python3 -c \"open('{word}','w').write('x')\"", f"cd nested && rm {word}"):
                with self.subTest(command=command):
                    self.same(command)

    def test_git_dir_and_home_in_the_environment_or_the_line(self):
        other = {"GIT_DIR": os.path.join(self.nested, ".git")}
        for command in ("rm tostate/status.json", "git status && cat x | while read f; do rm $f; done"):
            self.same(command, extra=other)
        self.same(f"HOME={self.specs} git config --global core.pager x; git config --global core.pager x")
        self.same("rm ~/.gitconfig", extra={"HOME": self.repo})

    def test_a_sourced_script_with_changes_of_folder(self):
        write(self.repo, "lib.sh", f"rm status.json\ncd {self.inner}\nrm status.json\nwhile read f; do cp x $f; done\n")
        self.assertIn("status.json", self.same("source lib.sh && true"))


class KeptForOneCallOnly(Kept):
    """What a call keeps is asked again by the next one, and by a changed environment in the same one."""

    def hook(self, command):
        """Run the hook's entry point on a Bash call and say whether it refused."""
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": self.repo})
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, self.env), mock.patch.object(loop_gate_hook, "stdin_text", lambda: payload), \
                mock.patch.object(loop_gate_hook, "deny") as deny:
            loop_gate_hook.hook_judged()
        self.assertIsNone(gate_once.CACHE)
        return deny.called

    @unittest.skipIf(os.name == "nt", "needs symbolic links")
    def test_a_link_pointed_elsewhere_between_two_calls(self):
        link = os.path.join(self.repo, "link")
        os.makedirs(os.path.join(self.repo, "plain"))
        os.symlink(os.path.join(self.repo, "plain"), link)
        self.assertFalse(self.hook("rm link/status.json"))
        os.remove(link)
        os.symlink(self.inner, link)
        self.assertTrue(self.hook("rm link/status.json"))

    def test_a_home_changed_within_one_call_is_read_again(self):
        gate_once.CACHE = {}
        self.addCleanup(setattr, gate_once, "CACHE", None)
        seen = []
        for home in (self.repo, self.specs):
            with mock.patch.dict(os.environ, {"HOME": home}):
                seen.append(gate_layout2.account_places())
                self.assertIn(os.path.join(home, ".gitconfig"), seen[-1])
        self.assertNotEqual(seen[0], seen[1])


class Counted(Kept):
    """A sourced file of thousands of lines: a count of the work, never a time."""

    def script(self, lines=LINES):
        """Write lib.sh, whose words name folders that exist, do not, and lie outside the repo."""
        forms = ("ls src/d{n}/file_{n}", "test -e docs/../missing_{n}/x && echo ok_{n}", "nvm_{n}() {{ cat \"$1\" ; }}",
                 "printf '%s' ../other_{n}", "cat list_{n} | while read line; do mkdir -p out_{n}; done")
        write(self.repo, "lib.sh", "".join(forms[n % len(forms)].format(n=n) + "\n" for n in range(lines)))

    def test_a_large_script_sourced_before_a_read_of_a_file_passes(self):
        self.script()
        self.assertEqual(self.judged(f'. "$NVM_DIR/lib.sh"; head -5 {os.path.join(SCRIPTS, "loop_gate.py")}',
                                     extra={"NVM_DIR": self.repo}), "")

    def test_git_is_asked_a_few_times_not_once_a_word(self):
        self.script()
        calls, real = [], loop_paths.run_git_in

        def counted(repo, args, **options):
            calls.append((repo, tuple(args)))
            return real(repo, args, **options)
        with mock.patch.object(loop_paths, "run_git_in", counted):
            self.judged("source lib.sh && true")
        self.assertLessEqual(len(calls), GIT_LIMIT, sorted(set(calls))[:GIT_LIMIT])

    def test_the_whole_file_is_not_read_again_for_each_of_its_commands(self):
        self.script(MANY)
        whole, real = [], gate_layout2.quoted

        def counted(text):
            whole.extend([1] if len(text) > LONG else [])
            return real(text)
        with mock.patch.object(gate_layout2, "quoted", counted):
            self.judged("source lib.sh && true")
        self.assertLessEqual(len(whole), GIT_LIMIT)


if __name__ == "__main__":
    unittest.main()
