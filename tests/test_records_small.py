"""A small run beside an old full run's notes that the loop's home cannot check: it is said once, and the run goes on."""
import os
import unittest

from helpers import rmtree, write
from test_records_steps import Steps
from lean_walk import next_line

SAID = "can't be checked"


class Small(Steps):
    """A full run's locked test, then a small run."""

    def setUp(self):
        super().setUp()
        write(self.top, "spec.md", "# Spec top\n")
        self.assertEqual(self.lock()[0], 0)

    def started(self):
        """Walk a small run up to its builder; return its folder."""
        out = self.step(self.first())
        self.points(out)
        self.step(next_line(out))
        return self.spec()

    def record(self, folder, *words):
        return self.loop("collect_run_summary.py", "record", folder, *words)

    def goes_on(self):
        folder = self.started()
        code, out = self.record(folder, "stage", "--stage", "build")
        self.assertEqual(code, 0, out)
        said = out
        code, out = self.record(folder, "stage", "--stage", "build")
        self.assertEqual(code, 0, out)
        self.assertNotIn(SAID, out)
        with open(os.path.join(folder, ".run", "run-log.jsonl"), encoding="utf-8") as handle:
            self.assertEqual(2, handle.read().count("\"stage\": \"build\""))
        return folder, said

    def test_with_the_copy_lost(self):
        rmtree(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "witness"))
        folder, _ = self.goes_on()
        with open(os.path.join(folder, ".run", "unchecked-said.tmp"), encoding="utf-8") as handle:
            self.assertIn(SAID, handle.read())

    def test_with_the_notes_on_another_branch(self):
        self.loop("loop_features.py", "list")
        self.git("checkout", "-q", "-b", "mine", repo=self.specs)
        self.goes_on()

    def test_a_full_run_is_still_stopped(self):
        rmtree(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "witness"))
        code, out = self.record(self.top, "stage", "--stage", "build")
        self.assertEqual(code, 2, out)
        self.assertIn("holds no copy of the notes", out)


if __name__ == "__main__":
    unittest.main()
