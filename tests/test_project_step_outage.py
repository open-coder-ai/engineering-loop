"""A brief origin outage at `run` is a retry, not a stop that waits on a person (review C-P2, finding 1); only a
network-shaped failure is one (F-629-2), and the third one running is a stop that names its cause and time."""
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS
from step_layout2 import StepLayout2

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import project_net  # noqa: E402
import project_step_clone  # noqa: E402


DOWN = "https://127.0.0.1:1/x.git"  # nothing listens on port 1: "Failed to connect ... Couldn't connect to server"
LOCAL = {"no_proxy": "127.0.0.1", "NO_PROXY": "127.0.0.1", "GIT_TERMINAL_PROMPT": "0"}


class Outage(StepLayout2):
    """The origin is unreachable for one run and reachable again, in a split started and tip-checked green."""

    def setUp(self):
        """Keep the proxy of the machine out of the way of a loopback address."""
        super().setUp()
        patch = mock.patch.dict(os.environ, LOCAL)
        patch.start()
        self.addCleanup(patch.stop)

    def away(self):
        """Point origin at an address nothing answers on; return a function that points it back."""
        self.git("remote", "set-url", "origin", DOWN)
        return lambda: self.git("remote", "set-url", "origin", self.origin)

    def test_a_fetch_failure_at_run_is_a_retry_and_the_next_run_needs_no_person(self):
        """The run is refused for now, nothing is recorded as the split's stop, and a run after it goes through."""
        self.started()
        back = self.away()
        got, out, err = self.step("run", "--feature", "alpha", split=False)
        back()
        self.assertEqual(got, 2, out + err)
        self.assertNotIn("a person", out + err)
        status = self.status()
        self.assertFalse(status.get("stopped"), status.get("stopped"))
        self.assertEqual(status["items"]["alpha"]["state"], "ready")
        self.plan(alpha="merge")
        self.ok("run", "--feature", "alpha", split=False)  # no resume between: nothing stopped the split
        self.assertEqual(self.status()["items"]["alpha"]["state"], "merged")

    def test_the_third_failure_running_is_a_stop_that_names_the_cause_and_when_it_began(self):
        """Two brief failures are retries; the third running is recorded as the stop, naming the cause and the time."""
        self.started()
        back = self.away()
        codes = [self.step("run", "--feature", "alpha", split=False) for _ in range(project_net.RETRIES)]
        back()
        self.assertEqual([code[0] for code in codes[:-1]], [2, 2])
        self.assertEqual(codes[-1][0], 1, codes[-1][1] + codes[-1][2])
        stop = self.status()["stopped"]
        self.assertRegex(stop["needs"], r"Couldn't connect to server|Could not connect to server")  # git on Windows
        self.assertRegex(stop["needs"], r"first failed at \d{4}-\d\d-\d\dT")
        self.assertIn("resume", stop["needs"])
        self.assertNotIn("a person to fix", stop["needs"])

    def test_a_good_fetch_between_failures_starts_the_count_again(self):
        """Two failures, a good run, two more: no stop, because the three were not running."""
        self.started()
        for _ in range(2):
            back = self.away()
            self.assertEqual(self.step("run", "--feature", "alpha", split=False)[0], 2)
            back()
        self.assertEqual(self.step("tip")[0], 0)  # a fetch that works
        back = self.away()
        for _ in range(2):
            self.assertEqual(self.step("run", "--feature", "alpha", split=False)[0], 2)
        back()
        self.assertFalse(self.status().get("stopped"))

    def test_an_origin_that_is_gone_is_a_stop_that_waits_on_a_person(self):
        """A repository that does not exist is not a brief outage: it stays a refusal recorded as the stop."""
        self.started()
        gone = self.origin + ".away"
        os.rename(self.origin, gone)
        try:
            got, out, err = self.step("run", "--feature", "alpha", split=False)
        finally:
            os.rename(gone, self.origin)
        self.assertEqual(got, 2, out + err)
        self.assertIn("a person", self.status()["stopped"]["needs"])

    def test_a_clone_failure_is_a_retry_and_leaves_no_folder(self):
        """A clone from an address nothing answers on is refused for now (NotNow), with nothing left behind."""
        folder = os.path.join(self.tmp, "work", "alpha")
        with self.assertRaises(project_step_clone.run.NotNow) as caught:
            project_step_clone.plain_clone(DOWN, folder)
        self.assertIn("no person is needed", str(caught.exception))
        self.assertFalse(os.path.lexists(folder))
        self.assertIsNone(loop_paths.driver_checkout(folder))
        self.assertEqual(os.listdir(os.path.dirname(folder)), [])

    def test_a_clone_of_a_repository_that_is_not_there_is_not_a_retry(self):
        """A missing repository is a plain refusal: the lead is not told to retry it with no person."""
        folder = os.path.join(self.tmp, "work", "beta")
        with self.assertRaises(project_step_clone.run.Refused) as caught:
            project_step_clone.plain_clone(self.origin + ".missing", folder)
        self.assertNotIsInstance(caught.exception, project_step_clone.run.NotNow)
        self.assertNotIn("no person", str(caught.exception))
        self.assertFalse(os.path.lexists(folder))


