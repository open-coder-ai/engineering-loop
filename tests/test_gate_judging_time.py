"""W3-20c: the gate bounds the time it spends judging a command, not only the processes it starts.

The splitter counts its work and looks at the hook's clock as it goes. A command still being read when the hook's budget
is spent is one the gate cannot read: refused in one line, wherever the folder. The clock here is an injected one that
moves a fixed step each time it is read, so the tests count looks at the clock and assert no wall-clock time."""
import io
import json
import os
import sys
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from gate_patch import patch_gate
from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_base  # noqa: E402
import gate_last_net  # noqa: E402
import gate_hooks  # noqa: E402
import gate_shell  # noqa: E402
import loop_gate  # noqa: E402

STEP = 5.0  # seconds the injected clock moves each time it is read
LOOKS = 4 * int(gate_hooks.HOOK_BUDGET / STEP)  # the most reads of the clock before the budget is seen to be spent


def hook_answer(command, clock=None):
    """Return (the hook's refusal text or "", how many times the clock was read) for a Bash command in a plain folder."""
    holder = tempfile.TemporaryDirectory()
    folder = holder.name
    payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": folder,
                          "tool_input": {"command": command}})
    reads, out = [], io.StringIO()
    real = gate_base.time.monotonic

    def moved():
        """Return the injected clock: each read moves it one step."""
        reads.append(1)
        return len(reads) * STEP

    try:
        with patch_gate("stdin_text", return_value=payload), redirect_stdout(out), \
                mock.patch.object(gate_base.time, "monotonic", moved if clock is None else real):
            loop_gate.hook()
    finally:
        holder.cleanup()
    said = out.getvalue()
    return (json.loads(said)["permissionDecisionReason"] if said else ""), len(reads)


class SlowToRead(unittest.TestCase):
    """Commands that take the gate longer to read than the hook's budget are refused, not allowed late."""

    def refused(self, command):
        """Assert the command is refused in one line, after a counted number of looks at the clock."""
        said, looks = hook_answer(command)
        self.assertIn("refused", said)
        self.assertIn("could not finish checking", said)
        self.assertNotIn("\n", said)
        self.assertLessEqual(looks, LOOKS)

    def test_a_one_mebibyte_one_word_command_is_refused(self):
        self.refused("echo " + "a" * (1 << 20))

    def test_a_one_word_command_just_under_the_length_limit_is_refused_by_the_time(self):
        self.refused("echo " + "a" * (127 << 10))

    def test_many_substitutions_are_refused(self):
        self.refused("echo " + "$(x)" * (1 << 14))

    def test_deep_quoting_of_substitutions_is_refused(self):
        self.refused("echo " + '"$(x)"' * (1 << 13))

    def test_a_long_heredoc_of_substitutions_is_refused(self):
        self.refused("cat <<EOF\n" + "$(x) a\n" * (1 << 13) + "EOF")

    def test_many_tokens_are_refused(self):
        self.refused("echo a;" * (1 << 14))

    def test_the_splitter_counts_its_work_in_a_word_it_cannot_cut(self):
        looks = []
        with patch_gate("check_clock", lambda: looks.append(1)):
            gate_shell.split_words("echo " + "a" * 100_000)
        self.assertGreaterEqual(len(looks), 100_000 // gate_base.CHECK_EVERY)


class ReadInTime(unittest.TestCase):
    """What the gate reads within the budget is judged exactly as before."""

    def test_a_sixty_four_kibibyte_command_is_allowed(self):
        said = hook_answer("echo " + "a" * (1 << 16), clock="real")[0]
        if gate_last_net.CUTS:
            self.assertEqual(said, "")
        else:  # no signal can stop a long reading (Windows): so much outside heredoc bodies is not started on
            self.assertIn("it holds more than 16 KB outside heredoc bodies.", said)

    def test_split_words_gives_what_shlex_gives(self):
        for text in ("a 'b c' \"d e\" f\\ g", "x=1 y='$(z)'", "it's", "a\\", "", "  ", "'a''b'\"c\"d"):
            try:
                expected = __import__("shlex").split(text)
            except ValueError:
                with self.assertRaises(ValueError):
                    gate_shell.split_words(text, windows=False)
                continue
            self.assertEqual(gate_shell.split_words(text, windows=False), expected, text)


if __name__ == "__main__":
    unittest.main()
