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
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from test_state_integrity import StateGateBase

sys.path.insert(0, SCRIPTS)
import gate_trust  # noqa: E402
import loop_gate  # noqa: E402
import loop_paths  # noqa: E402

SLOW_GIT = """#!{python}
import os, subprocess, sys, time
with open(os.environ["SLOW_GIT_LOG"], "a", encoding="utf-8") as log:
    log.write(" ".join(sys.argv[1:]).replace("\\n", " ") + "\\n")
time.sleep(float(os.environ.get("SLOW_GIT_SECONDS", "0")))
sys.exit(subprocess.run([{git!r}, *sys.argv[1:]], check=False).returncode)
"""
LONG = " && ".join(f"git status --short && ls src{n} && python3 -m unittest tests.test_{n}" for n in range(15))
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

    def hook(self, command, seconds="0"):
        """Run the hook in this process on a Bash call; return (the parsed answer or None, the git calls it made)."""
        with open(self.log, "w", encoding="utf-8"):
            pass
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                   "cwd": self.repo}
        out = io.StringIO()
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, {**self.env, "SLOW_GIT_SECONDS": seconds}), \
                mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), contextlib.redirect_stdout(out):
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

    def test_B5_a_long_command_with_a_slow_git_is_judged_within_the_hooks_time(self):
        with mock.patch.object(loop_gate, "HOOK_BUDGET", 6):
            answer, calls = self.hook(LONG, seconds="0.5")
        self.assertIsNone(answer, answer and answer.get("hookSpecificOutput", answer))
        self.assertLessEqual(len(calls), 10)

    def test_B5_a_hook_whose_time_runs_out_still_refuses_what_it_could_not_check(self):
        with mock.patch.object(loop_gate, "HOOK_BUDGET", 1):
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

        with mock.patch.object(loop_gate, "mark_hook_seen", side_effect=broken):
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
