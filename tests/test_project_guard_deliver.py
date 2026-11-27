"""Tests that deliver() runs the guard scan at merge: report never refuses, enforce parks, required parks if not run."""
import io
import json
import os
import sys
from contextlib import redirect_stdout
from unittest import mock

from guard_fixtures import AWS
from helpers import write
from test_project_deliver import DeliverCase

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugins", "engineering-loop",
                                "scripts"))
import project_guard  # noqa: E402
import project_guard_run  # noqa: E402
import project_run  # noqa: E402


class Base(DeliverCase):
    """An item delivered by the driver's own deliver() in each mode; a subclass adds commits first."""

    def setUp(self):
        """Add a run summary the driver can add its block to."""
        super().setUp()
        self.prepare()
        write(self.spec, "run-summary.md", "# Run summary\n\n- Result: merged\n")
        self.commit_specs()

    def prepare(self):
        """Add nothing; a subclass adds commits to the verified item here."""

    def entry(self):
        """Return W001's status entry."""
        return self.status["items"]["W001"]

    def run_as(self, mode="report", required=False):
        """Deliver with the preflight's mode; return (outcome, what the driver printed)."""
        self.ctx["cfg"].update(guard_scan=mode, guard_scan_required=required)
        out = io.StringIO()
        with redirect_stdout(out):
            return self.deliver(), out.getvalue()

class Clean(Base):
    """A correct item."""

    def test_enforce_merges_a_correct_item(self):
        outcome, _ = self.run_as("enforce")
        self.assertIsNone(outcome)
        self.assertEqual(self.project_head(), self.tip)
        self.assertEqual((self.entry()["guard_scan"]["outcome"], self.entry()["guard_scan"]["counts"]["error"]),
                         ("pass", 0))

    def test_off_runs_no_scan_and_the_records_say_so(self):
        with mock.patch.object(project_guard, "scan") as scan:
            outcome, printed = self.run_as("off")
        self.assertIsNone(outcome)
        scan.assert_not_called()
        self.assertEqual(self.entry()["guard_scan"]["outcome"], "off")
        self.assertIn("W001: guard scan: off (preflight)", printed)

    def test_a_scan_that_could_not_run_goes_on_loudly_in_report_unless_required(self):
        with mock.patch.object(project_guard_run, "SCAN", os.path.join(self.repo, "gone.py")):
            outcome, printed = self.run_as("report", required=False)
        self.assertIsNone(outcome, "report and not required: the item proceeds")
        self.assertEqual(self.entry()["guard_scan"]["outcome"], "not_run")
        self.assertIn("warning: W001: guard scan: not run (guard_scan.py is missing from the plugin)", printed)
        self.assertEqual(self.project_head(), self.tip)

    def test_enforce_parks_an_item_whose_scan_could_not_run_whatever_required_says(self):
        for required in (False, True):
            with mock.patch.object(project_guard_run, "SCAN", os.path.join(self.repo, "gone.py")):
                outcome, _ = self.run_as("enforce", required=required)
            self.assertEqual(outcome, ("parked", "guard scan did not run: guard_scan.py is missing from the plugin"))
            self.assertEqual(self.project_head(), self.project_tip)

    def test_a_timeout_cannot_open_the_merge_in_enforce(self):
        slow = os.path.join(self.repo, "slow.py")
        with open(slow, "w", encoding="utf-8") as handle:
            handle.write("import time\ntime.sleep(60)\n")
        with mock.patch.object(project_guard_run, "SCAN", slow), mock.patch.object(project_guard_run, "SCAN_SECONDS", 1):
            outcome, printed = self.run_as("enforce")
        self.assertEqual(outcome[0], "parked")
        self.assertIn("guard scan did not run: the scan did not finish in 1 seconds", outcome[1])
        self.assertIn("warning: W001: guard scan: not run", printed)

    def test_required_parks_an_item_whose_scan_could_not_run_in_report(self):
        with mock.patch.object(project_guard_run, "SCAN", os.path.join(self.repo, "gone.py")):
            outcome, _ = self.run_as("report", required=True)
        self.assertEqual(outcome, ("parked", "guard scan did not run: guard_scan.py is missing from the plugin"))
        self.assertEqual(self.project_head(), self.project_tip)

    def test_a_rerun_after_the_branch_already_moved_records_skipped_not_a_pass(self):
        self.assertIsNone(self.run_as("enforce")[0])
        self.status["items"]["W001"].pop("guard_scan")
        outcome, printed = self.run_as("enforce")
        self.assertIsNone(outcome)
        self.assertEqual(self.entry()["guard_scan"]["outcome"], "skipped")
        self.assertIn("warning: W001: guard scan: skipped (no commits in range)", printed)

    def test_a_status_from_before_this_change_resumes_as_not_yet_scanned(self):
        self.assertNotIn("guard_scan", self.entry())
        self.assertEqual(project_guard.section_lines(self.status), [])
        self.assertIn("guard_scan", project_run.read_preflight(
            "- Project branch: project/demo\n- Time limit per item: 1 hours\n"
            "- Budget: per item [80] agent runs · project [80] sessions · [none] tokens · [none] hours\n"))


