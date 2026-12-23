"""SC-3f: in folder mode (no git) ship writes a handoff folder a person applies; git mode is unchanged."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import helpers
import test_verify_folder as folder_tests
from helpers import SCRIPTS, person_only, run_script
from test_verify_folder import put

if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
LOG = '{"kind": "stage", "stage": "ship"}\n'
KEPT = '{"kind": "stage", "stage": "ship"}\n'
PLAN = "# Plan\n\nR1 is covered by tests/check.txt.\n"
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def patch_tool():
    """Return the patch program, or None. On Windows Git's own: the first on PATH there can be Strawberry Perl's 2.5.9,
    which stops on an assertion for a patch with LF line endings."""
    if os.name == "nt":
        git = os.path.dirname(os.path.dirname(shutil.which("git") or ""))
        for root in (git, os.path.dirname(git)):
            if os.path.isfile(os.path.join(root, "usr", "bin", "patch.exe")):
                return os.path.join(root, "usr", "bin", "patch.exe")
    return shutil.which("patch")


def apply_diff(text, root):
    """Apply a git-style diff of whole text files to a folder, as `git apply` or `patch -p1` would."""
    rows, at = text.splitlines(True), 0
    while at < len(rows) and not rows[at].startswith("diff --git"):
        at += 1  # a note before the first file, which `git apply` and `patch` skip too
    while at < len(rows):
        rel = re.match(r"diff --git a/(.+) b/\1\n", rows[at]).group(1)
        at += 1
        kind = "modified"
        while at < len(rows) and not rows[at].startswith(("@@", "diff --git")):
            kind = {"new": "new", "dele": "deleted"}.get(rows[at][:3 if rows[at][0] == "n" else 4], kind)
            at += 1
        path = os.path.join(root, *rel.split("/"))
        with open(path, "rb") if kind != "new" else open(os.devnull, "rb") as source:
            old = source.read().decode("utf-8").splitlines(True) if kind != "new" else []
        new, cursor = [], 0
        while at < len(rows) and rows[at].startswith("@@"):
            found = HUNK.match(rows[at])
            first = int(found.group(1)) - (0 if found.group(2) == "0" else 1)
            new += old[cursor:first]
            cursor, at, before = first, at + 1, " "
            while at < len(rows) and not rows[at].startswith(("@@", "diff --git")):
                mark = rows[at][0]
                if mark == "\\":
                    if before in " +":
                        new[-1] = new[-1].rstrip("\n")
                elif mark == "+":
                    new.append(rows[at][1:])
                else:
                    cursor += 1
                    if mark == " ":
                        new.append(old[cursor - 1])
                before, at = mark, at + 1
        new += old[cursor:]
        if kind == "deleted":
            os.remove(path)
        else:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as out:
                out.write("".join(new).encode("utf-8"))


class Ship(folder_tests.RecordBase):
    """A folder with a baseline snapshot, a changed tree, a verified snapshot and the spec folder's stage files."""

    def setUp(self):
        """Change the tree, snapshot it, verify it, then write what ship writes after verify."""
        super().setUp()
        self.base = "1"
        put(os.path.join(self.folder, "a.txt"), "one\ntwo\nthree\n")
        put(os.path.join(self.folder, "new.txt"), "no newline at the end")
        put(os.path.join(self.folder, "empty.txt"), "")
        put(os.path.join(self.folder, "crlf.txt"), "a\r\nb\r\n")
        os.remove(os.path.join(self.folder, "src", "b.txt"))
        put(os.path.join(self.spec, "plan.md"), PLAN)
        self.snapshot()
        self.write_record()
        put(os.path.join(self.spec, "run-summary.md"), "# Run summary\n")
        put(os.path.join(self.spec, ".run", "run-log.jsonl"), LOG)
        self.assertEqual(run_script("keep_run_log.py", self.spec)[0], 0)
        self.target = os.path.join(self.spec, "handoff")

    def ship(self, *extra, anchor=True):
        """Run keep_run_log.py in folder mode; return (code, out, err)."""
        args = ["--folder", self.folder, "--base", self.base] + (["--anchor", self.anchor()] if anchor else [])
        return run_script("keep_run_log.py", self.spec, *args, *extra, env=self.env)

    def tree(self, root):
        """Return {relative path: bytes} of every file under a folder."""
        found = {}
        for top, _, names in os.walk(root):
            for name in names:
                path = os.path.join(top, name)
                with open(path, "rb") as handle:
                    found[os.path.relpath(path, root).replace(os.sep, "/")] = handle.read()
        return found

    def copy_of(self, number):
        """Return a new folder holding snapshot `number`."""
        dest = os.path.join(self.tmp, f"copy-{number}-{len(os.listdir(self.tmp))}")
        code, _, err = run_script("folder_backend.py", "--state", self.state, "checkout", str(number), dest)
        self.assertEqual((code, err), (0, ""))
        return dest


