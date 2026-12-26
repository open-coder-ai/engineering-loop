"""A lost loop home or a new machine: setup names the old notes in the project and the one command that keeps them."""
import os
import re
import shutil
import subprocess
import unittest

from helpers import SH, rmtree, run_script
from test_records_steps import Steps


class Forgotten(Steps):
    """The home no longer knows the notes that lie in the project."""

    def setUp(self):
        super().setUp()
        for one in ("repos.json", "witness"):
            path = os.path.join(self.env["ENGINEERING_LOOP_HOME"], one)
            if os.path.isdir(path):
                rmtree(path)
            elif os.path.exists(path):
                os.remove(path)
        self.beside = self.repo + "-specs"
        self.addCleanup(rmtree, self.beside)

    def command(self, out):
        found = re.search(r"run: (mv .+)$", out, re.MULTILINE)
        self.assertIsNotNone(found, out)
        return found.group(1)

    def test_status_names_the_notes_and_its_command_keeps_them(self):
        _, out = self.loop("onboard.py", "status")
        self.assertIn(".engineering-loop", out)
        self.assertIn("If they are yours", out)
        done = subprocess.run([SH, "-c", self.command(out)], cwd=self.repo, env={**os.environ, **self.env},
                              capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        code, out = self.loop("loop_features.py", "list")
        self.assertEqual(code, 0, out)
        self.assertIn("top", out)

    def test_naming_the_folder_is_refused_with_the_same_way_on(self):
        code, out = self.loop("loop_paths.py", "set", "--specs", self.specs)
        self.assertEqual(code, 2, out)
        self.assertIn("nothing in it is read", out)
        self.command(out)

    def test_a_folder_beside_that_is_taken_is_not_moved_into(self):
        os.mkdir(self.beside)
        _, out = self.loop("onboard.py", "status")
        self.assertIn("-old-notes", self.command(out))
        shutil.rmtree(self.beside)


class Known(Steps):
    def test_notes_the_home_knows_are_not_named(self):
        _, out = self.loop("onboard.py", "status")
        self.assertNotIn("If they are yours", out)


if __name__ == "__main__":
    unittest.main()
