"""The copy of a project's records that the loop's home keeps: what the program wrote is put back when it was changed,
what a person or an agent wrote only when it is gone, and the records' history only goes forward."""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import records_known
from helpers import SCRIPTS, SYMLINKS, RepoCase, rmtree, write

sys.path.insert(0, SCRIPTS)
import records_witness as witness  # noqa: E402
import records_witness_store as stores  # noqa: E402

TOP = "single/top"
LOCK, LOG, SPEC = f"{TOP}/tests-lock.json", f"{TOP}/.run/run-log.jsonl", f"{TOP}/spec.md"
BAR = 0.3  # seconds a step may cost on 2,000 record files


class Witnessed(RepoCase):
    """A project with its records inside, and a folder that stands for the loop's home and is given to each call."""

    def setUp(self):
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = os.path.realpath(home.name)
        self.specs, self.project = records_known.make(self)
        records_known.known(self.home, self.repo, os.path.basename(self.repo))
        write(self.project, SPEC, "# Spec\n")
        self.noted("a spec")
        self.assertEqual("", witness.seen(self.home, self.specs, "start"))
        self.put(LOCK, "{\"tasks\": 1}\n")
        self.put(LOG, "{\"kind\": \"start\"}\n")

    def path(self, name):
        return os.path.join(self.project, *name.split("/"))

    def held(self):
        return witness.held(self.home, self.specs)

    def seen(self):
        return witness.seen(self.home, self.specs, "a step")

    def put(self, name, text, **more):
        """Write a record as the program does."""
        return witness.write(self.home, self.path(name), text, "a step", **more)

    def add(self, line):
        """Add a line to the run log as the program does."""
        return witness.append(self.home, self.path(LOG), line, "the log")

    def text(self, name):
        with open(self.path(name), "rb") as handle:
            return handle.read().decode("utf-8")

    def noted(self, word):
        """Commit the records in their own repository, as a lead does."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", word, repo=self.specs)
        return self.git("rev-parse", "HEAD", repo=self.specs)

    def store(self):
        return witness.place_of(self.home, self.specs).store

    def back(self, *names):
        """Look, and assert which files the words name, and that a second look has nothing to say."""
        said = self.held()
        for name in names:
            self.assertIn(name, said)
        self.assertEqual("", self.held())
        return said


class Records(Witnessed):
    """The kinds of files."""

    def test_nothing_is_said_of_records_that_are_as_the_loop_left_them(self):
        self.assertEqual("", self.held())
        self.assertEqual("", witness.held(self.home, self.path(TOP)))

    def test_a_changed_and_a_missing_program_file_are_put_back(self):
        write(self.project, LOCK, "{\"tasks\": 2}\n")
        os.remove(self.path(LOG))
        self.assertIn("were put back", self.back("tests-lock.json (changed)", "run-log.jsonl (gone)"))
        self.assertEqual("{\"tasks\": 1}\n", self.text(LOCK))
        self.assertEqual("{\"kind\": \"start\"}\n", self.text(LOG))

    def test_an_approval_the_loop_did_not_write_is_taken_away_and_kept_aside(self):
        write(self.project, f"{TOP}/approval.json", "{\"by\": \"nobody\"}\n")
        said = self.back("approval.json (not written by the loop)")
        self.assertFalse(os.path.lexists(self.path(f"{TOP}/approval.json")))
        self.assertIn("nobody", self.found(said, f"{TOP}/approval.json"))

    def found(self, said, name):
        """Return the text of a file in the folder the words name."""
        folder = re.search(r"What lay there is kept as files in (.+)\.$", said).group(1)
        with open(os.path.join(folder, os.path.basename(self.project), *name.split("/")), encoding="utf-8") as handle:
            return handle.read()

    def test_the_words_say_where_the_found_version_lies_and_only_when_there_is_one(self):
        os.remove(self.path(LOG))
        self.assertNotIn("is kept", self.back("run-log.jsonl (gone)"))
        said = []
        for text in ("found\n", "found again\n"):  # within one second: each keeps a folder of its own
            write(self.project, LOCK, text)
            said.append(self.back("tests-lock.json (changed)"))
        self.assertEqual(["found\n", "found again\n"], [self.found(one, LOCK) for one in said])

    def test_words_nobody_could_hear_wait_for_the_next_look(self):
        write(self.project, LOCK, "found\n")
        first = witness.held(self.home, self.specs, later=True)
        os.remove(self.path(LOG))
        self.assertEqual([first], self.held().splitlines()[:1])
        self.assertEqual("", self.held())

    def test_a_home_that_was_never_made_knows_no_records(self):
        nowhere = os.path.join(self.home, "nowhere")
        self.assertEqual("", witness.held(nowhere, self.specs))
        self.assertFalse(os.path.exists(nowhere))

    def test_line_ends_and_an_added_line_of_the_log_are_no_records(self):
        for text in ("{\"kind\": \"start\"}\r\n", "{\"kind\": \"start\"}\n{\"kind\": \"end\"}\n", ""):
            with self.subTest(text=text):
                with open(self.path(LOG), "wb") as handle:
                    handle.write(text.encode())
                self.back("run-log.jsonl (changed)")
                self.assertEqual("{\"kind\": \"start\"}\n", self.text(LOG))

    def test_a_spec_may_change_and_comes_back_only_when_it_is_gone(self):
        write(self.project, SPEC, "# Spec, second draft\n")
        self.assertEqual("", self.held())
        self.assertEqual("", self.seen())
        os.remove(self.path(SPEC))
        self.back("spec.md (gone)")
        self.assertEqual("# Spec, second draft\n", self.text(SPEC))

    def test_a_file_whose_removal_was_committed_stays_away(self):
        self.git("rm", "-q", os.path.relpath(self.path(SPEC), self.specs), repo=self.specs)
        self.git("commit", "-q", "-m", "no spec", repo=self.specs)
        self.assertEqual("", self.back())
        self.assertFalse(os.path.lexists(self.path(SPEC)))

    def test_a_committed_removal_of_a_lock_does_not_count(self):
        self.noted("the lock")
        self.assertEqual("", self.held())
        self.git("rm", "-q", os.path.relpath(self.path(LOCK), self.specs), repo=self.specs)
        self.git("commit", "-q", "-m", "no lock", repo=self.specs)
        self.back("tests-lock.json (gone)")
        self.assertEqual("{\"tasks\": 1}\n", self.text(LOCK))

    def test_a_look_after_a_step_does_not_take_a_changed_program_file(self):
        write(self.project, LOCK, "{\"tasks\": 2}\n")
        self.assertIn("tests-lock.json (changed)", self.seen())
        self.assertEqual("{\"tasks\": 1}\n", self.text(LOCK))

    def test_working_files_of_a_run_are_left_alone(self):
        write(self.project, f"{TOP}/.run/reply.md", "words\n")
        write(self.project, f"{TOP}/.run/verify/copy/approval.json", "{}\n")
        self.assertEqual("", self.seen())
        os.remove(self.path(f"{TOP}/.run/reply.md"))
        self.assertEqual("", self.held())
        self.assertTrue(os.path.isfile(self.path(f"{TOP}/.run/verify/copy/approval.json")))

    def test_working_files_come_back_only_with_a_run_folder_that_is_gone(self):
        for name in ("review.json", "handoff/T01/findings.md", "log.lock"):
            write(self.project, f"{TOP}/.run/{name}", name + "\n")
        self.assertEqual("", self.seen())
        os.rename(self.path(f"{TOP}/.run/review.json"), self.path(f"{TOP}/.run/review.prev.json"))
        self.assertEqual("", self.held() + self.seen())  # the run moved it
        rmtree(self.path(f"{TOP}/.run"))
        self.back(".run/run-log.jsonl (gone)", ".run/review.prev.json (gone)")
        self.assertEqual("handoff/T01/findings.md\n", self.text(f"{TOP}/.run/handoff/T01/findings.md"))
        self.assertEqual({"handoff", "review.prev.json", "run-log.jsonl"}, set(os.listdir(self.path(f"{TOP}/.run"))))

    def test_a_small_runs_working_files_and_a_checkouts_are_not_kept(self):
        write(self.project, "single/small/.run/points.md", "P1\n")
        write(self.project, f"{TOP}/.run/copy/.git/HEAD", "ref: refs/heads/main\n")
        write(self.project, f"{TOP}/.run/copy/a.md", "x\n")
        self.seen()
        for name in ("single/small/.run", f"{TOP}/.run/copy"):
            rmtree(self.path(name))
        self.assertEqual("", self.held())

    def test_names_with_quotes_and_letters_of_other_scripts(self):
        name = f"{TOP}/notes \u00fc \u4e2d.md" if os.name == "nt" else f"{TOP}/notes \"\u00fc\" \u4e2d \\.md"
        write(self.project, name, "words\n")
        self.seen()
        os.remove(self.path(name))
        self.back("(gone)")
        self.assertEqual("words\n", self.text(name))

    def test_attributes_in_the_records_change_no_byte(self):
        write(self.specs, ".gitattributes", "* text eol=crlf ident filter=other working-tree-encoding=UTF-16\n")
        self.put(LOCK, "{\"id\": \"$Id$\"}\n")
        os.remove(self.path(LOCK))
        self.back("tests-lock.json (gone)")
        self.assertEqual("{\"id\": \"$Id$\"}\n", self.text(LOCK))

    @SYMLINKS
    def test_a_link_is_no_record_and_nothing_is_written_through_one(self):
        other = os.path.join(self.home, "other")
        write(other, "lock", "{\"tasks\": 1}\n")
        os.remove(self.path(LOCK))
        os.symlink(os.path.join(other, "lock"), self.path(LOCK))
        self.assertNotIn("is kept", self.back("tests-lock.json (not a plain file)"))
        self.assertFalse(os.path.islink(self.path(LOCK)))
        rmtree(self.path(TOP))
        os.symlink(other, self.path(TOP))
        with self.assertRaisesRegex(witness.Unvouched, "is a link"):
            self.held()
        self.assertEqual(["lock"], os.listdir(other))


class Writes(Witnessed):
    """The program's own writes."""

    def cut_off(self):
        """Write a lock and end between the copy and the folder."""
        real = witness.put_file

        def put(top, name, data):
            if name.endswith("tests-lock.json"):
                raise KeyboardInterrupt
            real(top, name, data)
        with mock.patch.object(witness, "put_file", put), self.assertRaises(KeyboardInterrupt):
            self.put(LOCK, "{\"tasks\": 3}\n")
        self.assertEqual("{\"tasks\": 1}\n", self.text(LOCK))

    def test_a_write_cut_off_before_the_folder_is_finished_by_the_next_look(self):
        self.cut_off()
        self.back("tests-lock.json (changed)")
        self.assertEqual("{\"tasks\": 3}\n", self.text(LOCK))

    def test_after_a_write_cut_off_a_changed_record_is_still_put_back(self):
        self.cut_off()
        for name in (LOCK, LOG):
            write(self.project, name, "{\"tasks\": \"swept\"}\n")
        self.back("tests-lock.json (changed)", "run-log.jsonl (changed)")
        self.assertEqual("{\"tasks\": 3}\n", self.text(LOCK))
        self.assertEqual("{\"kind\": \"start\"}\n", self.text(LOG))

    def test_a_record_changed_since_the_step_read_it_is_not_built_upon(self):
        write(self.project, LOCK, "{\"tasks\": 2}\n")
        with self.assertRaisesRegex(witness.Unvouched, "tests-lock.json was changed"):
            self.put(LOCK, "{\"tasks\": [2, 3]}\n")
        self.assertEqual("{\"tasks\": 1}\n", self.text(LOCK))

    def test_the_second_of_two_steps_that_read_the_same_record_is_refused(self):
        was = self.text(LOCK)
        self.put(LOCK, "{\"tasks\": \"first\"}\n", was=was)
        with self.assertRaisesRegex(witness.Unvouched, "another step"):
            self.put(LOCK, "{\"tasks\": \"second\"}\n", was=was)
        self.assertEqual("{\"tasks\": \"first\"}\n", self.text(LOCK))

    def test_lines_added_by_many_at_once_are_all_there(self):
        threads = [threading.Thread(target=self.add, args=(f"{{\"n\": {number}}}\n",)) for number in range(12)]
        for one in threads:
            one.start()
        for one in threads:
            one.join()
        lines = self.text(LOG).splitlines()
        self.assertEqual(set(range(12)), {json.loads(line).get("n") for line in lines[1:]})
        self.assertEqual(13, len(lines))
        self.assertEqual("", self.held())

    def test_a_line_added_to_a_changed_log_joins_the_true_one(self):
        write(self.project, LOG, "{\"kind\": \"swept\"}\n")
        self.assertIn("run-log.jsonl (changed)", self.add("{\"n\": 1}\n"))
        self.assertEqual("{\"kind\": \"start\"}\n{\"n\": 1}\n", self.text(LOG))

    def test_a_record_the_program_removes_stays_away(self):
        witness.remove(self.home, self.path(LOG), "the end")
        self.assertFalse(os.path.lexists(self.path(LOG)))
        self.assertEqual("", self.held())

    def test_a_folder_the_program_removes_stays_away_with_all_it_held(self):
        witness.remove(self.home, self.path(f"{TOP}/.run"), "the end")
        self.assertFalse(os.path.lexists(self.path(f"{TOP}/.run")))
        self.assertEqual("", self.held())
        self.assertTrue(os.path.isfile(self.path(LOCK)))


    def test_a_folder_the_program_moves_takes_its_records_along(self):
        self.noted("the lock")
        new = os.path.join(self.project, "release-1", "top")
        os.makedirs(os.path.dirname(new))
        witness.rename(self.home, self.path(TOP), new, "move", lambda: os.rename(self.path(TOP), new))
        self.assertEqual("", self.held())
        self.assertFalse(os.path.lexists(self.path(TOP)))
        write(new, "tests-lock.json", "swept")
        self.back("release-1/top/tests-lock.json (changed)")

    def test_a_marker_of_the_layout_is_taken_when_new_and_put_back_when_changed(self):
        write(self.project, ".layout", "specs-layout: 2\n")
        self.assertEqual("", self.seen())
        write(self.project, ".layout", "specs-layout: 1\n")
        self.back(".layout (changed)")
        self.assertEqual("specs-layout: 2\n", self.text(".layout"))


