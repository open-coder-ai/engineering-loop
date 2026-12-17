"""Tests that project_folder.py's delivery primitives refuse what they must and keep the snapshot chain verifiable."""
import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

from helpers import SCRIPTS, person_only, run_script

sys.path.insert(0, SCRIPTS)
import folder_backend  # noqa: E402
import project_folder  # noqa: E402


def case_blind(folder):
    """Return whether a folder cannot hold two names that differ only in case (Windows, and macOS by default)."""
    probe = os.path.join(folder, "case-probe")
    with open(probe, "w", encoding="utf-8"):
        pass
    return os.path.exists(os.path.join(folder, "CASE-PROBE"))


APART = "case-apart"  # the placeholder folder feature_apart writes edits under where names cannot differ in case


class Base(unittest.TestCase):
    """A live project folder, a snapshot store with one snapshot of it, and a staging copy of that snapshot."""

    def setUp(self):
        """Make the folders, snapshot the project once and check it out as staging."""
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="el-pf-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.state = os.path.join(self.tmp, "state")
        self.staging = os.path.join(self.tmp, "staging")
        self.live = os.path.join(self.tmp, "live")
        for rel, text in (("a.txt", "one\n"), ("b.txt", "two\n"), ("sub/c.txt", "three\n")):
            self.put(self.live, rel, text)
        self.run_fb("snapshot", self.live, "--label", "start")
        self.start = self.head()
        project_folder.work_copy(self.state, self.start, self.staging)
        self.anchor = self.start

    @staticmethod
    def put(root, rel, text):
        """Write a file under a folder."""
        path = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as out:
            out.write(text)

    @staticmethod
    def read(root, rel):
        """Return a file's text."""
        with open(os.path.join(root, *rel.split("/")), encoding="utf-8") as source:
            return source.read()

    def run_fb(self, *args):
        """Run folder_backend.py on the store and assert it exited 0."""
        code, out, err = run_script("folder_backend.py", "--state", self.state, *args)
        self.assertEqual((code, err), (0, ""), out)
        return out

    def head(self):
        """Return the chain's head hash."""
        return self.run_fb("head").strip()

    def verify(self):
        """Assert the chain, its copies and the kept anchor all check out."""
        self.assertIn("anchor reached", self.run_fb("verify", "--anchor", self.anchor))

    def feature(self, name, edits, tip=None):
        """Cut a work copy at the tip, apply edits {path: text or None}, and return (work folder, change set)."""
        tip = tip or self.start
        work = os.path.join(self.tmp, name)
        project_folder.work_copy(self.state, tip, work)
        for rel, text in edits.items():
            if text is None:
                os.remove(os.path.join(work, *rel.split("/")))
            else:
                self.clear_way(work, rel)
                self.put(work, rel, text)
        return work, project_folder.change_set(self.state, tip, work)

    def feature_apart(self, name, edits):
        """Like feature, for edits that add a name differing only in case from one the tip holds. A folder that cannot
        hold both (Windows) gets each edit under a placeholder folder, and the change set names it as given: apply
        judges the names of the change set against the tip's, never the folder, so it refuses all the same."""
        if not case_blind(self.tmp):
            return self.feature(name, edits)
        work, changes = self.feature(name, {f"{APART}/{rel}": text for rel, text in edits.items()})
        for kind in ("added", "modified"):
            changes[kind] = {rel[len(APART) + 1:]: info for rel, info in changes[kind].items()}
        return work, changes

    @staticmethod
    def clear_way(root, rel):
        """Remove a folder at rel, and any file at a folder above it, so rel can be written as a file."""
        parts = rel.split("/")
        for count in range(1, len(parts)):
            above = os.path.join(root, *parts[:count])
            if os.path.isfile(above):
                os.remove(above)
        if os.path.isdir(os.path.join(root, *parts)):
            shutil.rmtree(os.path.join(root, *parts))

    def tree_for(self, name, edits, tip=None):
        """Return the tree a feature's edits make on the tip, built by apply."""
        work, changes = self.feature(name, edits, tip)
        tip = tip or self.start
        dest = os.path.join(self.tmp, f"tree-{name}")
        found = project_folder.apply(self.state, tip, changes, dest)
        self.assertEqual(found["result"], "applied")
        return dest

    def deliver(self, name, edits, tip=None, **named):
        """Build a feature's tree on the tip and deliver it."""
        tree = self.tree_for(name, edits, tip)
        return project_folder.delivery_snapshot(self.state, self.staging, tree, tip or self.start, name, **named)


