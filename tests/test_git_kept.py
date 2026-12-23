"""Within one gate hook call git is asked each question once, and no other way than a read is ever kept."""
import os
import subprocess
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, SYMLINKS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import check_tests_locked_git as locked  # noqa: E402
import gate_readings  # noqa: E402
import loop_gate_hook  # noqa: E402
import loop_gate_hookio  # noqa: E402
import loop_paths  # noqa: E402
import loop_paths_kept  # noqa: E402
import quick_late  # noqa: E402

READS = (["rev-parse", "HEAD"], ["ls-tree", "-r", "HEAD"], ["symbolic-ref", "--quiet", "HEAD"], ["remote"],
         ["remote", "get-url", "origin"], ["config", "--get", "user.name"], ["config", "-z", "--list"],
         ["config", "push.default"], ["config", "--type=bool", "rebase.updateRefs"], ["var", "GIT_EDITOR"],
         ["-c", "a.b=c", "config", "--get", "a.b"], ["show-ref"], ["hash-object", "--stdin"], ["cat-file", "blob", "a" * 40], ["diff", "--name-only"])
OTHERS = (["update-ref", "refs/heads/x", "HEAD"], ["symbolic-ref", "HEAD", "refs/heads/x"],
          ["symbolic-ref", "-d", "HEAD"], ["config", "user.name", "x"], ["config", "--unset", "user.name"],
          ["config", "--get", "a.b", "--add"], ["config", "--file", "f", "a.b", "v"], ["config", "a.b", "--type=bool", "v"],
          ["config", "--add", "a.b"], ["-c", "a.b=c", "update-ref", "x", "y"], ["remote", "add", "o", "u"], ["remote", "set-url", "o", "u"],
          ["hash-object", "-w", "--stdin-paths"], ["diff", "--output=x"], ["log", "--output", "x"], ["fetch"],
          ["push"], ["commit"], ["add", "-A"], ["checkout", "x"], ["reset"], ["branch", "x"], ["tag", "x"], [])


class Asked:
    """A stand-in git run that counts its calls and answers with the count."""

    def __init__(self):
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return subprocess.CompletedProcess(["git"], 0, str(self.calls), "")


class Forms(unittest.TestCase):
    """Which forms are kept."""

    def test_a_read_form_is_a_read_and_every_other_form_is_not(self):
        for args in READS:
            self.assertTrue(loop_paths_kept.reads(args), args)
        for args in OTHERS:
            self.assertFalse(loop_paths_kept.reads(args), args)

    def test_one_question_is_run_once_and_another_folder_environment_or_option_is_another_question(self):
        cache, run = {}, Asked()

        def ask(repo="r", args=("rev-parse", "HEAD"), **options):
            return loop_paths_kept.once(cache, repo, list(args), run, **options).stdout

        self.assertEqual((ask(), ask(), ask(timeout=5)), ("1", "1", "1"))
        self.assertEqual(ask(repo="other"), "2")
        self.assertEqual(ask(flags=["-c", "a.b=c"]), "3")
        self.assertEqual(ask(env={"A": "1"}), "4")
        self.assertEqual(ask(extra={"A": "1"}), "5")
        self.assertEqual(ask(text=True), "6")
        with mock.patch.dict(os.environ, {"EL_OTHER": "1"}):
            self.assertEqual(ask(), "7")
        self.assertEqual(ask(), "1")

    def test_a_call_with_input_or_an_open_stdin_or_no_cache_is_run_every_time(self):
        cache, run = {}, Asked()
        for options in ({"input": b"x"}, {"stdin": subprocess.PIPE}):
            loop_paths_kept.once(cache, "r", ["cat-file", "--batch"], run, **options)
            loop_paths_kept.once(cache, "r", ["cat-file", "--batch"], run, **options)
        loop_paths_kept.once(None, "r", ["rev-parse"], run)
        loop_paths_kept.once(None, "r", ["rev-parse"], run)
        self.assertEqual((run.calls, cache), (6, {}))

    def test_a_form_that_may_change_the_repo_empties_the_cache_and_a_scratch_hash_does_not(self):
        cache, run = {("kept",): 1}, Asked()
        loop_paths_kept.once(cache, "r", ["hash-object", "-w", "--stdin-paths"], run,
                             extra={"GIT_OBJECT_DIRECTORY": "d"})
        self.assertIn(("kept",), cache)
        loop_paths_kept.once(cache, "r", ["update-ref", "refs/heads/x", "HEAD"], run)
        self.assertEqual(cache, {})


class AfterTheVerdict(RepoCase):
    """The hook seals and saves after its verdict, through writes the runner never sees: nothing kept answers there."""

    def head(self):
        done = loop_paths.run_in(self.repo, ["rev-parse", "HEAD"], capture_output=True, text=True, check=False)
        return done.stdout.strip()

    def test_a_second_save_sees_the_firsts_change_and_the_next_call_starts_empty(self):
        seen = []

        def at_stage(payload, command, repo):
            for name in ("one.txt", "two.txt"):  # two saves, each committed by a process of its own
                seen.append(self.head())
                write(self.repo, name, name)
                seen.append(self.commit(name))
            seen.append(self.head())

        with mock.patch.object(loop_paths, "GIT_CACHE", {}), mock.patch.object(quick_late, "at_stage", at_stage):
            before = self.head()
            loop_gate_hook.late_end({}, "", self.repo)
            self.assertEqual(loop_paths.GIT_CACHE, {})
            self.assertEqual(self.head(), seen[-1])
        self.assertEqual((seen[0], seen[2], seen[4]), (before, seen[1], seen[3]))


