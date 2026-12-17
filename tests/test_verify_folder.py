"""SC-3e: verify in a copied checkout of a snapshot in folder mode, and a verify record that says it was a local run."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, person_only, run_script

ALLOWED = "ENGINEERING_LOOP_ALLOWED"
NOT_AN_ANCHOR = "1" * 64
SPEC = ("# Spec\n\n## Requirements\n\n| ID | Requirement |\n|---|---|\n| R1 | It adds. |\n")
ROW = "| R1 | It adds. | tests/check.txt | 1 passed | ok | pass | |\n"
TABLE = ("## Every requirement\n\n| ID | Requirement | Tests that prove it | Ran and passed | Evidence | Result | Reason |\n"
         "|---|---|---|---|---|---|---|\n")


def put(path, text):
    """Write a text file, making its folder."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as out:
        out.write(text)


class FolderCase(unittest.TestCase):
    """A plain folder in folder mode with one snapshot, a loop home, and a parent for checkouts."""

    def setUp(self):
        """Choose folder mode on a small folder and take snapshot 1."""
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="el-vfolder-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = os.path.join(self.tmp, "work")
        self.home, self.state = os.path.join(self.tmp, "home"), os.path.join(self.tmp, "state")
        self.specs_folder = os.path.join(self.tmp, "loop-specs")
        os.makedirs(self.specs_folder)
        self.parent = os.path.join(self.tmp, "checkouts")
        os.makedirs(self.parent)
        put(os.path.join(self.folder, "a.txt"), "one\n")
        put(os.path.join(self.folder, "src", "b.txt"), "two\n")
        put(os.path.join(self.folder, "tests", "check.txt"), "t\n")
        self.env = {"ENGINEERING_LOOP_HOME": self.home}
        self.assertEqual(self.paths("set", "--folder", self.folder, "--state", self.state,
                                    "--specs-folder", self.specs_folder)[0], 0)
        self.snapshot()

    def paths(self, *args):
        """Run loop_paths.py with the temporary loop home."""
        return run_script("loop_paths.py", *args, env=self.env)

    def snapshot(self):
        """Take a snapshot of the folder."""
        code, out, err = run_script("folder_backend.py", "--state", self.state, "snapshot", self.folder)
        self.assertEqual((code, err), (0, ""), out)

    def anchor(self):
        """Return the head hash of the snapshot log, as the person would keep it."""
        code, out, err = run_script("folder_backend.py", "--state", self.state, "head")
        self.assertEqual((code, err), (0, ""), out)
        return out.strip()

    def prepare(self, *extra):
        """Run verify_checkout.py prepare --folder into the parent with the kept anchor; return (code, out, err)."""
        anchored = extra if "--anchor" in extra else ("--anchor", self.anchor(), *extra)
        return run_script("verify_checkout.py", "prepare", "--folder", self.folder, "--into", self.parent, *anchored,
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

    @person_only
    def test_copies_the_latest_snapshot_outside_the_folder(self):
        path = self.prepared()
        self.assertTrue(path.startswith(self.parent))
        with open(os.path.join(path, "src", "b.txt"), encoding="utf-8") as source:
            self.assertEqual(source.read(), "two\n")

    @person_only
    def test_names_the_snapshot_it_copied(self):
        code, out, _ = self.prepare()
        self.assertEqual(code, 0)
        self.assertRegex(out, r"snapshot: 1\b")

    @person_only
    def test_a_later_edit_of_the_live_folder_is_not_in_the_checkout(self):
        put(os.path.join(self.folder, "a.txt"), "changed after the snapshot\n")
        path = self.prepared()
        with open(os.path.join(path, "a.txt"), encoding="utf-8") as source:
            self.assertEqual(source.read(), "one\n")

    @person_only
    def test_an_older_snapshot_can_be_named(self):
        put(os.path.join(self.folder, "a.txt"), "two\n")
        self.snapshot()
        code, out, err = self.prepare("--snapshot", "1")
        self.assertEqual((code, err), (0, ""))
        path = re.search(r"^checkout: (.+)$", out, re.MULTILINE).group(1)
        with open(os.path.join(path, "a.txt"), encoding="utf-8") as source:
            self.assertEqual(source.read(), "one\n")

    @person_only
    def test_folder_mode_not_set_is_refused(self):
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        result = run_script("verify_checkout.py", "prepare", "--folder", other, "--into", self.parent,
                            "--anchor", NOT_AN_ANCHOR, env=self.env)
        self.one_line_refusal(result, ["cannot check", "folder mode is not set"])

    @person_only
    def test_no_snapshot_is_refused(self):
        shutil.rmtree(self.state)
        self.one_line_refusal(self.prepare("--anchor", NOT_AN_ANCHOR), ["no snapshot log"])

    @person_only
    def test_a_parent_inside_the_folder_is_refused(self):
        inner = os.path.join(self.folder, "co")
        os.makedirs(inner)
        result = run_script("verify_checkout.py", "prepare", "--folder", self.folder, "--into", inner,
                            "--anchor", self.anchor(), env=self.env)
        self.one_line_refusal(result, ["inside"])

    @person_only
    def test_an_altered_store_copy_is_refused_not_checked_out(self):
        blobs = os.path.join(self.state, "blobs")
        victim = os.path.join(blobs, min(os.listdir(blobs)))
        with open(victim, "wb") as out:
            out.write(b"tampered\n")
        self.one_line_refusal(self.prepare(), ["altered"])
        self.assertEqual(os.listdir(self.parent), [])

    @person_only
    def test_a_snapshot_with_an_unreadable_file_is_refused(self):
        entry = os.path.join(self.state, "log.jsonl")
        with open(entry, encoding="utf-8") as source:
            line = json.loads(source.readline())
        line["unreadable"] = ["secret.txt"]
        with open(entry, "w", encoding="utf-8") as out:
            out.write(json.dumps(line, sort_keys=True, separators=(",", ":")) + "\n")
        self.one_line_refusal(self.prepare(), ["unreadable", "secret.txt"])

    @person_only
    def test_git_prepare_without_folder_still_needs_a_commit_repo(self):
        code, _, err = run_script("verify_checkout.py", "prepare", "--repo", self.folder, "--into", self.parent,
                                  env=self.env)
        self.assertEqual(code, 2)
        self.assertIn("git", err)


class StatusAndClean(FolderCase):
    """status compares the checkout with the snapshot; clean removes only what prepare made."""

    @person_only
    def test_untouched_checkout_is_clean(self):
        self.assertEqual(self.verify("status", self.prepared())[0], 0)

    @person_only
    def test_a_changed_file_is_named_and_exits_1(self):
        path = self.prepared()
        put(os.path.join(path, "src", "b.txt"), "edited\n")
        code, out, _ = self.verify("status", path)
        self.assertEqual(code, 1)
        self.assertIn("modified: src/b.txt", out)

    @person_only
    def test_an_added_and_a_removed_file_are_named(self):
        path = self.prepared()
        put(os.path.join(path, "new.txt"), "x\n")
        os.remove(os.path.join(path, "a.txt"))
        code, out, _ = self.verify("status", path)
        self.assertEqual(code, 1)
        self.assertIn("added: new.txt", out)
        self.assertIn("removed: a.txt", out)

    @person_only
    def test_build_output_is_allowed_and_reported(self):
        path = self.prepared()
        put(os.path.join(path, "build", "out.txt"), "built\n")
        code, out, _ = self.verify("status", path)
        self.assertEqual(code, 0, out)
        self.assertIn("build output: build", out)

    @person_only
    def test_clean_removes_a_prepared_checkout(self):
        path = self.prepared()
        code, out, _ = self.verify("clean", path)
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(path))

    @person_only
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

    @person_only
    def test_runs_in_the_copy_and_leaves_the_live_folder_alone(self):
        path = self.prepared()
        code, out, err = self.run_it(path, sys.executable, "-c", "import os;open('made.txt','w').write('x');"
                                     "print(os.getcwd())")
        self.assertEqual(code, 0, err)
        self.assertEqual(os.path.realpath(out.strip()), os.path.realpath(path))
        self.assertFalse(os.path.exists(os.path.join(self.folder, "made.txt")))

    @person_only
    def test_a_copy_changed_before_the_run_is_refused(self):
        path = self.prepared()
        put(os.path.join(path, "a.txt"), "edited\n")
        code, out, err = self.run_it(path, sys.executable, "-c", "print('ran')")
        self.assertEqual(code, 2)
        self.assertNotIn("ran", out)
        self.assertIn("not the snapshot", err)

    @person_only
    def test_a_command_the_preflight_does_not_allow_is_refused(self):
        path = self.prepared()
        code, _, err = self.run_it(path, "echo", "hi")
        self.assertEqual(code, 2)
        self.assertIn("preflight allows", err)

    @person_only
    def test_a_folder_prepare_did_not_record_is_refused(self):
        code, _, err = self.run_it(self.parent, sys.executable, "-c", "1")
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)


