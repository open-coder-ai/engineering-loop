"""EL-GATE: the refusals the first real run met that were wrong or unhelpful, each pinned.

A line-range sed print of a plugin file is a read; any other sed on it is still a write. A refusal for time says not to
send the command again, and where the hook's time went. A $(...) refusal says what to write instead.
"""
import io
import json
import os
import builtins
import collections
import subprocess
import sys
import shutil
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

import test_gate_plugin_reach as reach
from gate_patch import patch_gate
from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_base  # noqa: E402
import gate_base_clock  # noqa: E402
import gate_sed  # noqa: E402
import gate_trust  # noqa: E402
import check_tests_locked_git  # noqa: E402
import gate_unread  # noqa: E402
import loop_paths  # noqa: E402
import person_step  # noqa: E402
import loop_paths_kept  # noqa: E402
import loop_gate  # noqa: E402
import loop_gate_hook  # noqa: E402


class SedPrintsOfThePlugin(reach.PluginReach):
    """A sed that only prints a line range of a plugin file reads it; every other sed on it writes or may write.

    The checkout and plugin root are the ones test_gate_plugin_reach builds; its own tests are not run again here."""

    def test_a_line_range_print_of_a_plugin_file_is_a_read(self):
        for command in (f"sed -n '1,40p' {self.root}/skills/rules/findings-format.md",
                        f"sed -n 5p {self.script}", f"sed -n '10,$p' {self.script}", f"sed --quiet 1,3p {self.script}",
                        f"sed -n -n 1p {self.script}", f"sed 1,3p {self.script}",
                        f"sed -n '1,40p' {self.script} | head -3"):
            self.assertFalse(self.refused(command), command)

    def test_every_other_sed_on_a_plugin_file_is_still_refused(self):
        for command in (f"sed -i s/gate/x/ {self.script}", f"sed -n -i 1p {self.script}", f"sed -ni 1p {self.script}",
                        f"sed --in-place 1p {self.script}", f"sed --in-place=.bak -n 1p {self.script}",
                        f"sed -n '1w out.txt' {self.script}", f"sed -n '1,3p;w out.txt' {self.script}",
                        f"sed -n -e 1p {self.script}", f"sed -f {self.script} README.md", f"sed -s 1p {self.script}",
                        f"sed -n '1e touch x' {self.script}", f"sed s/a/b/w {self.script}",
                        f"sed -n 1p -- {self.script} --in-place", f"sed -n 1p {self.script} -i",
                        f"sed -n '$!p' {self.script}", f"sed -n p {self.script}",
                        f"sed -n 1,3p {self.script} > {self.script}", f"sed -n 1p README.md > {self.script}"):
            self.assertTrue(self.refused(command), command)

    def test_the_print_shape_is_exact(self):
        self.assertTrue(gate_sed.prints_only(["-n", "1,40p", "a.md"]))
        self.assertTrue(gate_sed.prints_only(["--silent", "$p", "a.md", "b.md"]))
        self.assertTrue(gate_sed.prints_only(["-n", "/x/p", "a.md"]))  # a matched range is printed, nothing else
        self.assertTrue(gate_sed.prints_only(["-nE", "1p", "a.md"]))
        for args in ([], ["-n"], ["-n", "1,40p", "-i", "a.md"], ["-n", "-e", "1p", "a.md"], ["-i", "1p", "a.md"],
                     ["-n", "1,40pw", "a.md"], ["-n", "1,40p;1d", "a.md"], ["-n", "/x/w a.md"],
                     ["-n", "1~2p", "a.md"], ["-ni", "1p", "a.md"]):
            self.assertFalse(gate_sed.prints_only(args), args)


for _name in [name for name in dir(reach.PluginReach) if name.startswith("test_")]:
    setattr(SedPrintsOfThePlugin, _name, None)  # the base class's tests run in its own module, not again here

def refusal_of(command, cwd, clock=None, **env):
    """Return the hook's refusal text (empty when it said nothing) and the answer's deny ids for a Bash command."""
    payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": cwd,
                          "tool_input": {"command": command}})
    out, ids = io.StringIO(), []
    with patch_gate("stdin_text", return_value=payload), redirect_stdout(out), \
            mock.patch.object(loop_gate_hook, "mark_hook_seen", lambda *a, denied=None, **k: ids.extend(denied or [])), \
            mock.patch.dict(os.environ, {gate_unread.ITEM_SESSION: "1", **env}):
        loop_gate.hook()
    said = out.getvalue()
    return (json.loads(said)["hookSpecificOutput"]["permissionDecisionReason"] if said else ""), ids


