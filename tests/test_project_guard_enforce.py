"""In enforce, a guard scan that parks the item on a file it could not read records fail, not pass."""
import json
import sys
import unittest
from unittest import mock

from guard_fixtures import GitCase
from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import project_guard  # noqa: E402
import project_guard_run  # noqa: E402


class EnforceOutcome(GitCase):
    """The recorded outcome agrees with what the merge does."""

    def merge(self, mode, unscanned):
        """Run the merge-time scan with one pack that passes and the given unread files; return (refusal, record)."""
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"big.bin": b"x" * 10}, "change")
        with open(project_guard_run.INDEX, encoding="utf-8") as handle:
            pack = json.load(handle)["packs"][0]
        found = {"guardrails": "ran", "packs": [{"id": pack["id"], "mode": "report", "outcome": "pass"}],
                 "results": [], "unscanned": unscanned}
        entry = {}
        with mock.patch.object(project_guard_run, "call", return_value=(found, None)), \
                mock.patch("builtins.print"):
            why = project_guard.at_merge({"guard_scan": mode, "guard_scan_required": True}, "W001", entry, self.repo,
                                         base, head, None)
        return why, entry["guard_scan"], pack["id"]

    def test_an_enforce_scan_that_parks_on_an_unread_file_records_fail(self):
        why, record, name = self.merge("enforce", ["big.bin"])
        self.assertIn("not scanned: `big.bin`", why)
        self.assertEqual(record["outcome"], "fail")
        self.assertEqual(record["packs"], [{"id": name, "outcome": "fail"}])
        self.assertTrue(project_guard.lines(record)[0].startswith(f"guard scan: enforce, fail; packs {name} fail;"),
                        project_guard.lines(record)[0])

    def test_a_report_scan_with_an_unread_file_still_records_pass_and_merges(self):
        why, record, _ = self.merge("report", ["big.bin"])
        self.assertIsNone(why)
        self.assertEqual(record["outcome"], "pass")

    def test_an_enforce_scan_that_read_every_file_passes_silently(self):
        why, record, _ = self.merge("enforce", [])
        self.assertIsNone(why)
        self.assertEqual(record["outcome"], "pass")
        self.assertEqual(record["not_scanned"], [])


if __name__ == "__main__":
    unittest.main()