class Handoff(Ship):
    """A normal folder-mode run ships, and what it writes is the spec, the plan, the diff, the record and the logs."""

    @person_only
    def test_a_normal_run_ships_without_refusal(self):
        code, out, err = self.ship()
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("handoff:", out)

    @person_only
    def test_the_folder_holds_exactly_these_files(self):
        self.assertEqual(self.ship()[0], 0)
        self.assertEqual(sorted(os.listdir(self.target)),
                         ["change.diff", "plan.md", "run-log.jsonl", "run-summary.md", "spec.md", "verify.md"])

    @person_only
    def test_the_copies_are_the_spec_folders_files(self):
        self.assertEqual(self.ship()[0], 0)
        for name in ("spec.md", "plan.md", "verify.md", "run-summary.md", "run-log.jsonl"):
            self.assertEqual(self.tree(self.target)[name], self.tree(self.spec)[name], name)

    @person_only
    def test_the_diff_applied_to_the_baseline_gives_the_shipped_tree(self):
        self.assertEqual(self.ship()[0], 0)
        baseline, shipped = self.copy_of(1), self.copy_of(self.latest())
        self.assertNotEqual(self.tree(baseline), self.tree(shipped))
        with open(os.path.join(self.target, "change.diff"), encoding="utf-8", newline="") as source:
            apply_diff(source.read(), baseline)
        self.assertEqual(self.tree(baseline), self.tree(shipped))

    @person_only
    def test_a_real_patch_tool_applies_the_diff_the_same_way(self):
        git = shutil.which("git")
        if git is None:
            self.skipTest("no git on this machine to apply a patch with")
        self.assertEqual(self.ship()[0], 0)
        baseline, shipped = self.copy_of(1), self.copy_of(self.latest())
        done = subprocess.run([git, "apply", "--unsafe-paths", "--directory", baseline,
                               os.path.join(self.target, "change.diff")], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.tree(baseline), self.tree(shipped))

    @person_only
    def test_the_diff_names_the_files_of_the_change_set(self):
        self.assertEqual(self.ship()[0], 0)
        with open(os.path.join(self.target, "change.diff"), encoding="utf-8") as source:
            named = sorted(re.findall(r"^diff --git a/(.+) b/", source.read(), re.MULTILINE))
        code, out, err = run_script("folder_backend.py", "--state", self.state, "changed", "1", str(self.latest()))
        self.assertEqual((code, err), (0, ""))
        changed = sorted(line.split(" ", 1)[1] for line in out.splitlines() if line.split(" ", 1)[0] in (
            "added", "removed", "modified"))
        self.assertEqual(named, changed)

    @person_only
    def test_a_second_run_replaces_the_first(self):
        self.assertEqual(self.ship()[0], 0)
        self.assertEqual(self.ship()[0], 0)
        self.assertEqual(len(os.listdir(self.target)), 6)

    @person_only
    def test_nothing_outside_the_handoff_folder_is_written(self):
        before = self.tree(self.tmp)
        self.assertEqual(self.ship()[0], 0)
        after = self.tree(self.tmp)
        added = {name for name in after if name not in before}
        self.assertTrue(added and all("/specs/001-add/handoff/" in "/" + name for name in added), added)
        self.assertEqual({name: data for name, data in before.items() if after.get(name) != data}, {})

    def latest(self):
        """Return the newest snapshot number."""
        with open(os.path.join(self.state, "log.jsonl"), encoding="utf-8") as log:
            return len(log.read().splitlines())