class RecordBase(FolderCase):
    """A spec folder in the project folder, and helpers to stamp and check a folder-mode verify record."""

    def setUp(self):
        """Add a spec folder to the project folder and take a fresh snapshot."""
        super().setUp()
        self.spec = os.path.join(self.folder, "specs", "001-add")
        put(os.path.join(self.spec, "spec.md"), SPEC)
        self.snapshot()

    def stamp(self):
        """Return the stamp line for the latest snapshot."""
        code, out, err = run_script("verify_record.py", "stamp-folder", self.spec, "--folder", self.folder,
                                    "--anchor", self.anchor(), env=self.env)
        self.assertEqual((code, err), (0, ""), out)
        return out.strip()

    def write_record(self, line=None, row=ROW, sealed=True):
        """Write verify.md with the stamp line and one requirement row, then seal it as the loop does."""
        put(os.path.join(self.spec, "verify.md"), f"# Verify\n\n{line or self.stamp()}\n\n{TABLE}{row}")
        if sealed:
            self.assertEqual(run_script("verify_record.py", "seal", self.spec)[0], 0)

    def snapshot_unprivileged(self):
        """Take a snapshot as a user that mode 000 binds (nobody, when running as root)."""
        drop = None
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            def drop():
                """Give up root in the child."""
                os.setgroups([])
                os.setgid(65534)
                os.setuid(65534)
            for top, folders, names in os.walk(self.tmp):
                for one in [top] + [os.path.join(top, name) for name in folders + names
                                   if name != "locked.txt"]:
                    os.chmod(one, 0o777)
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "folder_backend.py"), "--state", self.state,
                               "snapshot", self.folder], capture_output=True, text=True, check=False, preexec_fn=drop)
        self.assertEqual(done.returncode, 0, done.stderr)
        locked = os.path.join(self.folder, "locked.txt")
        self.addCleanup(os.chmod, locked, 0o644)

    def check(self, *extra):
        """Run check-folder; return (code, out, err)."""
        return run_script("verify_record.py", "check-folder", self.spec, "--folder", self.folder,
                          *(extra if "--anchor" in extra else ("--anchor", self.anchor(), *extra)), env=self.env)



