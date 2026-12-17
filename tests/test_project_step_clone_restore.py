"""P2-2 (review C-P2): a git clone that fails inside `project_step.py run` leaves the feature's entry as it was before
the call, and the next run goes through. Run through the real `project_step.py`: only the clone command fails, from
a wrapper, because the account's config reaches the hardened fetch before it (the fetch fails first, never the clone)."""
import os

from helpers import SCRIPTS, write
from step_layout2 import StepLayout2
from test_project_step import WRAPPER

CLONE_ONLY = """import subprocess
import loop_paths
real_run_in = loop_paths.run_in
def run_in(repo, args, **options):
    if args and args[0] == "clone" and os.environ.get("CLONE_FAILS"):
        return subprocess.CompletedProcess(args, 128, "", os.environ["CLONE_FAILS"])
    return real_run_in(repo, args, **options)
loop_paths.run_in = run_in
"""
BRIEF = "fatal: unable to access 'https://h/x.git/': Failed to connect to h port 443: Connection timed out"
GONE = "fatal: repository 'https://h/x.git/' not found"


class CloneOnly(StepLayout2):
    """The fetch before the clone works; the clone is what fails."""

    def setUp(self):
        super().setUp()
        overrides = os.path.join(self.tmp, "overrides.json")
        text = WRAPPER.format(scripts=SCRIPTS, overrides=overrides)
        text = text.replace("import project_run, project_step", "import os\nimport project_run, project_step")
        text = text.replace("over = json.load", CLONE_ONLY + "over = json.load", 1)
        self.wrapper = write(self.tmp, "step-clone.py", text)

    def assertRestored(self, entry):
        """The keys the restore owns are as before the call (the claim's own base and spec stay): nothing ran."""
        self.assertEqual({key: entry.get(key) for key in ("state", "reason", "moved", "catch_up", "attempts",
                                                          "agent_runs", "elapsed")},
                         {"state": "ready", "reason": None, "moved": None, "catch_up": None, "attempts": 0,
                          "agent_runs": 0, "elapsed": 0.0})

    def fails(self, text):
        """Run alpha with the clone failing as the text says; return (code, output)."""
        self.env["CLONE_FAILS"] = text
        try:
            got, out, err = self.step("run", "--feature", "alpha", split=False)
        finally:
            del self.env["CLONE_FAILS"]
        return got, out + err

    def test_a_clone_that_fails_for_now_restores_the_entry_and_the_next_run_goes_through(self):
        self.started()
        got, out = self.fails(BRIEF)
        self.assertEqual(got, 2, out)
        self.assertIn("clone", out)
        status = self.status()
        self.assertFalse(status.get("stopped"), status.get("stopped"))
        self.assertRestored(status["items"]["alpha"])
        self.assertFalse(os.path.exists(os.path.join(self.home, "work", "demo", "alpha")))
        self.plan(alpha="merge")
        self.ok("run", "--feature", "alpha", split=False)  # no resume between: nothing stopped the split
        self.assertEqual(self.status()["items"]["alpha"]["state"], "merged")

    def test_a_clone_that_fails_for_good_restores_the_entry_and_records_the_stop_for_a_person(self):
        self.started()
        got, out = self.fails(GONE)
        self.assertEqual(got, 2, out)
        status = self.status()
        self.assertIn("a person", status["stopped"]["needs"])
        self.assertRestored(status["items"]["alpha"])
