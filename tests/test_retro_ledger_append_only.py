"""W3-10: retro_counts.py keeps the ledger append-only. It records the entry count and digest it last wrote in the
loop's home; a ledger that is shorter, or whose earlier entries differ, is refused (exit 2) with a named reason, so a
reset, stash, clean, hard link or computed-path write that changed it is seen where the ledger is read."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

from helpers import SCRIPTS, run_script
from test_retro_counts import FP, RetroCase

PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}


class AppendOnly(RetroCase):
    """Three runs of three different fingerprints, added to the ledger one at a time."""

    def setUp(self):
        super().setUp()
        self.home = tempfile.mkdtemp()
        self.env = {"ENGINEERING_LOOP_HOME": self.home}
        self.count = 0

    def add_run(self):
        """Add one run with a fingerprint of its own and run the script; return (exit code, out, err)."""
        self.count += 1
        self.run_log(f"00{self.count}-x", [("fingerprint", {"task": "T01", "fingerprint": f"{FP[:-1]}{self.count}"})])
        return self.retro("--threshold", "1", "--ledger", self.ledger)

    def retro(self, *args, env=None):
        return run_script("retro_counts.py", *self.argv(args), env={**self.env, **(env or {})})

    def three(self):
        for _ in range(3):
            code, _, err = self.add_run()
            self.assertEqual(code, 0, err)
        self.assertEqual(len(self.entries()), 3)

    def test_a_normal_append_passes(self):
        self.three()

    def test_a_tail_truncation_is_refused_with_a_named_reason(self):
        self.three()
        self.write_ledger(self.entries()[:2])
        code, _, err = self.add_run()
        self.assertEqual(code, 2)
        self.assertIn("ledger shortened", err)
        self.assertEqual(len(self.entries()), 2)  # nothing written over it

    def test_a_middle_edit_is_refused_with_a_named_reason(self):
        self.three()
        entries = self.entries()
        entries[1] = {**entries[1], "status": "applied", "commit": "abc1234"}
        self.write_ledger(entries)
        code, _, err = self.add_run()
        self.assertEqual(code, 2)
        self.assertIn("ledger changed", err)

    def test_a_deleted_ledger_is_refused(self):
        self.three()
        os.remove(self.ledger)
        code, _, err = self.add_run()
        self.assertEqual(code, 2)
        self.assertIn("ledger shortened", err)

    def test_a_ledger_the_record_has_not_seen_passes(self):
        self.write_ledger([])
        code, _, err = self.add_run()
        self.assertEqual(code, 0, err)

    def accept_at_terminal(self, typed, env=None):
        """Run accept-ledger with a controlling terminal, as a person's own terminal gives, and type an answer."""
        import pty
        import select
        pid, master = pty.fork()
        if pid == 0:
            os.execve(sys.executable, [sys.executable, os.path.join(SCRIPTS, "retro_counts.py"), "accept-ledger",
                                       self.ledger], {**os.environ, **self.env, **PERSON, **(env or {})})
        out = b""
        while b"typing that number" not in out:
            if not select.select([master], [], [], 20)[0]:
                break
            try:
                out += os.read(master, 4096)
            except OSError:  # the child ended: what it printed is the answer
                break
        os.write(master, typed.encode() + b"\n")
        while select.select([master], [], [], 5)[0]:
            try:
                data = os.read(master, 4096)
            except OSError:
                break
            if not data:
                break
            out += data
        _, status = os.waitpid(pid, 0)
        os.close(master)
        return os.waitstatus_to_exitcode(status), out.decode(errors="replace")

    def edited(self):
        """Settle the first entry as a person would, by editing the file; return the number of entries."""
        entries = self.entries()
        entries[0] = {**entries[0], "status": "rejected", "date": "2026-12-09", "reason": "not needed"}
        self.write_ledger(entries)
        return len(entries)

    def record(self):
        with open(os.path.join(self.home, "retro-ledger-seen.json"), encoding="utf-8") as handle:
            return handle.read()

    def test_accept_ledger_needs_a_terminal_and_the_entry_count(self):
        self.three()
        count, before = self.edited(), self.record()
        for env in ({}, {"CLAUDECODE": "1"}):  # no terminal (a person's env, and an agent's): refused, unchanged
            code, out, _ = run_script("retro_counts.py", "accept-ledger", self.ledger, env={**self.env, **PERSON, **env})
            self.assertIn(code, (1, 2), out)
            self.assertEqual(self.record(), before)
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "retro_counts.py"), "accept-ledger", self.ledger],
                              input=f"{count}\n", capture_output=True, text=True, check=False, start_new_session=True,
                              env={**os.environ, **self.env, **PERSON})
        self.assertEqual(done.returncode, 2)  # the count piped on stdin is no terminal
        self.assertIn("needs a person at a terminal", done.stdout)
        self.assertEqual(self.record(), before)
        self.assertEqual(self.add_run()[0], 2)  # still refused

    @unittest.skipIf(os.name == "nt", "needs a pseudo-terminal")
    def test_a_person_at_a_terminal_who_types_the_count_accepts_the_edit(self):
        self.three()
        count = self.edited()
        code, out = self.accept_at_terminal(str(count + 1))
        self.assertEqual(code, 2, out)
        self.assertIn("not the ledger's entry count", out)
        self.assertEqual(self.add_run()[0], 2)
        count = len(self.entries())
        code, out = self.accept_at_terminal(str(count))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.add_run()[0], 0)
        self.assertEqual(self.entries()[0]["status"], "rejected")

    def test_remember_refuses_a_changed_ledger_unless_a_person_confirmed(self):
        import retro_counts
        self.three()
        entries = self.entries()[:2]
        with unittest.mock.patch.dict(os.environ, self.env), self.assertRaises(SystemExit):
            retro_counts.remember(self.ledger, entries)
        self.assertEqual(json.loads(self.record())[os.path.realpath(self.ledger)]["entries"], 3)

    def test_a_ledger_is_checked_where_it_is_read_even_when_a_log_could_not_be_checked(self):
        self.three()
        self.write_ledger(self.entries()[:2])
        os.makedirs(os.path.join(self.folder, "009-bad", ".run"))
        with open(os.path.join(self.folder, "009-bad", ".run", "run-log.jsonl"), "w", encoding="utf-8") as handle:
            handle.write("not json\n")
        code, _, err = self.retro("--threshold", "1", "--ledger", self.ledger)
        self.assertEqual(code, 2)
        self.assertIn("ledger shortened", err)

    def test_two_ledgers_written_at_once_both_keep_their_record(self):
        other = os.path.join(tempfile.mkdtemp(), "retro-ledger.json")
        folders = []
        for number in range(6):
            folder = tempfile.mkdtemp()
            self.folder = folder
            self.run_log("001-a", [("fingerprint", {"task": "T01", "fingerprint": f"{FP[:-1]}{number}"})])
            folders.append(folder)
        runs = [subprocess.Popen([sys.executable, os.path.join(SCRIPTS, "retro_counts.py"),
                                  *self.argv(["--threshold", "1", "--ledger", ledger], folder)],
                                 env={**os.environ, **self.env}, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
                for index, folder in enumerate(folders) for ledger in [self.ledger if index % 2 else other]]
        for run in runs:
            _, err = run.communicate(timeout=120)
            self.assertEqual(run.returncode, 0, err)
        record = json.loads(self.record())
        self.assertEqual(sorted(held["entries"] for held in record.values()), [3, 3])

    def test_the_record_holds_counts_and_a_digest_and_no_entry_text(self):
        self.three()
        with open(os.path.join(self.home, "retro-ledger-seen.json"), encoding="utf-8") as handle:
            record = json.load(handle)
        (held,) = record.values()
        self.assertEqual(set(held), {"entries", "digest"})
        self.assertEqual(held["entries"], 3)
