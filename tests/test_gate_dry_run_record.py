"""P5b round 6 (C): the gate reads a dry run's sandbox from the driver's record in the loop's home, never from the repo's
own engineeringloop.* settings, which a session can write."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import dry_run  # noqa: E402
import loop_gate  # noqa: E402


class SandboxFromTheRecord(RepoCase):
    """A repo with a planted dryrun mark, and a loop home with or without a record."""

    def setUp(self):
        """Make a loop home and plant the mark of a dry run with a sandbox of `/` in the repo's config."""
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = os.path.realpath(home.name)
        env = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home})
        env.start()
        self.addCleanup(env.stop)
        self.git("config", "engineeringloop.dryrun", "true")
        self.git("config", "engineeringloop.sandbox", "/")
        self.outside = tempfile.TemporaryDirectory()
        self.addCleanup(self.outside.cleanup)
        self.git("init", "-q", "--bare", self.outside.name)

    def record(self, *sandboxes):
        """Write the driver's record of sandboxes."""
        write(self.home, dry_run.SANDBOXES, json.dumps({name: {"token": "t", "parent": "p", "lead": "driver"}
                                                        for name in sandboxes}))

    def test_a_planted_mark_makes_no_sandbox_and_widens_nothing(self):
        self.assertIsNone(loop_gate.dry_run_sandbox(self.repo))
        self.record()
        self.assertIsNone(loop_gate.dry_run_sandbox(self.repo))

    def test_the_record_names_the_sandbox_whatever_the_repos_settings_say(self):
        self.record(os.path.realpath(self.repo))
        self.assertEqual(loop_gate.dry_run_sandbox(self.repo), os.path.realpath(self.repo))
        self.assertEqual(loop_gate.dry_run_sandbox(os.path.join(self.repo, "sub")), os.path.realpath(self.repo))
        self.assertIsNone(loop_gate.dry_run_sandbox(self.outside.name))

    def test_a_push_outside_the_recorded_sandbox_is_refused_though_the_config_says_slash(self):
        self.git("remote", "add", "real", self.outside.name)
        self.record(os.path.realpath(self.repo))
        found = loop_gate.Judge().run("git push real HEAD", self.repo)
        self.assertTrue(any("dry run" in str(item).lower() for item in found), found)

    def test_a_record_that_names_the_root_is_ignored_and_a_broken_one_names_nothing(self):
        self.record(os.sep)
        self.assertIsNone(loop_gate.dry_run_sandbox(self.repo))
        write(self.home, dry_run.SANDBOXES, "not json")
        self.assertIsNone(loop_gate.dry_run_sandbox(self.repo))

    def test_the_record_file_is_the_one_dry_run_writes(self):
        self.assertEqual(loop_gate.DRY_RUN_RECORD, dry_run.SANDBOXES)


if __name__ == "__main__":
    unittest.main()