class Outside(Witnessed):
    """Records that lie elsewhere are written as before, and no copy is kept."""

    def test_a_folder_beside_the_project_has_no_copy(self):
        beside = os.path.join(self.home, "tool-specs", "tool", "single", "top")
        os.makedirs(beside)
        path = os.path.join(beside, "tests-lock.json")
        self.assertIsNone(witness.place_of(self.home, beside))
        self.assertEqual("", witness.write(self.home, path, "{}\n", "a step"))
        self.assertEqual("", witness.append(self.home, path, "x\n", "a step"))
        with open(path, encoding="utf-8") as handle:
            self.assertEqual("{}\nx\n", handle.read())
        write(beside, "tests-lock.json", "changed\n")
        self.assertEqual("", witness.held(self.home, beside) + witness.seen(self.home, beside, "a step"))
        with open(path, encoding="utf-8") as handle:
            self.assertEqual("changed\n", handle.read())
        witness.remove(self.home, path, "a step")
        self.assertFalse(os.path.exists(path))


class History(Witnessed):
    """The records' own git."""

    def test_a_new_commit_is_taken_and_an_older_state_is_put_forward_again(self):
        first = self.git("rev-parse", "HEAD", repo=self.specs)
        last = self.noted("the lock")
        self.assertEqual("", self.held())
        self.git("update-ref", "refs/heads/main", first, repo=self.specs)
        self.assertIn("history", self.back())
        self.assertEqual(last, self.git("rev-parse", "HEAD", repo=self.specs))
        self.assertEqual("", self.git("status", "--porcelain", "--untracked-files=no", repo=self.specs))

    def test_a_rewritten_commit_is_undone_and_kept_aside(self):
        last = self.noted("the lock")
        self.held()
        self.git("commit", "-q", "--amend", "-m", "another past", repo=self.specs)
        other = self.git("rev-parse", "HEAD", repo=self.specs)
        said = self.back()
        self.assertIn("their git history", said)
        self.assertEqual(last, self.git("rev-parse", "HEAD", repo=self.specs))
        line = said.split("can be read with: ")[1]  # typed as it is printed
        shown = subprocess.run(shlex.split(line), capture_output=True, text=True, check=True).stdout
        self.assertIn(other, shown)
        self.assertIn("another past", shown)

    def test_another_branch_is_said_and_nothing_is_changed(self):
        self.git("checkout", "-q", "-b", "other", repo=self.specs)
        with self.assertRaisesRegex(witness.Unvouched, "switch main"):
            self.held()
        self.git("checkout", "-q", "main", repo=self.specs)
        self.assertEqual("", self.held())

    def test_a_lost_git_folder_and_a_lost_folder_come_back_with_their_history(self):
        last, ident = self.noted("the lock"), os.path.join(self.specs, ".git", "engineering-loop-id")
        self.seen()
        with open(ident, encoding="ascii") as handle:
            was = handle.read()
        for lost in (os.path.join(self.specs, ".git"), self.specs):
            with self.subTest(lost=os.path.basename(lost)):
                rmtree(lost)
                self.assertIn("history", self.back())
                self.assertEqual(last, self.git("rev-parse", "HEAD", repo=self.specs))
                self.assertEqual("", self.git("status", "--porcelain", "--untracked-files=no", repo=self.specs))
                self.assertEqual("{\"tasks\": 1}\n", self.text(LOCK))
                self.assertEqual("# Spec\n", self.text(SPEC))
                with open(ident, encoding="ascii") as handle:
                    self.assertEqual(was, handle.read())


