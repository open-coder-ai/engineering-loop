"""Tests that the blob reader waits on git's pipes without select(), which Windows lacks for a pipe."""
import subprocess
import sys
import time
import unittest
import unittest.mock

from guard_fixtures import GitCase
from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_git  # noqa: E402
from guard_checks import blobs as blobs_module  # noqa: E402
from guard_checks.gitchange import HARDENED  # noqa: E402


def no_select(*_):
    """Stand in for select.select on a pipe under Windows: it raises."""
    raise OSError(10038, "an operation was attempted on something that is not a socket")


class WithoutSelect(GitCase):
    """The reader as it runs where select() cannot wait on a pipe."""

    def test_a_blob_is_read_through_a_helper_thread_when_select_cannot_wait_on_a_pipe(self):
        sha = self.git("rev-parse", "HEAD:README.txt")
        with unittest.mock.patch.object(blobs_module, "SELECT_PIPES", False), \
                unittest.mock.patch.object(blobs_module.select, "select", no_select):
            reader = blobs_module.Blobs(HARDENED, self.repo, loop_git.stripped_env(("cat-file",)))
            try:
                self.assertEqual(reader.get(sha, 1000), (b"hello\n", None))
                self.assertEqual(reader.get("0" * 40, 1000)[1], "unreadable", "a missing object is not a crash")
            finally:
                reader.close()

    def test_a_process_that_never_answers_times_out_inside_the_deadline(self):
        silent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], stdout=subprocess.PIPE)
        self.addCleanup(silent.wait)
        self.addCleanup(silent.kill)
        start = time.monotonic()
        with self.assertRaises(TimeoutError):
            blobs_module.Blobs.read_within(silent, 10, 0.3)
        self.assertLess(time.monotonic() - start, 5)


if __name__ == "__main__":
    unittest.main()
