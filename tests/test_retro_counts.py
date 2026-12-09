"""Tests for retro_counts.py: rows repeated across run logs, unread lines, the ledger and its re-raise rule."""
import io
import json
import os
import random
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)
import collect_run_summary  # noqa: E402
import retro_counts  # noqa: E402

SCRIPT = "retro_counts.py"
FP = "0f1e2d3c4b5a6978"


class RetroCase(unittest.TestCase):
    """A folder of spec folders, each with a run log written by collect_run_summary.py itself."""

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.ledger = os.path.join(tempfile.mkdtemp(), "retro-ledger.json")

    def run_log(self, run, events, when=None):
        """Write one run's log with the real writer, then set every event's time (by default a minute of its own, as
        two real runs do not start in the same minute); return the log path."""
        self.started = getattr(self, "started", 0) + 1
        when = when or f"2026-12-01 {10 + self.started // 60:02d}:{self.started % 60:02d} UTC"
        spec = os.path.join(self.folder, run)
        for kind, values in events:
            collect_run_summary.add_event(spec, kind, values)
        path = collect_run_summary.log_path(spec)
        lines = []
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                event = json.loads(line)
                event["time"] = when
                lines.append(json.dumps(event, sort_keys=True) + "\n")
        with open(path, "w", encoding="utf-8") as handle:
            handle.writelines(lines)
        return path

    def three_runs(self, day="2026-12-01"):
        """Write three runs that share one fingerprint, started at 10:00, 10:01 and 10:02 on the day."""
        for minute, run in enumerate(("001-a", "002-b", "003-c")):
            self.run_log(run, [FINGERPRINT], when=f"{day} 10:{minute:02d} UTC")

    def agent_rows(self, threshold):
        """Return the rows file the retro skill would write for the logs under the folder: a key from each line (a
        value with a control character makes none), and a row for each key found in `threshold` runs or more, each
        run with its latest event time. The key rule is the skill's, written here only to feed the script."""
        seen = retro_counts.count(self.folder, time.monotonic() + 600)
        per_key = {}
        for path in seen["logs"]:
            place = retro_counts.folder_id(self.folder, path)
            if place not in seen["runs"]:
                continue
            data, _ = retro_counts.read_log(path)
            events = retro_counts.parse_log(data, time.monotonic() + 600)[0]
            reviewers = {event["findings_file"]: event["agent"] for event in events
                         if event["kind"] == "start" and "findings_file" in event}
            for event in events:
                kind, key = event["kind"], None
                if kind == "fingerprint":
                    key = f"failure fingerprint {event['fingerprint']}"
                elif kind in ("plan-gap", "spec-gap"):
                    key = f"{kind.upper().replace('-', ' ')} from {event.get('agent', 'an agent not recorded')}"
                elif kind == "refusal":
                    key = f"gate rule {event['policy']} refusing"
                elif kind == "recheck" and event.get("withdrawn", 0) > 0:
                    key = f"withdrawn finding of {reviewers.get(event.get('reply'), 'a reviewer not recorded')}"
                if key and key.isprintable():
                    per_key.setdefault(key, {})[place] = seen["runs"][place]
        return [{"key": key, "runs": runs} for key, runs in per_key.items() if len(runs) >= threshold]

    def argv(self, args, folder=None, ledger=None):
        """Return the command line of the ledger command for the args an old-style call gives (--ledger, --threshold,
        --seconds, --status), after writing the rows file the skill would write for the folder's logs."""
        args, ledger = list(args), ledger or os.path.join(tempfile.mkdtemp(), "retro-ledger.json")
        if "--ledger" in args:
            at = args.index("--ledger")
            ledger = args[at + 1]
            del args[at:at + 2]
        folder = folder or self.folder
        self.folder, saved = folder, self.folder
        threshold = int(args[args.index("--threshold") + 1]) if "--threshold" in args else 3
        rows = os.path.join(tempfile.mkdtemp(), "rows.json")
        with open(rows, "w", encoding="utf-8") as handle:
            json.dump(self.agent_rows(threshold) if os.path.isdir(folder) else [], handle)
        self.folder = saved
        return ["ledger", ledger, "--rows", rows, "--logs", folder, *args]

    def retro(self, *args, folder=None):
        """Run the script on the folder; return (exit code, stdout, stderr)."""
        return run_script(SCRIPT, *self.argv(args, folder))

    def main(self, *args):
        """Run main in this process on the folder; return its exit code."""
        return retro_counts.main(self.argv(args))

    def rows(self, out):
        """Return the printed rows."""
        return [re.sub(r" \(ledger: [^)]*\)$", "", line) for line in out.splitlines() if line.startswith("- ")]

    def entries(self):
        """Return the ledger's entries."""
        with open(self.ledger, encoding="utf-8") as handle:
            return json.load(handle)["entries"]

    def write_ledger(self, entries):
        """Write a ledger by hand, as a person would."""
        with open(self.ledger, "w", encoding="utf-8") as handle:
            json.dump({"entries": entries}, handle)


FINGERPRINT = ("fingerprint", {"task": "T01", "fingerprint": FP})
PLAN_GAP = ("plan-gap", {"task": "T02", "why": "the plan names no file", "agent": "implementer-agent"})
SPEC_GAP = ("spec-gap", {"task": "T02", "why": "R3 cannot be met"})
REFUSAL = ("refusal", {"policy": "loop-gate", "agent": "implementer-agent", "where": "pre-tool"})
REPLY = ".run/handoff/T01/findings-review-recheck.md"
WITHDRAWAL = [
    ("start", {"stage": "build", "agent": "reviewer-agent", "task": "T01", "findings_file": REPLY}),
    ("agent", {"stage": "build", "agent": "reviewer-agent", "task": "T01", "blocking": 1, "non_blocking": 0}),
    ("recheck", {"task": "T01", "sent_back": 1, "withdrawn": 1, "stood": 0, "reply": REPLY, "lines": ["ab"]}),
]


