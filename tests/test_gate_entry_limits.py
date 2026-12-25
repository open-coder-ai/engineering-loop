"""The hook answers whatever the command's length or shape: refused at once, or stopped in time, never silent."""
import contextlib
import io
import json
import os
import re
import sys
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, assert_linear

sys.path.insert(0, str(SCRIPTS))
import gate_last_net  # noqa: E402
import gate_names  # noqa: E402
import gate_step_env  # noqa: E402
import loop_gate_hook  # noqa: E402

NUL = chr(0)


def hooked(command):
    """Return what the hook's judging prints for a Bash command in a folder that is no repository."""
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": os.path.abspath(os.sep)}
    said = io.StringIO()
    with mock.patch.object(loop_gate_hook, "stdin_text", lambda: json.dumps(payload)), \
            contextlib.redirect_stdout(said):
        gate_last_net.answered(loop_gate_hook.hook_judged)
    return said.getvalue()


def long_heredoc(line, size):
    """Return a command that writes about `size` bytes of the line to a file."""
    return "cat > notes.md <<'EOF'\n" + (line * size)[:size] + "\nEOF"


class AtTheEntry(unittest.TestCase):
    """What is refused before anything reads it, and what is not."""

    def test_a_nul_or_too_long_a_command_is_refused(self):
        for command in (NUL + "git status", "gi" + NUL + "t status", "echo " + "a" * (128 * 1024)):
            self.assertIn('"deny"', hooked(command), repr(command[:20]))

    def test_an_ordinary_long_heredoc_passes_soon(self):
        for line in ("Some ordinary words of a note.\n", "def add(one, two):\n    return one + two\n"):
            for size in (20_000, 60_000, 120_000):
                started = time.monotonic()
                self.assertEqual(hooked(long_heredoc(line, size)), "", size)
                self.assertLess(time.monotonic() - started, gate_last_net.CUT_SECONDS, size)

    def test_without_a_signal_only_the_text_outside_heredocs_is_held_lower(self):
        with mock.patch.object(gate_last_net, "CUTS", False):
            self.assertEqual(hooked(long_heredoc("Some ordinary words.\n", 60_000)), "")
            self.assertIn("outside heredoc", hooked("echo " + "a " * 10_000))


@unittest.skipUnless(gate_last_net.CUTS, "no signal.setitimer on this system")
class StoppedInTime(unittest.TestCase):
    """A judging that runs long ends in a refusal."""

    def cut(self, work):
        """Run `work` as the hook's judging with one second to do it; return what was printed and the seconds."""
        said, started = io.StringIO(), time.monotonic()
        with mock.patch.object(gate_last_net, "CUT_SECONDS", 1), contextlib.redirect_stdout(said):
            gate_last_net.answered(work)
        return said.getvalue(), time.monotonic() - started

    def test_a_search_in_progress_is_ended_and_refused(self):
        slow = re.compile(r"openSync\s*\([^)]*['\"][wa]")  # takes time growing with the square of the line
        out, taken = self.cut(lambda: slow.search("openSync(" * 200_000))
        self.assertIn('"deny"', out)
        self.assertLess(taken, 10)

    def test_a_judging_that_catches_every_exception_is_still_refused(self):
        def stubborn():
            end = time.monotonic() + 20
            while time.monotonic() < end:
                try:
                    time.sleep(0.05)
                except Exception:  # noqa: BLE001 - what the judge does
                    pass
            return 0

        out, taken = self.cut(stubborn)
        self.assertIn('"deny"', out)
        self.assertLess(taken, 10)


class Linear(unittest.TestCase):
    """The two searches that were not linear."""

    def test_clearing_grows_with_the_line(self):
        for unit in ("env ", "unset ", "export ", "declare ", "python ", "bash x.py ", "export -n ", "env -u ",
                     "-n", "| python -x "):
            with self.subTest(unit=unit):
                assert_linear(self, lambda n: gate_step_env.clearing((unit * n)[:n]), 15000, unit)

    def test_reading_definitions_grows_with_the_line(self):
        for unit in ("a; ", "alias a=b; ", "hash -p x y; "):
            with self.subTest(unit=unit):
                assert_linear(self, lambda n: gate_names.defines("git", (unit * n)[:n]), 4000, unit)


if __name__ == "__main__":
    unittest.main()