class Record(RecordBase):
    """The folder-mode verify record names the snapshot and calls the run local, never CI."""

    @person_only
    def test_the_stamp_names_the_snapshot_and_the_manifest(self):
        line = self.stamp()
        self.assertRegex(line, r"Snapshot verified: 2 · Manifest: sha256 [0-9a-f]{64}")
        self.assertRegex(line, r"Spec: sha256 [0-9a-f]{64}")

    @person_only
    def test_the_stamp_says_local_and_never_ci(self):
        line = self.stamp()
        self.assertIn("local run", line)
        self.assertNotRegex(line, r"\bCI\b")

    @person_only
    def test_a_sealed_record_edited_afterwards_or_never_sealed_is_refused(self):
        self.write_record(row=ROW.replace("| pass |", "| fail |").replace("| |", "| broke |"))
        self.assertEqual(self.check("--merge")[0], 1)
        with open(os.path.join(self.spec, "verify.md"), encoding="utf-8") as handle:
            text = handle.read()
        put(os.path.join(self.spec, "verify.md"), text.replace("| fail |", "| pass |"))
        code, out, _ = self.check("--merge")
        self.assertEqual(code, 1)
        self.assertIn("verify.md row 1 (R1) is not the row that was sealed", out)
        self.write_record(sealed=False)
        code, out, _ = self.check("--merge")
        self.assertEqual(code, 1)
        self.assertIn("carries no results seal", out)

    @person_only
    def test_a_matching_record_is_ok(self):
        self.write_record()
        code, out, err = self.check("--merge")
        self.assertEqual(code, 0, (out, err))
        self.assertIn("local run", out)

    @person_only
    def test_a_newer_snapshot_makes_the_record_stale(self):
        self.write_record()
        put(os.path.join(self.folder, "a.txt"), "later\n")
        self.snapshot()
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertIn("snapshot 2", out)
        self.assertIn("now at snapshot 3", out)

    @person_only
    def test_a_changed_spec_is_refused(self):
        self.write_record()
        put(os.path.join(self.spec, "spec.md"), SPEC + "\nmore\n")
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertIn("spec.md has changed", out)

    @person_only
    def test_a_header_that_calls_the_run_ci_is_refused(self):
        self.write_record(self.stamp().replace("local run", "CI run"))
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertIn("CI", out)

    @person_only
    def test_a_fail_row_is_refused_to_merge(self):
        self.write_record(row=ROW.replace("| pass |", "| fail |").replace("| |\n", "| broke |\n"))
        self.assertEqual(self.check("--merge")[0], 1)

    @person_only
    def test_no_record_is_a_finding_not_a_traceback(self):
        code, out, err = self.check()
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", err)
        self.assertIn("no verify.md", out)

    @person_only
    def test_folder_mode_not_set_is_a_cannot_check(self):
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        code, _, err = run_script("verify_record.py", "stamp-folder", self.spec, "--folder", other,
                                  "--anchor", NOT_AN_ANCHOR, env=self.env)
        self.assertEqual(code, 2)
        self.assertIn("folder mode is not set", err)