class Threshold(RetroCase):
    """A thing seen in two runs prints nothing; in three it prints one row naming the three runs."""

    def test_two_runs_print_no_row_and_say_so(self):
        for run in ("001-a", "002-b"):
            self.run_log(run, [FINGERPRINT])
        code, out, err = self.retro()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.rows(out), [])
        self.assertIn("no row: nothing repeated in 3 or more runs", out)

    def test_three_runs_print_one_row_with_the_three_run_ids(self):
        for run in ("001-a", "002-b", "003-c"):
            self.run_log(run, [FINGERPRINT, FINGERPRINT])
        code, out, err = self.retro()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.rows(out), [f"- failure fingerprint {FP}: 3 runs: 001-a, 002-b, 003-c"])
        self.assertNotIn("no row", out)

    def test_the_threshold_is_a_flag(self):
        for run in ("001-a", "002-b"):
            self.run_log(run, [REFUSAL])
        code, out, _ = self.retro("--threshold", "2")
        self.assertEqual(self.rows(out), ["- gate rule loop-gate refusing: 2 runs: 001-a, 002-b"])

    def test_each_kind_of_row_counts_across_runs(self):
        for run in ("001-a", "002-b", "003-c"):
            self.run_log(run, [FINGERPRINT, PLAN_GAP, SPEC_GAP, REFUSAL, *WITHDRAWAL])
        code, out, err = self.retro()
        self.assertEqual(code, 0, err)
        runs = ": 3 runs: 001-a, 002-b, 003-c"
        self.assertEqual(sorted(self.rows(out)), sorted([
            f"- failure fingerprint {FP}{runs}", f"- PLAN GAP from implementer-agent{runs}",
            f"- SPEC GAP from an agent not recorded{runs}", f"- gate rule loop-gate refusing{runs}",
            f"- withdrawn finding of reviewer-agent{runs}"]))
        self.assertIn("not counted: the same check-pack item", out)

    def test_three_withdrawals_by_one_reviewer_make_one_row(self):
        for run in ("001-a", "002-b", "003-c"):
            self.run_log(run, WITHDRAWAL)
        _, out, _ = self.retro()
        self.assertEqual(self.rows(out), ["- withdrawn finding of reviewer-agent: 3 runs: 001-a, 002-b, 003-c"])

    def test_a_recheck_that_withdrew_nothing_is_not_a_withdrawal(self):
        stood = [WITHDRAWAL[0], WITHDRAWAL[1], ("recheck", {**WITHDRAWAL[2][1], "withdrawn": 0, "stood": 1})]
        for run in ("001-a", "002-b", "003-c"):
            self.run_log(run, stood)
        _, out, _ = self.retro()
        self.assertEqual(self.rows(out), [])

    def test_different_fingerprints_or_rules_are_different_rows(self):
        for number, run in enumerate(("001-a", "002-b", "003-c")):
            self.run_log(run, [("fingerprint", {"task": "T01", "fingerprint": f"{number:016x}"}),
                               ("refusal", {**REFUSAL[1], "policy": f"rule-{number}"})])
        _, out, _ = self.retro()
        self.assertEqual(self.rows(out), [])

    def test_logs_are_found_at_any_depth_and_named_by_their_spec_folder(self):
        for run in ("specs/001-a", "x/y/002-b", "003-c"):
            self.run_log(run, [REFUSAL])
        _, out, _ = self.retro()
        self.assertEqual(self.rows(out), ["- gate rule loop-gate refusing: 3 runs: 003-c, specs/001-a, x/y/002-b"])


class Unread(RetroCase):
    """A line that is not an event the writer records is printed as unread, never skipped."""

    def test_a_malformed_line_is_printed_as_unread_and_the_rest_still_count(self):
        paths = [self.run_log(run, [FINGERPRINT]) for run in ("001-a", "002-b", "003-c")]
        bad = ["{not json", "[1, 2]", '{"kind": "nonsense"}', '{"kind": "fingerprint", "task": "T01"}',
               '{"kind": "refusal", "policy": 7, "agent": "a", "where": "CI"}']
        with open(paths[1], "a", encoding="utf-8") as handle:
            handle.write("\n".join(bad) + "\n")
        with open(paths[2], "ab") as handle:
            handle.write(b"\xff\xfe\n")
        code, out, err = self.retro()
        self.assertEqual(code, 0, err)
        unread = [line for line in out.splitlines() if line.startswith("unread: ")]
        self.assertEqual(len(unread), 6)
        for line, why in zip(unread, ("not JSON", "not a JSON object", "no kind that", "fingerprint without fingerprint",
                                      "refusal with policy of the wrong type")):
            self.assertIn("002-b line ", line)
            self.assertIn(why, line)
        self.assertIn("003-c line 2: not UTF-8", unread[5])
        self.assertIn("6 unread line(s)", out)
        self.assertEqual(self.rows(out), [f"- failure fingerprint {FP}: 3 runs: 001-a, 002-b, 003-c"])

    def test_past_twenty_unread_lines_in_one_log_the_rest_are_counted_on_one_line(self):
        path = self.run_log("001-a", [FINGERPRINT])
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("junk\n" * 25)
        _, out, _ = self.retro()
        self.assertEqual(sum(1 for line in out.splitlines() if line.startswith("unread: 001-a line")), 20)
        self.assertIn("unread: 001-a: 5 more unread line(s), not shown", out)
        self.assertIn("25 unread line(s)", out)

    def test_a_log_over_the_cap_or_not_a_regular_file_cannot_be_checked_and_nothing_is_written(self):
        for run in ("001-a", "002-b", "003-c"):
            self.run_log(run, [FINGERPRINT])
        big = os.path.join(self.folder, "004-d", ".run")
        os.makedirs(big)
        with open(os.path.join(big, "run-log.jsonl"), "w", encoding="utf-8") as handle:
            handle.write("x" * (3 * 1024 * 1024))
        code, out, _ = self.retro("--ledger", self.ledger)
        self.assertEqual(code, 2)
        self.assertIn("cannot check: 004-d: over 2 MB", out)
        self.assertFalse(os.path.exists(self.ledger))
        if hasattr(os, "symlink"):
            os.remove(os.path.join(big, "run-log.jsonl"))
            os.symlink(collect_run_summary.log_path(os.path.join(self.folder, "001-a")),
                       os.path.join(big, "run-log.jsonl"))
            code, out, _ = self.retro()
            self.assertEqual(code, 2)
            self.assertIn("cannot check: 004-d: not a regular file", out)

    def test_ten_megabytes_of_hostile_input_ends_inside_the_time_limit(self):
        rng = random.Random(7)
        shapes = [b"[" * 200000, b'{"kind": "fingerprint", "fingerprint": ' + b"[" * 100000,
                  bytes(rng.randrange(256) for _ in range(4096)), b'{"kind": "' + b"a" * 500000 + b'"}',
                  b"\n" * 50000, b"{}" * 100000]
        written = 0
        for number in range(6):
            spec = os.path.join(self.folder, f"{number:03d}-hostile", ".run")
            os.makedirs(spec)
            chunk = b"\n".join(rng.choice(shapes) for _ in range(40))[:1900 * 1024]
            with open(os.path.join(spec, "run-log.jsonl"), "wb") as handle:
                handle.write(chunk)
            written += len(chunk)
        self.assertGreaterEqual(written, 10 * 1024 * 1024)
        started = time.monotonic()
        code, out, err = self.retro("--seconds", "30")
        self.assertLess(time.monotonic() - started, 30)
        self.assertIn(code, (0, 2), err)
        self.assertIn("unread line(s)", out + err)

    def test_a_folder_with_no_run_log_cannot_be_checked_and_says_so(self):
        os.makedirs(os.path.join(self.folder, "001-a"))
        with open(os.path.join(self.folder, "001-a", "run-summary.md"), "w", encoding="utf-8") as handle:
            handle.write("# Run summary 001\n")
        code, out, err = self.retro("--ledger", self.ledger)
        self.assertEqual(code, 2)
        self.assertIn("no run-log.jsonl under it", err)
        self.assertNotIn("no row", out)
        self.assertFalse(os.path.exists(self.ledger))

    def test_over_the_time_limit_nothing_is_counted_or_written(self):
        for run in ("001-a", "002-b", "003-c"):
            self.run_log(run, [FINGERPRINT] * 20)
        code, _, err = self.retro("--seconds", "0", "--ledger", self.ledger)
        self.assertEqual(code, 2)
        self.assertIn("over the time limit of 0 s", err)
        self.assertFalse(os.path.exists(self.ledger))