class Submodule(Base):
    """An item that adds a submodule: content the scan does not read."""

    def prepare(self):
        """Add a gitlink and verify the item again."""
        self.git("update-index", "--add", "--cacheinfo", f"160000,{self.project_tip},vendor/lib")
        self.git("commit", "-q", "-m", f"[{self.number}] T03: a submodule")
        self.verify_again()

    def test_it_parks_in_enforce_and_is_a_listed_note_in_report(self):
        outcome, _ = self.run_as("enforce")
        self.assertEqual(outcome[0], "parked")
        self.assertIn("not scanned: `vendor/lib`", outcome[1])
        self.assertEqual(self.project_head(), self.project_tip)
        self.assertIsNone(self.run_as("report")[0])
        self.assertEqual(self.entry()["guard_scan"]["not_scanned"], ["vendor/lib"])
        self.assertEqual(self.project_head(), self.tip)


class KeyAdded(Base):
    """An item whose first commit adds a made-up AWS-style key."""

    def prepare(self):
        """Add the commit holding the key and verify the item again."""
        write(self.repo, "config.py", f'KEY = "{AWS}"\n')
        self.commit(f"[{self.number}] T02: config")
        self.verify_again()

    def test_report_merges_the_item_and_lists_the_finding_everywhere(self):
        outcome, printed = self.run_as("report")
        self.assertIsNone(outcome, "report mode refuses nothing")
        self.assertEqual(self.project_head(), self.tip)
        record = self.entry()["guard_scan"]
        self.assertEqual((record["mode"], record["outcome"], record["counts"]["error"]), ("report", "fail", 1))
        self.assertEqual(record["findings"][0]["file"], "config.py")
        self.assertIn("W001: - would block in enforce mode: [secrets/credential-pattern] `config.py:1` (commit ", printed)
        self.status.update(streak=0)
        self.entry().update(state="merged")
        with mock.patch.object(project_run, "save"), mock.patch.object(project_run, "settle"), \
                mock.patch.object(project_run, "publish") as publish, redirect_stdout(io.StringIO()):
            project_run.end_item({"backlog": []}, self.status, "W001", self.entry(), self.spec)
        with open(os.path.join(self.spec, "run-summary.md"), encoding="utf-8") as handle:
            summary = handle.read()
        self.assertIn("- Result: merged", summary)
        self.assertIn("would block in enforce mode: [secrets/credential-pattern] `config.py:1` (commit ", summary)
        self.assertIn(os.path.join(self.spec, "run-summary.md"), publish.call_args.args[2])
        status = {"project": "p", "branch": "b", "stopped": None, "items": self.status["items"], "totals": {
            "started_at": "t", "sessions": 0, "tokens": None, "agent_runs": 0}}
        self.assertIn("- W001: guard scan: report, fail;", project_run.render(status))
        json.dumps(self.entry())

    def test_enforce_parks_the_item_with_the_finding_and_moves_nothing(self):
        outcome, printed = self.run_as("enforce")
        self.assertEqual(outcome[0], "parked")
        self.assertIn("guard scan (enforce) refuses the merge: 1 blocking finding(s): "
                      "[secrets/credential-pattern] `config.py:1` (commit ", outcome[1])
        self.assertEqual(self.project_head(), self.project_tip)
        self.assertEqual(self.entry()["guard_scan"]["mode"], "enforce")
        self.assertIn("W001: - blocking: [secrets/credential-pattern] `config.py:1` (commit ", printed)

    def test_a_key_added_and_removed_in_two_commits_is_reported_in_report_and_parks_in_enforce(self):
        write(self.repo, "config.py", "KEY = 'from the environment'\n")
        self.commit(f"[{self.number}] T03: remove the key")
        self.verify_again()
        outcome, printed = self.run_as("report")
        self.assertIsNone(outcome)
        self.assertEqual(self.entry()["guard_scan"]["counts"]["error"], 1, "the net change no longer adds the key")
        self.assertIn("would block in enforce mode: [secrets/credential-pattern] `config.py:1` (commit ", printed)
        self.assertEqual(self.project_head(), self.tip)

    def test_enforce_parks_that_item_and_moves_nothing(self):
        write(self.repo, "config.py", "KEY = 'from the environment'\n")
        self.commit(f"[{self.number}] T03: remove the key")
        self.verify_again()
        outcome, _ = self.run_as("enforce")
        self.assertEqual(outcome[0], "parked")
        self.assertIn("`config.py:1` (commit ", outcome[1])
        self.assertEqual(self.project_head(), self.project_tip)