class ChainEntries(Base):
    """base_of and tip_of read chain entries and refuse what the chain does not hold."""

    @person_only
    def test_tip_is_newest_entry(self):
        """The tip is the newest entry's hash."""
        self.assertEqual(project_folder.tip_of(self.state)[0], self.start)
        self.deliver("one", {"a.txt": "ONE\n"})
        self.assertEqual(project_folder.tip_of(self.state)[0], self.head())
        self.assertNotEqual(self.head(), self.start)

    @person_only
    def test_tip_refused_for_an_empty_chain(self):
        """A chain with no entry has no tip."""
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        open(os.path.join(empty, "log.jsonl"), "wb").close()
        with self.assertRaisesRegex(project_folder.Refused, "holds no snapshot"):
            project_folder.tip_of(empty)

    @person_only
    def test_base_found_and_gone(self):
        """A base the chain holds is found; one it does not hold is refused."""
        self.assertEqual(project_folder.base_of(self.state, self.start)[1]["n"], 1)
        with self.assertRaisesRegex(project_folder.Refused, "holds no entry"):
            project_folder.base_of(self.state, "f" * 64)

    @person_only
    def test_unreadable_chain_refused(self):
        """A log with a changed entry is refused, not read."""
        log = os.path.join(self.state, "log.jsonl")
        with open(log, "rb") as source:
            data = source.read()
        with open(log, "wb") as out:
            out.write(data.replace(b'"n":1', b'"n":2'))
        with self.assertRaisesRegex(project_folder.Refused, "cannot be read"):
            project_folder.tip_of(self.state)


class WorkCopy(Base):
    """work_copy copies a snapshot into an absent or empty folder, through no link."""

    @person_only
    def test_copies_the_snapshot(self):
        """A copy holds the snapshot's files."""
        dest = os.path.join(self.tmp, "copy")
        self.assertEqual(project_folder.work_copy(self.state, self.start, dest), dest)
        self.assertEqual(self.read(dest, "sub/c.txt"), "three\n")

    @person_only
    def test_empty_dest_is_allowed(self):
        """An existing empty folder is a fine destination."""
        dest = os.path.join(self.tmp, "copy")
        os.makedirs(dest)
        project_folder.work_copy(self.state, self.start, dest)
        self.assertEqual(self.read(dest, "a.txt"), "one\n")

    @person_only
    def test_non_empty_dest_refused(self):
        """A destination that holds a file is refused and left as it was."""
        dest = os.path.join(self.tmp, "copy")
        self.put(dest, "keep.txt", "mine\n")
        with self.assertRaisesRegex(project_folder.Refused, "is not empty"):
            project_folder.work_copy(self.state, self.start, dest)
        self.assertEqual(os.listdir(dest), ["keep.txt"])

    @person_only
    @unittest.skipUnless(hasattr(os, "symlink"), "needs symbolic links")
    def test_link_above_the_path_refused(self):
        """A link above the destination is refused and nothing is written through it."""
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        os.symlink(elsewhere, os.path.join(self.tmp, "via"))
        with self.assertRaisesRegex(project_folder.Refused, "is a link"):
            project_folder.work_copy(self.state, self.start, os.path.join(self.tmp, "via", "copy"))
        self.assertEqual(os.listdir(elsewhere), [])

    @person_only
    def test_unknown_snapshot_refused(self):
        """A snapshot the chain does not hold is refused."""
        with self.assertRaisesRegex(project_folder.Refused, "holds no entry"):
            project_folder.work_copy(self.state, "0" * 64, os.path.join(self.tmp, "copy"))

    def forge(self, names):
        """Replace the start snapshot's manifest with one that holds the names, and point the log entry at it."""
        files = {name: {"sha256": "0" * 64, "size": 0, "mode": 420} for name in names}
        data = folder_backend.canonical(files)
        key = folder_backend.sha(data)
        with open(os.path.join(self.state, "manifests", f"{key}.json"), "wb") as out:
            out.write(data)
        entry = project_folder.tip_of(self.state)[1]
        entry["manifest"] = key
        with open(os.path.join(self.state, "log.jsonl"), "wb") as out:
            out.write(folder_backend.canonical(entry) + b"\n")
        return folder_backend.sha(folder_backend.canonical(entry))

    @person_only
    def test_forged_manifest_refused_before_any_write(self):
        """A manifest with a NUL, a case-only pair, or a file that is also a folder never half-writes the copy."""
        for names, word in ((["a\0b"], "NUL"), (["A.txt", "a.txt"], "only in case"), (["x", "x/y"], "as a file and")):
            dest = os.path.join(self.tmp, "forged-" + word.split()[0])
            head = self.forge(names)
            with self.assertRaisesRegex(project_folder.Refused, word):
                project_folder.work_copy(self.state, head, dest)
            self.assertFalse(os.path.exists(dest), names)

    @person_only
    def test_missing_stored_copy_refused(self):
        """A snapshot whose stored copy is gone is refused, not copied in part."""
        blobs = os.path.join(self.state, "blobs")
        os.remove(os.path.join(blobs, sorted(os.listdir(blobs))[0]))
        with self.assertRaisesRegex(project_folder.Refused, "missing"):
            project_folder.work_copy(self.state, self.start, os.path.join(self.tmp, "copy"))


