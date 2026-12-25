"""The light run's setup question when the specs folder saved for a project, and its parent, were deleted."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "plugins", "engineering-loop", "scripts"))

import lean_open  # noqa: E402
import lean_setup  # noqa: E402
import lean_show  # noqa: E402
import loop_paths  # noqa: E402
import onboard_short  # noqa: E402

NAMED = "[user]\n\tname = Pat\n\temail = test@example.com\n"
UNNAMED = "[user]\n\tuseConfigOnly = true\n"


class Gone(unittest.TestCase):
    """A project whose saved specs folder, parent included, is not on disk."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.top = os.path.realpath(temp.name)
        self.root = os.path.join(self.top, "project")
        os.mkdir(self.root)
        self.assertEqual(loop_paths.run_git(self.root, "init", "-q")[0], 0)
        self.specs = os.path.join(self.top, "deleted", "project-specs")

    def account(self, text):
        """Make git's global config hold this text for the rest of the test."""
        config = os.path.join(self.top, "gitconfig")
        with open(config, "w", encoding="utf-8") as handle:
            handle.write(text)
        names = {name: value for name, value in os.environ.items()
                 if not name.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_")) and name != "EMAIL"}
        patch = mock.patch.dict(os.environ, {**names, "GIT_CONFIG_GLOBAL": config, "GIT_CONFIG_NOSYSTEM": "1"},
                                clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def saved(self, source):
        """Make the loop's links answer with the deleted folder, from this source."""
        patch = mock.patch.object(loop_paths, "locate", return_value={"specs": self.specs, "source": source})
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_named_person_is_not_told_git_does_not_know_them(self):
        self.account(NAMED)
        self.assertFalse(onboard_short.no_identity(self.root, self.specs))

    def test_a_person_git_cannot_name_is_still_told(self):
        self.account(UNNAMED)
        self.assertTrue(onboard_short.no_identity(self.root, self.specs))

    def test_the_folder_saved_for_this_project_is_said_to_be_gone(self):
        self.saved("saved for this repo")
        self.assertEqual(lean_setup.gone(self.root), " (the folder saved for this project is gone)")

    def test_a_folder_that_is_there_or_was_never_saved_for_it_is_not(self):
        self.saved("saved default")
        self.assertEqual(lean_setup.gone(self.root), "")
        os.makedirs(self.specs)
        self.saved("saved for this repo")
        self.assertEqual(lean_setup.gone(self.root), "")

    def test_the_setup_question_carries_the_words(self):
        self.saved("saved for this repo")
        offer = mock.patch.object(lean_setup, "setup_offer", return_value=(self.specs, "", "true", ""))
        with offer, mock.patch.object(lean_setup, "no_remote", return_value=""):
            said = lean_show.setup(self.root, "slug", ())[1]
        self.assertIn(f"specs in {lean_open.shown(self.specs)} (the folder saved for this project is gone).", said)


if __name__ == "__main__":
    unittest.main()
