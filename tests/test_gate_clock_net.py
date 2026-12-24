"""GATE-CLOCK: the hook answers once, before the client's time is up."""
import io
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_agents  # noqa: E402
import gate_last_net  # noqa: E402
import gate_rules  # noqa: E402

# A hook whose judging never ends, in its own process: the timer must end it.
STUCK = """
import sys, time
sys.path.insert(0, sys.argv[1])
import gate_agents, gate_last_net, gate_rules
gate_last_net.LAST_NET_SECONDS = 0.2
gate_agents.STATE["agent"] = None if sys.argv[2] == "claude" else sys.argv[2]
def stuck():
    if sys.argv[3] == "answered":
        gate_rules.deny("first")
    time.sleep(60)
    gate_rules.deny("second")
gate_last_net.answered(stuck)
"""


class LastNet(unittest.TestCase):
    """One answer, in the asking agent's form."""

    def stuck(self, agent, state):
        """Return (the one answer, the exit code) of a hook that never finishes judging."""
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run([sys.executable, "-c", STUCK, SCRIPTS, agent, state], cwd=folder, timeout=30,
                                  capture_output=True, text=True, check=False)
        lines = done.stdout.splitlines()
        self.assertEqual(len(lines), 1, done.stdout + done.stderr)
        return json.loads(lines[0]), done.returncode

    def test_a_judging_that_never_ends_is_refused_in_each_agents_form(self):
        for agent, reason in (("claude", lambda said: said["hookSpecificOutput"]["permissionDecisionReason"]),
                              ("cursor", lambda said: said["agent_message"]),
                              ("copilot", lambda said: said["permissionDecisionReason"]),
                              ("gemini", lambda said: said["reason"])):
            with self.subTest(agent=agent):
                said, code = self.stuck(agent, "silent")
                self.assertEqual(code, 0)
                self.assertIn("did not finish checking this command within 0.2 s", reason(said))

    def test_an_answer_already_given_is_the_only_one(self):
        said, code = self.stuck("claude", "answered")
        self.assertEqual((said["permissionDecisionReason"], code), ("first", 0))

    def test_the_refusal_is_the_form_deny_prints(self):
        for agent in (None, *gate_agents.AGENTS):
            out = io.StringIO()
            with mock.patch.dict(gate_agents.STATE, agent=agent, denied=False), redirect_stdout(out):
                gate_rules.deny("why")
                self.assertEqual(gate_last_net.refusal("why") + "\n", out.getvalue(), agent)

    def test_a_judging_in_time_writes_its_answer_once_and_leaves_no_timer(self):
        out, before = io.StringIO(), threading.active_count()
        with redirect_stdout(out):
            self.assertEqual(gate_last_net.answered(lambda: print("answer") or 7), 7)
        time.sleep(0.05)
        self.assertEqual((out.getvalue(), threading.active_count()), ("answer\n", before))

    def test_a_judging_that_fails_still_writes_what_it_had_said(self):
        def fails():
            print("said")
            raise ValueError("after")

        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(ValueError):
            gate_last_net.answered(fails)
        self.assertEqual(out.getvalue(), "said\n")


if __name__ == "__main__":
    unittest.main()