class TimeoutRefusal(unittest.TestCase):
    """A refusal for time tells the agent what to do instead, says where the time went, and is counted as a timeout."""

    def setUp(self):
        """A scratch folder on a loop branch, so the gate judges there."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = os.path.realpath(folder.name)
        for args in (("init", "-q", "-b", "loop/001-x"), ("-c", "user.name=a", "-c", "user.email=a@b", "commit",
                                                          "-q", "--allow-empty", "-m", "i")):
            os.system(f"git -C '{self.repo}' {' '.join(args)}")

    def test_the_text_says_not_to_resend_and_to_pass_a_file(self):
        self.assertIn("Do not send this command again", loop_gate_hook.TIMEOUT_ADVICE)
        self.assertIn("Write tool", loop_gate_hook.TIMEOUT_ADVICE)

    def test_a_command_that_runs_out_of_the_hooks_time_is_counted_as_a_timeout_and_names_the_phase(self):
        def slow(command, folder):
            """Spend the hook's clock the way a stuck git call does, then fail as the clock does."""
            with gate_base_clock.phase("git and other programs"):
                gate_base.CLOCK["deadline"] = time.monotonic() - 1
                time.sleep(0.06)
            gate_base.CLOCK["expired"] = True
            raise gate_base.OutOfTime("the hook's time is used up")

        with mock.patch.object(loop_gate_hook, "judged", slow), mock.patch.object(loop_gate_hook, "watching",
                                                                                  lambda folder: True):
            said, ids = refusal_of("python3 x.py <<'EOF'\nhello\nEOF", self.repo)
        self.assertIn("could not finish checking", said)
        self.assertIn("Do not send this command again", said)
        self.assertIn("git and other programs 0.", said)
        self.assertEqual(ids, ["timeout"])

    def test_a_clock_spent_before_the_answer_gives_the_same_advice(self):
        def spent(command, folder):
            """Return no findings but mark the clock spent, as a swallowed TimeoutExpired does."""
            gate_base.CLOCK["expired"] = True
            return ""

        with mock.patch.object(loop_gate_hook, "judged", spent):
            said, ids = refusal_of("git status", self.repo)
        self.assertIn("ran out of time", said)
        self.assertIn("Do not send this command again", said)
        self.assertEqual(ids, ["timeout"])

    def late_question(self):
        """Run a question past its own 1 s limit and swallow the timeout, as gh's caller does."""
        try:
            gate_base.run_in_time([sys.executable, "-c", "import time; time.sleep(5)"], timeout=1,
                                  capture_output=True)
        except subprocess.TimeoutExpired:
            pass

    def test_a_question_past_its_own_limit_is_still_refused_and_the_words_name_it_not_the_hooks_time(self):
        def swallowed(command, folder):
            self.late_question()
            return ""

        def raised(command, folder):
            self.late_question()
            raise gate_base.OutOfTime("the hook's time is used up")

        for stand_in in (swallowed, raised):
            with mock.patch.object(loop_gate_hook, "judged", stand_in), \
                    mock.patch.object(loop_gate_hook, "watching", lambda folder: True):
                said, ids = refusal_of("git status", self.repo)
            self.assertIn("refused. One question the gate asked did not answer in time (python", said)
            self.assertIn(", 1 s), so it could not finish checking. Try the command once more", said)
            self.assertNotIn("time.sleep", said)
            self.assertNotIn("Do not send this command again", said)
            self.assertEqual(ids, ["timeout"])

    def test_a_hook_that_has_spent_its_time_keeps_its_words_after_a_late_question(self):
        def spent(command, folder):
            self.late_question()
            gate_base.CLOCK["deadline"] = time.monotonic() - 1
            return ""

        with mock.patch.object(loop_gate_hook, "judged", spent):
            said, _ = refusal_of("git status", self.repo)
        self.assertIn("ran out of time", said)
        self.assertIn("Do not send this command again", said)

    def test_a_question_is_named_by_its_program_and_verb_only(self):
        for command, name in ((["C:\\gh\\gh.exe", "pr", "view", "secret-branch", "--json", "x"], "gh pr view"),
                              (["gh", "api", "repos/o/r?token=abc"], "gh api"),
                              (["/usr/bin/git", "-C", "/p", "-c", "a.b=token", "rev-parse", "HEAD"], "git rev-parse"),
                              (["npm", "run", "token"], "npm"), ("curl -H token", "a shell command")):
            self.assertEqual(gate_base_clock.asked(command), name, command)

    def test_the_hooks_seconds_are_one_deadline_so_a_late_cheap_call_gets_what_is_left(self):
        """The 0.033 s of the trial was the time left, not the time a call took: say so in the text's numbers."""
        with gate_base.within(40):
            gate_base.CLOCK["deadline"] = time.monotonic() + 0.033
            with self.assertRaises(Exception) as caught:
                gate_base.run_in_time(["python3", "-c", "import time; time.sleep(2)"])
            self.assertTrue(gate_base.CLOCK["expired"], caught.exception)