class ChangeSet(Base):
    """change_set names what a work folder changed since its base."""

    @person_only
    def test_added_modified_removed(self):
        """Each kind of change is named, and an untouched file is not."""
        _, changes = self.feature("f", {"a.txt": "ONE\n", "new.txt": "n\n", "b.txt": None})
        self.assertEqual((sorted(changes["added"]), sorted(changes["modified"]), changes["removed"]),
                         (["new.txt"], ["a.txt"], ["b.txt"]))

    @person_only
    def test_no_change_is_empty(self):
        """A copy nobody touched changes nothing."""
        _, changes = self.feature("f", {})
        self.assertEqual((changes["added"], changes["modified"], changes["removed"]), ({}, {}, []))

    @person_only
    def test_unknown_base_refused(self):
        """A base the chain does not hold is refused."""
        with self.assertRaisesRegex(project_folder.Refused, "holds no entry"):
            project_folder.change_set(self.state, "e" * 64, self.live)

    @person_only
    def test_missing_work_refused(self):
        """A work folder that does not exist is refused."""
        with self.assertRaisesRegex(project_folder.Refused, "is not a folder"):
            project_folder.change_set(self.state, self.start, os.path.join(self.tmp, "nope"))

    @person_only
    def test_unreadable_file_refused(self):
        """A file that cannot be read has an unknown change, so the change set is refused."""
        work, _ = self.feature("f", {})
        found = ({"a.txt": {"sha256": "0" * 64, "size": 1, "mode": 420}}, 0, ["a.txt"])
        with mock.patch.object(folder_backend, "scan", return_value=found):
            with self.assertRaisesRegex(project_folder.Refused, "cannot be read, so their change is unknown"):
                project_folder.change_set(self.state, self.start, work)

    @person_only
    def test_scan_fault_refused(self):
        """A folder that cannot be listed is refused with the reason."""
        work, _ = self.feature("f", {})
        with mock.patch.object(folder_backend, "scan", side_effect=folder_backend.Stop("cannot check: boom")):
            with self.assertRaisesRegex(project_folder.Refused, "cannot be read: cannot check: boom"):
                project_folder.change_set(self.state, self.start, work)