class Classes(unittest.TestCase):
    """Which git failures are a brief outage (retry, no person) and which need a person."""

    BRIEF = ("fatal: unable to access 'https://h/x.git/': Could not resolve host: h",
             "fatal: unable to access 'https://h/x.git/': Failed to connect to h port 443: Connection timed out",
             "ssh: connect to host h port 22: Connection refused\nfatal: Could not read from remote repository.",
             "fatal: unable to access 'https://h/x.git/': Recv failure: Connection reset by peer",
             "fatal: unable to access 'https://h/x.git/': The requested URL returned error: 503",
             "error: RPC failed; HTTP 502 curl 22 The requested URL returned error: 502\nfatal: early EOF",
             "fatal: unable to access 'x': Failed to connect to 127.0.0.1 port 1: Couldn't connect to server",
             "fatal: unable to access 'https://h/x.git/': The requested URL returned error: 429",
             "fatal: unable to access 'https://h/x.git/': CONNECT tunnel failed, response 502",
             "fatal: unable to access 'https://h/x.git/': gnutls_handshake() failed: Error in the pull function.",
             "fatal: unable to access 'https://h/x.git/': OpenSSL SSL_read: SSL_ERROR_SYSCALL, errno 104",
             "fatal: unable to access 'https://h/x.git/': Recv failure: errno 104")
    PERMANENT = ("fatal: repository '/o/x.git' does not exist",
                 "fatal: '/o/x.git' does not appear to be a git repository\nfatal: Could not read from remote "
                 "repository.",
                 "remote: Repository not found.\nfatal: repository 'https://h/x.git/' not found",
                 "fatal: could not read Username for 'https://h': terminal prompts disabled",
                 "remote: Invalid username or password.\nfatal: Authentication failed for 'https://h/x.git/'",
                 "git@h: Permission denied (publickey).\nfatal: Could not read from remote repository.",
                 "fatal: unable to access 'https://h/x.git/': The requested URL returned error: 403",
                 "fatal: unable to access 'https://h/x.git/': The requested URL returned error: 404",
                 "fatal: transport 'file' not allowed",
                 "fatal: Could not resolve host: h\nfatal: Authentication failed for 'https://h/x.git/'",
                 "", "fatal: something nobody has seen before")

    def test_a_network_shaped_failure_is_a_brief_outage_and_nothing_else_is(self):
        for text in self.BRIEF:
            self.assertIsInstance(project_net.failure("fetch", "cannot fetch", text), project_net.Outage, text)
        for text in self.PERMANENT:
            error = project_net.failure("fetch", "cannot fetch", text)
            self.assertNotIsInstance(error, project_net.NotNow, text)
            self.assertIsInstance(error, project_net.Refused, text)
            self.assertNotIn("no person", str(error), text)


class Counted(unittest.TestCase):
    """The count of one step's brief failures, for the clone as for the fetch."""

    def test_the_third_clone_failure_running_is_a_stop_and_a_good_clone_clears_the_count(self):
        with tempfile.TemporaryDirectory() as folder:
            ctx = {"sessions_dir": os.path.join(folder, "sessions")}
            error = project_net.failure("clone", "git clone failed", "fatal: Could not resolve host: h")
            for _ in range(project_net.RETRIES - 1):
                with self.assertRaises(project_net.Outage):
                    project_net.counted(ctx, error)
            project_net.done(ctx, "clone")  # a clone that worked between
            for _ in range(project_net.RETRIES - 1):
                with self.assertRaises(project_net.Outage):
                    project_net.counted(ctx, error)
            with self.assertRaises(project_net.Stopped) as stop:
                project_net.counted(ctx, error)
            self.assertIn("Could not resolve host: h", stop.exception.needs)
            self.assertRegex(stop.exception.needs, r"first failed at \d{4}-\d\d-\d\dT")
            self.assertEqual(os.listdir(ctx["sessions_dir"]), [])  # the stop is recorded: the count starts again

    def test_another_kind_of_step_has_its_own_count(self):
        with tempfile.TemporaryDirectory() as folder:
            ctx = {"sessions_dir": folder}
            for kind in ("fetch", "clone", "fetch", "clone"):
                with self.assertRaises(project_net.Outage):
                    project_net.counted(ctx, project_net.failure(kind, "x", "Connection refused"))
