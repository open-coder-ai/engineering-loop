"""SC-3e: verify in a copied checkout of a snapshot in folder mode, and a verify record that says it was a local run."""
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

from helpers import run_script

ALLOWED = "ENGINEERING_LOOP_ALLOWED"
SPEC = ("# Spec\n\n## Requirements\n\n| ID | Requirement |\n|---|---|\n| R1 | It adds. |\n")
ROW = "| R1 | It adds. | tests/check.txt | 1 passed | ok | pass | |\n"
TABLE = ("## Every requirement\n\n| ID | Requirement | Tests that prove it | Ran and passed | Evidence | Result | Reason |\n"
         "|---|---|---|---|---|---|---|\n")


def put(path, text):
    """Write a text file, making its folder."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as out:
        out.write(text)


class FolderCase(unittest.TestCase):
    """A plain folder in folder mode with one snapshot, a loop home, and a parent for checkouts."""

    def setUp(self):
        """Choose folder mode on a small folder and take snapshot 1."""
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="el-vfolder-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = os.path.join(self.tmp, "work")
        self.home, self.state = os.path.join(self.tmp, "home"), os.path.join(self.tmp, "state")
        self.parent = os.path.join(self.tmp, "checkouts")
        os.makedirs(self.parent)
        put(os.path.join(self.folder, "a.txt"), "one\n")
        put(os.path.join(self.folder, "src", "b.txt"), "two\n")
        put(os.path.join(self.folder, "tests", "check.txt"), "t\n")
        self.env = {"ENGINEERING_LOOP_HOME": self.home}
        self.assertEqual(self.paths("set", "--folder", self.folder, "--state", self.state)[0], 0)
        self.snapshot()

    def paths(self, *args):
        """Run loop_paths.py with the temporary loop home."""
        return run_script("loop_paths.py", *args, env=self.env)

    def snapshot(self):
        """Take a snapshot of the folder."""
        code, out, err = run_script("folder_backend.py", "--state", self.state, "snapshot", self.folder)
        self.assertEqual((code, err), (0, ""), out)

    def prepare(self, *extra):
        """Run verify_checkout.py prepare --folder into the parent; return (code, out, err)."""
        return run_script("verify_checkout.py", "prepare", "--folder", self.folder, "--into", self.parent, *extra,
                          env=self.env)

    def prepared(self):
        """Prepare a checkout and return its path."""
        code, out, err = self.prepare()
        self.assertEqual((code, err), (0, ""), out)
        return re.search(r"^checkout: (.+)$", out, re.MULTILINE).group(1)

    def verify(self, *args):
        """Run verify_checkout.py with the loop home."""
        return run_script("verify_checkout.py", *args, env=self.env)

    def one_line_refusal(self, result, words):
        """Assert exit 2, one stderr line with the words, no traceback."""
        code, out, err = result
        self.assertEqual(code, 2, (out, err))
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertNotIn("Traceback", err)
        for word in words:
            self.assertIn(word, err)


class Prepare(FolderCase):
    """prepare --folder copies a snapshot, never the live folder, and records it."""

    def test_copies_the_latest_snapshot_outside_the_folder(self):
        path = self.prepared()
        self.assertTrue(path.startswith(self.parent))
        with open(os.path.join(path, "src", "b.txt"), encoding="utf-8") as source:
            self.assertEqual(source.read(), "two\n")

    def test_names_the_snapshot_it_copied(self):
        code, out, _ = self.prepare()
        self.assertEqual(code, 0)
        self.assertRegex(out, r"snapshot: 1\b")

    def test_a_later_edit_of_the_live_folder_is_not_in_the_checkout(self):
        put(os.path.join(self.folder, "a.txt"), "changed after the snapshot\n")
        path = self.prepared()
        with open(os.path.join(path, "a.txt"), encoding="utf-8") as source:
            self.assertEqual(source.read(), "one\n")

    def test_an_older_snapshot_can_be_named(self):
        put(os.path.join(self.folder, "a.txt"), "two\n")
        self.snapshot()
        code, out, err = self.prepare("--snapshot", "1")
        self.assertEqual((code, err), (0, ""))
        path = re.search(r"^checkout: (.+)$", out, re.MULTILINE).group(1)
        with open(os.path.join(path, "a.txt"), encoding="utf-8") as source:
            self.assertEqual(source.read(), "one\n")

    def test_folder_mode_not_set_is_refused(self):
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        result = run_script("verify_checkout.py", "prepare", "--folder", other, "--into", self.parent, env=self.env)
        self.one_line_refusal(result, ["cannot check", "folder mode is not set"])

    def test_no_snapshot_is_refused(self):
        shutil.rmtree(self.state)
        self.one_line_refusal(self.prepare(), ["no snapshot log"])

    def test_a_parent_inside_the_folder_is_refused(self):
        inner = os.path.join(self.folder, "co")
        os.makedirs(inner)
        result = run_script("verify_checkout.py", "prepare", "--folder", self.folder, "--into", inner, env=self.env)
        self.one_line_refusal(result, ["inside"])

    def test_an_altered_store_copy_is_refused_not_checked_out(self):
        blobs = os.path.join(self.state, "blobs")
        victim = os.path.join(blobs, min(os.listdir(blobs)))
        with open(victim, "wb") as out:
            out.write(b"tampered\n")
        self.one_line_refusal(self.prepare(), ["altered"])
        self.assertEqual(os.listdir(self.parent), [])

    def test_a_snapshot_with_an_unreadable_file_is_refused(self):
        entry = os.path.join(self.state, "log.jsonl")
        with open(entry, encoding="utf-8") as source:
            line = json.loads(source.readline())
        line["unreadable"] = ["secret.txt"]
        with open(entry, "w", encoding="utf-8") as out:
            out.write(json.dumps(line, sort_keys=True, separators=(",", ":")) + "\n")
        self.one_line_refusal(self.prepare(), ["unreadable", "secret.txt"])

    def test_git_prepare_without_folder_still_needs_a_commit_repo(self):
        code, _, err = run_script("verify_checkout.py", "prepare", "--repo", self.folder, "--into", self.parent,
                                  env=self.env)
        self.assertEqual(code, 2)
        self.assertIn("git", err)


class StatusAndClean(FolderCase):
    """status compares the checkout with the snapshot; clean removes only what prepare made."""

    def test_untouched_checkout_is_clean(self):
        self.assertEqual(self.verify("status", self.prepared())[0], 0)

    def test_a_changed_file_is_named_and_exits_1(self):
        path = self.prepared()
        put(os.path.join(path, "src", "b.txt"), "edited\n")
        code, out, _ = self.verify("status", path)
        self.assertEqual(code, 1)
        self.assertIn("modified: src/b.txt", out)

    def test_an_added_and_a_removed_file_are_named(self):
        path = self.prepared()
        put(os.path.join(path, "new.txt"), "x\n")
        os.remove(os.path.join(path, "a.txt"))
        code, out, _ = self.verify("status", path)
        self.assertEqual(code, 1)
        self.assertIn("added: new.txt", out)
        self.assertIn("removed: a.txt", out)

    def test_build_output_is_allowed_and_reported(self):
        path = self.prepared()
        put(os.path.join(path, "build", "out.txt"), "built\n")
        code, out, _ = self.verify("status", path)
        self.assertEqual(code, 0, out)
        self.assertIn("build output: build", out)

    def test_clean_removes_a_prepared_checkout(self):
        path = self.prepared()
        code, out, _ = self.verify("clean", path)
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(path))

    def test_clean_leaves_a_folder_prepare_did_not_make(self):
        stranger = os.path.join(self.parent, "engineering-loop-verify-abcd1234")
        put(os.path.join(stranger, "x.txt"), "x\n")
        code, _, err = self.verify("clean", stranger)
        self.assertEqual(code, 2)
        self.assertTrue(os.path.exists(stranger), err)


class RunIn(FolderCase):
    """run_in_checkout.py runs an allowed command in the copy, and refuses a copy that is not the snapshot."""

    def run_it(self, path, *words, allowed=None):
        """Run run_in_checkout.py with the sys.executable -c command allowed."""
        env = {**self.env, ALLOWED: json.dumps(allowed or [f"{sys.executable} -c"])}
        return run_script("run_in_checkout.py", path, *words, env=env)

    def test_runs_in_the_copy_and_leaves_the_live_folder_alone(self):
        path = self.prepared()
        code, out, err = self.run_it(path, sys.executable, "-c", "import os;open('made.txt','w').write('x');"
                                     "print(os.getcwd())")
        self.assertEqual(code, 0, err)
        self.assertEqual(os.path.realpath(out.strip()), os.path.realpath(path))
        self.assertFalse(os.path.exists(os.path.join(self.folder, "made.txt")))

    def test_a_copy_changed_before_the_run_is_refused(self):
        path = self.prepared()
        put(os.path.join(path, "a.txt"), "edited\n")
        code, out, err = self.run_it(path, sys.executable, "-c", "print('ran')")
        self.assertEqual(code, 2)
        self.assertNotIn("ran", out)
        self.assertIn("not the snapshot", err)

    def test_a_command_the_preflight_does_not_allow_is_refused(self):
        path = self.prepared()
        code, _, err = self.run_it(path, "echo", "hi")
        self.assertEqual(code, 2)
        self.assertIn("preflight allows", err)

    def test_a_folder_prepare_did_not_record_is_refused(self):
        code, _, err = self.run_it(self.parent, sys.executable, "-c", "1")
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)


class Record(FolderCase):
    """The folder-mode verify record names the snapshot and calls the run local, never CI."""

    def setUp(self):
        """Add a spec folder to the project folder and take a fresh snapshot."""
        super().setUp()
        self.spec = os.path.join(self.folder, "specs", "001-add")
        put(os.path.join(self.spec, "spec.md"), SPEC)
        self.snapshot()

    def stamp(self):
        """Return the stamp line for the latest snapshot."""
        code, out, err = run_script("verify_record.py", "stamp-folder", self.spec, "--folder", self.folder,
                                    env=self.env)
        self.assertEqual((code, err), (0, ""), out)
        return out.strip()

    def write_record(self, line=None, row=ROW):
        """Write verify.md with the stamp line and one requirement row."""
        put(os.path.join(self.spec, "verify.md"), f"# Verify\n\n{line or self.stamp()}\n\n{TABLE}{row}")

    def check(self, *extra):
        """Run check-folder; return (code, out, err)."""
        return run_script("verify_record.py", "check-folder", self.spec, "--folder", self.folder, *extra,
                          env=self.env)

    def test_the_stamp_names_the_snapshot_and_the_manifest(self):
        line = self.stamp()
        self.assertRegex(line, r"Snapshot verified: 2 · Manifest: sha256 [0-9a-f]{64}")
        self.assertRegex(line, r"Spec: sha256 [0-9a-f]{64}")

    def test_the_stamp_says_local_and_never_ci(self):
        line = self.stamp()
        self.assertIn("local run", line)
        self.assertNotRegex(line, r"\bCI\b")

    def test_a_matching_record_is_ok(self):
        self.write_record()
        code, out, err = self.check("--merge")
        self.assertEqual(code, 0, (out, err))
        self.assertIn("local run", out)

    def test_a_newer_snapshot_makes_the_record_stale(self):
        self.write_record()
        put(os.path.join(self.folder, "a.txt"), "later\n")
        self.snapshot()
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertIn("snapshot 2", out)
        self.assertIn("now at snapshot 3", out)

    def test_a_changed_spec_is_refused(self):
        self.write_record()
        put(os.path.join(self.spec, "spec.md"), SPEC + "\nmore\n")
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertIn("spec.md has changed", out)

    def test_a_header_that_calls_the_run_ci_is_refused(self):
        self.write_record(self.stamp().replace("local run", "CI run"))
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertIn("CI", out)

    def test_a_fail_row_is_refused_to_merge(self):
        self.write_record(row=ROW.replace("| pass |", "| fail |").replace("| |\n", "| broke |\n"))
        self.assertEqual(self.check("--merge")[0], 1)

    def test_no_record_is_a_finding_not_a_traceback(self):
        code, out, err = self.check()
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", err)
        self.assertIn("no verify.md", out)

    def test_folder_mode_not_set_is_a_cannot_check(self):
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        code, _, err = run_script("verify_record.py", "stamp-folder", self.spec, "--folder", other, env=self.env)
        self.assertEqual(code, 2)
        self.assertIn("folder mode is not set", err)


if __name__ == "__main__":
    unittest.main()