class Anchor(RecordBase):
    """Every verify path takes the anchor the person kept; a missing one, or one the chain does not reach, refuses."""

    def cut_newest_entry(self):
        """Drop the last log line, as a writer of the store could."""
        path = os.path.join(self.state, "log.jsonl")
        with open(path, encoding="utf-8") as source:
            lines = source.readlines()
        with open(path, "w", encoding="utf-8", newline="\n") as out:  # a hashed log keeps its bytes
            out.writelines(lines[:-1])

    @person_only
    def test_prepare_without_an_anchor_is_refused(self):
        code, out, err = run_script("verify_checkout.py", "prepare", "--folder", self.folder, "--into", self.parent,
                                    env=self.env)
        self.one_line_refusal((code, out, err), ["anchor"])
        self.assertEqual(os.listdir(self.parent), [])

    @person_only
    def test_prepare_with_a_wrong_anchor_is_refused(self):
        self.one_line_refusal(self.prepare("--anchor", NOT_AN_ANCHOR), ["does not reach the anchor"])
        self.assertEqual(os.listdir(self.parent), [])

    @person_only
    def test_stamp_and_check_need_an_anchor(self):
        for command in ("stamp-folder", "check-folder"):
            self.one_line_refusal(run_script("verify_record.py", command, self.spec, "--folder", self.folder,
                                             env=self.env), ["anchor"])
            self.one_line_refusal(run_script("verify_record.py", command, self.spec, "--folder", self.folder,
                                             "--anchor", NOT_AN_ANCHOR, env=self.env), ["does not reach the anchor"])

    @person_only
    def test_a_dropped_newest_entry_is_not_a_good_record(self):
        self.write_record()  # stamped at snapshot 2
        put(os.path.join(self.folder, "a.txt"), "three\n")
        self.snapshot()
        kept = self.anchor()  # the head of snapshot 3
        self.cut_newest_entry()  # the log now ends at snapshot 2, the record's own snapshot
        self.one_line_refusal(self.prepare("--anchor", kept), ["does not reach the anchor"])
        self.one_line_refusal(self.check("--anchor", kept), ["does not reach the anchor"])
        self.one_line_refusal(run_script("verify_record.py", "stamp-folder", self.spec, "--folder", self.folder,
                                         "--anchor", kept, env=self.env), ["does not reach the anchor"])

    @person_only
    def test_the_newest_snapshot_is_the_one_the_anchor_covers(self):
        older = self.anchor()  # covers snapshot 2
        put(os.path.join(self.folder, "a.txt"), "three\n")
        self.snapshot()
        code, out, err = self.prepare("--anchor", older)
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(out, r"snapshot: 2\b")
        self.one_line_refusal(self.prepare("--anchor", older, "--snapshot", "3"), ["newer than the anchor"])

    @person_only
    def test_a_record_for_a_snapshot_the_anchor_has_passed_is_stale(self):
        self.write_record()
        older = self.anchor()
        put(os.path.join(self.folder, "a.txt"), "three\n")
        self.snapshot()
        code, out, _ = self.check("--anchor", self.anchor())
        self.assertEqual(code, 1)
        self.assertIn("now at snapshot 3", out)
        self.assertEqual(self.check("--anchor", older)[0], 1)  # the live folder moved on too