class Ledger(RetroCase):
    """The script adds proposed entries only; a rejected row is held back unless a run is newer than the rejection."""

    def test_a_new_row_is_added_as_proposed_once(self):
        self.three_runs()
        code, out, err = self.retro("--ledger", self.ledger)
        self.assertEqual(code, 0, err)
        self.assertIn("(ledger: new, proposed)", out)
        [entry] = self.entries()
        self.assertEqual((entry["key"], entry["status"], entry["runs"]),
                         (f"failure fingerprint {FP}", "proposed", ["001-a", "002-b", "003-c"]))
        code, out, _ = self.retro("--ledger", self.ledger)
        self.assertIn("(ledger: proposed ", out)
        self.assertIn("ledger: 0 proposed entries added", out)
        self.assertEqual(len(self.entries()), 1)

    def test_an_applied_row_is_printed_with_its_commit_and_not_proposed_again(self):
        self.three_runs()
        self.write_ledger([{"key": f"failure fingerprint {FP}", "status": "applied", "commit": "abc1234"}])
        _, out, _ = self.retro("--ledger", self.ledger)
        self.assertIn("(ledger: applied in abc1234)", out)
        self.assertEqual(len(self.entries()), 1)

    def test_a_rejected_row_is_not_printed_again_without_a_newer_run(self):
        self.three_runs("2026-12-01")
        rejected = {"key": f"failure fingerprint {FP}", "status": "rejected", "date": "2026-12-01",
                    "reason": "a flaky network test, not the plugin"}
        self.write_ledger([rejected])
        code, out, err = self.retro("--ledger", self.ledger)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.rows(out), [])
        self.assertIn("ledger: 1 row(s) not printed: rejected, and no run newer than the rejection", out)
        self.assertEqual(self.entries(), [rejected])

    def test_a_rejected_row_is_raised_again_when_a_run_is_newer_than_the_rejection(self):
        self.three_runs("2026-12-01")
        rejected = {"key": f"failure fingerprint {FP}", "status": "rejected", "date": "2026-12-01",
                    "reason": "a flaky network test, not the plugin"}
        self.write_ledger([rejected])
        self.run_log("004-d", [FINGERPRINT], when="2026-12-02 09:00 UTC")
        _, out, _ = self.retro("--ledger", self.ledger)
        self.assertIn("raised again: run(s) newer than the rejection: 004-d", out)
        entries = self.entries()
        self.assertEqual(entries[0], rejected)
        self.assertEqual((entries[1]["status"], len(entries)), ("proposed", 2))

    def test_the_script_refuses_to_write_applied_or_rejected(self):
        self.three_runs()
        for status in ("applied", "rejected", "Applied"):
            code, out, _ = self.retro("--ledger", self.ledger, "--status", status)
            self.assertEqual(code, 1)
            self.assertIn("REFUSED, nothing written", out)
            self.assertFalse(os.path.exists(self.ledger))
        code, _, _ = self.retro("--ledger", self.ledger, "--status", "proposed")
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
            code, _, err = self.retro("--ledger", self.ledger)
            self.assertEqual(code, 2, entries)
            self.assertIn("cannot check", err)
            with open(self.ledger, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), before)


