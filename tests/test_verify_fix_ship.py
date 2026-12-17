"""VERIFY-FIX V11: ship's scrub reads what a copied file adds, also when the baseline already held that file."""
import os
import sys
import unittest

import test_ship_folder as ship_tests
from helpers import SCRIPTS, run_script
from test_verify_folder import put

sys.path.insert(0, SCRIPTS)
import ship_scrub  # noqa: E402
import verify_folder  # noqa: E402

FAKE = "gh" + "p_" + "FAKE" * 9 + "\n"  # shaped like a token, plainly not one
OLD = "gh" + "p_" + "OLDX" * 9 + "\n"


class CopiedFile(ship_tests.Ship):
    """run-summary.md is copied into the handoff; the baseline held it before this run."""

    def snapshot(self):
        """Take a snapshot as the person does: it is a step the app's permission prompt or a person's terminal runs."""
        code, out, err = run_script("folder_backend.py", "--state", self.state, "snapshot", self.folder,
                                    env={"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""})
        self.assertEqual((code, err), (0, ""), out)

    def latest(self):
        """Return the newest snapshot number, as text."""
        with open(os.path.join(self.state, "log.jsonl"), encoding="utf-8") as log:
            return str(len(log.read().splitlines()))

    def reship_with(self, text):
        """Make the baseline hold the spec folder as it is; verify a later snapshot; write text into run-summary.md after
        it, as ship's own stage files are written after verify; then ship."""
        self.snapshot()
        self.base = self.latest()
        put(os.path.join(self.folder, "a.txt"), "one\ntwo\nthree\nfour\n")
        self.snapshot()
        self.write_record()
        put(os.path.join(self.spec, "run-summary.md"), text)
        return self.ship()

    def test_a_token_added_to_a_file_the_baseline_held_is_refused_and_nothing_is_written(self):
        code, out, err = self.reship_with("# Run summary\n\n" + FAKE)
        self.assertEqual(code, 2, out)
        self.assertIn("secret", err)
        self.assertFalse(os.path.exists(os.path.join(self.target, "run-summary.md")), "the token reached the handoff")

    def test_a_token_the_baseline_file_already_held_is_not_new(self):
        put(os.path.join(self.spec, "run-summary.md"), "# Run summary\n\n" + OLD)
        code, out, err = self.reship_with("# Run summary\n\n" + OLD + "one more clean line\n")
        self.assertEqual((code, err), (0, ""), out)

    def test_a_second_token_beside_an_old_one_is_refused(self):
        put(os.path.join(self.spec, "run-summary.md"), "# Run summary\n\n" + OLD)
        code, out, err = self.reship_with("# Run summary\n\n" + OLD + FAKE)
        self.assertEqual(code, 2, out)
        self.assertIn("secret", err)

    def test_a_clean_file_the_baseline_held_ships(self):
        code, out, err = self.reship_with("# Run summary\n\nall requirements passed\n")
        self.assertEqual((code, err), (0, ""), out)

    def test_a_token_in_a_file_the_baseline_did_not_hold_is_still_refused(self):
        os.remove(os.path.join(self.spec, "run-summary.md"))
        self.snapshot()
        self.base = self.latest()
        put(os.path.join(self.folder, "a.txt"), "one\ntwo\nthree\nfour\n")
        self.snapshot()
        self.write_record()
        put(os.path.join(self.spec, "run-summary.md"), "# Run summary\n\n" + FAKE)
        code, _, err = self.ship()
        self.assertEqual(code, 2)
        self.assertIn("secret", err)


class Scrub(unittest.TestCase):
    """ship_scrub.scrub on its own: the spec folder's copied files against the baseline's text of them."""

    WHERE = "specs/001"
    BEFORE = {"specs/001/run-summary.md": {"mode": 420}}

    def scrub(self, new, old):
        """Scrub one copied run-summary.md whose baseline text is old (None: unreadable)."""
        ship_scrub.scrub([], {"run-summary.md": new.encode()}, self.BEFORE, self.WHERE, "handoff",
                         lambda rel: None if old is None else old.encode())

    def test_a_token_added_to_a_file_the_baseline_held_is_refused(self):
        with self.assertRaises(verify_folder.Cannot) as caught:
            self.scrub("# Run summary\n\n" + FAKE, "# Run summary\n")
        self.assertIn("secret", str(caught.exception))
        self.assertIn("run-summary.md", str(caught.exception))

    def test_a_token_the_baseline_file_held_is_not_new(self):
        self.scrub("# Run summary\n\n" + OLD + "a clean line\n", "# Run summary\n\n" + OLD)

    def test_a_second_token_beside_an_old_one_is_refused(self):
        with self.assertRaises(verify_folder.Cannot):
            self.scrub("# Run summary\n\n" + OLD + FAKE, "# Run summary\n\n" + OLD)

    def test_a_clean_file_the_baseline_held_passes(self):
        self.scrub("# Run summary\n\nall passed\n", "# Run summary\n")

    def test_a_baseline_text_that_cannot_be_read_reads_the_whole_file_as_new(self):
        with self.assertRaises(verify_folder.Cannot):
            self.scrub("# Run summary\n\n" + FAKE, None)

    def test_a_file_the_baseline_did_not_hold_is_read_whole(self):
        with self.assertRaises(verify_folder.Cannot):
            ship_scrub.scrub([], {"run-summary.md": FAKE.encode()}, {}, self.WHERE, "handoff", lambda rel: b"")
        ship_scrub.scrub([], {"run-summary.md": b"clean\n"}, {}, self.WHERE, "handoff", lambda rel: b"")