class LiveFolder(RecordBase):
    """check-folder says when the live folder is not what the record verified."""

    def unprivileged(self, *args):
        """Run verify_record.py as a user that mode 000 binds (nobody, when running as root)."""
        drop = None
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            def drop():
                """Give up root in the child."""
                os.setgroups([])
                os.setgid(65534)
                os.setuid(65534)
            for folder in (self.tmp, self.folder, self.spec, os.path.join(self.folder, "src")):
                os.chmod(folder, 0o755)
            os.chmod(self.home, 0o777)
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "verify_record.py"), *args], capture_output=True,
                              text=True, check=False, preexec_fn=drop, env={**os.environ, **self.env})
        return done.returncode, done.stdout, done.stderr


    @person_only
    def test_an_unreadable_file_in_the_newest_snapshot_is_could_not_check_even_for_a_stale_record(self):
        if os.name == "nt":
            self.skipTest("mode 000 is not a read refusal on Windows")
        self.write_record()
        put(os.path.join(self.folder, "locked.txt"), "secret\n")
        os.chmod(os.path.join(self.folder, "locked.txt"), 0)
        self.snapshot_unprivileged()
        code, out, err = self.check()
        self.assertEqual(code, 2, (out, err))
        self.assertIn("locked.txt", err)
        self.assertNotIn("ok", out)

    @person_only
    def test_a_live_edit_with_no_new_snapshot_is_not_covered(self):
        self.write_record()
        put(os.path.join(self.folder, "a.txt"), "edited\n")
        code, out, _ = self.check("--merge")
        self.assertEqual(code, 1, out)
        self.assertIn("does not cover the live folder", out)
        self.assertIn("a.txt", out)
        self.assertNotIn("ok", out.splitlines()[-1])

    @person_only
    def test_an_added_and_a_removed_live_file_are_named(self):
        self.write_record()
        put(os.path.join(self.folder, "new.txt"), "x\n")
        os.remove(os.path.join(self.folder, "src", "b.txt"))
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertIn("new.txt", out)
        self.assertIn("src/b.txt", out)

    @person_only
    def test_an_unreadable_live_file_is_could_not_check_never_clean(self):
        if os.name == "nt":
            self.skipTest("mode 000 is not a read refusal on Windows")
        self.write_record()
        locked = os.path.join(self.folder, "locked.txt")
        put(locked, "secret\n")
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o644)
        code, out, err = self.unprivileged("check-folder", self.spec, "--folder", self.folder, "--anchor",
                                           self.anchor())
        self.assertEqual(code, 2, (out, err))
        self.assertIn("unreadable", err)
        self.assertIn("locked.txt", err)

    @person_only
    def test_the_header_check_ignores_spacing_and_names_github_actions(self):
        for said in ("continuous  integration", "continuous\tintegration", "GitHub  Actions", "github actions"):
            self.write_record(self.stamp().replace("local run", f"{said} run"))
            code, out, _ = self.check()
            self.assertEqual(code, 1, said)
            self.assertIn("calls a local run CI", out, said)

    @person_only
    def test_the_header_may_not_say_continuous_integration(self):
        self.write_record(self.stamp().replace("local run", "continuous integration run"))
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertIn("calls a local run CI", out)