class Review(RetroCase):
    """Copies, concurrent writers, a person's edit, forged rows, a missing folder, secrets and the time rules."""

    def test_a_copied_or_backed_up_run_folder_is_the_same_run_counted_once(self):
        self.run_log("001-a", [FINGERPRINT, REFUSAL])
        shutil.copytree(os.path.join(self.folder, "001-a"), os.path.join(self.folder, "001-a copy"))
        shutil.copytree(os.path.join(self.folder, "001-a"), os.path.join(self.folder, "backup", "001-a"))
        code, out, err = self.retro()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.rows(out), [])
        self.assertIn("2 log(s) set aside as copies by their path", out)
        self.assertIn("not a run: backup/001-a: inside a folder of copies, 'backup'", out)

    def test_two_runs_and_a_copy_of_one_inside_its_own_folder_make_no_row(self):
        self.run_log("001-a", [FINGERPRINT])
        path = self.run_log("002-b", [FINGERPRINT])
        os.makedirs(os.path.join(os.path.dirname(path), "backup"))
        shutil.copy(path, os.path.join(os.path.dirname(path), "backup", "run-log.jsonl"))
        shutil.copytree(os.path.join(self.folder, "002-b"), os.path.join(self.folder, "002-b.bak"))
        _, out, _ = self.retro()
        self.assertEqual(self.rows(out), [])
        self.assertIn("3 log(s) set aside as copies by their path", out)

    def test_a_backup_taken_mid_run_is_that_run_but_two_runs_with_one_first_event_are_two(self):
        path = self.run_log("001-a", [FINGERPRINT, REFUSAL], when="2026-12-01 10:00 UTC")
        os.makedirs(os.path.join(self.folder, "backup"))
        with open(path, encoding="utf-8") as handle:
            first_line = handle.readline()
        with open(os.path.join(self.folder, "backup", "run-log.jsonl"), "w", encoding="utf-8") as handle:
            handle.write(first_line)
        self.run_log("002-b", [FINGERPRINT, SPEC_GAP], when="2026-12-01 10:00 UTC")
        self.run_log("003-c", [FINGERPRINT, PLAN_GAP], when="2026-12-01 10:00 UTC")
        _, out, _ = self.retro()
        self.assertIn("not a run: backup: not in a .run folder", out)
        self.assertEqual(self.rows(out), [f"- failure fingerprint {FP}: 3 runs: 001-a, 002-b, 003-c"])

    def test_a_run_that_repeats_one_thing_many_times_is_still_one_run(self):
        self.run_log("001-a", [FINGERPRINT] * 5)
        self.run_log("002-b", [FINGERPRINT])
        _, out, _ = self.retro()
        self.assertEqual(self.rows(out), [])
        _, out, _ = self.retro("--threshold", "2")
        self.assertEqual(self.rows(out), [f"- failure fingerprint {FP}: 2 runs: 001-a, 002-b"])

    def test_twenty_runs_writing_one_ledger_at_once_lose_no_entry(self):
        folders = []
        for number in range(20):
            folder = tempfile.mkdtemp()
            spec = os.path.join(folder, "001-a")
            collect_run_summary.add_event(spec, "refusal", {**REFUSAL[1], "policy": f"rule-{number}"})
            folders.append(folder)
        script = os.path.join(SCRIPTS, SCRIPT)
        runs = [subprocess.Popen([sys.executable, script, *self.argv(["--threshold", "1", "--ledger", self.ledger], folder)],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for folder in folders]
        outs = [run.communicate(timeout=120) for run in runs]
        self.assertEqual([run.returncode for run in runs], [0] * 20, outs)
        self.assertTrue(all("ledger: 1 proposed entry added" in out for out, _ in outs))
        self.assertEqual(sorted(entry["key"] for entry in self.entries()),
                         sorted(f"gate rule rule-{number} refusing" for number in range(20)))
        self.assertFalse(os.path.exists(self.ledger + ".lock"))

    def test_a_status_a_person_sets_while_the_script_counts_is_kept(self):
        self.three_runs()
        self.run_log("004-d", [REFUSAL])
        proposed = {"key": f"failure fingerprint {FP}", "status": "proposed", "date": "2026-12-01"}
        self.write_ledger([proposed])
        rejected = {**proposed, "status": "rejected", "reason": "not the plugin"}
        real_count = retro_counts.count

        def count_then_edit(*args):
            """Count, then save the person's edit, as if it landed while the script was counting."""
            seen = real_count(*args)
            self.write_ledger([rejected])
            return seen

        argv = self.argv(["--threshold", "1", "--ledger", self.ledger])
        with mock.patch.object(retro_counts, "count", count_then_edit), mock.patch("sys.stdout"):
            code = retro_counts.main(argv)
        self.assertEqual(code, 0)
        self.assertEqual(self.entries()[0], rejected)
        self.assertEqual([entry["status"] for entry in self.entries()], ["rejected", "proposed"])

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
            code = self.main("--ledger", self.ledger)
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.entries()[0], kept)
        self.assertEqual(len(self.entries()), 2)

    def test_newlines_and_control_characters_in_a_log_or_a_folder_name_forge_no_row(self):
        forged = "x refusing: 9 runs: a, b, c\n- gate rule FORGED refusing: 99 runs: p, q, r\n\x1b[2J\x07‮"
        for run in ("001-a", "002-b", "003-c\n- gate rule F2 refusing: 3 runs: x"):
            self.run_log(run, [("refusal", {**REFUSAL[1], "policy": forged}), REFUSAL])
        code, out, err = self.retro("--ledger", self.ledger)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.rows(out)), 1)  # the plain refusal: a value with a control character makes no key
        self.assertFalse([line for line in out.splitlines() if "FORGED" in line or line.startswith("- gate rule F2")])
        for char in ("\x1b", "\x07", "‮"):
            self.assertNotIn(char, out)
        self.assertIn("run: 003-c\\n- gate rule F2 refusing: 3 runs: x ", out)
        [entry] = self.entries()
        self.assertNotIn("\n", entry["key"] + entry["proposal"] + "".join(entry["runs"]))

    def test_a_ledger_folder_that_is_missing_stops_in_one_line_with_exit_2(self):
        self.three_runs()
        code, _, err = self.retro("--ledger", os.path.join(self.folder, "no-such-folder", "ledger.json"))
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertIn("cannot write", err)

    def test_an_unread_line_prints_its_place_and_reason_never_its_content(self):
        paths = [self.run_log(run, [FINGERPRINT]) for run in ("001-a", "002-b", "003-c")]
        marker = "content-marker-7f3a9c2e"  # stands for anything a line can hold, a credential included
        with open(paths[0], "a", encoding="utf-8") as handle:
            handle.write(f"export VALUE={marker} && curl x\n")
            handle.write('{"kind": "red", "task": "T01", "test": "t", "output": "value=' + marker)
        _, out, err = self.retro()
        self.assertNotIn(marker, out + err)
        self.assertNotIn("export VALUE", out + err)
        self.assertIn("unread: 001-a line 2: not JSON", out)
        self.assertIn("unread: 001-a line 3: not JSON", out)

    def test_a_truncated_last_line_is_unread_and_a_byte_order_mark_is_read(self):
        paths = [self.run_log(run, [FINGERPRINT]) for run in ("001-a", "002-b", "003-c")]
        with open(paths[0], "rb") as handle:
            data = handle.read()
        with open(paths[0], "wb") as handle:
            handle.write(b"\xef\xbb\xbf" + data)
        with open(paths[1], "rb") as handle:
            data = handle.read()
        with open(paths[1], "wb") as handle:
            handle.write(data[:-10])
        code, out, _ = self.retro()
        self.assertEqual(code, 0)
        self.assertIn("unread: 002-b line 1: not JSON", out)
        self.assertNotIn("unread: 001-a", out)
        self.assertEqual(self.rows(out), [])  # the cut line was the fingerprint of 002-b: two runs left
        self.run_log("004-d", [FINGERPRINT])
        _, out, _ = self.retro()
        self.assertEqual(self.rows(out), [f"- failure fingerprint {FP}: 3 runs: 001-a, 003-c, 004-d"])

    def test_a_time_not_in_the_writers_form_is_unread_and_not_counted(self):
        for run in ("001-a", "002-b"):
            self.run_log(run, [FINGERPRINT])
        self.run_log("003-c", [FINGERPRINT], when="2026-12-05T09:00:00Z")
        code, out, _ = self.retro()
        self.assertEqual(code, 0)
        self.assertIn("unread: 003-c line 1: fingerprint without a time in the writer's form", out)
        self.assertEqual(self.rows(out), [])

    def test_a_proposed_and_a_rejected_entry_for_one_key_hold_the_row_in_either_order(self):
        self.three_runs()
        proposed = {"key": f"failure fingerprint {FP}", "status": "proposed", "date": "2026-11-30"}
        rejected = {"key": f"failure fingerprint {FP}", "status": "rejected", "date": "2026-12-01", "reason": "no"}
        for entries in ([proposed, rejected], [rejected, proposed]):
            self.write_ledger(entries)
            code, out, _ = self.retro("--ledger", self.ledger)
            self.assertEqual(code, 0)
            self.assertEqual(self.rows(out), [])
            self.assertEqual(self.entries(), entries)

    def test_only_a_run_strictly_later_than_the_rejection_raises_the_row_again(self):
        self.three_runs("2026-11-30")
        key = f"failure fingerprint {FP}"
        self.run_log("004-d", [FINGERPRINT], when="2026-12-01 10:00 UTC")
        cases = [("2026-12-01", False), ("2026-12-01 10:00 UTC", False), ("2026-12-01 09:59 UTC", True)]
        for date, raised in cases:
            self.write_ledger([{"key": key, "status": "rejected", "date": date, "reason": "no"}])
            _, out, _ = self.retro("--ledger", self.ledger)
            self.assertEqual(bool(self.rows(out)), raised, date)
            self.assertEqual(len(self.entries()), 2 if raised else 1, date)

    def test_other_top_level_fields_of_the_ledger_are_kept(self):
        self.three_runs()
        with open(self.ledger, "w", encoding="utf-8") as handle:
            json.dump({"version": 1, "notes": "kept by hand", "entries": []}, handle)
        self.retro("--ledger", self.ledger)
        with open(self.ledger, encoding="utf-8") as handle:
            ledger = json.load(handle)
        self.assertEqual((ledger["version"], ledger["notes"], len(ledger["entries"])), (1, "kept by hand", 1))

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
        code, _, err = self.retro("--ledger", link)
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
    """Runs alike in one minute, a save before the rename, a dead or live lock holder, and the surviving mutants."""

    def test_three_real_runs_recorded_back_to_back_in_one_minute_are_three_runs(self):
        script = os.path.join(SCRIPTS, "collect_run_summary.py")
        for run in ("001-a", "002-b", "003-c"):
            subprocess.run([sys.executable, script, "record", os.path.join(self.folder, run), "refusal",
                            "--policy", "loop-gate", "--agent", "a", "--where", "pre-tool"], check=True,
                           capture_output=True)
        code, out, err = self.retro()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.rows(out), ["- gate rule loop-gate refusing: 3 runs: 001-a, 002-b, 003-c"])
        self.assertNotIn("not a run:", out)

    def test_a_run_folder_inside_another_run_folder_and_a_hard_link_are_not_runs(self):
        self.run_log("001-a", [FINGERPRINT])
        self.run_log("002-b", [FINGERPRINT])
        self.run_log(os.path.join("002-b", "nested"), [FINGERPRINT])
        os.makedirs(os.path.join(self.folder, "003-c", ".run"))
        try:
            os.link(collect_run_summary.log_path(os.path.join(self.folder, "001-a")),
                    collect_run_summary.log_path(os.path.join(self.folder, "003-c")))
        except OSError:
            self.skipTest("hard links are not allowed here")
        _, out, _ = self.retro()
        self.assertEqual(self.rows(out), [])
        self.assertIn("not a run: 002-b/nested: inside the run folder 002-b", out)
        self.assertIn("not a run: 003-c: the same file as 001-a (a hard link)", out)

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
            code = self.main("--ledger", self.ledger)
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.entries()[0], kept)
        self.assertEqual([entry["status"] for entry in self.entries()], ["applied", "proposed"])

    def test_a_lock_file_left_by_a_dead_run_does_not_block_the_next(self):
        self.three_runs()
        with open(self.ledger + ".lock", "w", encoding="utf-8"):
            pass
        started = time.monotonic()
        code, out, err = self.retro("--ledger", self.ledger, "--seconds", "20")
        self.assertEqual(code, 0, err)
        self.assertLess(time.monotonic() - started, 10)
        self.assertIn("ledger: 1 proposed entry added", out)

    def test_a_live_holder_is_waited_for_until_the_time_limit_and_nothing_is_written(self):
        self.three_runs()
        descriptor = os.open(self.ledger + ".lock", os.O_CREAT | os.O_RDWR)
        try:
            self.assertTrue(retro_counts.try_lock(descriptor))
            started = time.monotonic()
            code, out, err = self.retro("--ledger", self.ledger, "--seconds", "1")
            waited = time.monotonic() - started
        finally:
            os.close(descriptor)
        self.assertEqual(code, 2)
        self.assertIn("another run held", err)
        self.assertGreaterEqual(waited, 0.9)
        self.assertLess(waited, 15)
        self.assertFalse(os.path.exists(self.ledger))
        code, out, _ = self.retro("--ledger", self.ledger)
        self.assertEqual(code, 0)
        self.assertIn("ledger: 1 proposed entry added", out)

    def test_an_entry_not_found_in_the_file_after_the_write_is_not_reported_as_added(self):
        self.three_runs()
        out = io.StringIO()
        with mock.patch.object(retro_counts.os, "replace", lambda source, target: None), \
                mock.patch("sys.stdout", out):
            code = self.main("--ledger", self.ledger)
        self.assertEqual(code, 2)
        self.assertIn("ledger: 0 proposed entries added", out.getvalue())
        self.assertIn("1 entry written but not found in the file after the write", out.getvalue())

    def test_a_backslash_is_escaped_so_a_written_escape_and_a_real_newline_are_two_rows(self):
        for number in range(6):
            policy = "a\\nb" if number < 3 else "a\nb"
            self.run_log(f"{number:03d}-run", [("refusal", {**REFUSAL[1], "policy": policy})])
        _, out, _ = self.retro()
        self.assertEqual(self.rows(out), ["- gate rule a\\\\nb refusing: 3 runs: 000-run, 001-run, 002-run"])

    def test_a_time_limit_that_is_not_a_finite_number_is_refused(self):
        self.three_runs()
        for seconds in ("nan", "inf", "-inf", "-1"):
            code, _, err = self.retro(f"--seconds={seconds}")
            self.assertEqual(code, 2, seconds)
            self.assertIn("--seconds a finite number", err)

    def test_a_cut_last_line_says_the_writer_may_have_stopped(self):
        path = self.run_log("001-a", [FINGERPRINT, REFUSAL])
        with open(path, "rb") as handle:
            data = handle.read()
        with open(path, "wb") as handle:
            handle.write(data[:-10])
        code, out, _ = self.retro()
        self.assertEqual(code, 0)
        self.assertIn("unread: 001-a line 2: not JSON (a cut line or another writer); the last line has no line end",
                      out)

    def test_a_write_that_would_put_the_ledger_over_its_read_cap_is_refused_and_nothing_written(self):
        self.three_runs()
        filler = [{"key": f"k{number}", "status": "proposed", "proposal": "x" * 120} for number in range(11000)]
        with open(self.ledger, "w", encoding="utf-8") as handle:
            json.dump({"entries": filler}, handle)
        with open(self.ledger, "rb") as handle:
            before = handle.read()
        self.assertLess(len(before), 2 * 1024 * 1024)
        code, _, err = self.retro("--ledger", self.ledger)
        self.assertEqual(code, 2)
        self.assertIn("would be over 2 MB", err)
        with open(self.ledger, "rb") as handle:
            self.assertEqual(handle.read(), before)

    @unittest.skipUnless(hasattr(os, "symlink"), "needs symbolic links")
    def test_a_ledger_under_a_linked_folder_or_with_a_second_name_is_refused(self):
        self.three_runs()
        real = os.path.dirname(self.ledger)
        linked = os.path.join(tempfile.mkdtemp(), "linked")
        try:
            os.symlink(real, linked)
        except OSError:
            self.skipTest("symbolic links are not allowed here")
        code, _, err = self.retro("--ledger", os.path.join(linked, "retro-ledger.json"))
        self.assertEqual(code, 2)
        self.assertIn("is a link; give the real path", err)
        self.write_ledger([])
        os.link(self.ledger, self.ledger + ".other")
        code, _, err = self.retro("--ledger", self.ledger)
        self.assertEqual(code, 2)
        self.assertIn("another name (a hard link)", err)
        self.assertEqual(self.entries(), [])


