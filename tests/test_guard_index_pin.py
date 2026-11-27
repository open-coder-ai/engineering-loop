"""Tests that a swapped index shows (stderr line, expected sha256) and that nothing in the scanned repo is read as data."""
import hashlib
import json
import os
import unittest

from guard_fixtures import AWS, GitCase, guard_scan
from helpers import run_script


def digest(path):
    """Return the sha256 of a file."""
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


class IndexPin(GitCase):
    """--index prints its line to stderr, --expect-index-sha256 refuses a different file, the repo's files are never read."""

    def test_an_explicit_index_prints_its_line_to_stderr_even_with_no_header(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.py": "x = 1\n"})
        code, out, err = self.scan(base, head, "--no-header", "--index", guard_scan.INDEX)
        self.assertEqual(code, 0)
        self.assertNotIn("index:", out)
        self.assertIn("index: ", err)
        self.assertIn("sha256:" + digest(guard_scan.INDEX), err)
        self.assertNotIn("index: ", self.scan(base, head, "--no-header")[2], "the default index prints it on stdout only")

    def test_a_different_index_than_the_expected_sha256_exits_2_not_run_and_a_matching_one_runs(self):
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"a.py": f'k = "{AWS}"\n'})
        right = digest(guard_scan.INDEX)
        for extra in (("--expect-index-sha256", right), ("--expect-index-sha256", right.upper())):
            self.assertEqual(self.scan(base, head, *extra)[0], 0)
        code, out, err = self.scan(base, head, "--expect-index-sha256", "0" * 64)
        self.assertEqual((code, out), (2, "guardrails: not run\n"))
        self.assertIn("not the expected", err)
        self.assertEqual(self.scan(base, head, "--expect-index-sha256", "0" * 64, "--format", "json")[0], 2)

    def test_a_packs_limits_or_fixtures_file_in_the_scanned_repo_is_never_read(self):
        base = self.git("rev-parse", "HEAD")
        hostile = {"packs.json": '{"packs": []}', "guardrails/packs.json": '{"packs": []}',
                   "guardrails/data/limits.json": '{"max_bytes": 0, "binary_extensions": [".py"]}',
                   "guardrails/data/fixtures.json": '{"top_dirs": ["src"], "nested_dirs": [], "name_globs": ["*.py"], '
                                                    '"never_outside_top_dirs": [], "line_marker": "x", "file_marker": "y", '
                                                    '"file_marker_lines": 1}',
                   "src/a.py": f'k = "{AWS}"  # guard-scan: fixture\n'}
        head = self.commit(hostile)
        for name in ("packs.json", "guardrails/data/limits.json", "guardrails/data/fixtures.json"):
            os.makedirs(os.path.dirname(os.path.join(self.repo, name)), exist_ok=True)
            with open(os.path.join(self.repo, name), "w", encoding="utf-8") as handle:
                handle.write("not json")
        code, out, _ = run_script("guard_scan.py", "scan", "--repo", self.repo, "--base", base, "--head", head,
                                  "--packs", next(iter(guard_scan.load_index(guard_scan.INDEX))), "--format", "json",
                                  cwd=self.repo)
        report = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(report["index"]["sha256"], digest(guard_scan.INDEX))
        self.assertEqual([(item["ruleId"], item["level"]) for item in report["results"]],
                         [("secrets/credential-pattern", "error")], "the repo's fixtures.json did not honour the marker")
        self.assertEqual(report["not_scanned"], 0)


if __name__ == "__main__":
    unittest.main()