class Apply(Base):
    """apply puts a change set on the tip, and reports a path both sides changed as moved."""

    @person_only
    def test_disjoint_features_both_apply(self):
        """Two features that change different paths both apply, the second on the first's tip."""
        first = self.deliver("one", {"a.txt": "ONE\n"})
        work, changes = self.feature("two", {"b.txt": "TWO\n", "sub/d.txt": "d\n"})
        dest = os.path.join(self.tmp, "tree-two")
        found = project_folder.apply(self.state, first["hash"], changes, dest)
        self.assertEqual(found["result"], "applied")
        self.assertEqual((self.read(dest, "a.txt"), self.read(dest, "b.txt"), self.read(dest, "sub/d.txt")),
                         ("ONE\n", "TWO\n", "d\n"))
        second = project_folder.delivery_snapshot(self.state, self.staging, dest, first["hash"], "two")
        self.assertEqual(second["n"], 3)
        self.verify()

    @person_only
    def test_removal_applies(self):
        """A removed file is gone from the tree."""
        tree = self.tree_for("f", {"b.txt": None})
        self.assertFalse(os.path.exists(os.path.join(tree, "b.txt")))
        self.assertTrue(os.path.exists(os.path.join(tree, "a.txt")))

    @person_only
    def test_overlap_moved(self):
        """A path both sides changed to different content is reported as moved, and nothing is built."""
        first = self.deliver("one", {"a.txt": "ONE\n", "b.txt": "B1\n"})
        _, changes = self.feature("two", {"a.txt": "TWO\n", "sub/c.txt": "x\n"})
        dest = os.path.join(self.tmp, "tree-two")
        found = project_folder.apply(self.state, first["hash"], changes, dest)
        self.assertEqual(found, {"result": "moved", "paths": ["a.txt"]})
        self.assertFalse(os.path.exists(dest))

    @person_only
    def test_removed_and_edited_moved(self):
        """A path one side removed and the other edited is moved."""
        first = self.deliver("one", {"b.txt": None})
        _, changes = self.feature("two", {"b.txt": "edited\n"})
        found = project_folder.apply(self.state, first["hash"], changes, os.path.join(self.tmp, "t"))
        self.assertEqual(found["paths"], ["b.txt"])

    @person_only
    def test_same_result_on_both_sides_applies(self):
        """Both sides making the same change to a path is no conflict."""
        first = self.deliver("one", {"a.txt": "SAME\n"})
        _, changes = self.feature("two", {"a.txt": "SAME\n"})
        found = project_folder.apply(self.state, first["hash"], changes, os.path.join(self.tmp, "t"))
        self.assertEqual(found["result"], "applied")

    @person_only
    def test_work_changed_after_change_set_refused(self):
        """A work file edited after the change set was taken is refused and the half-built tree is removed."""
        work, changes = self.feature("two", {"a.txt": "TWO\n"})
        self.put(work, "a.txt", "EDITED AFTER\n")
        dest = os.path.join(self.tmp, "t")
        with self.assertRaisesRegex(project_folder.Refused, "changed in the work folder"):
            project_folder.apply(self.state, self.start, changes, dest)
        self.assertFalse(os.path.exists(dest))

    @person_only
    def test_work_file_gone_refused(self):
        """A work file removed after the change set was taken is refused."""
        work, changes = self.feature("two", {"a.txt": "TWO\n"})
        os.remove(os.path.join(work, "a.txt"))
        with self.assertRaisesRegex(project_folder.Refused, "gone or not a regular file"):
            project_folder.apply(self.state, self.start, changes, os.path.join(self.tmp, "t"))

    @person_only
    def test_file_becomes_folder(self):
        """A file turned into a folder (a becomes a/b) applies even though the tip is unmoved."""
        tree = self.tree_for("f", {"b.txt": None, "b.txt/inner.txt": "in\n"})
        self.assertEqual(self.read(tree, "b.txt/inner.txt"), "in\n")

    @person_only
    def test_folder_becomes_file(self):
        """A folder turned into a file (sub/c.txt gone, sub a file) applies."""
        tree = self.tree_for("f", {"sub": "now a file\n"})
        self.assertEqual(self.read(tree, "sub"), "now a file\n")

    @person_only
    def test_tip_adds_below_a_file_work_adds(self):
        """The tip adds d/f while the work adds a file d: moved, in either direction."""
        first = self.deliver("one", {"d/f": "x\n"})
        _, changes = self.feature("two", {"d": "file\n"})
        found = project_folder.apply(self.state, first["hash"], changes, os.path.join(self.tmp, "t1"))
        self.assertEqual(found, {"result": "moved", "paths": ["d"]})
        other = self.deliver("three", {"e": "file\n"}, tip=first["hash"])
        _, changes = self.feature("four", {"e/g": "y\n"})
        found = project_folder.apply(self.state, other["hash"], changes, os.path.join(self.tmp, "t2"))
        self.assertEqual(found, {"result": "moved", "paths": ["e/g"]})

    @person_only
    def test_removed_what_tip_modified_moved(self):
        """A path the work removed and the tip modified is moved."""
        first = self.deliver("one", {"b.txt": "changed on the tip\n"})
        _, changes = self.feature("two", {"b.txt": None})
        found = project_folder.apply(self.state, first["hash"], changes, os.path.join(self.tmp, "t"))
        self.assertEqual(found, {"result": "moved", "paths": ["b.txt"]})

    @person_only
    def test_merged_names_collide_refused(self):
        """A change set whose result holds two names that differ only in case is refused, and nothing is built."""
        _, changes = self.feature_apart("f", {"A.TXT": "upper\n"})
        dest = os.path.join(self.tmp, "t")
        with self.assertRaisesRegex(project_folder.Refused, "only in case"):
            project_folder.apply(self.state, self.start, changes, dest)
        self.assertFalse(os.path.exists(dest))

    @person_only
    def test_file_and_folder_that_differ_in_case_refused(self):
        """A new folder A.TXT beside the file a.txt, and a new file SUB beside the folder sub, are refused."""
        for edits in ({"A.TXT/x": "x\n"}, {"SUB": "file\n"}):
            _, changes = self.feature_apart("f" + next(iter(edits)).replace("/", ""), edits)
            with self.assertRaisesRegex(project_folder.Refused, "only in case"):
                project_folder.apply(self.state, self.start, changes, os.path.join(self.tmp, "t"))

    @person_only
    def test_two_folders_that_differ_in_case_refused(self):
        """A new folder SUB beside the folder sub is refused."""
        _, changes = self.feature_apart("f", {"SUB/y": "y\n"})
        with self.assertRaisesRegex(project_folder.Refused, "only in case"):
            project_folder.apply(self.state, self.start, changes, os.path.join(self.tmp, "t"))

    @person_only
    def test_deep_folders_that_differ_in_case_refused(self):
        """Folders a/B and a/b, two levels down, are a case pair too, and nothing is built."""
        first = self.deliver("one", {"a/b/d": "d\n"})
        _, changes = self.feature("two", {"a/B/c": "c\n"})
        dest = os.path.join(self.tmp, "t")
        with self.assertRaisesRegex(project_folder.Refused, "only in case"):
            project_folder.apply(self.state, first["hash"], changes, dest)
        self.assertFalse(os.path.exists(dest))

    @person_only
    def test_tip_name_that_collides_with_the_change_set_refused(self):
        """A name the tip added that differs only in case from one the change set adds is refused."""
        first = self.deliver("one", {"Zed.txt": "z\n"})
        _, changes = self.feature("two", {"zed.txt": "z\n"})
        with self.assertRaisesRegex(project_folder.Refused, "only in case"):
            project_folder.apply(self.state, first["hash"], changes, os.path.join(self.tmp, "t"))

    @person_only
    def test_remove_and_add_in_another_case_applies(self):
        """Removing b.txt and adding B.TXT leaves one spelling, so it applies."""
        tree = self.tree_for("f", {"b.txt": None, "B.TXT": "upper\n"})
        self.assertEqual(sorted(os.listdir(tree)), ["B.TXT", "a.txt", "sub"])

    @person_only
    def test_names_that_only_casefold_alike_apply(self):
        """Distinct names such as Strasse and Straße are not a case pair."""
        tree = self.tree_for("f", {"Strasse": "a\n", "Stra\u00dfe": "b\n"})
        self.assertEqual((self.read(tree, "Strasse"), self.read(tree, "Stra\u00dfe")), ("a\n", "b\n"))

    @person_only
    def test_emptied_folder_with_a_sibling_kept(self):
        """Removing p/q/r.txt prunes p/q but keeps p, which still holds a sibling."""
        first = self.deliver("one", {"p/q/r.txt": "r\n", "p/s.txt": "s\n"})
        work, changes = self.feature("f", {"p/q/r.txt": None}, tip=first["hash"])
        found = project_folder.apply(self.state, first["hash"], changes, os.path.join(self.tmp, "t"))
        self.assertEqual(found["result"], "applied")
        self.assertEqual(sorted(os.listdir(os.path.join(found["tree"], "p"))), ["s.txt"])

    @person_only
    def test_nested_folder_becomes_a_file(self):
        """Removing a/b/c and adding a file a leaves no empty folder in the way: the nearest folder goes first."""
        first = self.deliver("one", {"a/b/c": "c\n"})
        tree = self.tree_for("f", {"a/b/c": None, "a": "now a file\n"}, tip=first["hash"])
        self.assertEqual(self.read(tree, "a"), "now a file\n")

    @person_only
    def test_unsafe_path_refused(self):
        """A change set that names a path climbing out of the tree is refused and the tree is removed."""
        _, changes = self.feature("two", {"a.txt": "TWO\n"})
        changes["removed"] = ["../outside.txt"]
        dest = os.path.join(self.tmp, "t")
        with self.assertRaisesRegex(project_folder.Refused, "could not be applied"):
            project_folder.apply(self.state, self.start, changes, dest)
        self.assertFalse(os.path.exists(dest))

    @person_only
    def test_unknown_tip_refused(self):
        """A tip the chain does not hold is refused."""
        _, changes = self.feature("two", {"a.txt": "TWO\n"})
        with self.assertRaisesRegex(project_folder.Refused, "holds no entry"):
            project_folder.apply(self.state, "d" * 64, changes, os.path.join(self.tmp, "t"))