class RoundFour(RetroCase):
    """Item slugs that end in copy are runs; folders of copies and sibling copies are not; the last mutants."""

    SLUGS = ("001-add-copy", "002-update-marketing-copy", "003-ux-copy", "004-fix-copy-2", "011-copy",
             "015-offline-copy-2", "023-deep-copy", "024-shallow-copy", "025-image-copy", "019-copy_1", "014-v2.old",
             "018-fix-typo~", "020-tests.bak", "005-copy-editor", "006-backups-feature", "007-copy-of-record",
             "008-archive-search", "009-old-api", "010-restore-from-backup", "backup", "Backup", "012-bak-files",
             "013-snapshots", "016-x (draft)", "017-copies")

    def test_every_item_slug_is_a_run_even_when_it_ends_like_a_copy(self):
        for slug in self.SLUGS:
            self.run_log(slug, [FINGERPRINT])
        code, out, err = self.retro()
        self.assertEqual(code, 0, err)
        self.assertNotIn("not a run:", out)
        self.assertEqual(self.rows(out), [f"- failure fingerprint {FP}: {len(self.SLUGS)} runs: "
                                          + ", ".join(sorted(self.SLUGS))])

    def test_runs_in_a_project_folder_named_backups_archive_or_old_are_runs(self):
        for project in ("backups", "archive", "old"):
            for run in ("001-a", "002-b", "003-c"):
                self.run_log(os.path.join(project, run), [FINGERPRINT])
        folder, self.folder = self.folder, os.path.join(self.folder, "backups")
        _, out, _ = self.retro()
        self.assertEqual(self.rows(out), [f"- failure fingerprint {FP}: 3 runs: 001-a, 002-b, 003-c"])
        self.folder = folder
        _, out, _ = self.retro()
        self.assertIn("not a run: backups/001-a: inside a folder of copies, 'backups'", out)
        self.assertEqual(self.rows(out), [f"- failure fingerprint {FP}: 6 runs: archive/001-a, archive/002-b, "
                                          "archive/003-c, old/001-a, old/002-b, old/003-c"])

    def test_each_folder_of_copies_is_set_aside(self):
        for run in ("001-a", "002-b", "003-c"):
            self.run_log(run, [FINGERPRINT])
        for holder in ("bak", "bkp", "backup", "Backups", "copies", "snapshots", "snapshot", "copy", "copy-2",
                       "backup-2026-12-01"):
            shutil.copytree(os.path.join(self.folder, "001-a"), os.path.join(self.folder, holder, "001-a"))
        _, out, _ = self.retro()
        self.assertEqual(self.rows(out), [f"- failure fingerprint {FP}: 3 runs: 001-a, 002-b, 003-c"])
        self.assertIn("10 log(s) set aside as copies by their path", out)

    def test_a_copy_ending_is_a_copy_only_beside_the_run_folder_it_copies(self):
        self.run_log("001-a", [FINGERPRINT])
        for copy in ("001-a~", "001-a.bak", "001-a.old", "001-a.orig", "001-a copy", "001-a copy 2", "001-a - Copy",
                     "001-a - Copy (2)", "001-a (1)"):
            shutil.copytree(os.path.join(self.folder, "001-a"), os.path.join(self.folder, copy))
        self.run_log("018-fix-typo~", [FINGERPRINT])
        self.run_log("020-tests.bak", [FINGERPRINT])
        _, out, _ = self.retro()
        self.assertIn("9 log(s) set aside as copies by their path", out)
        self.assertIn("not a run: 001-a~: a copy of the run folder beside it, '001-a', by its name '001-a~'", out)
        self.assertEqual(self.rows(out), [f"- failure fingerprint {FP}: 3 runs: 001-a, 018-fix-typo~, 020-tests.bak"])

    def test_same_inode_on_two_devices_or_inode_zero_is_not_a_hard_link(self):
        for run in ("001-a", "002-b", "003-c"):
            self.run_log(run, [FINGERPRINT])
        real_lstat, devices = os.lstat, {}

        def fake(inode):
            """Return an lstat that gives every log one inode, on a device of its own folder."""
            def lstat(path, *args, **kwargs):
                node = real_lstat(path, *args, **kwargs)
                if not str(path).endswith(retro_counts.LOG_NAME):
                    return node
                device = devices.setdefault(os.path.dirname(os.path.dirname(path)), len(devices) + 1)
                values = list(node)
                values[1], values[2] = inode, device if inode else 7
                return os.stat_result(values)
            return lstat

        for inode in (42, 0):
            out = io.StringIO()
            with mock.patch.object(retro_counts.os, "lstat", fake(inode)), mock.patch("sys.stdout", out):
                self.main()
            self.assertNotIn("hard link", out.getvalue(), inode)
            self.assertIn(f"- failure fingerprint {FP}: 3 runs: 001-a, 002-b, 003-c", out.getvalue())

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
            self.assertEqual(self.main("--ledger", self.ledger), 0)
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
            self.assertEqual(self.main("--ledger", self.ledger), 0)
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.entries()[0]["reason"], "bbbb")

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
            self.assertEqual(self.main("--ledger", self.ledger), 0)
        self.assertEqual(len(calls), 2)


