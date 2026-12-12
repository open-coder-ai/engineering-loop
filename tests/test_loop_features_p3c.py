"""Tests for loop_features.py's P3c entry points: the Legacy mapping in state_of, ship, and the migrate dispatch."""
import json
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from test_project_run_layout2 import Layout2Case

sys.path.insert(0, SCRIPTS)
import loop_features  # noqa: E402
import loop_features_state  # noqa: E402
import loop_paths  # noqa: E402


class LegacyState(Layout2Case):
    """A migrated feature carries `- Legacy: W002`; the split's status.json is still keyed by W002."""

    def make(self, status_items, legacy="- Legacy: W002\n"):
        """Write a split with the feature `login` and a status.json of the given items; return (paths, folder)."""
        folder = self.split("release-1", features=("login",), approved=("login",))
        write(folder, "login/feature.md", "# Feature: login\n- After: none\n- Kind: feature\n" + legacy)
        write(folder, "status.json", json.dumps({"items": status_items, "runs": {}}))
        paths = loop_paths.resolve(self.repo, self.specs)
        return paths, os.path.join(folder, "login")

    def test_a_legacy_line_maps_the_feature_to_its_old_item_state(self):
        """The state is the one status.json holds for W002, not 'open'."""
        paths, folder = self.make({"W002": {"state": "merged"}})
        self.assertEqual(loop_features.state_of(paths, "release-1", "login", folder, unpushed=set()), "merged")

    def test_the_name_wins_when_status_holds_it_and_no_legacy_line_means_open(self):
        """Only a missing name falls back to the Legacy token."""
        paths, folder = self.make({"login": {"state": "failed"}, "W002": {"state": "merged"}})
        self.assertEqual(loop_features.state_of(paths, "release-1", "login", folder, unpushed=set()), "failed")
        paths, folder = self.make({"W002": {"state": "merged"}}, legacy="")
        self.assertEqual(loop_features.state_of(paths, "release-1", "login", folder, unpushed=set()), "open")

    def test_a_live_run_of_the_legacy_token_is_running(self):
        """The run claim is keyed by the old token too."""
        paths, folder = self.make({"W002": {"state": "running"}})
        with mock.patch.object(loop_features_state, "live_claim", side_effect=lambda status, name: name == "W002"):
            self.assertEqual(loop_features.state_of(paths, "release-1", "login", folder, unpushed=set()), "running")


class Dispatch(unittest.TestCase):
    """migrate is one line in main; ship is a command."""

    def test_migrate_goes_to_loop_migrate_with_the_rest_of_the_line(self):
        """loop_features.py migrate X Y calls loop_migrate.main(["X", "Y"])."""
        import loop_migrate
        with mock.patch.object(loop_migrate, "main", return_value=7) as called:
            self.assertEqual(loop_features.main(["migrate", "--specs", "x"]), 7)
        called.assert_called_once_with(["--specs", "x"])

    def test_ship_is_a_command_that_names_a_split(self):
        """ship needs the split; project_step.ship does the work."""
        import project_step
        with mock.patch.object(project_step, "ship", return_value=0) as called:
            self.assertEqual(loop_features.main(["ship", "release-1", "--repo", "r", "--specs", "s"]), 0)
        args = called.call_args[0][0]
        self.assertEqual((args.split, args.repo, args.specs), ("release-1", "r", "s"))
        self.assertEqual(args.words[:2], ["ship", "release-1"])


if __name__ == "__main__":
    unittest.main()
