"""Tests for feature_overlap.py: which running features change the same files, read from the branch diffs alone."""
import contextlib
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, allow_remote, write

sys.path.insert(0, SCRIPTS)
import feature_overlap  # noqa: E402
import loop_paths  # noqa: E402

SHA = "a" * 64
TEST_HOME = {"ENGINEERING_LOOP_SPECS": ""}


class ModuleShapeTest(unittest.TestCase):
    """feature_overlap.py runs every git question through loop_paths.run_in, never a raw process."""

    def test_the_module_has_no_subprocess_reference(self):
        """A grep of the module finds no subprocess import or call."""
        with open(os.path.join(SCRIPTS, "feature_overlap.py"), encoding="utf-8") as handle:
            self.assertNotIn("subprocess", handle.read())


class OverlapCase(RepoCase):
    """A production repo with an origin that holds loop/* branches, and a layout-2 project folder of splits."""

    def setUp(self):
        """Create the origin, push main, and an empty layout-2 project folder."""
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": home.name, **TEST_HOME})
        patch.start()
        self.addCleanup(patch.stop)
        bare = tempfile.TemporaryDirectory()
        self.addCleanup(bare.cleanup)
        self.origin = os.path.realpath(bare.name)
        self.git("init", "-q", "--bare", "-b", "main", repo=self.origin)
        allow_remote(self.origin)
        self.git("remote", "add", "origin", self.origin)
        self.git("push", "-q", "origin", "main")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = os.path.realpath(folder.name)
        write(self.folder, ".layout", "specs-layout: 2\n")
        self.paths = {"folder": self.folder, "layout": 2, "project": "demo"}

    def split(self, name, features=(), state="running", locked=(), shipped=False):
        """Write a split folder with a status.json listing `features` in `state` and a tests lock of `locked` paths."""
        folder = os.path.join(self.folder, name)
        write(folder, "split.md", "kind: project\n")
        status = {"items": {one: {"state": state} for one in features}}
        status.update({"shipped": {"at": "now"}} if shipped else {})
        write(folder, "status.json", json.dumps(status))
        if locked:
            write(folder, "tests-lock.json", json.dumps({"tasks": {"t": {"files": {one: SHA for one in locked}}},
                                                         "changes": []}))
        return folder

    def branch(self, feature, files, push=True):
        """Create loop/feature from main with these files written (a name maps to its text), push it, return to main."""
        self.git("checkout", "-q", "-b", f"loop/{feature}", "main")
        for name, text in files.items():
            write(self.repo, name, text)
        self.commit(f"work on {feature}")
        if push:
            self.git("push", "-q", "origin", f"loop/{feature}")
        self.git("checkout", "-q", "main")
        self.git("branch", "-q", "-D", f"loop/{feature}") if push else None

    def main(self, *args):
        """Run the module's command line in-process; return (exit code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(loop_paths, "locate", return_value=self.paths):
            code = feature_overlap.main(["--repo", self.repo, *args])
        return code, out.getvalue(), err.getvalue()


class BranchFilesTest(OverlapCase):
    """What a branch changed is read from its diff with the merge-base of the default branch."""

    def test_lists_only_what_the_branch_changed_since_the_merge_base(self):
        """A file main changed after the branch left is not the branch's change."""
        self.branch("alpha", {"src/a.py": "a\n", "README.md": "alpha\n"})
        write(self.repo, "later.txt", "main moved\n")
        self.commit("main moves on")
        self.git("push", "-q", "origin", "main")
        feature_overlap.fetch(self.repo)
        base = feature_overlap.default_base(self.repo)
        self.assertEqual(feature_overlap.branch_files(self.repo, base, "alpha"), {"src/a.py", "README.md"})

    def test_a_move_lists_both_ends(self):
        """A rename counts for the old and the new path, so a feature that edits the old one overlaps."""
        write(self.repo, "old.py", "x = 1\n" * 20)
        self.commit("add old")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "-b", "loop/mover", "main")
        self.git("mv", "old.py", "new.py")
        self.commit("move")
        self.git("push", "-q", "origin", "loop/mover")
        self.git("checkout", "-q", "main")
        feature_overlap.fetch(self.repo)
        files = feature_overlap.branch_files(self.repo, feature_overlap.default_base(self.repo), "mover")
        self.assertEqual(files, {"old.py", "new.py"})

    def test_a_feature_with_no_pushed_branch_is_none(self):
        """No branch yet is not an empty change set."""
        feature_overlap.fetch(self.repo)
        self.assertIsNone(feature_overlap.branch_files(self.repo, feature_overlap.default_base(self.repo), "ghost"))

    def test_default_base_without_origin_refs_is_unreadable(self):
        """A checkout with no origin default branch refuses; it never reports 'no overlap'."""
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        with self.assertRaises(feature_overlap.Unreadable):
            feature_overlap.default_base(self.repo)

    def test_fetch_failure_is_unreadable(self):
        """A remote that cannot be fetched stops the report."""
        self.git("remote", "set-url", "origin", os.path.join(self.origin, "gone"))
        with self.assertRaises(feature_overlap.Unreadable):
            feature_overlap.fetch(self.repo)


