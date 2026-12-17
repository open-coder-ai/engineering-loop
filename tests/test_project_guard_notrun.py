"""Tests that every way the guard scan cannot run is a not_run record with its reason, and that enforce always parks."""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from guard_fixtures import GitCase
from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import project_guard  # noqa: E402
import project_guard_run  # noqa: E402

ROUTES = [
    ("timeout", "import time\ntime.sleep(60)\n", "did not finish in 1 seconds"),
    ("exit 2", "import sys\nprint('{\"guardrails\": \"not run\", \"exit\": 2, \"error\": \"stopped\"}')\nsys.exit(2)\n",
     "the scan exited 2: stopped"),
    ("a crash in a check", "import sys\nprint('{\"guardrails\": \"not run\", \"exit\": 2, \"error\": \"unexpected error\"}')\n"
     "sys.exit(2)\n", "the scan exited 2: unexpected error"),
    ("a crash of the script", "raise SystemExit(1)\n", "the scan exited 1"),
    ("bad json", "print('not json at all')\n", "output the driver cannot read"),
    ("wrong shape", "print('[1, 2]')\n", "output the driver cannot read"),
    ("script missing", None, "guard_scan.py is missing from the plugin"),
    ("too many commits", "print('{}')\n", "2 commits, more than the 1 the driver scans"),
]


class DidNotRun(GitCase):
    """The scan fails to run by each route; in enforce the item always parks, in report only when it is required."""

    def fake(self, source):
        """Make a stand-in scan script (None: none at all) and point the driver at it."""
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(folder, ignore_errors=True))
        path = os.path.join(folder, "guard_scan.py")
        if source is not None:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(source)
        patch = mock.patch.object(project_guard_run, "SCAN", path if source is not None else path + ".gone")
        patch.start()
        self.addCleanup(patch.stop)

    def test_each_route_is_a_not_run_record_with_its_reason_and_parks_in_enforce_or_when_required(self):
        base = self.git("rev-parse", "HEAD")
        self.commit({"a.py": "x = 1\n"}, "one")
        head = self.commit({"a.py": "x = 2\n"}, "two")
        for name, source, reason in ROUTES:
            with self.subTest(name), mock.patch.object(project_guard_run, "SCAN_SECONDS", 1), \
                    mock.patch.object(project_guard_run, "MAX_COMMITS", 1 if name == "too many commits" else 200), \
                    mock.patch.object(project_guard_run, "MAX_PARTS", 1 if name == "too many commits" else 5):
                self.fake(source)
                record = project_guard.scan(self.repo, base, head)
                self.assertEqual(record["outcome"], "not_run", record)
                self.assertIn(reason, record["reason"])
                for mode, required, parks in (("report", False, False), ("report", True, True),
                                              ("enforce", False, True), ("enforce", True, True)):
                    full = {**record, "mode": mode, "required": required}
                    shown = project_guard.lines(full)[0]
                    self.assertTrue(shown.startswith("guard scan: not run ("), shown)
                    self.assertIn("the item is parked" if parks else "went on without the scan", shown)
                    self.assertEqual(project_guard.refusal(full), f"guard scan did not run: {record['reason']}"
                                     if parks else None, (mode, required))

    def test_an_unreadable_pack_index_is_not_run_too(self):
        with mock.patch.object(project_guard_run, "INDEX", os.path.join(self.repo, "no-index.json")):
            record = project_guard.scan(self.repo, "a", "b")
        self.assertEqual(record["outcome"], "not_run")
        self.assertIn("pack index cannot be read", record["reason"])
        self.assertEqual(project_guard.refusal({**record, "mode": "enforce", "required": False}),
                         f"guard scan did not run: {record['reason']}")


if __name__ == "__main__":
    unittest.main()
