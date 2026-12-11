"""D3: publishing the status waits out another driver's git index lock, and refuses when it outlasts the wait."""
import os
import sys
import threading
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import project_run  # noqa: E402


class PublishLock(RepoCase):
    """project_run.publish against a specs repo whose index.lock another process holds."""

    def setUp(self):
        """Make a specs repo with a status file to publish and an index lock to hold."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.ctx = {"specs": self.specs, "status": os.path.join(self.project, "status.json"),
                    "status_md": os.path.join(self.project, "status.md")}
        write(self.project, "status.json", "{}\n")
        write(self.project, "status.md", "status\n")
        self.lock = os.path.join(self.specs, ".git", "index.lock")
        identity = mock.patch.dict(os.environ, {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                                                "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"})
        identity.start()
        self.addCleanup(identity.stop)

    def hold(self, seconds):
        """Create the index lock now and remove it after the given time."""
        write(os.path.join(self.specs, ".git"), "index.lock", "")
        timer = threading.Timer(seconds, lambda: os.path.exists(self.lock) and os.remove(self.lock))
        timer.start()
        self.addCleanup(timer.cancel)

    def test_a_lock_held_briefly_is_waited_out_and_the_status_is_committed(self):
        self.hold(0.5)
        project_run.publish(self.ctx, "project status: started")
        self.assertEqual(self.git("log", "-1", "--format=%s", repo=self.specs), "chore(loop): project status: started")

    def test_a_lock_held_past_the_wait_still_refuses_and_names_the_lock(self):
        self.hold(60)
        with mock.patch.object(loop_paths, "INDEX_LOCK_TRIES", 3), mock.patch.object(loop_paths, "INDEX_LOCK_PAUSE", 0):
            with self.assertRaises(project_run.Refused) as caught:
                project_run.publish(self.ctx, "project status: started")
        self.assertIn("cannot stage the status files", str(caught.exception))
        self.assertIn("index.lock", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