class NoProgramTest(OverlapCase):
    """Reading a branch diff never runs a program named in the repo's config or attributes."""

    def hostile(self):
        """Point diff.external, a textconv driver and a diff driver at a script that writes a marker; return it."""
        marker = os.path.join(self.repo, "..", "marker-" + os.path.basename(self.repo))
        marker = os.path.realpath(os.path.dirname(self.repo)) + os.sep + "marker-" + os.path.basename(self.repo)
        script = os.path.join(self.repo, ".git", "hook.py")
        with open(script, "w", encoding="utf-8") as handle:
            handle.write(f"#!{sys.executable}\nopen({marker!r}, 'a').write('ran')\n")
        os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR)
        self.git("config", "diff.external", script)
        self.git("config", "diff.evil.textconv", script)
        self.git("config", "diff.evil.command", script)
        write(self.repo, ".git/info/attributes", "*.py diff=evil\n")
        return marker

    def test_no_program_runs_reading_a_branch(self):
        """Marker test: the same repo config does run a program for a plain `git diff`, and not for branch_files."""
        self.branch("alpha", {"src/a.py": "a\n"})
        marker = self.hostile()
        feature_overlap.fetch(self.repo)
        base = feature_overlap.default_base(self.repo)
        self.assertEqual(feature_overlap.branch_files(self.repo, base, "alpha"), {"src/a.py"})
        self.assertFalse(os.path.exists(marker), "branch_files ran a program from the repo's config")
        self.git("diff", f"{base}...refs/remotes/origin/loop/alpha")
        self.assertTrue(os.path.exists(marker), "control: the hostile config must run for a plain git diff")
        os.remove(marker)
        feature_overlap.branch_files(self.repo, base, "alpha")
        self.assertFalse(os.path.exists(marker))


class CompareTest(unittest.TestCase):
    """compare() pairs features by common files and marks files another split's tests lock holds."""

    def test_pairs_and_locks(self):
        """Two features of different splits sharing two files, one in the other split's lock."""
        files = {"a": {"x.py", "y.py", "own.py"}, "b": {"x.py", "y.py"}, "c": {"z.py"}}
        splits = {"a": "one", "b": "two", "c": "two"}
        found = feature_overlap.compare(files, splits, {"one": {"own.py"}, "two": {"y.py"}})
        self.assertEqual(sorted(found), ["a", "b"])
        self.assertEqual(found["a"], [{"feature": "b", "split": "two", "same_split": False, "files": ["x.py", "y.py"],
                                       "locked": {"y.py": ["two"]}}])
        self.assertEqual(found["b"][0]["locked"], {})  # y.py is b's own split's lock, not another split's
        self.assertNotIn("c", found)

    def test_same_split(self):
        """Features of one split are reported as the same split."""
        found = feature_overlap.compare({"a": {"x"}, "b": {"x"}}, {"a": "s", "b": "s"}, {})
        self.assertTrue(found["a"][0]["same_split"])

    def test_summary_caps_files_and_names_locks(self):
        """The status line shows four files and a count, the split, and the lock."""
        one = {"feature": "b", "split": "two", "same_split": False, "files": [f"f{n}" for n in range(6)],
               "locked": {"f1": ["two"]}}
        self.assertEqual(feature_overlap.summary(one), "b [two]: f0, f1, f2, f3 (+2 more); f1 locked in two")