class Refusals(Ship):
    """Each refusal is one line, exit 2, and writes no handoff folder."""

    def refused(self, words, written=False, **keyword):
        """Run ship and assert one refusal line holding the words and no handoff folder."""
        code, out, err = self.ship(**keyword)
        self.assertEqual(code, 2, (out, err))
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertNotIn("Traceback", err)
        for word in words:
            self.assertIn(word, err)
        self.assertEqual(os.path.exists(self.target), written)

    @person_only
    def test_an_unreadable_file_in_the_newest_snapshot_stops_the_handoff_as_could_not_check(self):
        if os.name == "nt":
            self.skipTest("mode 000 is not a read refusal on Windows")
        put(os.path.join(self.folder, "locked.txt"), "secret\n")
        os.chmod(os.path.join(self.folder, "locked.txt"), 0)
        self.snapshot_unprivileged()
        code, out, err = self.ship()
        self.assertEqual(code, 2, (out, err))
        self.assertIn("locked.txt", err)
        self.assertFalse(os.path.exists(self.target))

    @person_only
    def test_a_missing_verify_record_is_refused(self):
        os.remove(os.path.join(self.spec, "verify.md"))
        self.refused(["verify"])

    @person_only
    def test_a_record_for_an_older_snapshot_is_refused(self):
        put(os.path.join(self.folder, "a.txt"), "changed after verify\n")
        self.snapshot()
        self.refused(["verify record does not stand", "snapshot"])

    @person_only
    def test_a_folder_edited_after_the_record_is_refused(self):
        put(os.path.join(self.folder, "a.txt"), "edited, not snapshotted\n")
        self.refused(["does not stand", "a.txt"])

    @person_only
    def test_a_spec_edited_after_the_record_is_refused(self):
        put(os.path.join(self.spec, "spec.md"), folder_tests.SPEC + "\nA new line.\n")
        self.refused(["does not stand", "spec.md"])

    @person_only
    def test_a_missing_plan_is_refused(self):
        os.remove(os.path.join(self.spec, "plan.md"))
        self.refused(["plan.md"])

    @person_only
    def test_a_missing_run_summary_is_refused(self):
        os.remove(os.path.join(self.spec, "run-summary.md"))
        self.refused(["run-summary.md"])

    @person_only
    def test_no_anchor_is_refused_by_the_arguments(self):
        code, _, err = self.ship(anchor=False)
        self.assertEqual(code, 2)
        self.assertIn("--anchor", err)
        self.assertFalse(os.path.exists(self.target))

    @person_only
    def test_a_wrong_anchor_is_refused(self):
        code, _, err = run_script("keep_run_log.py", self.spec, "--folder", self.folder, "--base", "1", "--anchor",
                                  folder_tests.NOT_AN_ANCHOR, env=self.env)
        self.assertEqual(code, 2)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertFalse(os.path.exists(self.target))

    @person_only
    def test_a_folder_that_is_not_in_folder_mode_is_refused(self):
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        code, _, err = run_script("keep_run_log.py", self.spec, "--folder", other, "--base", "1", "--anchor",
                                  self.anchor(), env=self.env)
        self.assertEqual(code, 2)
        self.assertEqual(len(err.strip().splitlines()), 1, err)

    @person_only
    def test_a_changed_binary_file_is_refused_because_a_diff_cannot_carry_it(self):
        with open(os.path.join(self.folder, "blob.bin"), "wb") as out:
            out.write(b"\0\1\2")
        self.snapshot()
        self.write_record()
        self.refused(["blob.bin", "cannot be carried"])

    @person_only
    def test_a_secret_named_file_is_refused(self):
        put(os.path.join(self.folder, ".env"), "NAME=value\n")
        self.snapshot()
        self.write_record()
        self.refused([".env", "secret"])

    @person_only
    def test_a_secret_shaped_value_is_refused(self):
        put(os.path.join(self.folder, "notes.txt"), "token gh" + "p_" + "aB3dE5gH7jK9mN1pQ3sT5vW7yZ9bC1dE3fG5\n")
        self.snapshot()
        self.write_record()
        self.refused(["secret", "notes.txt"])

    @person_only
    def test_a_folder_inside_the_handoff_name_is_not_overwritten(self):
        put(os.path.join(self.target, "mine", "keep.txt"), "keep\n")
        self.refused(["handoff"], written=True)
        self.assertTrue(os.path.exists(os.path.join(self.target, "mine", "keep.txt")))


