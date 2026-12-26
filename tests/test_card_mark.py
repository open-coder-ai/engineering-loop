"""A run of the tests that print the setup card leaves no mark under the session the developer runs them in.

The mark lies in the temporary folder, named by the session's id, and the plugin's stop hook reads it: a mark under
a live id has that session told to show a card nobody was offered."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS
from test_records_place import CARD_SESSION

sys.path.insert(0, SCRIPTS)
import onboard_card_seen as seen  # noqa: E402

TESTS = os.path.dirname(os.path.abspath(__file__))
LIVE = "the-developers-own-session"
PRINT_A_CARD = (  # one test of each module that shows the card
    "test_onboard_card.Full.test_a_folder_that_is_no_repository_yet",
    "test_onboard_changes.Full.test_the_changed_lines_and_the_words_for_the_setup_line",
    "test_records_place.Spelled.test_from_the_card_to_the_first_step",
    "test_records_owner.LeftOut.test_a_gitignore_that_shows_every_folder_sends_a_new_setup_beside_the_project",
    "test_records_full.Beside.test_a_new_setup_for_the_full_path_lies_beside_the_project",
    "test_records_edges.Doubt.test_the_answer_copied_gives_it_notes_of_its_own",
)


class CardMark(unittest.TestCase):
    """The card's tests run under a session id of their own, from the fixture they share."""

    def test_no_card_is_marked_under_the_session_the_tests_are_run_in(self):
        with tempfile.TemporaryDirectory() as temporary:
            env = {**os.environ, "TMPDIR": temporary, "TEMP": temporary, "TMP": temporary,
                   "CLAUDE_CODE_SESSION_ID": LIVE}
            done = subprocess.run([sys.executable, "-m", "unittest", *PRINT_A_CARD], cwd=TESTS, env=env,
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
            self.assertEqual(done.returncode, 0, done.stderr)
            with mock.patch.object(tempfile, "tempdir", temporary):
                self.assertFalse(os.path.exists(seen.place(LIVE)), "a card was marked under the live session")
                self.assertTrue(os.path.exists(seen.place(CARD_SESSION)), "no card was marked: nothing was proved")


if __name__ == "__main__":
    unittest.main()
