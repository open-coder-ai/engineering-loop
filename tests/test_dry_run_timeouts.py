"""dry_run.py never waits for ever on a loop script or on a case's own test command."""
import ast
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import dry_run  # noqa: E402


class Timeouts(unittest.TestCase):
    """A hung script or test ends the call with a line that says so."""

    def test_a_script_that_hangs_is_stopped_and_named(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "hang.py"), "w", encoding="utf-8") as handle:
                handle.write("import time\ntime.sleep(60)\n")
            with mock.patch.object(dry_run, "HERE", folder), mock.patch.object(dry_run, "SCRIPT_SECONDS", 1):
                code, said = dry_run.script("hang.py")
        self.assertEqual(code, 124)
        self.assertIn("hang.py did not finish in 1 seconds", said)

    def test_a_script_that_finishes_is_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "ok.py"), "w", encoding="utf-8") as handle:
                handle.write("print('fine')\n")
            with mock.patch.object(dry_run, "HERE", folder):
                self.assertEqual(dry_run.script("ok.py"), (0, "fine"))

    def test_every_subprocess_run_in_dry_run_has_a_timeout_or_is_a_git_call_with_its_own(self):
        with open(os.path.join(SCRIPTS, "dry_run.py"), encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        bare = [node.lineno for node in ast.walk(tree) if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute) and node.func.attr in ("run", "call", "check_output")
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess"
                and not any(keyword.arg == "timeout" for keyword in node.keywords)]
        self.assertEqual(bare, [], "a subprocess call with no timeout")


if __name__ == "__main__":
    unittest.main()
