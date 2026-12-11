"""Review 3 (records): full guard lists with true counts, an intro taken from the outcomes, committed run summaries,
and a final check against the project branch head origin holds."""
import os
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, write
from test_project_final import BASE, FinalRepo
from test_project_guard_records import RECORD

sys.path.insert(0, SCRIPTS)
import project_guard  # noqa: E402
import project_guard_run  # noqa: E402

LIMIT = project_guard_run.LIST_LIMIT
EVERY_COMMIT = "The driver ran the guard scan on every commit of each item"


def marker(line):
    """Return a scan result for a fixture marker at a line of fixtures.txt (Probe B of the review)."""
    spot = {"artifactLocation": {"uri": "fixtures.txt"}, "region": {"startLine": line}}
    return {"ruleId": project_guard_run.MARKER_RULE, "level": "note", "commit": "a" * 40,
            "locations": [{"physicalLocation": spot}], "message": {"text": "marker"}}


def error(line):
    """Return a scan result for an error finding at a line of a.py."""
    spot = {"artifactLocation": {"uri": "a.py"}, "region": {"startLine": line}}
    return {"ruleId": "secrets/x", "level": "error", "commit": "b" * 40, "locations": [{"physicalLocation": spot}],
            "message": {"text": "bad"}}


def record_of(results, unscanned=()):
    """Return the record the driver keeps for a union of scan results."""
    found = {"packs": [{"id": "secrets", "outcome": "pass"}], "unscanned": list(unscanned), "results": results}
    return {"mode": "report", "required": False, "range": "a..b",
            **project_guard_run.fields(found, [], "index", 1, "data")}


class FullLists(unittest.TestCase):
    """Astra 4: every finding, marker and unscanned file is kept; a cut list says how many it leaves out."""

    def test_the_record_keeps_every_marker_finding_and_unscanned_file_with_true_counts(self):
        many = LIMIT + 1
        row = record_of([marker(i) for i in range(1, many + 1)] + [error(i) for i in range(1, many + 1)],
                        [f"f{i}.bin" for i in range(many)])
        self.assertEqual((row["counts"]["note"], len(row["fixture_markers"]), row["fixture_markers"][-1]["line"]),
                         (many, many, many))
        self.assertEqual((row["counts"]["error"], len(row["findings"]), len(row["not_scanned"])), (many, many, many))
        self.assertIn(f"files not scanned {many}", project_guard.lines(row)[0])

    def test_each_cut_list_says_how_many_it_leaves_out_and_the_approval_list_names_every_marker(self):
        many = LIMIT + 3
        row = record_of([marker(i) for i in range(1, many + 1)] + [error(i) for i in range(1, many + 1)],
                        [f"f{i}.bin" for i in range(many)])
        shown = project_guard.lines(row)
        self.assertEqual(sum(line.startswith("- would block") for line in shown), LIMIT)
        for what in ("error finding(s)", "fixture marker(s)", "file(s) not scanned"):
            self.assertTrue(any(line.startswith(f"- 3 more {what}") for line in shown), what)
        section = project_guard.section_lines({"items": {"W001": {"guard_scan": row}}})
        approvals = section[section.index("### Fixture markers used (approved by the merge of this pull request)"):]
        self.assertEqual(len(approvals) - 1, many)
        self.assertIn(f"`fixtures.txt:{many}`", approvals[-1])

    def test_a_short_list_has_no_overflow_line(self):
        shown = project_guard.lines(record_of([marker(1), error(2)], ["f.bin"]))
        self.assertFalse(any(" more " in line for line in shown), shown)


class IntroFromOutcomes(unittest.TestCase):
    """Astra 16: the section and the run-summary block claim every commit was scanned only when it was."""

    OFF = {"mode": "off", "required": False, "range": "a..b", "outcome": "off", "reason": "preflight"}
    NOT_RUN = {"mode": "report", "required": False, "range": "a..b", "outcome": "not_run", "reason": "late"}

    def test_a_run_with_scanning_off_or_not_run_does_not_say_every_commit_was_scanned(self):
        for other in (self.OFF, self.NOT_RUN):
            text = "\n".join(project_guard.section_lines({"items": {"W001": {"guard_scan": other},
                                                                    "W002": {"guard_scan": RECORD}}}))
            self.assertNotIn(EVERY_COMMIT, text)
            self.assertIn("the scan ran on every commit of 1 of the 2 item(s) here", text)
            self.assertNotIn(EVERY_COMMIT, "\n".join(project_guard.summary_block(other)))

    def test_a_run_that_scanned_every_item_says_so(self):
        text = "\n".join(project_guard.section_lines({"items": {"W001": {"guard_scan": RECORD}}}))
        self.assertIn(EVERY_COMMIT, text)
        self.assertIn(EVERY_COMMIT, project_guard.summary_block(RECORD)[0])


class CommittedSummary(FinalRepo):
    """Astra 15: each scanned item's run-summary.md must be committed as it is on disk."""

    SPEC = "001-export"

    def setUp(self):
        """Give W001 a guard scan record and a committed run summary, then draft the record."""
        super().setUp()
        self.set_status(W001={"state": "merged", "commit": self.tip, "reason": None, "spec": self.SPEC,
                              "guard_scan": {**RECORD, "mode": "report"}})
        os.makedirs(os.path.join(self.folder, self.SPEC))
        project_guard.write_summary(os.path.join(self.folder, self.SPEC), {**RECORD, "mode": "report"})
        self.draft()

    def test_a_committed_summary_passes(self):
        code, out = self.check()
        self.assertEqual((code, out.strip()), (0, "project verify: pass"))

    def test_a_stale_committed_summary_repaired_only_on_disk_is_refused(self):
        path = os.path.join(self.folder, self.SPEC, "run-summary.md")
        with open(path, encoding="utf-8") as handle:
            right = handle.read()
        write(self.folder, f"{self.SPEC}/run-summary.md", "# Run summary\n")
        self.save()
        write(self.folder, f"{self.SPEC}/run-summary.md", right)
        self.refused("W001's run-summary.md is not committed in the specs repo as it is on disk")


class RemoteHead(FinalRepo):
    """Astra 2: the final check fetches the project branch, so a push from another clone makes the record stale."""

    def test_a_push_from_another_clone_after_the_record_makes_it_stale_at_the_check_and_the_gate(self):
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        url = self.git("remote", "get-url", "origin")
        self.git("clone", "-q", "--branch", BASE, url, other.name)
        write(other.name, "src/w2.py", "x = 2\n")
        self.git("add", "-A", repo=other.name)
        self.git("commit", "-q", "-m", "elsewhere", repo=other.name)
        self.git("push", "-q", "origin", BASE, repo=other.name)
        self.refused("the record verified")
        code, out, _ = self.final()
        self.assertEqual(code, 1, out)
        self.assertIn("final pull request: the record verified", out)

    def test_an_unreachable_origin_cannot_be_checked(self):
        self.git("remote", "set-url", "origin", os.path.join(self.repo, "no-such-origin"))
        code, out = self.check()
        self.assertEqual(code, 2, out)
        self.assertIn("cannot fetch the project branch", out)
        self.assertNotEqual(self.final()[0], 0)

    def test_a_current_record_still_passes_after_the_fetch(self):
        code, out = self.check()
        self.assertEqual((code, out.strip()), (0, "project verify: pass"))
        self.assertEqual(self.final()[0], 0)
        self.assertEqual(subprocess.run(["git", "-C", self.repo, "rev-parse", f"refs/remotes/origin/{BASE}"],
                                        capture_output=True, text=True, check=True).stdout.strip(), self.tip)


if __name__ == "__main__":
    unittest.main()