class Round2(Ship):
    """Review of PR 319: no false refusal on an old secret-shaped line, nothing omitted unseen, a safe write."""

    SECRET = "token = 'gh" + "p_" + "aB3dE5gH7jK9mN1pQ3sT5vW7yZ9bC1dE3fG5'\n"
    OTHER = "token = 'gh" + "p_" + "zY9xW7vU5tS3rQ1pO9nM7lK5jI3hG1fE9dC7'\n"

    def again(self):
        """Snapshot, stamp and run ship once more; return (code, out, err)."""
        self.snapshot()
        self.write_record()
        return self.ship()

    def apply_with_git(self):
        """Apply the handoff diff to a copy of the base snapshot with git; return the copy and the shipped copy."""
        git = shutil.which("git")
        self.assertIsNotNone(git, "git is needed to apply the diff")
        baseline, shipped = self.copy_of(self.base), self.copy_of(self.latest())
        done = subprocess.run([git, "apply", "--unsafe-paths", "--directory", baseline,
                               os.path.join(self.target, "change.diff")], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        return baseline, shipped

    def modes(self, root):
        """Return {path: executable?} of the files under a folder."""
        return {name: os.access(os.path.join(root, name), os.X_OK) for name in self.tree(root)}

    def latest(self):
        """Return the newest snapshot number."""
        with open(os.path.join(self.state, "log.jsonl"), encoding="utf-8") as log:
            return len(log.read().splitlines())

    @person_only
    def test_a_secret_shaped_line_the_baseline_already_held_is_not_new(self):
        put(os.path.join(self.folder, "old.txt"), self.SECRET)
        self.snapshot()
        self.base = str(self.latest())
        put(os.path.join(self.folder, "old.txt"), self.SECRET + "an innocent line\n")
        code, out, err = self.again()
        self.assertEqual((code, err), (0, ""), out)

    @person_only
    def test_a_secret_shaped_line_added_beside_an_old_one_is_refused(self):
        put(os.path.join(self.folder, "old.txt"), self.SECRET)
        self.snapshot()
        self.base = str(self.latest())
        put(os.path.join(self.folder, "old.txt"), self.SECRET + self.OTHER)
        code, _, err = self.again()
        self.assertEqual(code, 2)
        self.assertIn("secret", err)
        self.assertFalse(os.path.exists(self.target))

    @person_only
    def test_a_mode_only_change_is_in_the_diff_and_applies(self):
        if os.name == "nt":
            self.skipTest("a Windows file has no executable bit to change")
        os.chmod(os.path.join(self.folder, "tests", "check.txt"), 0o755)
        code, out, err = self.again()
        self.assertEqual((code, err), (0, ""), out)
        with open(os.path.join(self.target, "change.diff"), encoding="utf-8") as source:
            self.assertIn("old mode 100644\nnew mode 100755\n", source.read())
        baseline, shipped = self.apply_with_git()
        self.assertEqual(self.tree(baseline), self.tree(shipped))
        self.assertEqual(self.modes(baseline), self.modes(shipped))

    @person_only
    def test_a_permission_the_diff_cannot_carry_is_named_in_the_diff_and_the_output(self):
        if os.name == "nt":
            self.skipTest("Windows has no permission bits beyond read-only")
        os.chmod(os.path.join(self.folder, "tests", "check.txt"), 0o600)
        code, out, err = self.again()
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("tests/check.txt", out)
        with open(os.path.join(self.target, "change.diff"), encoding="utf-8") as source:
            self.assertTrue(source.read().startswith("# note: a permission other than the executable bit"))

    @person_only
    @unittest.skipUnless(helpers.can_symlink(), "this process cannot create symbolic links")
    def test_a_symbolic_link_is_named_and_the_diff_still_applies(self):
        os.symlink("a.txt", os.path.join(self.folder, "alias"))
        code, out, err = self.again()
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("alias", out)
        with open(os.path.join(self.target, "change.diff"), encoding="utf-8") as source:
            self.assertIn("# note: symbolic links are not tracked", source.read())
        baseline, shipped = self.apply_with_git()
        self.assertEqual(self.tree(baseline), self.tree(shipped))

    @person_only
    def test_a_name_outside_ascii_is_quoted_as_git_does_and_applies(self):
        put(os.path.join(self.folder, "caf\u00e9.txt"), "milk\n")
        code, out, err = self.again()
        self.assertEqual((code, err), (0, ""), out)
        baseline, shipped = self.apply_with_git()
        self.assertEqual(self.tree(baseline), self.tree(shipped))

    @person_only
    def test_names_are_quoted_as_git_quotes_them(self):
        import ship_folder
        self.assertEqual(ship_folder.quoted("a/plain name.txt"), "a/plain name.txt")
        self.assertEqual(ship_folder.quoted("a/tab\there"), '"a/tab\\there"')
        self.assertEqual(ship_folder.quoted('a/q"uote'), '"a/q\\"uote"')
        self.assertEqual(ship_folder.quoted("a/back\\slash"), '"a/back\\\\slash"')
        self.assertEqual(ship_folder.quoted("a/\u00e9"), '"a/\\303\\251"')

    @person_only
    def test_a_failed_write_keeps_the_earlier_handoff(self):
        import ship_folder
        self.assertEqual(self.ship()[0], 0)
        with open(os.path.join(self.target, "spec.md"), "rb") as source:
            first = source.read()
        real = os.replace
        calls = []

        def failing(source, dest):
            """Fail the move of the new folder into place, as a full disk or a lock would."""
            calls.append(dest)
            if len(calls) == 2:
                raise OSError("no space")
            return real(source, dest)

        with mock.patch.object(ship_folder.os, "replace", failing), self.assertRaises(ship_folder.on_verify_folder.Cannot):
            ship_folder.write(self.spec, "changed\n", {name: b"new\n" for name in ship_folder.COPIED})
        with open(os.path.join(self.target, "spec.md"), "rb") as source:
            self.assertEqual(source.read(), first)
        self.assertEqual([name for name in os.listdir(self.spec) if name.startswith(".tmp-handoff")], [])

    @person_only
    def test_a_stray_file_in_the_handoff_folder_is_replaced(self):
        put(os.path.join(self.target, ".DS_Store"), "junk\n")
        self.assertEqual(self.ship()[0], 0)
        self.assertEqual(len(os.listdir(self.target)), 6)

    @person_only
    def test_a_leftover_staging_folder_the_tool_made_is_cleaned_and_is_not_drift(self):
        import ship_folder
        left = os.path.join(self.spec, ".tmp-handoff-abc123")
        put(os.path.join(left, ship_folder.MARK), "")
        put(os.path.join(left, "new", "spec.md"), "half written\n")
        code, out, err = self.ship()
        self.assertEqual((code, err), (0, ""), out)
        self.assertFalse(os.path.exists(left))

    @person_only
    def test_a_user_folder_or_file_with_the_staging_name_is_not_hidden_or_removed(self):
        for kind in ("folder", "file"):
            mine = os.path.join(self.spec, ".tmp-handoff-mine")
            put(os.path.join(mine, "x.txt") if kind == "folder" else mine, "mine\n")
            code, _, err = self.ship()
            self.assertEqual(code, 2, kind)
            self.assertIn(".tmp-handoff-mine", err)
            self.assertTrue(os.path.exists(mine), kind)
            self.assertEqual(len(err.strip().splitlines()), 1, err)
            shutil.rmtree(mine) if kind == "folder" else os.remove(mine)

    @person_only
    def test_a_crash_between_the_two_moves_is_restored_by_the_next_ship(self):
        import ship_folder
        self.assertEqual(self.ship()[0], 0)
        left = os.path.join(self.spec, ".tmp-handoff-abc123")
        put(os.path.join(left, ship_folder.MARK), "")
        os.makedirs(left, exist_ok=True)
        os.replace(self.target, os.path.join(left, "old"))
        self.assertEqual(ship_folder.clean(self.spec), None)
        self.assertTrue(os.path.isfile(os.path.join(self.target, "spec.md")))
        self.assertFalse(os.path.exists(left))

    def apply_with_patch(self):
        """Apply the handoff diff to a copy of the base snapshot with patch -p1; return the copy and the shipped one."""
        patch = patch_tool()
        if patch is None:
            self.skipTest("no patch tool on this machine")
        baseline, shipped = self.copy_of(self.base), self.copy_of(self.latest())
        with open(os.path.join(self.target, "change.diff"), "rb") as source:
            done = subprocess.run([patch, "-p1", "-d", baseline], stdin=source, capture_output=True, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return baseline, shipped

    def old_file(self, secret_at, change_at, count=9):
        """Snapshot a file whose line `secret_at` is secret-shaped, then change its line `change_at`; ship."""
        rows = [f"row {number}\n" for number in range(1, count + 1)]
        rows[secret_at - 1] = self.SECRET
        put(os.path.join(self.folder, "old.txt"), "".join(rows))
        self.snapshot()
        self.base = str(self.latest())
        rows[change_at - 1] = "changed\n"
        put(os.path.join(self.folder, "old.txt"), "".join(rows))
        return self.again()

    @person_only
    def test_an_old_secret_line_is_not_carried_as_context_and_the_diff_still_applies(self):
        code, out, err = self.old_file(secret_at=5, change_at=3)  # row 5 is two lines below the change
        self.assertEqual((code, err), (0, ""), out)
        with open(os.path.join(self.target, "change.diff"), encoding="utf-8") as source:
            text = source.read()
        self.assertNotIn("aB3dE5gH7jK9mN1pQ3sT5vW7yZ9bC1dE3fG5", text)
        self.assertIn("+changed\n", text)
        baseline, shipped = self.apply_with_git()
        self.assertEqual(self.tree(baseline), self.tree(shipped))
        baseline, shipped = self.apply_with_patch()
        self.assertEqual(self.tree(baseline), self.tree(shipped))
        baseline, shipped = self.copy_of(self.base), self.copy_of(self.latest())
        apply_diff(text, baseline)
        self.assertEqual(self.tree(baseline), self.tree(shipped))

    @person_only
    def test_an_old_secret_line_above_the_change_is_not_carried_either(self):
        code, out, err = self.old_file(secret_at=3, change_at=5)
        self.assertEqual((code, err), (0, ""), out)
        with open(os.path.join(self.target, "change.diff"), encoding="utf-8") as source:
            self.assertNotIn("aB3dE5gH7jK9mN1pQ3sT5vW7yZ9bC1dE3fG5", source.read())
        baseline, shipped = self.apply_with_git()
        self.assertEqual(self.tree(baseline), self.tree(shipped))

    FRAGMENT = "aB3dE5gH7jK9mN1pQ3sT5vW7yZ9bC1dE3fG5"

    def whole(self, how):
        """Apply the handoff as its notes say: the diff (with git or patch -p1), then files/, then the deletes."""
        baseline, shipped = self.copy_of(self.base), self.copy_of(self.latest())
        path = os.path.join(self.target, "change.diff")
        with open(path, encoding="utf-8") as source:
            text = source.read()
        if "diff --git" not in text:  # only notes: there is no patch to apply
            done = subprocess.CompletedProcess([], 0, "", "")
        elif how == "git":
            done = subprocess.run([shutil.which("git"), "apply", "--unsafe-paths", "--directory", baseline, path],
                                  capture_output=True, text=True, check=False)
        else:
            with open(path, "rb") as source:
                done = subprocess.run([patch_tool() or "patch", "-p1", "-d", baseline], stdin=source,
                                      capture_output=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        zero = os.path.join(self.target, "change-zero.diff")
        if os.path.exists(zero):  # the hunks with no context: git needs --unidiff-zero for them, patch does not
            command = ([shutil.which("git"), "apply", "--unidiff-zero", "--unsafe-paths", "--directory", baseline, zero]
                       if how == "git" else [patch_tool() or "patch", "-p1", "-d", baseline, "-i", zero])
            done = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(done.returncode, 0, done.stderr)
        for row in text.splitlines():
            found = re.match(r"# note: replace (\S+) with files/(\S+)$", row)
            if found:
                shutil.copyfile(os.path.join(self.target, "files", found.group(2)),
                                os.path.join(baseline, found.group(1)))
            found = re.match(r"# note: delete (\S+)$", row)
            if found:
                os.remove(os.path.join(baseline, found.group(1)))
        self.assertEqual(self.tree(baseline), self.tree(shipped))
        return text

    def outside_files(self):
        """Return the text of everything in the handoff folder except the copies under files/."""
        return "".join(data.decode("utf-8") for name, data in self.tree(self.target).items()
                       if not name.startswith("files/"))

    @person_only
    def test_a_removed_old_secret_line_ships_with_the_file_copied_whole(self):
        put(os.path.join(self.folder, "old.txt"), "keep\n" + self.SECRET + "tail\n")
        self.snapshot()
        self.base = str(self.latest())
        put(os.path.join(self.folder, "old.txt"), "keep\ntail\n")
        put(os.path.join(self.folder, "a.txt"), "one\nTWO\nthree\n")  # a change the diff carries beside the copy
        code, out, err = self.again()
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("diff --git a/a.txt", self.outside_files())
        self.assertNotIn(self.FRAGMENT, self.outside_files() + out)
        self.assertIn("# note: replace old.txt with files/old.txt\n", self.outside_files())
        self.assertIn("replace old.txt with files/old.txt", out)
        with open(os.path.join(self.target, "files", "old.txt"), encoding="utf-8") as copy:
            self.assertEqual(copy.read(), "keep\ntail\n")
        self.assertNotIn(self.FRAGMENT, "".join(data.decode() for data in self.tree(self.target).values()))
        for how in ("git", "patch"):
            self.whole(how)
        self.assertEqual(self.ship()[0], 0)  # a handoff that holds files/ is replaced like any other

    @person_only
    def test_a_deleted_file_with_an_old_secret_line_ships_with_a_delete_note(self):
        put(os.path.join(self.folder, "old.txt"), self.SECRET)
        self.snapshot()
        self.base = str(self.latest())
        os.remove(os.path.join(self.folder, "old.txt"))
        code, out, err = self.again()
        self.assertEqual((code, err), (0, ""), out)
        self.assertNotIn(self.FRAGMENT, self.outside_files() + out)
        self.assertIn("# note: delete old.txt\n", self.outside_files())
        self.assertFalse(os.path.exists(os.path.join(self.target, "files", "old.txt")))
        for how in ("git", "patch"):
            self.whole(how)

    @person_only
    def test_an_append_directly_beside_an_old_secret_line_ships_with_zero_context_and_a_note(self):
        code, out, err = self.old_file(secret_at=4, change_at=3)  # the line right below the change
        self.assertEqual((code, err), (0, ""), out)
        everything = self.outside_files() + "".join(data.decode() for data in self.tree(self.target).values())
        self.assertNotIn(self.FRAGMENT, everything + out)
        self.assertFalse(os.path.exists(os.path.join(self.target, "files")))
        self.assertIn("# note: apply with git apply --unidiff-zero\n", self.outside_files())
        self.assertIn("--unidiff-zero", out)
        for how in ("git", "patch"):
            self.whole(how)

    @person_only
    def test_a_removed_old_secret_line_with_another_old_one_kept_is_refused_in_one_line(self):
        put(os.path.join(self.folder, "old.txt"), self.SECRET + "mid\n" + self.SECRET.replace("aB3", "xY7") + "tail\n")
        self.snapshot()
        self.base = str(self.latest())
        put(os.path.join(self.folder, "old.txt"), "mid\n" + self.SECRET.replace("aB3", "xY7") + "tail\n")
        code, out, err = self.again()
        self.assertEqual(code, 2, out)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertIn("old.txt", err)
        self.assertNotIn(self.FRAGMENT, err)
        self.assertFalse(os.path.exists(self.target))

    @person_only
    def test_a_new_secret_in_a_file_that_is_copied_whole_is_still_refused(self):
        put(os.path.join(self.folder, "old.txt"), "keep\n" + self.SECRET + "tail\n")
        self.snapshot()
        self.base = str(self.latest())
        put(os.path.join(self.folder, "old.txt"), "keep\n" + self.OTHER)
        code, _, err = self.again()
        self.assertEqual(code, 2)
        self.assertIn("secret", err)
        self.assertFalse(os.path.exists(self.target))

    @person_only
    def test_a_run_with_no_secret_line_ships_the_same_diff_as_before(self):
        import ship_folder
        before, after = self.copy_of(1), self.copy_of(self.latest())
        old = {rel: data.decode("utf-8") for rel, data in self.tree(before).items()}
        new = {rel: data.decode("utf-8") for rel, data in self.tree(after).items()}
        for rel in sorted(old.keys() & new.keys()):
            if old[rel] != new[rel]:
                import difflib
                plain = list(difflib.unified_diff(ship_folder.lines(old[rel]), ship_folder.lines(new[rel]), "a", "b",
                                                  n=3, lineterm="\n"))
                self.assertEqual("".join(ship_folder.body(old[rel], new[rel])), "".join(plain[2:]), rel)

    @person_only
    @unittest.skipUnless(helpers.can_symlink(), "this process cannot create symbolic links")
    def test_a_symbolic_link_name_with_a_newline_is_escaped_in_the_note(self):
        if os.name == "nt":
            self.skipTest("a name with a newline cannot exist on Windows")
        os.symlink("a.txt", os.path.join(self.folder, "bad\nname"))
        code, out, err = self.again()
        self.assertEqual((code, err), (0, ""), out)
        with open(os.path.join(self.target, "change.diff"), encoding="utf-8") as source:
            first = source.read().split("diff --git", 1)[0]
        self.assertTrue(all(row.startswith("# note:") for row in first.splitlines()), first)
        self.assertIn('"bad\\nname"', first)
        self.assertEqual(len(out.strip().splitlines()), len([row for row in out.splitlines() if row.strip()]))
        self.assertNotIn("bad\nname", out)
        baseline, shipped = self.apply_with_git()
        self.assertEqual(self.tree(baseline), self.tree(shipped))

    @person_only
    def test_a_spec_folder_at_the_project_root_is_said_in_one_line_to_be_unsupported(self):
        put(os.path.join(self.folder, ".run", "run-log.jsonl"), LOG)
        code, out, err = run_script("keep_run_log.py", self.folder, "--folder", self.folder, "--base", self.base,
                                    "--anchor", self.anchor(), env=self.env)
        self.assertEqual(code, 2, out)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertIn("project folder itself", err)
        self.assertNotIn("does not cover the live folder", err)


GOLDEN = """diff --git a/a.txt b/a.txt
--- a/a.txt
+++ b/a.txt
@@ -1 +1,3 @@
 one
+two
+three
diff --git a/crlf.txt b/crlf.txt
new file mode 100644
--- /dev/null
+++ b/crlf.txt
@@ -0,0 +1,2 @@
+a\r
+b\r
diff --git a/empty.txt b/empty.txt
new file mode 100644
diff --git a/new.txt b/new.txt
new file mode 100644
--- /dev/null
+++ b/new.txt
@@ -0,0 +1 @@
+no newline at the end
\\ No newline at end of file
diff --git a/specs/001-add/plan.md b/specs/001-add/plan.md
new file mode 100644
--- /dev/null
+++ b/specs/001-add/plan.md
@@ -0,0 +1,3 @@
+# Plan
+
+R1 is covered by tests/check.txt.
diff --git a/specs/001-add/spec.md b/specs/001-add/spec.md
new file mode 100644
--- /dev/null
+++ b/specs/001-add/spec.md
@@ -0,0 +1,7 @@
+# Spec
+
+## Requirements
+
+| ID | Requirement |
+|---|---|
+| R1 | It adds. |
diff --git a/src/b.txt b/src/b.txt
deleted file mode 100644
--- a/src/b.txt
+++ /dev/null
@@ -1 +0,0 @@
-two
"""


class Round3(Ship):
    """Review of PR 324: zero-context hunks never reach plain `git apply`; note-only, spaced names, concurrent ships."""

    ZERO = "change-zero.diff"
    again, latest = Round2.again, Round2.latest

    def read(self, name):
        """Return the text of a file in the handoff folder."""
        with open(os.path.join(self.target, name), encoding="utf-8", newline="") as source:
            return source.read()

    def git_apply(self, root, name, *flags):
        """Run git apply on a handoff file against a folder; return the finished process."""
        return subprocess.run([shutil.which("git"), "apply", *flags, "--unsafe-paths", "--directory", root,
                               os.path.join(self.target, name)], capture_output=True, text=True, check=False)

    @person_only
    def test_a_zero_context_hunk_goes_to_its_own_file_and_each_file_applies_as_named(self):
        rows = [f"row {number}\n" for number in range(1, 10)]
        rows[3] = Round2.SECRET
        put(os.path.join(self.folder, "old.txt"), "".join(rows))
        self.snapshot()
        self.base = str(self.latest())
        rows[2] = "changed\n"  # right above the secret line: no context can be kept
        put(os.path.join(self.folder, "old.txt"), "".join(rows))
        put(os.path.join(self.folder, "a.txt"), "one\nTWO\nthree\n")  # a change plain git apply handles
        code, out, err = self.again()
        self.assertEqual((code, err), (0, ""), out)
        main, zero = self.read("change.diff"), self.read(self.ZERO)
        self.assertNotRegex(main, r"(?m)^@@ -\d+,0 ")
        self.assertNotIn("old.txt", "".join(row for row in main.splitlines(True) if row.startswith("diff --git")))
        self.assertIn("diff --git a/old.txt", zero)
        for text in (main, out):
            self.assertIn(self.ZERO, text)
            self.assertIn("--unidiff-zero", text)
        baseline, shipped = self.copy_of(self.base), self.copy_of(self.latest())
        self.assertEqual(self.git_apply(baseline, "change.diff").returncode, 0)
        self.assertEqual(self.git_apply(baseline, self.ZERO, "--unidiff-zero").returncode, 0)
        self.assertEqual(self.tree(baseline), self.tree(shipped))
        self.assertNotIn(Round2.FRAGMENT, main + zero + out)

    @person_only
    def test_plain_git_apply_of_the_diff_never_misapplies_an_insert_only_zero_context_hunk(self):
        put(os.path.join(self.folder, "old.txt"), "a\n" + Round2.SECRET + "b\n")
        self.snapshot()
        self.base = str(self.latest())
        put(os.path.join(self.folder, "old.txt"), "a\n" + Round2.SECRET + "X\nb\n")
        put(os.path.join(self.folder, "a.txt"), "one\nTWO\nthree\n")
        code, out, err = self.again()
        self.assertEqual((code, err), (0, ""), out)
        baseline, shipped = self.copy_of(self.base), self.copy_of(self.latest())
        self.assertEqual(self.git_apply(baseline, "change.diff").returncode, 0)
        with open(os.path.join(baseline, "old.txt"), encoding="utf-8") as source:
            self.assertEqual(source.read(), "a\n" + Round2.SECRET + "b\n")  # left alone, never "a SECRET b X"
        self.assertEqual(self.git_apply(baseline, self.ZERO, "--unidiff-zero").returncode, 0)
        self.assertEqual(self.tree(baseline), self.tree(shipped))

    @person_only
    def test_a_note_only_handoff_says_there_is_no_diff_to_apply(self):
        put(os.path.join(self.folder, "old.txt"), Round2.SECRET)
        self.snapshot()
        self.base = str(self.latest())
        os.remove(os.path.join(self.folder, "old.txt"))
        code, out, err = self.again()
        self.assertEqual((code, err), (0, ""), out)
        text = self.read("change.diff")
        self.assertNotIn("diff --git", text)
        self.assertIn("no diff to apply", text.splitlines()[0])
        self.assertIn("no diff to apply", out)

    @person_only
    def test_replace_and_delete_notes_quote_a_name_with_a_space(self):
        put(os.path.join(self.folder, "my old.txt"), "keep\n" + Round2.SECRET + "tail\n")
        put(os.path.join(self.folder, "gone away.txt"), Round2.SECRET)
        self.snapshot()
        self.base = str(self.latest())
        put(os.path.join(self.folder, "my old.txt"), "keep\ntail\n")
        os.remove(os.path.join(self.folder, "gone away.txt"))
        code, out, err = self.again()
        self.assertEqual((code, err), (0, ""), out)
        text = self.read("change.diff")
        for note in ('# note: delete "gone away.txt"\n', '# note: replace "my old.txt" with "files/my old.txt"\n'):
            self.assertIn(note, text)
            self.assertIn(note[2:], out)
        self.assertTrue(os.path.isfile(os.path.join(self.target, "files", "my old.txt")))

    @person_only
    def test_a_run_with_no_secret_line_writes_the_same_handoff_as_before(self):
        self.assertEqual(self.ship()[0], 0)
        self.assertEqual(self.read("change.diff"), GOLDEN)
        self.assertEqual(sorted(os.listdir(self.target)),
                         ["change.diff", "plan.md", "run-log.jsonl", "run-summary.md", "spec.md", "verify.md"])

    def stage(self, mark):
        """Make a staging folder as ship does, holding a marker with this text; return its path."""
        import ship_folder
        left = os.path.join(self.spec, ".tmp-handoff-live")
        put(os.path.join(left, ship_folder.MARK), mark)
        put(os.path.join(left, "new", "spec.md"), "half written\n")
        return left

    @person_only
    def test_a_concurrent_ships_staging_folder_is_not_removed(self):
        import time
        import ship_folder
        left = self.stage(f"{os.getpid()} {time.time()}")
        ship_folder.clean(self.spec)
        self.assertTrue(os.path.isdir(os.path.join(left, "new")))

    @person_only
    def test_a_staging_folder_with_a_stale_or_empty_marker_is_removed(self):
        import time
        import ship_folder
        for mark in (f"{os.getpid()} {time.time() - 7 * 86400}", "", "not a marker"):
            left = self.stage(mark)
            ship_folder.clean(self.spec)
            self.assertFalse(os.path.exists(left), mark)

    @person_only
    @unittest.skipUnless(os.name == "posix", "a process id is checked on posix only")
    def test_a_staging_folder_of_a_process_that_has_ended_is_removed(self):
        import time
        import ship_folder
        done = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True,
                              check=True)
        left = self.stage(f"{done.stdout.strip()} {time.time()}")
        ship_folder.clean(self.spec)
        self.assertFalse(os.path.exists(left))


class GitMode(unittest.TestCase):
    """Without --folder, keep_run_log.py is what it was: it keeps the log and writes no handoff folder."""

    def test_the_kept_log_and_its_line_are_unchanged(self):
        with tempfile.TemporaryDirectory() as spec:
            put(os.path.join(spec, ".run", "run-log.jsonl"), LOG)
            code, out, err = run_script("keep_run_log.py", spec)
            self.assertEqual((code, err), (0, ""))
            self.assertEqual(out, f"kept: 1 record(s) in {os.path.join(spec, 'run-log.jsonl')}\n")
            with open(os.path.join(spec, "run-log.jsonl"), encoding="utf-8") as kept:
                self.assertEqual(kept.read(), json.dumps(json.loads(KEPT), sort_keys=True) + "\n")
            self.assertEqual(sorted(os.listdir(spec)), [".run", "run-log.jsonl"])

    def test_the_folder_arguments_need_each_other(self):
        with tempfile.TemporaryDirectory() as spec:
            put(os.path.join(spec, ".run", "run-log.jsonl"), LOG)
            for args in (("--folder", spec), ("--anchor", "a"), ("--base", "1")):
                self.assertEqual(run_script("keep_run_log.py", spec, *args)[0], 2, args)
            self.assertFalse(os.path.exists(os.path.join(spec, "run-log.jsonl")))


if __name__ == "__main__":
    unittest.main()
