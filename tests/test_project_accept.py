"""Tests that project_run.py accept is a person's step: no agent shell, no live driver, no malformed status."""
import hashlib
import json
import os
import subprocess
import unittest

from helpers import write
from test_project_run import ProjectHarness


class Accept(ProjectHarness):
    """accept on a started project."""

    def setUp(self):
        """Start the project, so it has status files and a record."""
        super().setUp()
        code, out, err = self.driver("start")
        self.assertEqual(code, 0, out + err)
        with open(self.state_path(), encoding="utf-8") as handle:
            self.record = handle.read()

    def state_path(self):
        """Return the driver's hash record for this project."""
        folder = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "project-run")
        return os.path.join(folder, next(name for name in os.listdir(folder) if name.endswith(".state.json")))

    def accept_as(self, **env):
        """Run accept with these environment variables; return (exit code, output and error text)."""
        done = subprocess.run(self.command("accept"), capture_output=True, text=True, check=False, timeout=300,
                              env={**os.environ, **self.env, "CLAUDECODE": "", "AI_AGENT": "",
                                   "CHOCK_AGENT_COMMIT": "", **env})
        return done.returncode, done.stdout + done.stderr

    def assert_record_kept(self):
        """Check the hash record is as the driver left it."""
        with open(self.state_path(), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), self.record)

    def test_accept_is_refused_in_an_agents_shell(self):
        for marker, value in (("CLAUDECODE", "1"), ("AI_AGENT", "claude-code"), ("CHOCK_AGENT_COMMIT", "1")):
            code, out = self.accept_as(**{marker: value})
            self.assertEqual(code, 2, (marker, out))
            self.assertIn("a person's own terminal", out)
        self.assert_record_kept()

    def test_accept_is_refused_while_a_live_driver_holds_the_lock(self):
        tag = hashlib.sha256(self.folder.encode("utf-8")).hexdigest()[:10]
        name = f"{os.path.basename(self.folder)}-{tag}.lock"
        write(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "project-run"), name, json.dumps({"pid": os.getpid()}))
        code, out = self.accept_as()
        self.assertEqual(code, 2, out)
        self.assertIn("holds the lock", out)
        self.assert_record_kept()

    def test_a_status_that_is_not_a_json_object_is_refused_and_the_anchor_kept(self):
        write(self.project, "status.json", "{not json")
        code, out = self.accept_as()
        self.assertEqual(code, 2, out)
        self.assertIn("not a JSON object", out)
        self.assert_record_kept()

    def test_a_person_accepts_and_the_lock_is_released(self):
        code, out = self.accept_as()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.driver("resume")[0], 0)


if __name__ == "__main__":
    unittest.main()
