"""Tests for retro_counts.py: the rows file the retro skill writes, the ledger and its re-raise rule. The counting
the script used to do is the retro skill's text now; its fixtures are the eval recorded in the pull request."""
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)
import retro_counts  # noqa: E402

SCRIPT = "retro_counts.py"
FP = "0f1e2d3c4b5a6978"
AT = "2026-12-01 10:00 UTC"


class RetroCase(unittest.TestCase):
    """A folder with the rows file the retro skill writes, and a ledger beside it."""

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.rows_file = os.path.join(self.folder, "rows.json")
        self.ledger = os.path.join(tempfile.mkdtemp(), "retro-ledger.json")

    def row(self, key, runs, moment=AT):
        """Return a row: a list of run ids all at one time, or a dict of run id to time."""
        return {"key": key, "runs": dict(runs) if isinstance(runs, dict) else {run: moment for run in runs}}

    def set_rows(self, rows):
        """Write the rows file."""
        with open(self.rows_file, "w", encoding="utf-8") as handle:
            json.dump(rows, handle)

    def three_runs(self, day="2026-12-01", later=None):
        """Write a rows file with one fingerprint in three runs, started at 10:00, 10:01 and 10:02 on the day, and
        the runs in `later` (run id to time)."""
        runs = {run: f"{day} 10:0{minute} UTC" for minute, run in enumerate(("001-a", "002-b", "003-c"))}
        self.set_rows([self.row(f"failure fingerprint {FP}", {**runs, **(later or {})})])

    def retro(self, *args, ledger=None):
        """Run the script's ledger command; return (exit code, stdout, stderr)."""
        return run_script(SCRIPT, "ledger", ledger or self.ledger, "--rows", self.rows_file, *args)

    def rows(self, out):
        """Return the printed rows."""
        return [line for line in out.splitlines() if line.startswith("- ")]

    def entries(self):
        """Return the ledger's entries."""
        with open(self.ledger, encoding="utf-8") as handle:
            return json.load(handle)["entries"]

    def write_ledger(self, entries):
        """Write a ledger by hand, as a person would."""
        with open(self.ledger, "w", encoding="utf-8") as handle:
            json.dump({"entries": entries}, handle)


class Ledger(RetroCase):
    """The script adds proposed entries only; a rejected row is held back unless a run is newer than the rejection."""

    def test_a_new_row_is_added_as_proposed_once(self):
        self.three_runs()
        code, out, err = self.retro()
        self.assertEqual(code, 0, err)
        self.assertIn("(ledger: new, proposed)", out)
        [entry] = self.entries()
        self.assertEqual((entry["key"], entry["status"], entry["runs"]),
                         (f"failure fingerprint {FP}", "proposed", ["001-a", "002-b", "003-c"]))
        code, out, _ = self.retro()
        self.assertIn("(ledger: proposed ", out)
        self.assertIn("ledger: 0 proposed entries added", out)
        self.assertEqual(len(self.entries()), 1)

    def test_an_applied_row_is_printed_with_its_commit_and_not_proposed_again(self):
        self.three_runs()
        self.write_ledger([{"key": f"failure fingerprint {FP}", "status": "applied", "commit": "abc1234"}])
        _, out, _ = self.retro()
        self.assertIn("(ledger: applied in abc1234)", out)
        self.assertEqual(len(self.entries()), 1)

    def test_a_rejected_row_is_not_printed_again_without_a_newer_run(self):
        self.three_runs("2026-12-01")
        rejected = {"key": f"failure fingerprint {FP}", "status": "rejected", "date": "2026-12-01",
                    "reason": "a flaky network test, not the plugin"}
        self.write_ledger([rejected])
        code, out, err = self.retro()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.rows(out), [])
        self.assertIn("ledger: 1 row(s) not printed: rejected, and no run newer than the rejection", out)
        self.assertEqual(self.entries(), [rejected])

    def test_a_rejected_row_is_raised_again_when_a_run_is_newer_than_the_rejection(self):
        self.three_runs("2026-12-01", later={"004-d": "2026-12-02 09:00 UTC"})
        rejected = {"key": f"failure fingerprint {FP}", "status": "rejected", "date": "2026-12-01",
                    "reason": "a flaky network test, not the plugin"}
        self.write_ledger([rejected])
        _, out, _ = self.retro()
        self.assertIn("raised again: run(s) newer than the rejection: 004-d", out)
        entries = self.entries()
        self.assertEqual(entries[0], rejected)
        self.assertEqual((entries[1]["status"], len(entries)), ("proposed", 2))

    def test_the_script_refuses_to_write_applied_or_rejected(self):
        self.three_runs()
        for status in ("applied", "rejected", "Applied"):
            code, out, _ = self.retro("--status", status)
            self.assertEqual(code, 1)
            self.assertIn("REFUSED, nothing written", out)
            self.assertFalse(os.path.exists(self.ledger))
        code, _, _ = self.retro("--status", "proposed")
        self.assertEqual(code, 0)
        self.assertEqual([entry["status"] for entry in self.entries()], ["proposed"])

    def test_a_ledger_it_cannot_trust_stops_and_is_not_rewritten(self):
        self.three_runs()
        bad = [[{"key": "k", "status": "done"}], [{"key": "k", "status": "rejected", "reason": "r"}],
               [{"key": "k", "status": "applied"}], "not a ledger"]
        for entries in bad:
            self.write_ledger(entries)
            with open(self.ledger, encoding="utf-8") as handle:
                before = handle.read()
            code, _, err = self.retro()
            self.assertEqual(code, 2, entries)
            self.assertIn("cannot check", err)
            with open(self.ledger, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), before)


