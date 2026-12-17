"""REPAIR-FIX (cloud S3, B1a): a red tip says why, and the suite runs in the environment check 6 runs in, so a command
that passes at preflight and by hand (python3 -m compileall) is not read as red by the step's private bytecode folder."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from step_layout2 import StepLayout2
from test_project_step_repair_red import Breaker

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_trust  # noqa: E402


class Suite(unittest.TestCase):
    """run_suite on a folder, with the environment the step process gives its children."""

    def tree(self):
        """Return a folder holding two small packages, the shape `compileall -q invkit tests` reads."""
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        write(holder.name, "invkit/a.py", "x = 1\n")
        write(holder.name, "tests/t.py", "y = 1\n")
        return holder.name

    def ctx(self, *commands):
        """Return the context run_suite reads."""
        return {"cfg": {"suite": list(commands), "hours": 1}, "suite_box": "not available"}

    def run_suite(self, *commands, env=None):
        """Run the suite under the step's children's variables (NO_CACHE); return (failing, the context)."""
        ctx, tree = self.ctx(*commands), self.tree()
        with mock.patch.dict(os.environ, env if env is not None else project_trust.NO_CACHE):
            with mock.patch.object(project_run.suite_box, "box_argv", lambda _ctx, argv, _tree: argv):
                return project_run.run_suite(ctx, tree), ctx

    def test_compileall_passes_under_the_steps_private_bytecode_folder(self):
        self.assertIn("PYTHONPYCACHEPREFIX", project_trust.NO_CACHE)
        failing, _ = self.run_suite("python3 -m compileall -q invkit tests")
        self.assertIsNone(failing)

    def test_the_suite_still_gets_the_other_variables_the_step_sets(self):
        look = ("python3 -c \"import os, sys; sys.exit(0 if (os.environ.get('PYTHONPYCACHEPREFIX'), "
                "os.environ.get('PYTHONDONTWRITEBYTECODE'), os.environ.get('PYTHONNOUSERSITE')) == (None, '1', '1') "
                "else 7)\"")
        failing, _ = self.run_suite(look)
        self.assertIsNone(failing)

    def test_a_failing_command_leaves_its_cause_for_the_report(self):
        say = "python3 -c \"import sys; print('one'); print('two', file=sys.stderr); sys.exit(3)\""
        failing, ctx = self.run_suite(say)
        self.assertEqual(failing, say)
        self.assertEqual(ctx["suite_cause"]["what"], "exited 3")
        self.assertEqual(ctx["suite_cause"]["tail"], ["one", "two"])

    def test_a_passing_suite_leaves_no_cause(self):
        failing, ctx = self.run_suite("python3 -c pass")
        self.assertEqual((failing, ctx.get("suite_cause")), (None, None))

    def test_the_cause_keeps_the_last_lines_only(self):
        noisy = "python3 -c \"import sys\nfor n in range(30): print('line', n)\nsys.exit(1)\""
        _, ctx = self.run_suite(noisy)
        self.assertEqual(len(ctx["suite_cause"]["tail"]), 10)
        self.assertEqual(ctx["suite_cause"]["tail"][-1], "line 29")


class RedTipSays(Breaker, StepLayout2):
    """The step's red tip names the failing command and its exit on the console."""

    def test_a_red_tip_prints_the_failing_command_and_its_exit(self):
        self.ok("start")
        self.break_the_branch()
        got, out, err = self.step("tip")
        self.assertEqual(got, 1, out + err)
        self.assertIn("tip: red; repair item repair-1 registered", out)
        self.assertIn("tip: `python check.py` exited 1", err)

    def test_a_green_tip_prints_no_cause(self):
        self.ok("start")
        got, out, err = self.step("tip")
        self.assertEqual(got, 0, out + err)
        self.assertNotIn("exited", err)


if __name__ == "__main__":
    unittest.main()