class Guards(FolderCase):
    """clean checks more than the registry; git mode never reads the folder-mode record."""

    @person_only
    def test_clean_leaves_a_registered_folder_that_holds_no_marker(self):
        stranger = os.path.join(self.parent, "engineering-loop-verify-abcd1234")
        put(os.path.join(stranger, "x.txt"), "x\n")
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "folder-checkouts.json"), "w", encoding="utf-8") as out:
            json.dump({stranger: {"token": "t", "folder": self.folder, "state": self.state, "snapshot": 1,
                                  "manifest": "0" * 64, "parent": self.parent}}, out)
        code, _, err = self.verify("clean", stranger)
        self.assertEqual(code, 2)
        self.assertTrue(os.path.exists(stranger), err)

    @person_only
    def test_clean_leaves_a_copy_whose_marker_holds_another_token(self):
        path = self.prepared()
        marker = os.path.join(path, ".engineering-loop-verify-folder")
        with open(marker, "w", encoding="utf-8") as out:
            out.write("not the token\n")
        code, _, err = self.verify("clean", path)
        self.assertEqual(code, 2)
        self.assertTrue(os.path.exists(path), err)

    @person_only
    def test_a_prepared_copy_is_still_clean_with_its_marker_in_place(self):
        self.assertEqual(self.verify("status", self.prepared())[0], 0)

    @person_only
    def test_a_git_checkout_that_commits_the_marker_name_is_still_git_mode(self):
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "folder-checkouts.json"), "w", encoding="utf-8") as out:
            out.write("{not json")
        stranger = os.path.join(self.parent, "engineering-loop-verify-abcd1234")
        put(os.path.join(stranger, ".engineering-loop-verify-folder"), "token\n")
        subprocess.run(["git", "init", "-q", stranger], check=True)
        for command in ("status", "clean"):
            code, out, err = self.verify(command, stranger)
            self.assertEqual(code, 2, (out, err))
            self.assertNotIn("folder checkout record", err)
        run_code, _, run_err = run_script("run_in_checkout.py", stranger, sys.executable, "-c", "1",
                                          env={**self.env, ALLOWED: json.dumps([f"{sys.executable} -c"])})
        self.assertEqual(run_code, 2)
        self.assertNotIn("folder checkout record", run_err)

    @person_only
    def test_a_snapshot_that_holds_a_git_folder_is_refused_by_prepare(self):
        put(os.path.join(self.folder, ".git", "HEAD"), "ref: refs/heads/main\n")
        self.snapshot()
        self.one_line_refusal(self.prepare(), [".git"])
        self.assertEqual(os.listdir(self.parent), [])

    @person_only
    def test_git_mode_status_and_clean_never_read_a_corrupt_folder_record(self):
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "folder-checkouts.json"), "w", encoding="utf-8") as out:
            out.write("{not json")
        stranger = os.path.join(self.parent, "engineering-loop-verify-abcd1234")
        os.makedirs(stranger)
        for command in ("status", "clean"):
            code, out, err = self.verify(command, stranger)
            self.assertEqual(code, 2, (out, err))
            self.assertNotIn("folder checkout record", err)
        self.assertIn("no marker", self.verify("status", stranger)[2])


if __name__ == "__main__":
    unittest.main()
