"""guardrails/setup_guardrails.py exits 1 and prints no next step when a policy add or the final check fails."""
import contextlib
import importlib.util
import io
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("setup_guardrails", os.path.join(ROOT, "guardrails", "setup_guardrails.py"))
setup_guardrails = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup_guardrails)

NEXT_STEP = "Review the changes"


class SetupGuardrails(unittest.TestCase):
    """main() with every subprocess stubbed."""

    def run_main(self, failing):
        """Run main with the chock subcommands named in `failing` returning 1; return (exit, out, err, commands)."""
        commands = []

        def fake_run(command, check=True, **_):
            """Record a command and fail it when it is a chock subcommand named in `failing`."""
            commands.append(command)
            failed = command[0] == "chock" and command[1] in failing
            return mock.Mock(returncode=1 if failed else 0, stdout="a.py\n")

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(setup_guardrails.subprocess, "run", fake_run), \
                mock.patch.object(setup_guardrails.shutil, "which", return_value="chock"), \
                mock.patch.object(setup_guardrails.os, "chdir"), \
                mock.patch.object(setup_guardrails.Path, "is_dir", lambda path: path.name == ".chock"), \
                mock.patch.object(sys, "argv", ["setup_guardrails.py"]), \
                mock.patch.dict(os.environ, clear=False), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            for name in setup_guardrails.AGENT_MARKERS:
                os.environ.pop(name, None)
            code = setup_guardrails.main()
        return code, out.getvalue(), err.getvalue(), commands

    def test_success_prints_the_next_step_and_exits_0(self):
        code, out, _, _ = self.run_main(failing=())
        self.assertEqual(code, 0)
        self.assertIn(NEXT_STEP, out)

    def test_a_failed_add_exits_1_without_the_next_step(self):
        code, out, err, commands = self.run_main(failing=("add",))
        self.assertTrue(any(c[1] == "add" for c in commands))
        self.assertEqual(code, 1)
        self.assertNotIn(NEXT_STEP, out)
        self.assertIn("Could not add", err)

    def test_a_failed_final_check_exits_1_without_the_next_step(self):
        code, out, err, _ = self.run_main(failing=("check",))
        self.assertEqual(code, 1)
        self.assertNotIn(NEXT_STEP, out)
        self.assertIn("chock check failed", err)


if __name__ == "__main__":
    unittest.main()