class KeptSteps(RepoCase):
    """The person-step check takes the steps of the verdict's first reading of the same command, and no other's."""

    STEP = f"python3 {os.path.join(SCRIPTS, 'check_backlog.py')} approve folder --by Pat"

    def read(self, command, kept):
        with mock.patch.object(loop_paths, "GIT_CACHE", kept), \
                mock.patch.object(loop_gate_hookio, "Judge", wraps=loop_gate_hookio.Judge) as readings:
            return loop_gate_hookio.person_steps(command, self.repo), readings.call_count

    def test_after_the_verdict_the_steps_are_those_a_fresh_reading_finds_and_none_is_made(self):
        for command in (self.STEP, f"true && {self.STEP}", "git status", f"bash -c '{self.STEP}'"):
            fresh, made = self.read(command, None)
            self.assertEqual(made, 1, command)
            kept = {}
            with mock.patch.object(loop_paths, "GIT_CACHE", kept):
                loop_gate_hook.judge(command, self.repo)
            self.assertEqual(self.read(command, kept), (fresh, 0), command)
        self.assertEqual(len(self.read(self.STEP, None)[0]), 1)

    def test_another_command_or_folder_and_git_bashs_reading_are_read_anew(self):
        kept = {}
        with mock.patch.object(loop_paths, "GIT_CACHE", kept):
            loop_gate_hook.judge("git status", self.repo)
            self.assertEqual(self.read(self.STEP, kept)[1], 1)
            kept.clear()
            with gate_readings.as_git_bash():
                loop_gate_hookio.keep_steps(self.STEP, self.repo, mock.Mock(steps=[]))
        self.assertEqual(kept, {})


class Repo(RepoCase):
    """The same through loop_paths.run_in on a real repository."""

    def ask(self, *args):
        return loop_paths.run_in(self.repo, list(args), capture_output=True, text=True, check=False).stdout.strip()

    def test_a_second_ask_starts_no_git_and_a_ref_changed_through_the_runner_is_seen(self):
        with mock.patch.object(loop_paths, "GIT_CACHE", {}), \
                mock.patch.object(loop_paths, "run_git_in", wraps=loop_paths.run_git_in) as runs:
            first = self.ask("rev-parse", "HEAD")
            self.assertEqual((self.ask("rev-parse", "HEAD"), runs.call_count), (first, 1))
            write(self.repo, "more.txt", "more\n")
            second = self.commit("more")  # outside the runner: only the call's own answers are kept
            self.assertEqual(self.ask("rev-parse", "HEAD"), first)
            self.ask("update-ref", "refs/heads/other", second)
            self.assertEqual(self.ask("rev-parse", "HEAD"), second)

    def test_outside_a_hook_call_nothing_is_kept(self):
        first = self.ask("rev-parse", "HEAD")
        write(self.repo, "more.txt", "more\n")
        self.assertNotEqual(self.commit("more"), first)
        self.assertNotEqual(self.ask("rev-parse", "HEAD"), first)

    def names(self):
        write(self.repo, "tests/one.py", "one\n")
        write(self.repo, "tests/two words.py", "two\n")
        write(self.repo, "tests/deep/three.py", "three\n")
        self.commit("tests")
        return ["tests/one.py", "tests/two words.py", "tests/deep/three.py", "tests/none.py", "tests", "tests/deep",
                "tests//one.py", "./tests/one.py", "tests/*.py"]

    def same_as_one_by_one(self, names):
        self.assertEqual(locked.digests_at(self.repo, "HEAD", names),
                         {name: locked.digest_at(self.repo, "HEAD", name) for name in names})
        self.assertEqual(locked.digests_staged(self.repo, names),
                         {name: locked.digest_staged(self.repo, name) for name in names})

    def test_the_batched_digests_answer_as_the_single_ones_do(self):
        names = self.names()
        self.same_as_one_by_one(names)
        self.assertEqual(sum(value is not None for value in locked.digests_at(self.repo, "HEAD", names[:3]).values()), 3)
        write(self.repo, "tests/one.py", "staged\n")
        self.git("add", "tests/one.py")
        self.same_as_one_by_one(names)
        with mock.patch.object(locked, "NAMES_CHARS", 20):
            self.same_as_one_by_one(names)

    @SYMLINKS
    def test_a_link_has_no_digest_in_the_batch_either(self):
        self.names()
        os.symlink("one.py", os.path.join(self.repo, "tests", "link.py"))
        self.commit("link")
        self.same_as_one_by_one(["tests/link.py", "tests/one.py"])
        self.assertIsNone(locked.digests_at(self.repo, "HEAD", ["tests/link.py"])["tests/link.py"])

    def test_three_locked_files_take_one_listing_and_one_read(self):
        names = self.names()[:3]
        with mock.patch.object(locked, "git_run", wraps=locked.git_run) as runs:
            locked.digests_at(self.repo, "HEAD", names)
        self.assertEqual([call.args[1][0] for call in runs.call_args_list], ["ls-tree", "cat-file"])


if __name__ == "__main__":
    unittest.main()
