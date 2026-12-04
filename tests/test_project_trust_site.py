"""Tests for A3 phase 2, review round 2: no user site code runs, and an unsettled orphan reaches the final record."""
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import project_guard_run  # noqa: E402
import project_run  # noqa: E402
import project_trust  # noqa: E402
import project_verify  # noqa: E402

PLANT = "import os\nopen(os.environ['A3_MARK'], 'a').write('ran %d\\n' % os.getpid())\n"


class UserSite(unittest.TestCase):
    """A usercustomize.py and a .pth file in the user site folder never run in the driver's Python children."""

    def setUp(self):
        """Point HOME at a scratch home and plant both files in its user site folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.mark = os.path.join(folder.name, "mark")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        self.env.update(HOME=folder.name, USERPROFILE=folder.name, APPDATA=folder.name, A3_MARK=self.mark)
        site = subprocess.run([sys.executable, "-c", "import site; print(site.getusersitepackages())"],
                              capture_output=True, text=True, env=self.env, check=True).stdout.strip()
        write(site, "usercustomize.py", PLANT)
        write(site, "evil.pth", "import os; open(os.environ['A3_MARK'], 'a').write('pth\\n')\n")

    def runs(self, *argv):
        """Run argv in the scratch home and return the lines the plant wrote."""
        if os.path.exists(self.mark):
            os.remove(self.mark)
        subprocess.run(list(argv), capture_output=True, text=True, env=self.env, check=False, timeout=120)
        return pathlib.Path(self.mark).read_text(encoding="utf-8").splitlines() if os.path.exists(self.mark) else []

    def test_the_plant_runs_in_a_plain_python(self):
        self.assertEqual(len(self.runs(sys.executable, os.path.join(SCRIPTS, "loop_gate.py"), "--help")), 2)

    def test_no_python_child_of_the_driver_runs_it(self):
        for argv in (project_run.GATE_CHECK, project_run.BACKLOG_CHECK, project_run.PREFLIGHT):
            self.assertEqual(argv[:1 + len(project_trust.PYTHON_FLAGS)], project_run.PYTHON)
        self.assertEqual(self.runs(*project_run.PYTHON, os.path.join(SCRIPTS, "loop_gate.py"), "--help"), [])
        self.assertEqual(self.runs(sys.executable, *project_guard_run.PYTHON_FLAGS, os.path.join(SCRIPTS, "guard_scan.py"),
                                   "--help"), [])

    def test_the_driver_re_runs_itself_with_the_flags_before_it_imports_anything(self):
        shadow = os.path.join(os.path.dirname(self.mark), "shadow")
        write(shadow, "argparse.py", "import sys\nsys.stderr.write('SHADOW argparse ran\\n')\nraise SystemExit(9)\n")
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "project_run.py"), "--help"], capture_output=True,
                              text=True, env={**self.env, "PYTHONPATH": shadow}, check=False, timeout=120)
        self.assertNotIn("SHADOW", done.stderr)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("usage:", done.stdout)


class Unsettled(RepoCase):
    """An orphan the sweep could not end is kept in status.json across resume and named by the final record."""

    def test_an_unsettled_sweep_is_kept_and_named(self):
        status = {"branch": "main", "items": {}}
        project_trust.ADOPTED["unsettled"] = "processes were still starting under the driver after 10 seconds"
        with self.assertRaises(project_run.Stopped):
            project_run.check_orphans(status)
        self.assertNotIn("unsettled", project_trust.ADOPTED)
        self.assertEqual(len(status["orphans"]), 1)
        status["stopped"] = None  # what resume does
        found = project_verify.delivery_problems(status, self.repo)
        self.assertTrue(any("processes kept starting under the driver" in line for line in found), found)


if __name__ == "__main__":
    unittest.main()