class Review(RetroCase):
    """Concurrent writers, a person's edit, a missing folder, a linked ledger and the time rules."""

    def test_twenty_runs_writing_one_ledger_at_once_lose_no_entry(self):
        files = []
        for number in range(20):
            rows = os.path.join(self.folder, f"rows-{number}.json")
            self.rows_file = rows
            self.set_rows([self.row(f"gate rule rule-{number} refusing", ["001-a"])])
            files.append(rows)
        script = os.path.join(SCRIPTS, SCRIPT)
        runs = [subprocess.Popen([sys.executable, script, "ledger", self.ledger, "--rows", rows],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for rows in files]
        outs = [run.communicate(timeout=120) for run in runs]
        self.assertEqual([run.returncode for run in runs], [0] * 20, outs)
        self.assertTrue(all("ledger: 1 proposed entry added" in out for out, _ in outs))
        self.assertEqual(sorted(entry["key"] for entry in self.entries()),
                         sorted(f"gate rule rule-{number} refusing" for number in range(20)))
        self.assertFalse(os.path.exists(self.ledger + ".lock"))

    def test_an_edit_between_the_reread_and_the_write_is_read_again_not_overwritten(self):
        self.three_runs()
        self.write_ledger([])
        kept = {"key": "a person's note", "status": "applied", "commit": "abc1234"}
        real_decide, calls = retro_counts.decide, []

        def decide_then_edit(rows, entries):
            """Decide, then save a person's entry once, before the script writes."""
            calls.append(1)
            if len(calls) == 1:
                self.write_ledger([kept])
            return real_decide(rows, entries)

        with mock.patch.object(retro_counts, "decide", decide_then_edit), mock.patch("sys.stdout"):
            code = retro_counts.main(["ledger", self.ledger, "--rows", self.rows_file])
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.entries()[0], kept)
        self.assertEqual(len(self.entries()), 2)

    def test_a_ledger_folder_that_is_missing_stops_in_one_line_with_exit_2(self):
        self.three_runs()
        code, _, err = self.retro(ledger=os.path.join(self.folder, "no-such-folder", "ledger.json"))
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertIn("cannot write", err)

    def test_a_proposed_and_a_rejected_entry_for_one_key_hold_the_row_in_either_order(self):
        self.three_runs()
        proposed = {"key": f"failure fingerprint {FP}", "status": "proposed", "date": "2026-11-30"}
        rejected = {"key": f"failure fingerprint {FP}", "status": "rejected", "date": "2026-12-01", "reason": "no"}
        for entries in ([proposed, rejected], [rejected, proposed]):
            self.write_ledger(entries)
            code, out, _ = self.retro()
            self.assertEqual(code, 0)
            self.assertEqual(self.rows(out), [])
            self.assertEqual(self.entries(), entries)

    def test_only_a_run_strictly_later_than_the_rejection_raises_the_row_again(self):
        self.three_runs("2026-11-30", later={"004-d": "2026-12-01 10:00 UTC"})
        key = f"failure fingerprint {FP}"
        cases = [("2026-12-01", False), ("2026-12-01 10:00 UTC", False), ("2026-12-01 09:59 UTC", True)]
        for date, raised in cases:
            self.write_ledger([{"key": key, "status": "rejected", "date": date, "reason": "no"}])
            _, out, _ = self.retro()
            self.assertEqual(bool(self.rows(out)), raised, date)
            self.assertEqual(len(self.entries()), 2 if raised else 1, date)

    def test_other_top_level_fields_of_the_ledger_are_kept(self):
        self.three_runs()
        with open(self.ledger, "w", encoding="utf-8") as handle:
            json.dump({"version": 1, "notes": "kept by hand", "entries": []}, handle)
        self.retro()
        with open(self.ledger, encoding="utf-8") as handle:
            ledger = json.load(handle)
        self.assertEqual((ledger["version"], ledger["notes"], len(ledger["entries"])), (1, "kept by hand", 1))

    @unittest.skipUnless(hasattr(os, "symlink"), "needs symbolic links")

    @unittest.skipUnless(hasattr(os, "symlink"), "needs symbolic links")
    def test_a_ledger_that_is_a_symbolic_link_is_refused_and_its_target_left_alone(self):
        self.three_runs()
        target = os.path.join(os.path.dirname(self.ledger), "real.json")
        self.ledger, link = target, self.ledger
        self.write_ledger([])
        try:
            os.symlink(target, link)
        except OSError:
            self.skipTest("symbolic links are not allowed here")
        code, _, err = self.retro(ledger=link)
        self.assertEqual(code, 2)
        self.assertIn("not a link", err)
        self.assertTrue(os.path.islink(link))
        self.assertEqual(self.entries(), [])

    def test_the_usage_text_names_the_exit_codes(self):
        code, out, _ = run_script(SCRIPT, "--help")
        self.assertEqual(code, 0)
        for line in ("0  counted", "1  refused", "2  cannot check"):
            self.assertIn(line, out)


