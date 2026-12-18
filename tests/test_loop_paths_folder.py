"""loop_paths.py folder mode: set --folder, the best-effort notice, and folder-check's refusal of a missing or wrong anchor."""
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, person_only, run_script

HASH = re.compile(r"^[0-9a-f]{64}$")


class Folder(unittest.TestCase):
    """A plain project folder, a loop home and a state folder in temporary folders."""

    def setUp(self):
        """Make a folder with two files and a separate loop home."""
        self.tmp = tempfile.mkdtemp(prefix="el-fmode-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = os.path.realpath(os.path.join(self.tmp, "work"))
        self.home = os.path.join(self.tmp, "home")
        self.state = os.path.join(self.tmp, "state")
        self.specs_folder = os.path.join(self.tmp, "loop-specs")
        os.makedirs(self.specs_folder)
        os.makedirs(self.folder)
        for name, text in (("a.txt", "one\n"), ("b.txt", "two\n")):
            with open(os.path.join(self.folder, name), "w", encoding="utf-8") as out:
                out.write(text)
        self.env = {"ENGINEERING_LOOP_HOME": self.home}

    def paths(self, *args):
        """Run loop_paths.py with the temporary loop home."""
        return run_script("loop_paths.py", *args, env=self.env)

    def backend(self, *args):
        """Run folder_backend.py on the state folder."""
        return run_script("folder_backend.py", "--state", self.state, *args)

    def chosen(self):
        """Choose folder mode on the folder with an explicit state folder."""
        code, out, err = self.paths("set", "--folder", self.folder, "--state", self.state,
                                    "--specs-folder", self.specs_folder)
        self.assertEqual((code, err), (0, ""), out)
        return out

    def snapped(self):
        """Choose folder mode, take a snapshot, and return the head hash."""
        self.chosen()
        code, out, err = self.backend("snapshot", self.folder)
        self.assertEqual((code, err), (0, ""), out)
        code, out, err = self.backend("head")
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(out.strip(), HASH)
        return out.strip()

    def refused(self, *args, words):
        """Assert a loop_paths.py call exits 2 with one stderr line holding words and no traceback."""
        code, out, err = self.paths(*args)
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertNotIn("Traceback", err)
        for word in words:
            self.assertIn(word, err)


class Switch(Folder):
    """set --folder is the explicit choice and prints what folder mode does not promise."""

    def test_set_folder_records_the_folder_and_state(self):
        self.chosen()
        with open(os.path.join(self.home, "folder-mode.json"), encoding="utf-8") as source:
            saved = json.load(source)
        self.assertEqual(saved, {self.folder: {"state": os.path.realpath(self.state),
                                 "specs": os.path.realpath(self.specs_folder)}})

    def test_notice_names_what_folder_mode_does_not_promise(self):
        out = self.chosen()
        for words in ("best-effort", "does NOT refuse a change to your files when it is written", "loop's own state files", "needs git", "stage end", "keep the anchor",
                      "head", "folder-check"):
            self.assertIn(words.lower(), out.lower())

    def test_default_state_folder_is_outside_the_folder(self):
        code, _, err = self.paths("set", "--folder", self.folder, "--specs-folder", self.specs_folder)
        self.assertEqual((code, err), (0, ""))
        with open(os.path.join(self.home, "folder-mode.json"), encoding="utf-8") as source:
            state = json.load(source)[self.folder]["state"]
        self.assertTrue(state.startswith(os.path.realpath(self.home) + os.sep), state)
        self.assertFalse(os.path.exists(os.path.join(self.folder, ".engineering-loop")))

    def test_state_inside_the_folder_is_refused(self):
        self.refused("set", "--folder", self.folder, "--state", os.path.join(self.folder, "state"),
                     words=("cannot check", "must not contain"))

    def test_folder_that_is_not_a_folder_is_refused(self):
        self.refused("set", "--folder", os.path.join(self.tmp, "nope"), words=("cannot check", "not a folder"))

    def test_specs_folder_is_recorded_beside_the_state_folder(self):
        specs = os.path.join(self.folder, "specs")
        os.makedirs(specs)
        code, _, err = self.paths("set", "--folder", self.folder, "--specs-folder", specs)
        self.assertEqual((code, err), (0, ""))
        with open(os.path.join(self.home, "folder-mode.json"), encoding="utf-8") as source:
            self.assertEqual(json.load(source)[self.folder]["specs"], os.path.realpath(specs))

    def test_no_specs_folder_on_a_fresh_folder_is_refused_and_records_nothing(self):
        code, out, err = self.paths("set", "--folder", self.folder, "--state", self.state)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("folder mode needs --specs-folder <folder>", err)
        self.assertFalse(os.path.exists(self.home))
        self.assertFalse(os.path.exists(self.state))

    def test_set_again_without_specs_folder_exits_0_and_keeps_the_recorded_one(self):
        self.chosen()
        code, out, err = self.paths("set", "--folder", self.folder, "--state", self.state)
        self.assertEqual((code, err), (0, ""), out)
        with open(os.path.join(self.home, "folder-mode.json"), encoding="utf-8") as source:
            self.assertEqual(json.load(source)[self.folder]["specs"], os.path.realpath(self.specs_folder))

    def test_specs_folder_that_is_not_a_folder_is_refused(self):
        self.refused("set", "--folder", self.folder, "--specs-folder", os.path.join(self.tmp, "nope"),
                     words=("cannot check", "not a folder"))

    def test_specs_folder_without_folder_is_refused(self):
        code, _, err = self.paths("set", "--specs-folder", self.folder)
        self.assertEqual(code, 2, err)
        self.assertIn("--specs-folder goes with --folder", err)

    def test_specs_and_folder_together_are_refused(self):
        self.refused("set", "--folder", self.folder, "--specs", self.tmp, words=("not both",))

    def test_set_with_neither_is_refused_in_one_line(self):
        self.refused("set", words=("--specs", "--folder"))

    def test_state_without_folder_is_refused(self):
        self.refused("set", "--specs", self.tmp, "--state", self.state, words=("--state goes with --folder",))

    def test_git_mode_set_is_unchanged_by_the_new_options(self):
        """Without --folder, set still wants a git specs repo and writes only repos.json."""
        self.refused("set", "--repo", self.folder, "--specs", self.tmp, words=("not inside a git repository",))
        self.assertFalse(os.path.exists(os.path.join(self.home, "folder-mode.json")))


class Anchor(Folder):
    """folder-check: clean passes; a missing anchor, a wrong anchor or a tampered store is a one-line refusal."""

    @person_only
    def test_clean_store_with_the_right_anchor_passes(self):
        anchor = self.snapped()
        code, out, err = self.paths("folder-check", "--folder", self.folder, "--anchor", anchor)
        self.assertEqual((code, err), (0, ""), out)

    @person_only
    def test_missing_anchor_is_cannot_check(self):
        self.snapped()
        self.refused("folder-check", "--folder", self.folder, words=("cannot check", "no anchor"))

    @person_only
    def test_wrong_anchor_is_cannot_check(self):
        self.snapped()
        self.refused("folder-check", "--folder", self.folder, "--anchor", "0" * 64,
                     words=("cannot check", "anchor"))

    @person_only
    def test_malformed_anchor_is_cannot_check(self):
        self.snapped()
        self.refused("folder-check", "--folder", self.folder, "--anchor", "xyz", words=("cannot check", "anchor"))

    @person_only
    def test_tampered_stored_copy_is_cannot_check(self):
        anchor = self.snapped()
        blobs = os.path.join(self.state, "blobs")
        with open(os.path.join(blobs, min(os.listdir(blobs))), "wb") as out:
            out.write(b"edited\n")
        self.refused("folder-check", "--folder", self.folder, "--anchor", anchor, words=("cannot check", "altered"))

    @person_only
    def test_log_rewritten_without_the_kept_anchor_is_cannot_check(self):
        anchor = self.snapped()
        self.backend("snapshot", self.folder, "--label", "later")
        with open(os.path.join(self.state, "log.jsonl"), "rb") as source:
            first = source.read().split(b"\n")[0]
        with open(os.path.join(self.state, "log.jsonl"), "wb") as out:
            out.write(first.replace(b'"label":""', b'"label":"x"') + b"\n")
        self.assertRegex(anchor, HASH)
        self.refused("folder-check", "--folder", self.folder, "--anchor", anchor, words=("cannot check",))

    def test_folder_mode_not_set_is_cannot_check(self):
        self.refused("folder-check", "--folder", self.folder, "--anchor", "0" * 64,
                     words=("cannot check", "folder mode is not set"))

    def test_no_snapshot_yet_is_cannot_check(self):
        self.chosen()
        self.refused("folder-check", "--folder", self.folder, "--anchor", "0" * 64, words=("cannot check",))

    def test_unreadable_record_is_cannot_check(self):
        self.chosen()
        with open(os.path.join(self.home, "folder-mode.json"), "w", encoding="utf-8") as out:
            out.write("[1]")
        self.refused("folder-check", "--folder", self.folder, "--anchor", "0" * 64, words=("cannot check",))


class Ordinary(Folder):
    """A control that refuses correct work has failed: 200 ordinary folders, each with the right anchor, pass."""

    @person_only
    def test_two_hundred_ordinary_folders_pass(self):
        sys.path.insert(0, SCRIPTS)
        self.addCleanup(sys.path.remove, SCRIPTS)
        import folder_backend
        import loop_paths
        patched = mock.patch.dict(os.environ, self.env)
        patched.start()
        self.addCleanup(patched.stop)
        refusals = 0
        for number in range(200):
            work = os.path.join(self.tmp, f"w{number}")
            os.makedirs(os.path.join(work, "sub"))
            with open(os.path.join(work, "sub", "f.txt"), "w", encoding="utf-8") as out:
                out.write(f"file {number}\n" * (number % 7 + 1))
            state = os.path.join(self.tmp, f"s{number}")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                specs = os.path.join(self.tmp, f"p{number}")
                os.makedirs(specs)
                self.assertEqual(loop_paths.main(["set", "--folder", work, "--state", state,
                                                  "--specs-folder", specs]), 0)
                self.assertEqual(folder_backend.main(["--state", state, "snapshot", work]), 0)
                self.assertEqual(folder_backend.main(["--state", state, "head"]), 0)
                head = out.getvalue().strip().splitlines()[-1]
                refusals += loop_paths.main(["folder-check", "--folder", work, "--anchor", head]) != 0
        self.assertEqual(refusals, 0)


class Usage(unittest.TestCase):
    """The new code adds no import to the module's top level."""

    def test_folder_backend_is_imported_only_when_folder_mode_runs(self):
        with open(os.path.join(SCRIPTS, "loop_paths.py"), encoding="utf-8") as source:
            top = [line for line in source.read().splitlines() if line.startswith(("import ", "from "))]
        self.assertNotIn("import folder_backend", top)


if __name__ == "__main__":
    unittest.main()