class ReportTest(OverlapCase):
    """compute, apply, update and the command over a real origin."""

    def two_splits(self):
        """Two splits with two running features each branch changing shared.py; a locked test in split two."""
        self.split("one", ["alpha"])
        self.split("two", ["beta", "gamma"], locked=["tests/test_shared.py"])
        self.branch("alpha", {"shared.py": "1\n", "tests/test_shared.py": "t\n"})
        self.branch("beta", {"shared.py": "2\n"})
        self.branch("gamma", {"only_gamma.py": "g\n"})

    def test_compute_reports_pairs_across_splits(self):
        """alpha and beta share shared.py; gamma has no overlap; the locked test is marked for alpha only."""
        self.two_splits()
        found = feature_overlap.compute(self.paths, self.repo)
        self.assertEqual(sorted(found), ["alpha", "beta", "gamma"])
        self.assertEqual([(one["feature"], one["files"]) for one in found["alpha"]], [("beta", ["shared.py"])])
        self.assertEqual(found["gamma"], [])
        self.branch("delta", {"tests/test_shared.py": "changed\n"})
        self.split("three", ["delta"])
        found = feature_overlap.compute(self.paths, self.repo)
        self.assertEqual(found["delta"][0]["feature"], "alpha")
        self.assertEqual(found["delta"][0]["locked"], {"tests/test_shared.py": ["two"]})

    def test_merged_dropped_and_shipped_are_not_running(self):
        """A merged feature, a shipped split's feature and a feature without a branch take no part."""
        self.split("one", ["alpha"])
        self.split("two", ["beta"], state="merged")
        self.split("three", ["gamma"], shipped=True)
        self.split("four", ["delta"])
        for name in ("alpha", "beta", "gamma"):
            self.branch(name, {"shared.py": name})
        found = feature_overlap.compute(self.paths, self.repo)
        self.assertEqual(found, {"alpha": []})

    def test_apply_writes_only_the_status_it_is_given(self):
        """apply sets overlaps on the entries of one status, clears a stale one, and says whether it changed."""
        self.two_splits()
        found = feature_overlap.compute(self.paths, self.repo)
        status = {"items": {"alpha": {"state": "running"}, "x": {"state": "running", "overlaps": ["old"]}}}
        self.assertTrue(feature_overlap.apply(status, found))
        self.assertEqual(status["items"]["alpha"]["overlaps"], ["beta [two]: shared.py"])
        self.assertEqual(status["items"]["x"]["overlaps"], ["old"])  # not covered by the report: untouched
        self.assertFalse(feature_overlap.apply(status, found))
        quiet = {"items": {"gamma": {"state": "running"}}}
        self.assertFalse(feature_overlap.apply(quiet, found))
        self.assertNotIn("overlaps", quiet["items"]["gamma"])  # no overlaps and no field: no noise
        gone = {"items": {"gamma": {"state": "running", "overlaps": ["stale"]}}}
        self.assertTrue(feature_overlap.apply(gone, found))
        self.assertEqual(gone["items"]["gamma"]["overlaps"], [])

    def test_update_covers_all_splits_and_fills_the_drivers_own(self):
        """The driver of split two reads every split's branches but fills only its own entries."""
        self.two_splits()
        ctx = {**self.paths, "production": self.repo, "split": "two"}
        status = {"items": {"beta": {"state": "running"}, "gamma": {"state": "running"}}}
        found = feature_overlap.update(ctx, status)
        self.assertEqual(sorted(found), ["beta", "gamma"])
        self.assertEqual(status["items"]["beta"]["overlaps"], ["alpha [one]: shared.py"])
        self.assertNotIn("overlaps", status["items"]["gamma"])

    def test_command_prints_the_report_and_json(self):
        """overlap prints each pair with every file, the lock mark, and exits 0; --feature narrows it."""
        self.two_splits()
        self.git("checkout", "-q", "-b", "loop/beta", "refs/remotes/origin/loop/beta")
        write(self.repo, "tests/test_shared.py", "beta\n")
        self.commit("beta touches the locked test")
        self.git("push", "-q", "origin", "loop/beta")
        self.git("checkout", "-q", "main")
        code, out, err = self.main()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("alpha and beta [two] change the same files (different splits", out)
        self.assertIn("  tests/test_shared.py  (locked in two)\n", out + "\n")
        self.assertIn("  tests/test_shared.py\n", out + "\n")
        self.assertNotIn("gamma and", out)
        code, out, _ = self.main("--feature", "beta", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(list(json.loads(out)), ["beta"])
        code, out, _ = self.main("--feature", "gamma")
        self.assertEqual((code, out.strip()), (0, "no two running features change the same files"))

    def test_command_refuses_when_it_cannot_read(self):
        """No origin default branch, an unknown feature, or a layout-1 folder is a refusal with exit 2."""
        self.two_splits()
        code, _, err = self.main("--feature", "ghost")
        self.assertEqual(code, 2)
        self.assertIn("not a running feature", err)
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        code, _, err = self.main("--no-fetch")
        self.assertEqual(code, 2)
        self.assertIn("default branch", err)
        self.paths = {**self.paths, "layout": 1}
        self.assertEqual(self.main()[0], 2)

    def test_record_section_lists_overlaps_only_when_there_are_some(self):
        """The record section is absent with no overlaps, and escapes a pipe in a cell."""
        self.assertEqual(feature_overlap.record_lines({"items": {"a": {"overlaps": []}}}), [])
        lines = feature_overlap.record_lines({"items": {"a": {"overlaps": ["b [s]: x|y.py"]}}})
        self.assertEqual(lines[1], "## Overlaps")
        self.assertIn("| a | b [s]: x/y.py |", lines)


if __name__ == "__main__":
    unittest.main()