class RoundThree(RetroCase):
    """A save before the rename, a dead or live lock holder, and the surviving mutants."""

    def test_a_save_between_the_write_and_the_rename_is_read_again_not_overwritten(self):
        self.three_runs()
        self.write_ledger([])
        kept = {"key": "a person's note", "status": "applied", "commit": "abc1234"}
        real_chmod, calls = os.chmod, []

        def chmod_then_save(*args, **kwargs):
            """Set the mode, then let a person save the ledger once, just before the script would rename."""
            real_chmod(*args, **kwargs)
            calls.append(1)
            if len(calls) == 1:
                saved = self.ledger + ".person"
                with open(saved, "w", encoding="utf-8") as handle:
                    json.dump({"entries": [kept]}, handle)
                os.replace(saved, self.ledger)

        with mock.patch.object(retro_counts.os, "chmod", chmod_then_save), mock.patch("sys.stdout"):
            code = retro_counts.main(["ledger", self.ledger, "--rows", self.rows_file])
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.entries()[0], kept)
        self.assertEqual([entry["status"] for entry in self.entries()], ["applied", "proposed"])

    def test_a_lock_file_left_by_a_dead_run_does_not_block_the_next(self):
        self.three_runs()
        with open(self.ledger + ".lock", "w", encoding="utf-8"):
            pass
        started = time.monotonic()
        code, out, err = self.retro("--seconds", "20")
        self.assertEqual(code, 0, err)
        self.assertLess(time.monotonic() - started, 10)
        self.assertIn("ledger: 1 proposed entry added", out)

    def test_a_live_holder_is_waited_for_until_the_time_limit_and_nothing_is_written(self):
        self.three_runs()
        descriptor = os.open(self.ledger + ".lock", os.O_CREAT | os.O_RDWR)
        try:
            self.assertTrue(retro_counts.try_lock(descriptor))
            started = time.monotonic()
            code, out, err = self.retro("--seconds", "1")
            waited = time.monotonic() - started
        finally:
            os.close(descriptor)
        self.assertEqual(code, 2)
        self.assertIn("another run held", err)
        self.assertGreaterEqual(waited, 0.9)
        self.assertLess(waited, 15)
        self.assertFalse(os.path.exists(self.ledger))
        code, out, _ = self.retro()
        self.assertEqual(code, 0)
        self.assertIn("ledger: 1 proposed entry added", out)

    def test_an_entry_not_found_in_the_file_after_the_write_is_not_reported_as_added(self):
        self.three_runs()
        out = io.StringIO()
        with mock.patch.object(retro_counts.os, "replace", lambda source, target: None), \
                mock.patch("sys.stdout", out):
            code = retro_counts.main(["ledger", self.ledger, "--rows", self.rows_file])
        self.assertEqual(code, 2)
        self.assertIn("ledger: 0 proposed entries added", out.getvalue())
        self.assertIn("1 entry written but not found in the file after the write", out.getvalue())

    def test_a_time_limit_that_is_not_a_finite_number_is_refused(self):
        self.three_runs()
        for seconds in ("nan", "inf", "-inf", "-1"):
            code, _, err = self.retro(f"--seconds={seconds}")
            self.assertEqual(code, 2, seconds)
            self.assertIn("--seconds a finite number", err)

    def test_a_write_that_would_put_the_ledger_over_its_read_cap_is_refused_and_nothing_written(self):
        self.three_runs()
        filler = [{"key": f"k{number}", "status": "proposed", "proposal": "x" * 120} for number in range(11000)]
        with open(self.ledger, "w", encoding="utf-8") as handle:
            json.dump({"entries": filler}, handle)
        with open(self.ledger, "rb") as handle:
            before = handle.read()
        self.assertLess(len(before), 2 * 1024 * 1024)
        code, _, err = self.retro()
        self.assertEqual(code, 2)
        self.assertIn("would be over 2 MB", err)
        with open(self.ledger, "rb") as handle:
            self.assertEqual(handle.read(), before)

    @unittest.skipUnless(hasattr(os, "symlink"), "needs symbolic links")

    @unittest.skipUnless(hasattr(os, "symlink"), "needs symbolic links")
    def test_a_ledger_under_a_linked_folder_or_with_a_second_name_is_refused(self):
        self.three_runs()
        real = os.path.dirname(self.ledger)
        linked = os.path.join(tempfile.mkdtemp(), "linked")
        try:
            os.symlink(real, linked)
        except OSError:
            self.skipTest("symbolic links are not allowed here")
        code, _, err = self.retro(ledger=os.path.join(linked, "retro-ledger.json"))
        self.assertEqual(code, 2)
        self.assertIn("is a link; give the real path", err)
        self.write_ledger([])
        os.link(self.ledger, self.ledger + ".other")
        code, _, err = self.retro()
        self.assertEqual(code, 2)
        self.assertIn("another name (a hard link)", err)
        self.assertEqual(self.entries(), [])


