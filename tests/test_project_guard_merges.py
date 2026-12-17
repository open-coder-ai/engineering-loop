"""Tests that a merge is judged on what its resolution adds, and a root commit is scanned whole with --commit."""
import json
import os
import sys
import unittest
from unittest import mock

from guard_fixtures import AWS, GitCase, ALL
from helpers import SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)
import project_guard  # noqa: E402
import project_guard_run  # noqa: E402


class Merges(GitCase):
    """An item that merges the project branch back in is judged on its own change, not the project branch's."""

    def test_a_merge_that_brings_in_a_project_branch_secret_does_not_blame_the_item(self):
        start = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "-b", "item")
        self.commit({"feature.py": "x = 1\n"}, "item work")
        self.git("checkout", "-q", "-")
        tip = self.commit({"upstream.py": f'aws = "{AWS}"\n'}, "project branch change")
        self.git("checkout", "-q", "item")
        self.git("merge", "-q", "--no-edit", "--no-ff", tip)
        head = self.git("rev-parse", "HEAD")
        self.assertNotEqual(start, tip)
        record = project_guard.scan(self.repo, tip, head)
        self.assertEqual((record["outcome"], record["counts"]["error"]), ("pass", 0), record)
        self.assertEqual(record["commits"], 2, record)

    def merge_with(self, upstream, resolution):
        """Merge a project-branch commit of upstream files into an item branch, amending resolution in; return it."""
        self.git("checkout", "-q", "-b", "item")
        self.commit({"feature.py": "x = 1\n"}, "item work")
        self.git("checkout", "-q", "-")
        tip = self.commit(upstream, "project branch change")
        self.git("checkout", "-q", "item")
        self.git("merge", "-q", "--no-commit", "--no-ff", tip)
        for name, text in resolution.items():
            with open(os.path.join(self.repo, name), "w", encoding="utf-8") as handle:
                handle.write(text)
            self.git("add", "--", name)
        self.git("commit", "-q", "--no-edit")
        return tip, self.git("rev-parse", "HEAD")

    def test_a_secret_added_by_a_merges_own_resolution_and_removed_later_is_found_on_the_merge(self):
        tip, merge = self.merge_with({"other.txt": "later\n"}, {"evil.py": f'aws = "{AWS}"\n'})
        head = self.commit({"evil.py": "aws = None\n"}, "remove it")
        record = project_guard.scan(self.repo, tip, head)
        self.assertEqual(record["outcome"], "fail", record)
        self.assertEqual([(item["file"], item["commit"]) for item in record["findings"]], [("evil.py", merge[:12])])

    def test_a_clean_merge_of_an_unpinned_action_on_the_project_branch_does_not_blame_the_item(self):
        flow = "on: push\njobs:\n  a:\n    runs-on: x\n    steps:\n      - uses: actions/checkout@v4\n"
        tip, merge = self.merge_with({".github/workflows/ci.yml": flow}, {})
        record = project_guard.scan(self.repo, tip, merge)
        self.assertEqual(record["findings"], [], record)

    def test_without_gits_own_merge_the_other_sides_code_is_not_blamed_on_the_merge(self):
        """Review C-P3, finding 3: against the first parent alone, a project-branch file would be the item's finding."""
        tip, merge = self.merge_with({"upstream.py": f'aws = "{AWS}"\n'}, {})
        with mock.patch.object(project_guard_run, "auto_merge", return_value=None):
            record = project_guard.scan(self.repo, tip, merge)
        self.assertEqual((record["outcome"], record["findings"]), ("pass", []), record)

    def test_without_gits_own_merge_a_secret_the_resolution_adds_is_still_found_on_the_merge(self):
        tip, merge = self.merge_with({"other.txt": "later\n"}, {"evil.py": f'aws = "{AWS}"\n'})
        with mock.patch.object(project_guard_run, "auto_merge", return_value=None):
            record = project_guard.scan(self.repo, tip, merge)
        self.assertEqual([(item["file"], item["commit"]) for item in record["findings"]], [("evil.py", merge[:12])])

    def test_without_gits_own_merge_a_secret_the_item_added_on_its_side_is_found_on_its_own_commit(self):
        self.git("checkout", "-q", "-b", "item")
        added = self.commit({"feature.py": f'aws = "{AWS}"\n'}, "item work")
        self.git("checkout", "-q", "-")
        tip = self.commit({"other.txt": "later\n"}, "project branch change")
        self.git("checkout", "-q", "item")
        self.git("merge", "-q", "--no-edit", "--no-ff", tip)
        with mock.patch.object(project_guard_run, "auto_merge", return_value=None):
            record = project_guard.scan(self.repo, tip, self.git("rev-parse", "HEAD"))
        self.assertEqual([(item["file"], item["commit"]) for item in record["findings"]], [("feature.py", added[:12])])

    def test_a_secret_the_item_adds_beside_a_merge_is_still_found_with_its_commit(self):
        self.git("checkout", "-q", "-b", "item")
        added = self.commit({"feature.py": f'aws = "{AWS}"\n'}, "item work")
        self.git("checkout", "-q", "-")
        tip = self.commit({"other.txt": "later\n"}, "project branch change")
        self.git("checkout", "-q", "item")
        self.git("merge", "-q", "--no-edit", "--no-ff", tip)
        record = project_guard.scan(self.repo, tip, self.git("rev-parse", "HEAD"))
        self.assertEqual(record["outcome"], "fail", record)
        self.assertEqual([(item["file"], item["commit"]) for item in record["findings"]], [("feature.py", added[:12])])

    def test_a_root_commit_in_range_is_scanned_whole_not_a_not_run(self):
        orphan = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "--orphan", "fresh")
        self.git("rm", "-rq", "--cached", ".")
        root = self.commit({"app.py": f'aws = "{AWS}"\n'}, "root")
        head = self.commit({"README.txt": "more\n"}, "next")
        record = project_guard.scan(self.repo, orphan, head)
        self.assertEqual(record["outcome"], "fail", record)
        self.assertEqual([(item["file"], item["commit"]) for item in record["findings"]], [("app.py", root[:12])])

    def test_jobs_name_a_root_with_commit_and_a_merge_with_gits_own_merge(self):
        jobs = project_guard_run.jobs_of([("a" * 40, []), ("b" * 40, ["a" * 40]), ("c" * 40, ["b" * 40, "d" * 40])],
                                         "B", "H", lambda parents: "M" if parents == ["b" * 40, "d" * 40] else None)
        self.assertEqual(jobs, [(["--commit", "a" * 40], "a" * 12), (["--base", "b" * 40 + "^", "--head", "b" * 40],
                                                                     "b" * 12), (["--base", "M", "--head", "c" * 40],
                                                                                 "c" * 12),
                                (["--base", "B", "--head", "H"], None)])

    def test_jobs_scan_a_merge_git_cannot_make_against_each_parent(self):
        jobs = project_guard_run.jobs_of([("c" * 40, ["b" * 40, "d" * 40])], "B", "H")
        self.assertEqual(jobs, [(["--base", "b" * 40, "--head", "c" * 40], "c" * 12),
                                (["--base", "d" * 40, "--head", "c" * 40], "c" * 12), (["--base", "B", "--head", "H"], None)])
        self.assertTrue(all(isinstance(label, project_guard_run.Resolution) for _, label in jobs[:2]))


class CommitOption(GitCase):
    """guard_scan.py scan --commit scans a commit's whole tree as added files."""

    def test_commit_alone_scans_every_file_as_added(self):
        head = self.commit({"app.py": f'aws = "{AWS}"\n'}, "add")
        code, out, err = run_script("guard_scan.py", "scan", "--repo", self.repo, "--commit", head, "--packs", ALL,
                                    "--format", "json")
        self.assertIn(code, (0, 1), err)
        found = json.loads(out)
        self.assertEqual(found["guardrails"], "ran", found)
        self.assertIn(("secrets/credential-pattern", "app.py"), [
            (item["ruleId"], item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"])
            for item in found["results"]])

    def test_commit_with_base_or_without_either_is_refused(self):
        head = self.git("rev-parse", "HEAD")
        for extra in (["--commit", head, "--base", head], ["--base", head], []):
            code, _, err = run_script("guard_scan.py", "scan", "--repo", self.repo, *extra, "--packs", ALL)
            self.assertEqual(code, 2, (extra, err))
            self.assertIn("--commit alone", err)


if __name__ == "__main__":
    unittest.main()
