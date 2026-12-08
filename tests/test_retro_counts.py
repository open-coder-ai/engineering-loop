"""Tests for retro_counts.py: rows repeated across run logs, unread lines, the ledger and its re-raise rule."""
import json
import os
import random
import sys
import tempfile
import time
import unittest

from helpers import SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)
import collect_run_summary  # noqa: E402

SCRIPT = "retro_counts.py"
FP = "0f1e2d3c4b5a6978"


class RetroCase(unittest.TestCase):
    """A folder of spec folders, each with a run log written by collect_run_summary.py itself."""

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.ledger = os.path.join(tempfile.mkdtemp(), "retro-ledger.json")

    def run_log(self, run, events, when="2026-12-01 10:00 UTC"):
        """Write one run's log with the real writer, then set every event's time; return the log path."""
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

    def retro(self, *args):
        """Run the script on the folder; return (exit code, stdout, stderr)."""
        return run_script(SCRIPT, self.folder, *args)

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

    def three_runs(self, when="2026-12-01 10:00 UTC"):
        """Write three runs that share one fingerprint."""
        for run in ("001-a", "002-b", "003-c"):
            self.run_log(run, [FINGERPRINT], when=when)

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
        self.three_runs("2026-12-01 10:00 UTC")
        rejected = {"key": f"failure fingerprint {FP}", "status": "rejected", "date": "2026-12-01",
                    "reason": "a flaky network test, not the plugin"}
        self.write_ledger([rejected])
        code, out, err = self.retro("--ledger", self.ledger)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.rows(out), [])
        self.assertIn("ledger: 1 row(s) not printed: rejected, and no run newer than the rejection", out)
        self.assertEqual(self.entries(), [rejected])

    def test_a_rejected_row_is_raised_again_when_a_run_is_newer_than_the_rejection(self):
        self.three_runs("2026-12-01 10:00 UTC")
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


if __name__ == "__main__":
    unittest.main()
