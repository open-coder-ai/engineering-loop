"""W3-10: retro_counts.py keeps the ledger append-only. It records the entry count and digest it last wrote in the
loop's home; a ledger that is shorter, or whose earlier entries differ, is refused (exit 2) with a named reason, so a
reset, stash, clean, hard link or computed-path write that changed it is seen where the ledger is read."""
import json
import os
import tempfile

from helpers import run_script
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
        return run_script("retro_counts.py", self.folder, *args, env={**self.env, **(env or {})})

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

    def test_a_persons_edit_is_accepted_by_their_own_step_and_not_by_an_agents(self):
        self.three()
        entries = self.entries()
        entries[0] = {**entries[0], "status": "rejected", "date": "2026-12-09", "reason": "not needed"}
        self.write_ledger(entries)
        agent = {"CLAUDECODE": "1"}
        code, out, _ = run_script("retro_counts.py", "accept-ledger", self.ledger, env={**self.env, **agent})
        self.assertEqual(code, 1, out)
        self.assertEqual(self.add_run()[0], 2)
        code, out, err = run_script("retro_counts.py", "accept-ledger", self.ledger, env={**self.env, **PERSON})
        self.assertEqual(code, 0, (out, err))
        self.assertEqual(self.add_run()[0], 0)
        self.assertEqual(self.entries()[0]["status"], "rejected")
        self.assertEqual(len(self.entries()), 5)  # the refused run's row too

    def test_the_record_holds_counts_and_a_digest_and_no_entry_text(self):
        self.three()
        with open(os.path.join(self.home, "retro-ledger-seen.json"), encoding="utf-8") as handle:
            record = json.load(handle)
        (held,) = record.values()
        self.assertEqual(set(held), {"entries", "digest"})
        self.assertEqual(held["entries"], 3)