class Settings(Witnessed):
    """The settings of the records' own git."""

    def test_a_name_and_a_remote_set_there_alone_come_back_with_a_lost_folder(self):
        self.git("config", "user.name", "Pat of the notes", repo=self.specs)
        self.git("remote", "add", "origin", "https://example.com/acme/notes.git", repo=self.specs)
        self.assertEqual("", self.seen())
        rmtree(self.specs)
        self.back()
        self.assertEqual("Pat of the notes", self.git("config", "--local", "user.name", repo=self.specs))
        self.assertEqual("https://example.com/acme/notes.git", self.git("remote", "get-url", "origin", repo=self.specs))

    def test_a_setting_that_names_a_program_is_never_kept(self):
        self.assertEqual("", self.seen())
        self.git("config", "core.fsmonitor", "planted", repo=self.specs)
        self.seen()
        rmtree(self.specs)
        self.back()
        with open(os.path.join(self.specs, ".git", "config"), encoding="utf-8") as handle:
            self.assertNotIn("planted", handle.read())


class Stores(Witnessed):
    """A copy in the home that is gone, broken or old stops the step; it is never made anew from what lies there."""

    def refused(self, *names):
        """Assert that every way in is refused with words that name these, and that the lock is as it was."""
        for call in (self.held, self.seen, lambda: self.put(LOCK, "{}\n"), lambda: self.add("x\n")):
            with self.assertRaises(witness.Unvouched) as caught:
                call()
            for name in names:
                self.assertIn(name, str(caught.exception))
        self.assertEqual("{\"tasks\": 1}\n", self.text(LOCK))

    def test_a_lost_copy_vouches_for_no_lock(self):
        rmtree(os.path.join(self.home, "witness"))
        self.refused("tests-lock.json", "holds no copy")
        for name in (LOCK, LOG):
            os.remove(self.path(name))
        with self.assertRaisesRegex(witness.Unvouched, stores.HINT):  # it still names the copy that is gone
            self.held()
        os.remove(os.path.join(self.specs, ".git", stores.HINT))  # what a person does who has looked
        self.assertEqual("", self.held())
        self.put(LOCK, "{\"tasks\": 4}\n")
        self.assertEqual("", self.held())

    def test_a_broken_copy_is_said(self):
        for top, _, names in os.walk(os.path.join(self.store().path, "objects")):
            for name in names:
                os.chmod(os.path.join(top, name), 0o600)
                with open(os.path.join(top, name), "wb") as handle:
                    handle.write(b"swept")
        self.refused("the loop's home keeps a copy")

    def test_an_older_copy_is_said_and_puts_nothing_back(self):
        kept, copy = os.path.join(self.home, "backup"), os.path.join(self.home, "witness")
        shutil.copytree(copy, kept)
        self.put(LOCK, "{\"tasks\": \"newer\"}\n")
        rmtree(copy)
        os.rename(kept, copy)
        with self.assertRaisesRegex(witness.Unvouched, "older state"):
            self.held()
        self.assertEqual("{\"tasks\": \"newer\"}\n", self.text(LOCK))

    def test_an_older_folder_is_brought_up_to_the_copy(self):
        with open(os.path.join(self.specs, ".git", stores.HINT), encoding="ascii") as handle:
            hint = handle.read()
        self.put(LOCK, "{\"tasks\": \"newer\"}\n")
        write(self.project, LOCK, "{\"tasks\": 1}\n")
        write(self.specs, f".git/{stores.HINT}", hint)
        self.back("tests-lock.json (changed)")
        self.assertEqual("{\"tasks\": \"newer\"}\n", self.text(LOCK))

    def test_a_strangers_git_folder_in_the_place_is_not_used(self):
        write(self.specs, ".git/engineering-loop-id", "f" * 32 + "\n")
        self.refused("git folder that is not the one")

    @unittest.skipIf(os.name == "nt", "the planted program is a shell script")
    def test_a_program_named_in_the_copys_config_is_not_started(self):
        mark, hooks = os.path.join(self.home, "mark"), os.path.join(self.home, "hooks")
        write(hooks, "reference-transaction", f"#!/bin/sh\necho ran > '{mark}'\n")
        os.chmod(os.path.join(hooks, "reference-transaction"), 0o755)
        with open(os.path.join(self.store().path, "config"), "a", encoding="utf-8") as handle:
            handle.write(f"[core]\n\thooksPath = {hooks}\n\tfsmonitor = {hooks}/reference-transaction\n")
        self.put(LOCK, "{\"tasks\": 5}\n")
        self.noted("the lock")
        self.assertEqual("", self.seen())
        self.assertFalse(os.path.exists(mark))


