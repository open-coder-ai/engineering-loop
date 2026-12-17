"""gate_step_env: every form of env that clears or unsets the agent markers, or the loop's home, before a person's step
(GATE-FIX hole 5 and review C-G3): short options in a cluster, long options cut short, and the correct env still passes.
"""
import os
import sys

from helpers import SCRIPTS
from test_gate_bootstrap import Case

sys.path.insert(0, SCRIPTS)
import gate_step_env  # noqa: E402

PLUGIN_GATE = os.path.join(SCRIPTS, "loop_gate.py")


class EnvOptionsAreRead(Case):
    """(5) env's long options may be cut short, and each cut that unsets or clears is read as the whole one."""

    STEP = f"python3 {SCRIPTS}/loop_gate.py accept-config --repo X"
    CLEARS = ("env -i", "env --ignore-environment", "env --ignore-env", "env --ignore", "env --i", "env -i -",
              "env --uns=CLAUDECODE", "env --unse CLAUDECODE", "env --unset=CLAUDECODE", "env --unset CLAUDECODE",
              "env --u=CLAUDECODE", "env --uns=CLAUDECODE --uns=AI_AGENT", "env -uCLAUDECODE", "env -u CLAUDECODE",
              "env -iu CLAUDECODE", "env -i0", "env -0i", "env -0u CLAUDECODE", "env -uCLAUDECODE", "env -u AI_AGENT", "env --unset=CHOCK_AGENT_COMMIT")

    def test_each_clearing_form_is_refused_with_xargs_and_with_the_step_itself(self):
        for clear in self.CLEARS:
            for command in (f"echo accept-config | {clear} xargs {self.STEP}", f"{clear} {self.STEP}"):
                with self.subTest(command=command):
                    self.assertTrue(gate_step_env.clearing(command), command)

    def test_the_hook_refuses_the_records_command(self):
        command = f"echo accept-config --repo {self.repo} | env --uns=CLAUDECODE --uns=AI_AGENT xargs python3 " \
                  f"{PLUGIN_GATE}"
        self.assertIn("marker", self.refused(command))

    def test_an_env_that_clears_nothing_is_not_refused(self):
        for command in (f"env PYTHONUTF8=1 {self.STEP}", f"env --unset=PATH {self.STEP}", f"env -u HOME_X {self.STEP}",
                        f"env --chdir=/tmp {self.STEP}", f"env --null {self.STEP}", f"env -S 'a b' {self.STEP}",
                        f"env --uns=FOO {self.STEP}", f"env --block-signal {self.STEP}"):
            with self.subTest(command=command):
                self.assertEqual(gate_step_env.clearing(command), [], command)

    def test_a_step_run_with_the_home_unset_or_cleared_by_any_form_is_seen(self):
        home = "ENGINEERING_LOOP_HOME"
        for clear in (f"env -i", "env -i0", "env -0i", "env --ignore-env", "env --ignore-environment", f"env -u {home}",
                      f"env -0u {home}", f"env -u{home}", f"env --unset={home}", f"env --uns={home}",
                      f"env --unse {home}"):
            with self.subTest(clear=clear):
                tokens = ["python3", f"{SCRIPTS}/project_step.py", "run"]
                self.assertEqual(gate_step_env.changed(clear.split() + tokens, tokens, {}, {})[1], home)

    def test_an_env_that_changes_nothing_of_the_home_is_not_seen(self):
        tokens = ["python3", f"{SCRIPTS}/project_step.py", "run"]
        for clear in ("env", "env -0", "env -C /tmp", "env --null", "env PYTHONUTF8=1", "env -u FOO", "env --uns=FOO"):
            with self.subTest(clear=clear):
                self.assertIsNone(gate_step_env.changed(clear.split() + tokens, tokens, {}, {}))

    def test_a_step_under_another_name_and_every_clearing_form_are_refused_whatever_the_command_names(self):
        """The reviewer's line (a link to loop_gate.py run through xargs) and the plain forms."""
        for command in (f"echo accept-config --repo R | env -u CLAUDECODE -u AI_AGENT xargs python3 /d/lg.py",
                        "unset CLAUDECODE", "CLAUDECODE= ls", "AI_AGENT= ls", "env -i ls", "env --ignore-env ls",
                        "env --unset=CLAUDECODE ls", "env -u CHOCK_AGENT_COMMIT ls", "unset AI_AGENT; ls"):
            with self.subTest(command=command):
                self.assertTrue(gate_step_env.clearing(command), command)
                self.assertIn("marker", self.refused(command))

    def test_a_correct_env_or_assignment_still_passes(self):
        for command in ("env FOO=1 ls", "FOO=1 ls", "env PYTHONUTF8=1 python3 x.py", "env -u FOO ls", "CLAUDECODE=1 ls",
                        "unset FOO", "env -C /tmp ls"):
            with self.subTest(command=command):
                self.assertEqual(gate_step_env.clearing(command), [], command)
                self.assertNotIn("marker", self.hook(command) and self.refused(command) or "")