class RoundFour(RetroCase):
    """The ledger and its lock are private to the owner; edits in place and a replaced lock are read again."""

    @unittest.skipIf(os.name == "nt", "modes are POSIX")
    def test_a_new_ledger_and_the_lock_are_created_for_the_owner_only(self):
        self.three_runs()
        modes, real_remove = {}, os.remove

        def remove(path, *args, **kwargs):
            """Note the lock's mode before it goes."""
            if str(path).endswith(".lock"):
                modes["lock"] = stat.S_IMODE(os.lstat(path).st_mode)
            return real_remove(path, *args, **kwargs)

        with mock.patch.object(retro_counts.os, "remove", remove), mock.patch("sys.stdout"):
            self.assertEqual(retro_counts.main(["ledger", self.ledger, "--rows", self.rows_file]), 0)
        self.assertEqual(modes["lock"] & 0o077, 0)
        self.assertEqual(stat.S_IMODE(os.lstat(self.ledger).st_mode) & 0o077, 0)

    def test_a_same_size_edit_in_place_before_the_rename_is_read_again_not_overwritten(self):
        self.three_runs()
        self.write_ledger([{"key": "a person's note", "status": "rejected", "date": "2026-12-01", "reason": "aaaa"}])
        real_chmod, calls = os.chmod, []

        def chmod_then_edit(*args, **kwargs):
            """Let a person change four letters in place, same size and file, once, just before the rename."""
            real_chmod(*args, **kwargs)
            calls.append(1)
            if len(calls) == 1:
                with open(self.ledger, "r+b") as handle:
                    data = handle.read()
                    handle.seek(0)
                    handle.write(data.replace(b"aaaa", b"bbbb"))
                later = os.stat(self.ledger).st_mtime + 2
                os.utime(self.ledger, (later, later))

        with mock.patch.object(retro_counts.os, "chmod", chmod_then_edit), mock.patch("sys.stdout"):
            self.assertEqual(retro_counts.main(["ledger", self.ledger, "--rows", self.rows_file]), 0)
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.entries()[0]["reason"], "bbbb")

    @unittest.skipIf(os.name == "nt", "a locked file cannot be removed there")

    @unittest.skipIf(os.name == "nt", "a locked file cannot be removed there")
    def test_a_lock_file_replaced_after_it_was_locked_is_locked_again(self):
        self.three_runs()
        real_try, calls = retro_counts.try_lock, []

        def try_then_replace(descriptor):
            """Lock, then, once, let an earlier holder's cleanup put a new file at the lock's path. Only the ledger's
            own lock is counted: the record of known ledgers has a lock of its own."""
            taken = real_try(descriptor)
            if not os.path.realpath(f"/proc/self/fd/{descriptor}").endswith("retro-ledger.json.lock"):
                return taken
            calls.append(1)
            if len(calls) == 1:
                os.remove(self.ledger + ".lock")
                with open(self.ledger + ".lock", "w", encoding="utf-8"):
                    pass
            return taken

        with mock.patch.object(retro_counts, "try_lock", try_then_replace), mock.patch("sys.stdout"):
            self.assertEqual(retro_counts.main(["ledger", self.ledger, "--rows", self.rows_file]), 0)
        self.assertEqual(len(calls), 2)