class Look(RepoCase):
    """Records with nothing in them that a step believes."""

    def test_a_look_leaves_no_trace(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        specs, _ = records_known.make(self)
        records_known.known(home.name, self.repo, os.path.basename(self.repo))
        self.assertEqual("", witness.held(home.name, specs))
        self.assertEqual(["repos.json"], os.listdir(home.name))
        self.assertFalse(os.path.exists(os.path.join(specs, ".git", stores.HINT)))


class Moved(Witnessed):
    """A project that was moved keeps its copy."""

    def test_the_copy_follows_the_project(self):
        new = self.repo + "-new"
        os.rename(self.repo, new)
        self.addCleanup(os.rename, new, self.repo)
        specs = os.path.join(new, records_known.FOLDER)
        write(os.path.join(specs, os.path.basename(self.repo)), LOCK, "{\"tasks\": 2}\n")
        self.assertIn("tests-lock.json (changed)", witness.held(self.home, specs))


class Cost(Witnessed):
    """What a step costs on 2,000 record files."""

    def test_a_step_on_two_thousand_files_is_within_the_bar(self):
        for number in range(2000):
            write(self.project, f"single/feature-{number // 10}/note-{number}.md", f"line {number}\n" * 60)
        self.seen()
        took = []
        for number in range(7):
            began = time.perf_counter()
            self.held()
            self.put(LOCK, f"{{\"tasks\": {number}}}\n")
            self.seen()
            took.append(time.perf_counter() - began)
        if sys.platform.startswith("linux"):
            self.assertLess(sorted(took)[3], BAR, took)


if __name__ == "__main__":
    unittest.main()
