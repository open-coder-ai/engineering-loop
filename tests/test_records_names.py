"""The names and paths the records are found by: links, folders that can't be listed, letter case, forms of a letter, a
path through a link and a worktree's own folder; and what a look says when its note of the copy is wrong."""
import os
import subprocess
import sys
import unicodedata
import unittest
from unittest import mock

from helpers import SCRIPTS, SYMLINKS, write
from test_records_history import Own
from test_records_steps import Steps
from test_records_witness import LOCK, SPEC, TOP, witness

import records_looked as looked
import records_witness_files as files
import records_witness_store as stores

OTHER = "{\"tasks\": \"other\"}\n"


class Links(Own):
    """Folders of the records that a look would not see into."""

    @SYMLINKS
    def test_a_linked_folder_stops_the_look(self):
        aside = os.path.join(self.home, "aside")
        write(aside, "tests-lock.json", OTHER)
        for name in ("release-1", "single/other"):
            with self.subTest(name=name):
                os.symlink(aside, self.path(name))
                self.stopped(name, "is a link", "takes the link away")
                os.remove(self.path(name))
                self.assertEqual("", self.held())
        os.symlink(aside, self.path(f"{TOP}/pictures"))  # no step looks for a feature there: it is the person's own
        self.assertEqual("", self.held())
        self.assertFalse(looked.there(self.path(f"{TOP}/pictures/tests-lock.json")))

    @SYMLINKS
    def test_a_linked_run_folder_stops_the_look_and_a_link_deeper_in_it_does_not(self):
        aside = os.path.join(self.home, "aside")
        write(aside, "run-log.jsonl", "{}\n")
        os.symlink(aside, self.path(f"{TOP}/.run/cache"))
        self.assertEqual("", self.held())
        os.rename(self.path(f"{TOP}/.run"), os.path.join(self.home, "run"))
        os.symlink(aside, self.path(f"{TOP}/.run"))
        self.stopped(".run", "is a link", "put back")

    def test_a_folder_that_cannot_be_listed_stops_the_look(self):
        folder, real = self.path("single/other"), os.scandir
        write(folder, "tests-lock.json", OTHER)

        def scan(path=".", *more):
            """Refuse to list the one folder."""
            if os.path.abspath(os.fspath(path)) == folder:
                raise PermissionError(13, "no", folder)
            return real(path, *more)
        with mock.patch("os.scandir", scan):
            self.stopped("single/other", "can't be listed")


class Spelled(Own):
    """Names in other letters."""

    def test_a_program_s_name_in_other_case_is_the_program_s(self):
        for name in ("Tests-Lock.json", "Approval.JSON", "Status.json", ".run/Run-Log.jsonl", ".RUN/run-log.jsonl",
                     "te\u017fts-lock.json"):
            with self.subTest(name=name):
                self.assertEqual("program", files.kind(f"p/single/x/{name}"))
        self.assertEqual("fixed", files.kind("p/single/x/Claim"))
        self.assertEqual("written", files.kind("p/single/x/Notes.MD"))
        self.assertEqual("", files.kind(".RUN/x/notes.md"))

    def test_a_lock_in_other_case_is_put_away(self):
        write(self.project, "single/x/Tests-Lock.json", OTHER)
        self.back("Tests-Lock.json (not written by the loop)")
        self.assertFalse(os.path.lexists(self.path("single/x/Tests-Lock.json")))

    def test_a_lock_renamed_to_other_case_gets_its_name_back(self):
        os.rename(self.path(LOCK), self.path(f"{TOP}/Tests-Lock.json"))
        self.held()
        self.assertEqual("", self.held())
        self.assertIn("tests-lock.json", os.listdir(self.path(TOP)))
        self.assertEqual("{\"tasks\": 1}\n", self.text(LOCK))

    def test_a_first_look_believes_no_lock_in_other_case(self):
        os.remove(self.path(LOCK))
        os.remove(self.path(f"{TOP}/.run/run-log.jsonl"))
        write(self.project, f"{TOP}/Tests-Lock.json", OTHER)
        os.rename(os.path.join(self.home, "witness"), os.path.join(self.home, "away"))
        self.stopped("Tests-Lock.json", "holds no copy")

    def test_a_text_renamed_to_other_case_keeps_its_new_name_where_case_does_not_count(self):
        new = f"{TOP}/Spec.md"
        os.rename(self.path(SPEC), self.path(new))
        write(self.project, new, "# Spec, newest\n")
        real, old = os.path.lexists, self.path(SPEC)
        with mock.patch("os.path.lexists", lambda path: real(self.path(new) if path == old else path)):
            self.assertEqual("", self.held())
            self.assertEqual("", self.held())
        self.assertEqual("# Spec, newest\n", self.text(new))
        self.assertIn("Spec.md", os.listdir(self.path(TOP)))
        self.assertNotIn("spec.md", os.listdir(self.path(TOP)))

    @unittest.skipIf(sys.platform in ("darwin", "win32"), "the two names are one file there")
    def test_a_text_beside_one_in_other_case_is_another_file(self):
        write(self.project, f"{TOP}/Spec.md", "# Another\n")
        os.remove(self.path(SPEC))
        self.back("spec.md (gone)")
        self.assertEqual("# Another\n", self.text(f"{TOP}/Spec.md"))

    @unittest.skipIf(sys.platform in ("darwin", "win32"), "the two forms are one file there")
    def test_a_commit_that_spells_a_letter_in_the_other_form_takes_the_text_away(self):
        """Git on a Mac commits the composed form of a name whose decomposed form the disk may list."""
        composed, apart = (unicodedata.normalize(form, f"{TOP}/pr\u00fcfung.md") for form in ("NFC", "NFD"))
        write(self.project, composed, "words\n")
        self.noted("composed")
        os.rename(self.path(composed), self.path(apart))
        self.seen()
        self.notes("rm", "-q", "--cached", "--", self.rel(composed))
        self.notes("commit", "-q", "-m", "away")
        os.remove(self.path(apart))
        self.assertEqual("", self.held())
        self.assertFalse(os.path.lexists(self.path(apart)))


