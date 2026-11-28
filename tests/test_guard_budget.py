"""Tests that the guard scan's change reader stops ("not run") past its byte and file budget for the whole change."""
import contextlib
import io
import unittest
import unittest.mock

from guard_fixtures import ALL, GitCase, guard_scan

from guard_checks import base, gitchange


def limits(**budget):
    """Return a data() that gives limits.json with the budget changed and every other file as it is."""
    real = base.data

    def data(name):
        """Return the data file, the budget replaced in limits.json."""
        return {**real(name), **budget} if name == "limits.json" else real(name)

    return data


class Budget(GitCase):
    """The reader holds at most max_total_bytes of blobs and max_files rows; past either, nothing is a pass."""

    def read(self, base_sha, head, **budget):
        """Return (the SystemExit code or None, stderr) of reading base..head under the budget."""
        err = io.StringIO()
        with unittest.mock.patch.object(gitchange, "data", limits(**budget)), contextlib.redirect_stderr(err):
            try:
                gitchange.changed_files(self.repo, base_sha, head)
            except SystemExit as stopped:
                return stopped.code, err.getvalue()
        return None, err.getvalue()

    def test_a_change_over_the_byte_budget_stops(self):
        start = self.git("rev-parse", "HEAD")
        head = self.commit({"a.txt": "x" * 30, "b.txt": "y" * 30})
        code, err = self.read(start, head, max_total_bytes=40)
        self.assertEqual(code, 2)
        self.assertIn("over the scan's budget of 40 bytes", err)
        self.assertEqual(self.read(start, head, max_total_bytes=60)[0], None)

    def test_a_change_over_the_file_budget_stops_before_any_blob_is_read(self):
        start = self.git("rev-parse", "HEAD")
        head = self.commit({"a.txt": "1\n", "b.txt": "2\n", "c.txt": "3\n"})
        with unittest.mock.patch.object(gitchange.Blobs, "get", side_effect=AssertionError("a blob was read")):
            code, err = self.read(start, head, max_files=2)
        self.assertEqual(code, 2)
        self.assertIn("3 changed files, over the scan's budget of 2", err)
        self.assertEqual(self.read(start, head, max_files=3)[0], None)

    def scan(self, start, head, budget):
        """Return (exit code, stdout) of the scan run in this process under a byte budget."""
        out = io.StringIO()
        with unittest.mock.patch.object(gitchange, "data", limits(max_total_bytes=budget)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit) as end:
            guard_scan.main(["scan", "--repo", self.repo, "--base", start, "--head", head, "--packs", ALL,
                            "--no-header"])
        return end.exception.code, out.getvalue()

    def test_the_scan_says_not_run_and_exits_2_past_the_budget(self):
        start = self.git("rev-parse", "HEAD")
        head = self.commit({"a.txt": "x" * 30, "b.txt": "y" * 30})
        self.assertEqual(self.scan(start, head, 40), (2, "guardrails: not run\n"))
        self.assertEqual(self.scan(start, head, 60)[0], 0)

    def test_the_shipped_limits_name_both_budgets(self):
        shipped = base.data("limits.json")
        self.assertGreaterEqual(shipped["max_total_bytes"], 20 * shipped["max_bytes"])
        self.assertGreater(shipped["max_files"], 0)


if __name__ == "__main__":
    unittest.main()