class Outside(Base):
    """outside compares the live staging folder with the last delivery."""

    @person_only
    def test_clean(self):
        """Untouched staging shows nothing."""
        found = project_folder.outside(self.state, self.staging, self.start)
        self.assertEqual(found, {"added": [], "removed": [], "modified": [], "unreadable": [], "ahead": 0})

    @person_only
    def test_hand_edit_shows(self):
        """A file edited, added and removed by hand in staging shows."""
        self.put(self.staging, "a.txt", "by hand\n")
        self.put(self.staging, "extra.txt", "x\n")
        os.remove(os.path.join(self.staging, "b.txt"))
        found = project_folder.outside(self.state, self.staging, self.start)
        self.assertEqual((found["modified"], found["added"], found["removed"]), (["a.txt"], ["extra.txt"], ["b.txt"]))

    @person_only
    def test_unknown_delivery_refused(self):
        """A last delivery the chain does not hold is refused."""
        with self.assertRaisesRegex(project_folder.Refused, "holds no entry"):
            project_folder.outside(self.state, self.staging, "9" * 64)

    @person_only
    def test_missing_staging_is_all_removed(self):
        """A staging folder that is gone reads as every file removed."""
        shutil.rmtree(self.staging)
        found = project_folder.outside(self.state, self.staging, self.start)
        self.assertEqual(found["removed"], ["a.txt", "b.txt", "sub/c.txt"])