class Paths(Steps):
    """The records by another path."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.lock()[0], 0)

    def weaker(self, top):
        """Lay another lock and the test it would let pass."""
        write(top, "tests-lock.json", "{\"changes\": [], \"tasks\": {}}\n")

    @SYMLINKS
    def test_a_path_through_a_link_is_looked_at(self):
        link = os.path.join(self.repo, "notes")
        os.symlink(self.specs, link)
        self.weaker(self.top)
        there = os.path.join(link, os.path.relpath(self.top, self.specs))
        self.assertIn("tests-lock.json (changed)", self.loop("check_tests_locked.py", "verify-lock", there)[1])
        write(self.repo, "tests/test_two.py", "import unittest\n")
        code, out = self.loop("check_tests_locked.py", "lock", there, "--task", "T02", "--also", "tests/test_two.py",
                              "--pin", "tests/test_two.py")
        self.assertEqual(code, 0, out)
        self.assertNotIn("put back", self.loop("check_tests_locked.py", "verify-lock", self.top)[1])
        self.assertEqual({"T01", "T02"}, set(self.held()["tasks"]))

    def test_a_worktree_s_own_folder_is_not_the_records(self):
        tree = self.repo + "-tree"
        self.git("worktree", "add", "-q", "-b", "loop/top", tree)
        self.addCleanup(self.git, "worktree", "remove", "--force", tree)
        top = os.path.join(tree, ".engineering-loop", os.path.relpath(self.top, self.specs))
        self.weaker(top)
        code, out = self.loop("check_tests_locked.py", "verify-lock", top)
        self.assertEqual(code, 2, out)
        self.assertIn(self.specs, out)
        self.assertNotIn("Traceback", out)


class Noted(Own):
    """The records' own note of the copy's last commit."""

    def wrong(self):
        write(self.specs, f".git/{stores.HINT}", "1" * 40 + "\n")

    def test_a_wrong_note_beside_true_records_stops_nothing(self):
        self.wrong()
        write(self.project, SPEC, "# Spec, second draft\n")
        self.assertEqual("", self.held())
        self.assertEqual("# Spec, second draft\n", self.text(SPEC))
        write(self.project, LOCK, OTHER)
        self.back("tests-lock.json (changed)")

    def test_a_wrong_note_beside_another_lock_names_the_note(self):
        self.wrong()
        write(self.project, LOCK, OTHER)
        said = self.stopped("older state", "Nothing was changed")
        note = os.path.join(self.specs, ".git", stores.HINT)
        self.assertIn(f"deletes {note}", said)
        self.assertEqual(OTHER, self.text(LOCK))
        os.remove(note)
        self.back("tests-lock.json (changed)")


class Unsaid(Own):
    """Words that wait for somebody who hears them."""

    def look(self, end):
        """Look in a process of its own, which then ends as `end` says; return what it printed."""
        code = ("import os, sys\nsys.path.insert(0, sys.argv[1])\nimport records_witness as w\n"
                "said = w.held(sys.argv[2], sys.argv[3])\n" + end)
        return subprocess.run([sys.executable, "-c", code, SCRIPTS, self.home, self.specs], capture_output=True,
                              text=True, check=False).stdout

    def test_words_are_kept_until_the_process_that_says_them_has_ended(self):
        write(self.project, LOCK, OTHER)
        witness.held(self.home, self.specs, later=True)
        self.assertEqual("", self.look("os._exit(1)\n"))  # it was stopped before it could print them
        self.assertIn("tests-lock.json (changed)", self.look("print(said)\n"))
        self.assertEqual("\n", self.look("print(said)\n"))

    def test_words_that_came_while_others_were_said_wait_on(self):
        write(self.project, LOCK, OTHER)
        witness.held(self.home, self.specs, later=True)
        said = self.look("print(said)\nfolder = w.place_of(sys.argv[2], sys.argv[3]).store.folder\n"
                         "file = os.path.join(folder, 'unsaid')\nopen(file, 'a', encoding='utf-8').write('more\\n')\n")
        self.assertIn("tests-lock.json (changed)", said)
        self.assertEqual("more\n", self.look("print(said)\n"))


del Own, Steps
if __name__ == "__main__":
    unittest.main()