class RowsFile(RetroCase):
    """The rows file is the skill's count; its form is checked here, and a bad file leaves the ledger untouched."""

    def refused(self, rows, why):
        """Assert a rows file is refused with exit 2 and a line that names the reason, and no ledger is written."""
        self.set_rows(rows)
        code, _, err = self.retro()
        self.assertEqual(code, 2, rows)
        self.assertIn("cannot check", err)
        self.assertIn(why, err, rows)
        self.assertFalse(os.path.exists(self.ledger))

    def test_a_rows_file_that_is_not_a_list_of_the_right_objects_is_refused(self):
        good = self.row("a key", ["001-a"])
        self.refused({"key": "a key"}, "not a list of rows")
        self.refused(["a key"], "row 1 is not an object with key and runs")
        self.refused([{**good, "extra": 1}], "row 1 is not an object with key and runs")
        self.refused([{"key": "a key"}], "row 1 is not an object with key and runs")
        self.refused([good, good], "row 2: key 'a key' is listed twice")

    def test_a_key_must_be_one_to_two_hundred_printable_characters(self):
        for key in ("", "x" * 201, 7, None, "a\nb", "a\x1b[2Jb", "a\u202eb", "a\x00b", ["k"]):
            self.refused([self.row(key, ["001-a"])], "key is not 1 to 200 printable characters")
        self.set_rows([self.row("x" * 200, ["001-a"])])
        self.assertEqual(self.retro()[0], 0)

    def test_runs_are_an_object_of_run_ids_and_times_in_the_writers_form(self):
        self.refused([{"key": "k", "runs": []}], "runs is not a non-empty object")
        self.refused([{"key": "k", "runs": {}}], "runs is not a non-empty object")
        self.refused([{"key": "k", "runs": ["001-a"]}], "runs is not a non-empty object")
        self.refused([self.row("k", ["a\nb"])], "a run id is not 1 to 200 printable characters")
        self.refused([self.row("k", ["x" * 201])], "a run id is not 1 to 200 printable characters")
        self.refused([self.row("k", [""])], "a run id is not 1 to 200 printable characters")
        for moment in ("2026-12-01", "2026-12-01T10:00:00Z", "2026-12-01 10:00", "2026-12-01 10:00 UTC ", 7, None,
                       "2026-13-01 10:00 UTC", "2026-12-01 25:00 UTC"):
            self.refused([self.row("k", {"001-a": moment})], "is not written %Y-%m-%d %H:%M UTC")

    def test_a_file_that_is_not_json_or_not_there_or_not_a_regular_file_is_refused(self):
        code, _, err = self.retro()
        self.assertEqual((code, "cannot check"), (2, "cannot check"))
        self.assertIn("No such file", err)
        for data in (b"{not json", b"\xff\xfe", b""):
            with open(self.rows_file, "wb") as handle:
                handle.write(data)
            code, _, err = self.retro()
            self.assertEqual(code, 2, data)
            self.assertIn("not JSON in UTF-8", err)
        os.remove(self.rows_file)
        os.makedirs(self.rows_file)
        code, _, err = self.retro()
        self.assertEqual(code, 2)
        self.assertIn("not a regular file", err)
        self.assertFalse(os.path.exists(self.ledger))

    def test_a_rows_file_over_the_read_cap_is_refused(self):
        with open(self.rows_file, "w", encoding="utf-8") as handle:
            handle.write("[" + " " * (3 * 1024 * 1024) + "]")
        code, _, err = self.retro()
        self.assertEqual(code, 2)
        self.assertIn("over 2 MB", err)

    def test_no_row_is_said_and_nothing_is_added(self):
        self.set_rows([])
        code, out, err = self.retro()
        self.assertEqual(code, 0, err)
        self.assertIn("no row: the rows file holds none", out)
        self.assertIn("ledger: 0 proposed entries added", out)
        self.assertFalse(os.path.exists(self.ledger))

    def test_rows_print_largest_first_and_a_backslash_is_escaped_in_what_is_printed(self):
        self.set_rows([self.row("b key", ["001-a", "002-b"]), self.row("a key", ["001-a", "002-b"]),
                       self.row("big a\\nb", ["001-a", "002-b", "003-c"])])
        code, out, err = self.retro()
        self.assertEqual(code, 0, err)
        printed = [row.split(" (ledger")[0] for row in self.rows(out)]
        self.assertEqual(printed, ["- big a\\\\nb: 3 runs: 001-a, 002-b, 003-c", "- a key: 2 runs: 001-a, 002-b",
                                   "- b key: 2 runs: 001-a, 002-b"])
        self.assertEqual(self.entries()[0]["key"], "big a\\nb")
        self.assertNotIn("\n", "".join(entry["key"] + entry["proposal"] for entry in self.entries()))


if __name__ == "__main__":
    unittest.main()
