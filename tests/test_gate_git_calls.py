"""Tests for B5: the gate asks git each question once per hook call, so a long command fits the hook's time; the
caches never outlive one call; an item session may not run preflight.py repo."""
import collections
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from test_state_integrity import StateGateBase

sys.path.insert(0, SCRIPTS)
import gate_trust  # noqa: E402
import loop_gate  # noqa: E402
from gate_patch import patch_gate
import loop_paths  # noqa: E402

SLOW_GIT = """#!{python}
import os, subprocess, sys, time
with open(os.environ["SLOW_GIT_LOG"], "a", encoding="utf-8") as log:
    log.write(" ".join(sys.argv[1:]).replace("\\n", " ") + "\\n")
time.sleep(float(os.environ.get("SLOW_GIT_SECONDS", "0")))
sys.exit(subprocess.run([{git!r}, *sys.argv[1:]], check=False).returncode)
"""
LONG = " && ".join(f"git status --short && ls src{n} && python3 -m unittest tests.test_{n}" for n in range(15))
CALL_LIMIT = 10  # the most git calls a long command may cost in one hook call
GIT_COST = 3.0  # seconds of the hook's clock one git call is charged in the slow-git test
BUDGET = 45  # the hook's budget in that test: CALL_LIMIT * GIT_COST = 30 s of it is git, 15 s is headroom
HEREDOC = "python3 - <<'PY'\n" + "".join(f"import os\nprint(os.getcwd(), {n})\n" for n in range(40)) + "PY"


@unittest.skipIf(os.name == "nt", "the slow git stand-in is a POSIX script")
class GitCallsPerHook(StateGateBase):
    """A linked production repo on a loop branch, with a git on PATH that notes each call and can be slow."""

    def setUp(self):
        """Put the noting git first on PATH."""
        super().setUp()
        tools = tempfile.TemporaryDirectory()
        self.addCleanup(tools.cleanup)
        path = write(tools.name, "git", SLOW_GIT.format(python=sys.executable, git=shutil.which("git")))
        os.chmod(path, 0o755)
        self.log = os.path.join(tools.name, "git.log")
        self.env = {**self.env, "PATH": tools.name + os.pathsep + os.environ["PATH"], "SLOW_GIT_LOG": self.log}

    def clock(self, cost):
        """Return a monotonic clock that runs `cost` seconds ahead for every git call the stand-in has noted, so a slow
        git is charged to the hook's time without sleeping, and a loaded machine cannot change what it is charged."""
        real = time.monotonic

        def monotonic():
            """Real time plus the cost of the git calls made so far."""
            try:
                with open(self.log, encoding="utf-8") as handle:
                    return real() + cost * len(handle.read().splitlines())
            except OSError:
                return real()
        return monotonic

    def hook(self, command, seconds="0", git_cost=0.0):
        """Run the hook in this process on a Bash call; return (the parsed answer or None, the git calls it made).
        `seconds` makes each git really sleep; `git_cost` charges each git call to the hook's clock without sleeping."""
        with open(self.log, "w", encoding="utf-8"):
            pass
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                   "cwd": self.repo}
        out = io.StringIO()
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, {**self.env, "SLOW_GIT_SECONDS": seconds}), \
                mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), contextlib.redirect_stdout(out), \
                mock.patch("time.monotonic", self.clock(git_cost) if git_cost else time.monotonic):
            loop_gate.main(["hook"])
        with open(self.log, encoding="utf-8") as handle:
            calls = handle.read().splitlines()
        return (json.loads(out.getvalue()) if out.getvalue().strip() else None), calls

    def test_B5_each_git_question_is_asked_once_in_one_hook_call(self):
        for command in ("git status", LONG, HEREDOC):
            with self.subTest(command=command[:30]):
                answer, calls = self.hook(command)
                self.assertIsNone(answer)
                repeated = {call: count for call, count in collections.Counter(calls).items() if count > 1}
                self.assertEqual(repeated, {})

    def test_B5_a_long_command_asks_git_a_bounded_number_of_times(self):
        """Property 1, with no slow git and the hook's real budget: the count does not depend on how fast git is."""
        answer, calls = self.hook(LONG)
        self.assertIsNone(answer)
        self.assertLessEqual(len(calls), CALL_LIMIT)

    def test_B5_a_long_command_with_a_slow_git_is_judged_within_the_hooks_time(self):
        """Property 2: every git call costs GIT_COST seconds of the hook's clock (charged, not slept), so the bounded
        number of calls costs at most CALL_LIMIT * GIT_COST = 30 s of a 45 s budget. The 15 s left is for the hook's own
        work, which takes well under 1 s unloaded, so load cannot spend it; a gate that asked git 16 times or more
        (16 * 3 = 48 s) would run out of time and be refused, and this test would fail."""
        with patch_gate("HOOK_BUDGET", BUDGET):
            answer, calls = self.hook(LONG, git_cost=GIT_COST)
        self.assertIsNone(answer, answer and answer.get("hookSpecificOutput", answer))
        self.assertLessEqual(len(calls), CALL_LIMIT)

    def test_B5_a_hook_whose_time_runs_out_still_refuses_what_it_could_not_check(self):
        with patch_gate("HOOK_BUDGET", 1):
            answer, _ = self.hook(LONG + " && git commit -m x", seconds="0.5")
        self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("Engineering loop: refused", answer["hookSpecificOutput"]["permissionDecisionReason"])


class OneCall(StateGateBase):
    """What a hook call leaves behind, and what it refuses an item session."""

    def judged(self, command, env=None):
        """Run hook_judged in this process on a Bash call; return the parsed answer or None."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                   "cwd": self.repo}
        out = io.StringIO()
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, {**self.env, **(env or {})}), \
                mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), contextlib.redirect_stdout(out):
            loop_gate.hook_judged()
        return json.loads(out.getvalue()) if out.getvalue().strip() else None

    def test_B5_no_cache_outlives_a_hook_call_that_returns_or_raises(self):
        self.judged("git status")
        self.assertEqual((loop_paths.GIT_CACHE, gate_trust.CACHE), (None, None))

        def broken(*_):
            """Fail where nothing inside the hook catches it."""
            raise KeyboardInterrupt

        with patch_gate("mark_hook_seen", side_effect=broken):
            with self.assertRaises(KeyboardInterrupt):
                self.judged("git status")
        self.assertEqual((loop_paths.GIT_CACHE, gate_trust.CACHE), (None, None))

    def test_B5_an_item_session_may_not_run_preflight_repo(self):
        script = os.path.join(SCRIPTS, "preflight.py")
        item = {"ENGINEERING_LOOP_ITEM_SESSION": "1"}
        for command in (f"python3 {script} repo {self.inner}", f"cd {self.repo} && python {script} --gh gh repo",
                        f"python3 -m preflight repo {self.inner}", f"{script} repo"):
            with self.subTest(command=command):
                answer = self.judged(command, env=item)
                self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny")
                self.assertIn("never in an item session", answer["hookSpecificOutput"]["permissionDecisionReason"])
        answer = self.judged(f"python3 {script} repo {self.inner}")
        self.assertNotIn("never in an item session", json.dumps(answer or {}))


if __name__ == "__main__":
    unittest.main()