class LongCommandsAreDecidedFast(unittest.TestCase):
    """A 4,000-character save-findings heredoc is decided in well under a second, and allowed."""

    def test_a_long_quoted_heredoc_is_allowed_in_well_under_a_second(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        body = "\n".join(f"- finding {n}: it's `x` in a/b.py:{n}, \"quoted\" and {{braced}}" for n in range(80))
        command = (f"python3 \"{SCRIPTS}/collect_run_summary.py\" save-findings spec "
                   f"spec/.run/handoff/T01/findings-review.md <<'EOF'\n{body}\nEOF")
        self.assertGreater(len(command), 4000)
        main, seen, running = threading.get_ident(), collections.Counter(), threading.Event()

        def sample():
            """Note where the main thread is every 5 ms, so a run over the bound says where its time went."""
            while not running.wait(0.005):
                frame = sys._current_frames().get(main)
                while frame is not None:  # every frame up the stack, so the plugin's own function shows with its callers
                    if "scripts" in frame.f_code.co_filename:
                        seen[f"{os.path.basename(frame.f_code.co_filename)}:{frame.f_code.co_name}"] += 1
                    frame = frame.f_back

        watcher = threading.Thread(target=sample, daemon=True)
        watcher.start()
        began = time.monotonic()
        said, ids = refusal_of(command, folder)
        took = time.monotonic() - began
        running.set()
        watcher.join()
        self.assertLess(took, 1.0, f"{took:.2f} s; samples of 5 ms by plugin function: {seen.most_common(14)}")
        self.assertEqual((said, ids), ("", []))


class ProcessStartsAreNotSpent(unittest.TestCase):
    """The hook spends no process start on a question git must answer 'no repo' to, and still asks git wherever a repo
    may be: a Windows runner spent four seconds of a long command on four such starts."""

    def starts(self, folder, command="ls"):
        """Return how many processes the hook started for a command in a folder, and the refusal text."""
        started = []
        real = subprocess.Popen.__init__

        def counting(this, args, *more, **options):
            """Count the start, then make it."""
            started.append(args)
            real(this, args, *more, **options)

        with mock.patch.object(subprocess.Popen, "__init__", counting):
            said, _ = refusal_of(command, folder)
        return len(started), said

    def test_a_folder_outside_every_repo_starts_no_git_and_the_command_passes(self):
        with tempfile.TemporaryDirectory() as folder:
            count, said = self.starts(os.path.realpath(folder), "echo hello")
        self.assertEqual((count, said), (0, ""))

    def test_a_repo_is_still_asked_and_its_rules_still_refuse(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = os.path.realpath(folder)
            subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
            count, said = self.starts(repo, "git push origin main")
        self.assertGreater(count, 0)
        self.assertIn("refused", said)

    def test_only_a_folder_with_no_repo_sign_up_the_tree_is_answered_without_git(self):
        with tempfile.TemporaryDirectory() as folder:
            top = os.path.realpath(folder)
            plain, bare, linked = (os.path.join(top, name) for name in ("plain", "bare", "linked"))
            os.makedirs(os.path.join(plain, "deep"))
            subprocess.run(["git", "init", "-q", "--bare", bare], check=True)
            os.makedirs(linked)
            with open(os.path.join(linked, ".git"), "w", encoding="utf-8") as handle:
                handle.write("gitdir: ../elsewhere\n")
            ask = ["rev-parse", "--show-toplevel"]
            failure = loop_paths_kept.outside_a_repo(os.path.join(plain, "deep"), ask)
            self.assertEqual(failure.returncode, 128)
            self.assertIn("not a git repository", failure.stderr)
            self.assertIsNotNone(loop_paths_kept.outside_a_repo(os.path.join(plain, "deep"), ["symbolic-ref", "HEAD"]))
            for sign in (bare, linked):
                self.assertIsNone(loop_paths_kept.outside_a_repo(sign, ask), sign)
            self.assertIsNone(loop_paths_kept.outside_a_repo(os.path.join(plain, "deep"), ["config", "--get", "x"]))
            self.assertIsNone(loop_paths_kept.outside_a_repo(os.path.join(plain, "deep"), ["rev-parse", "--sq-quote", "a"]))
            with mock.patch.dict(os.environ, {"GIT_DIR": bare}):
                self.assertIsNone(loop_paths_kept.outside_a_repo(os.path.join(plain, "deep"), ask))
            with mock.patch.dict(os.environ, {"PATH": os.path.join(top, "no-programs-here")}):
                self.assertIsNone(loop_paths_kept.outside_a_repo(os.path.join(plain, "deep"), ask))  # no git: it fails


class AnswersGitGaveAreKept(unittest.TestCase):
    """A path's mode and blob at a full commit id, and a config's parsed pairs, are asked of git once."""

    def test_a_commit_ids_path_is_read_once_and_a_name_that_moves_is_read_each_time(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = os.path.realpath(folder)
            subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
            with open(os.path.join(repo, "a.txt"), "w", encoding="utf-8") as handle:
                handle.write("a\n")
            subprocess.run(["git", "-C", repo, "add", "."], check=True)
            subprocess.run(["git", "-C", repo, "-c", "user.name=a", "-c", "user.email=a@b", "commit", "-q", "-m", "i"],
                           check=True)
            commit = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], capture_output=True, text=True,
                                    check=True).stdout.strip()
            real, runs = check_tests_locked_git.git_run, []

            def counting(*args, **options):
                """Count the call, then make it."""
                runs.append(args)
                return real(*args, **options)

            with mock.patch.object(check_tests_locked_git, "git_run", counting):
                first = check_tests_locked_git.mode_and_blob_at(repo, commit, "a.txt")
                again = check_tests_locked_git.mode_and_blob_at(repo, commit, "a.txt")
                absent = [check_tests_locked_git.mode_and_blob_at(repo, commit, "b.txt") for _ in range(2)]
                moving = [check_tests_locked_git.mode_and_blob_at(repo, "HEAD", "a.txt") for _ in range(2)]
            self.assertEqual(first, again)
            self.assertEqual(first[0], "100644")
            self.assertEqual(absent, [(None, None)] * 2)
            self.assertEqual(len(runs), 1 + 1 + 2)  # a.txt once, b.txt once (absent is as fixed as present), HEAD twice

    def test_a_config_is_parsed_once_and_one_that_changed_is_parsed_again(self):
        loop_paths.parsed_config.kept.clear()
        started = []
        real = loop_paths.RAW_RUN

        def counting(*args, **options):
            """Count the start, then make it."""
            started.append(args)
            return real(*args, **options)

        with mock.patch.object(loop_paths, "RAW_RUN", counting):
            one = loop_paths.parsed_config(b"[user]\n\tname = a\n")
            same = loop_paths.parsed_config(b"[user]\n\tname = a\n", "config.worktree")
            other = loop_paths.parsed_config(b"[user]\n\tname = b\n")
            broken = [loop_paths.parsed_config(b"[user\n") for _ in range(2)]
        self.assertEqual((one, same), ([("user.name", "a")], [("user.name", "a")]))
        self.assertEqual(other, [("user.name", "b")])
        self.assertEqual(broken, [None, None])
        self.assertEqual(len(started), 3)


class TheHomeForGrantsIsAskedCheaply(unittest.TestCase):
    """person_step.home runs for every word of a command: on Windows a pwd import tried each time was most of the
    1.2 s of the long heredoc, so it is tried once, and the home it answers is the same."""

    def test_a_missing_pwd_module_falls_back_to_the_home_folder_and_is_never_imported_again(self):
        asked, real = [], builtins.__import__

        def counting(name, *args, **options):
            """Note an import of pwd, then make it."""
            asked.append(name) if name == "pwd" else None
            return real(name, *args, **options)

        env = {name: value for name, value in os.environ.items() if name != "ENGINEERING_LOOP_HOME"}
        with mock.patch.object(person_step, "pwd", None), mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(builtins, "__import__", counting):
            homes = {person_step.home() for _ in range(50)}
        self.assertEqual(homes, {os.path.join(os.path.expanduser("~"), ".engineering-loop")})
        self.assertEqual(asked, [])

    @unittest.skipUnless(person_step.pwd, "this system has no password database")
    def test_the_account_home_still_comes_from_the_password_database_and_not_from_home(self):
        env = {name: value for name, value in os.environ.items() if name != "ENGINEERING_LOOP_HOME"}
        with mock.patch.dict(os.environ, {**env, "HOME": "/planted"}, clear=True):
            self.assertEqual(person_step.home(),
                             os.path.join(person_step.pwd.getpwuid(os.getuid()).pw_dir, ".engineering-loop"))


class SubstitutionAdvice(unittest.TestCase):
    """The $(...) refusals stay, and each says what to write instead."""

    def test_a_command_substitution_is_still_refused_and_names_the_substitute(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        said, _ = refusal_of('git commit -m "$(cat msg.txt)"', folder)
        self.assertIn("refused", said)
        self.assertIn("run the inner command first", said)
        self.assertIn("git commit -F", said)
        said, _ = refusal_of("cat <(ls)", folder)
        self.assertIn("run the inner command first", said)

    def test_every_unreadable_command_reason_carries_the_instead_line(self):
        self.assertIn("run the inner command first", gate_unread.REFUSAL)
        self.assertIn("run the inner command first", gate_base.WRITE_OUT)
        self.assertIn("git commit -F", gate_base.WRITE_OUT)


if __name__ == "__main__":
    unittest.main()