class Delivery(Base):
    """delivery_snapshot writes the chain under one lock, in the order tree, snapshot, staging."""

    @person_only
    def test_success(self):
        """A delivery appends one entry and staging then equals it."""
        done = self.deliver("one", {"a.txt": "ONE\n"})
        self.assertEqual((done["n"], done["recovered"], done["hash"]), (2, False, self.head()))
        self.assertEqual(self.read(self.staging, "a.txt"), "ONE\n")
        self.assertEqual(project_folder.outside(self.state, self.staging, done["hash"])["modified"], [])
        self.verify()

    @person_only
    def test_stale_tip_refused(self):
        """A tree built on an entry that is no longer the tip is refused: the chain moved."""
        tree = self.tree_for("one", {"a.txt": "ONE\n"})
        other = self.tree_for("two", {"b.txt": "TWO\n"})
        project_folder.delivery_snapshot(self.state, self.staging, tree, self.start, "one")
        with self.assertRaisesRegex(project_folder.Refused, "the chain moved"):
            project_folder.delivery_snapshot(self.state, self.staging, other, self.start, "two")
        self.assertEqual(self.read(self.staging, "b.txt"), "two\n")
        self.verify()

    @person_only
    def test_missing_tree_refused(self):
        """A tree that is not a folder is refused."""
        with self.assertRaisesRegex(project_folder.Refused, "is not a folder"):
            project_folder.delivery_snapshot(self.state, self.staging, os.path.join(self.tmp, "no"), self.start, "x")

    @person_only
    def test_tree_with_colliding_names_refused(self):
        """A tree whose names differ only in case is refused before the snapshot, so the chain is not wedged."""
        tree = self.tree_for("one", {"a.txt": "ONE\n"})
        self.put(tree, "A.TXT", "upper\n")
        real = project_folder.folder_files

        def listing(state, folder):
            """Return the tree's files; where the folder is case-blind, with a.txt's record under both spellings."""
            files, unreadable = real(state, folder)
            return ({**files, "A.TXT": files["a.txt"]} if case_blind(self.tmp) else files), unreadable
        # where the write above went into a.txt, list the tree as if A.TXT were a file of its own
        with mock.patch.object(project_folder, "folder_files", listing), \
                self.assertRaisesRegex(project_folder.Refused, "only in case"):
            project_folder.delivery_snapshot(self.state, self.staging, tree, self.start, "one")
        self.assertEqual(self.head(), self.start)
        project_folder.work_copy(self.state, self.start, os.path.join(self.tmp, "still-works"))

    @person_only
    def test_hand_edited_staging_refused(self):
        """A delivery that would overwrite a hand edit is refused, and the edit stays."""
        tree = self.tree_for("one", {"a.txt": "ONE\n"})
        self.put(self.staging, "b.txt", "by hand\n")
        with self.assertRaisesRegex(project_folder.Refused, "changed outside the driver"):
            project_folder.delivery_snapshot(self.state, self.staging, tree, self.start, "one")
        self.assertEqual(self.read(self.staging, "b.txt"), "by hand\n")
        self.assertEqual(self.head(), self.start)

    @person_only
    def test_lock_held_refuses_after_waiting(self):
        """With the lock held elsewhere, a delivery refuses once its wait is over and writes nothing."""
        tree = self.tree_for("one", {"a.txt": "ONE\n"})
        outcome = []

        def attempt():
            """Try a delivery while the lock is held and record how it ended."""
            try:
                project_folder.delivery_snapshot(self.state, self.staging, tree, self.start, "one", wait=0.2)
                outcome.append("delivered")
            except project_folder.Refused as error:
                outcome.append(str(error))
        with project_folder.locked(self.state, 1):
            worker = threading.Thread(target=attempt, daemon=True)
            worker.start()
            worker.join(10)
            self.assertFalse(worker.is_alive(), "the delivery waited past its bound")
        self.assertRegex(outcome[0], "holds the chain lock")
        self.assertEqual(self.head(), self.start)

    @person_only
    def test_second_writer_waits_for_the_lock(self):
        """A writer that finds the lock held waits, then delivers once it is free."""
        tree = self.tree_for("one", {"a.txt": "ONE\n"})
        results = []
        with project_folder.locked(self.state, 1):
            worker = threading.Thread(target=lambda: results.append(
                project_folder.delivery_snapshot(self.state, self.staging, tree, self.start, "one", wait=10)))
            worker.start()
            worker.join(0.3)
            self.assertTrue(worker.is_alive(), "the writer did not wait")
        worker.join(10)
        self.assertEqual(results[0]["n"], 2)
        self.verify()

    @person_only
    def test_two_writers_racing_leave_a_valid_chain(self):
        """Two writers on the same tip: one delivers, the other is refused as moved, and the chain verifies."""
        trees = [self.tree_for(name, {file: name}) for name, file in (("one", "a.txt"), ("two", "b.txt"))]
        outcomes, gate = [], threading.Barrier(2)

        def writer(tree, name):
            """Deliver one tree and record how it ended."""
            gate.wait()
            try:
                outcomes.append(project_folder.delivery_snapshot(self.state, self.staging, tree, self.start, name,
                                                                 wait=10)["n"])
            except project_folder.Refused as error:
                outcomes.append(str(error))
        threads = [threading.Thread(target=writer, args=pair) for pair in zip(trees, ("one", "two"))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(sum(isinstance(item, int) for item in outcomes), 1, outcomes)
        self.assertEqual(len(folder_backend.chain(self.state)), 2)
        self.verify()

    @person_only
    def test_crash_after_snapshot_found_on_next_call(self):
        """A cut between the snapshot and the move into staging is finished by the next delivery."""
        tree = self.tree_for("one", {"a.txt": "ONE\n"})
        with mock.patch.object(project_folder, "swap", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                project_folder.delivery_snapshot(self.state, self.staging, tree, self.start, "one")
        cut = self.head()
        self.assertNotEqual(cut, self.start)
        shown = project_folder.outside(self.state, self.staging, self.start)
        self.assertEqual((shown["modified"], shown["ahead"]), ([], 1), "outside shows a chain ahead of staging")
        shown = project_folder.outside(self.state, self.staging, cut)
        self.assertEqual(shown["modified"], ["a.txt"])
        self.verify()
        tree_two = self.tree_for("two", {"b.txt": "TWO\n"}, tip=cut)
        done = project_folder.delivery_snapshot(self.state, self.staging, tree_two, cut, "two")
        self.assertEqual((done["recovered"], done["n"]), (True, 3))
        self.assertEqual((self.read(self.staging, "a.txt"), self.read(self.staging, "b.txt")), ("ONE\n", "TWO\n"))
        self.verify()

    @person_only
    def test_crash_with_staging_set_aside_found_on_next_call(self):
        """A cut after the old staging was set aside and before the new one is in place is rebuilt from the tip."""
        done = self.deliver("one", {"a.txt": "ONE\n"})
        os.replace(self.staging, self.staging + project_folder.SPARE)
        shown = project_folder.outside(self.state, self.staging, done["hash"])
        self.assertEqual(shown["removed"], ["a.txt", "b.txt", "sub/c.txt"])
        tree = self.tree_for("two", {"b.txt": "TWO\n"}, tip=done["hash"])
        again = project_folder.delivery_snapshot(self.state, self.staging, tree, done["hash"], "two")
        self.assertEqual((again["recovered"], again["n"]), (True, 3))
        self.assertFalse(os.path.exists(self.staging + project_folder.SPARE))
        self.verify()

    @person_only
    def test_move_failure_refused(self):
        """A tree that cannot be moved into staging is refused, naming that a new call recovers."""
        tree = self.tree_for("one", {"a.txt": "ONE\n"})
        real = os.replace

        def replace(source, target):
            """Fail only the move of the finished tree into staging."""
            if source == tree:
                raise OSError(18, "Invalid cross-device link")
            real(source, target)
        with mock.patch.object(project_folder.os, "replace", side_effect=replace):
            with self.assertRaisesRegex(project_folder.Refused, "call again to recover"):
                project_folder.delivery_snapshot(self.state, self.staging, tree, self.start, "one")
        tree_two = self.tree_for("two", {"b.txt": "TWO\n"}, tip=self.head())
        done = project_folder.delivery_snapshot(self.state, self.staging, tree_two, self.head(), "two")
        self.assertEqual((done["recovered"], done["n"]), (True, 3))
        self.verify()

    @person_only
    def test_crash_during_tree_build_changes_nothing(self):
        """A tree built and abandoned before the snapshot leaves the chain and staging as they were."""
        self.tree_for("one", {"a.txt": "ONE\n"})
        self.assertEqual(self.head(), self.start)
        self.assertEqual(project_folder.outside(self.state, self.staging, self.start)["ahead"], 0)

    @person_only
    def test_shortened_chain_fails_against_the_anchor(self):
        """A chain with its newest entry dropped, or one entry swapped, fails verify against the kept anchor."""
        self.deliver("one", {"a.txt": "ONE\n"})
        kept = self.head()
        self.anchor = kept
        log = os.path.join(self.state, "log.jsonl")
        with open(log, "rb") as source:
            lines = source.read().split(b"\n")[:-1]
        with open(log, "wb") as out:
            out.write(lines[0] + b"\n")
        code, _, err = run_script("folder_backend.py", "--state", self.state, "verify", "--anchor", kept)
        self.assertEqual(code, 2)
        self.assertIn("does not reach the anchor", err)

    @person_only
    def test_swapped_entry_fails_verify(self):
        """An entry swapped for another breaks the chain."""
        self.deliver("one", {"a.txt": "ONE\n"})
        self.deliver("two", {"b.txt": "TWO\n"}, tip=self.head())
        log = os.path.join(self.state, "log.jsonl")
        with open(log, "rb") as source:
            lines = source.read().split(b"\n")[:-1]
        with open(log, "wb") as out:
            out.write(b"\n".join([lines[0], lines[2], lines[1]]) + b"\n")
        code, _, err = run_script("folder_backend.py", "--state", self.state, "verify", "--anchor", self.anchor)
        self.assertEqual(code, 2)
        self.assertIn("log was altered", err)


if __name__ == "__main__":
    unittest.main()