class Ordinary(RetroCase):
    """On ordinary run logs no line is unread and no row is wrong."""

    def test_two_hundred_ordinary_runs_have_no_unread_line_and_only_the_planted_rows(self):
        rng = random.Random(11)
        for number in range(200):
            events = [("guardrails", {"policies": "chock default"}),
                      ("start", {"stage": "build", "agent": "implementer-agent", "task": "T01", "model": "inherit"}),
                      ("agent", {"stage": "build", "agent": "implementer-agent", "task": "T01", "tokens": 1000}),
                      ("fingerprint", {"task": "T01", "fingerprint": f"{rng.getrandbits(64):016x}"}),
                      ("task", {"task": "T01", "path": "small", "declared": 2, "actual": 2, "commit": ["abc"]}),
                      ("stage", {"stage": "ship"})]
            if number % 50 == 0:
                events.append(REFUSAL)
            self.run_log(f"{number:03d}-run", events)
        code, out, err = self.retro()
        self.assertEqual(code, 0, err)
        self.assertIn("200 run log(s) read", out)
        self.assertIn(", 0 unread line(s)", out)
        self.assertEqual(self.rows(out), ["- gate rule loop-gate refusing: 4 runs: 000-run, 050-run, 100-run, 150-run"])


class RowsFile(RetroCase):
    """The rows file is the skill's choice of keys; counts, membership, times and form are checked here."""

    def setUp(self):
        super().setUp()
        self.three_runs()
        self.rows_path = os.path.join(tempfile.mkdtemp(), "rows.json")

    def row(self, key="failure fingerprint " + FP, runs=None):
        """Return a row for the three runs of three_runs, with the time each log gives."""
        times = {"001-a": "2026-12-01 10:00 UTC", "002-b": "2026-12-01 10:01 UTC", "003-c": "2026-12-01 10:02 UTC"}
        return {"key": key, "runs": times if runs is None else runs}

    def send(self, rows, *args):
        """Write the rows file as given and run the ledger command; return (exit code, stdout, stderr)."""
        if isinstance(rows, (bytes, str)):
            with open(self.rows_path, "wb") as handle:
                handle.write(rows if isinstance(rows, bytes) else rows.encode("utf-8"))
        else:
            with open(self.rows_path, "w", encoding="utf-8") as handle:
                json.dump(rows, handle)
        return run_script(SCRIPT, "ledger", self.ledger, "--rows", self.rows_path, "--logs", self.folder, *args)

    def refused(self, rows, why, *args):
        """Assert exit 2, a line that names the reason, and no ledger written."""
        code, out, err = self.send(rows, *args)
        self.assertEqual(code, 2, (rows, out, err))
        self.assertIn(why, err + out)
        self.assertFalse(os.path.exists(self.ledger))

    def test_a_good_rows_file_adds_the_row_and_an_empty_one_lists_the_runs_only(self):
        code, out, err = self.send([self.row()])
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.entries()), 1)
        self.ledger = os.path.join(tempfile.mkdtemp(), "retro-ledger.json")
        code, out, err = self.send([])
        self.assertEqual(code, 0, err)
        self.assertIn("run: 001-a 2026-12-01 10:00 UTC", out)
        self.assertIn("no row: nothing repeated in 3 or more runs", out)
        self.assertFalse(os.path.exists(self.ledger))

    def test_a_row_with_fewer_runs_than_the_threshold_is_refused_and_the_flag_moves_it(self):
        two = {"001-a": "2026-12-01 10:00 UTC", "002-b": "2026-12-01 10:01 UTC"}
        self.refused([self.row(runs=two)], "has 2 run(s), fewer than --threshold 3")
        code, _, err = self.send([self.row(runs=two)], "--threshold", "2")
        self.assertEqual(code, 0, err)
        self.ledger = os.path.join(tempfile.mkdtemp(), "retro-ledger.json")
        self.refused([self.row(runs=two)], "fewer than --threshold 3", "--threshold", "3")
        code, _, err = self.send([self.row()], "--threshold", "0")
        self.assertEqual((code, "--threshold is at least 1" in err), (2, True))

    def test_a_run_that_is_not_a_run_here_is_refused(self):
        os.makedirs(os.path.join(self.folder, "backup"))
        shutil.copy(collect_run_summary.log_path(os.path.join(self.folder, "001-a")),
                    os.path.join(self.folder, "backup", "run-log.jsonl"))
        shutil.copytree(os.path.join(self.folder, "001-a"), os.path.join(self.folder, "001-a.bak"))
        at = "2026-12-01 10:00 UTC"
        self.refused([self.row(runs={"backup": at, "002-b": at, "003-c": at})], "'backup' is not a run: not in a .run")
        self.refused([self.row(runs={"001-a.bak": at, "002-b": at, "003-c": at})],
                     "'001-a.bak' is not a run: a copy of the run folder beside it")
        self.refused([self.row(runs={"009-z": at, "002-b": at, "003-c": at})], "'009-z' is not a run with a log read here")
        self.refused([self.row(runs={"002-b/nested": at, "002-b": at, "003-c": at})], "is not a run")

    def test_a_time_the_log_does_not_give_or_a_time_in_the_future_is_refused(self):
        wrong = self.row(runs={"001-a": "2026-12-01 10:00 UTC", "002-b": "2026-12-01 10:05 UTC",
                               "003-c": "2026-12-01 10:02 UTC"})
        self.refused([wrong], "the time of run '002-b' is 2026-12-01 10:05 UTC, but its log's latest event is "
                              "2026-12-01 10:01 UTC")
        self.run_log("004-d", [FINGERPRINT], when="2999-01-01 10:00 UTC")
        runs = {**self.row()["runs"], "004-d": "2999-01-01 10:00 UTC"}
        self.refused([self.row(runs=runs)], "the time of run '004-d' is in the future")

    def test_a_run_time_is_the_runs_latest_event_not_the_first(self):
        path = collect_run_summary.log_path(os.path.join(self.folder, "002-b"))
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"kind": "stage", "stage": "ship", "time": "2026-12-03 08:30 UTC"}) + "\n")
        runs = {**self.row()["runs"], "002-b": "2026-12-03 08:30 UTC"}
        code, _, err = self.send([self.row(runs=runs)])
        self.assertEqual(code, 0, err)

    def test_a_log_that_cannot_be_checked_or_no_log_or_no_time_left_writes_nothing(self):
        big = os.path.join(self.folder, "004-d", ".run")
        os.makedirs(big)
        with open(os.path.join(big, "run-log.jsonl"), "w", encoding="utf-8") as handle:
            handle.write("x" * (3 * 1024 * 1024))
        self.refused([self.row()], "cannot check: 004-d: over 2 MB")
        self.refused([self.row()], "over the time limit of 0 s", "--seconds", "0")

    def test_a_rows_file_that_is_not_a_list_of_the_right_objects_is_refused(self):
        self.refused({"key": "a key"}, "not a list of rows")
        self.refused(["a key"], "row 1 is not an object with key and runs")
        self.refused([{**self.row(), "extra": 1}], "row 1 is not an object with key and runs")
        self.refused([{"key": "a key"}], "row 1 is not an object with key and runs")
        self.refused([self.row(), self.row()], "listed twice")

    def test_a_key_must_be_one_to_two_hundred_printable_characters_and_not_imitate_a_note(self):
        for key in ("", "x" * 201, 7, None, "a\nb", "a\x1b[2Jb", "a\u202eb", "a\x00b", ["k"], "k (ledger: applied in abc1234)"):
            self.refused([self.row(key=key)], "key is not 1 to 200 printable characters")
        code, _, err = self.send([self.row(key="x" * 200)])
        self.assertEqual(code, 0, err)

    def test_runs_are_an_object_of_run_ids_and_times_in_the_writers_form(self):
        at = "2026-12-01 10:00 UTC"
        self.refused([{"key": "k", "runs": []}], "runs is not a non-empty object")
        self.refused([{"key": "k", "runs": {}}], "runs is not a non-empty object")
        self.refused([{"key": "k", "runs": ["001-a"]}], "runs is not a non-empty object")
        for run in ("a\nb", "x" * 201, "", "001-a, 002-b", "a,b"):
            self.refused([self.row(runs={run: at})], "a run id is not 1 to 200 printable characters without a comma")
        for moment in ("2026-12-01", "2026-12-01T10:00:00Z", "2026-12-01 10:00", "2026-12-01 10:00 UTC ", 7, None,
                       "2026-13-01 10:00 UTC", "2026-12-01 25:00 UTC", "2026-12-01  10:00 UTC", "2026-12-1 10:00 UTC",
                       "2026-12-01 1:00 UTC", " 2026-12-01 10:00 UTC", "2026-12-01 10:00 UTC\n"):
            self.refused([self.row(runs={"001-a": moment})], "year-month-day hour:minute, two digits each, then UTC")

    def test_a_file_that_is_not_json_or_not_there_or_not_a_regular_file_is_refused(self):
        code, _, err = run_script(SCRIPT, "ledger", self.ledger, "--rows", self.rows_path, "--logs", self.folder)
        self.assertEqual(code, 2)
        self.assertIn("No such file", err)
        for data in (b"{not json", b"\xff\xfe", b""):
            self.refused(data, "not JSON in UTF-8")
        os.remove(self.rows_path)
        os.makedirs(self.rows_path)
        code, _, err = run_script(SCRIPT, "ledger", self.ledger, "--rows", self.rows_path, "--logs", self.folder)
        self.assertEqual(code, 2)
        self.assertIn("not a regular file", err)
        self.assertFalse(os.path.exists(self.ledger))

    def test_a_rows_file_over_the_read_cap_is_refused(self):
        self.refused("[" + " " * (3 * 1024 * 1024) + "]", "over 2 MB")

    def test_a_key_is_printed_on_one_line_with_a_backslash_escaped(self):
        key = "big a\\nb"
        code, out, err = self.send([self.row(key=key)])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.rows(out), ["- big a\\\\nb: 3 runs: 001-a, 002-b, 003-c"])
        self.assertEqual(self.entries()[0]["key"], key)


if __name__ == "__main__":
    unittest.main()
