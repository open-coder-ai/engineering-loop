"""A split's repair item has no feature.md: `run --feature repair-1` finds its split from the status that holds it
(review C-S, S-L1)."""
import json
import os
import sys
import types

from helpers import SCRIPTS
from step_layout2 import StepLayout2

sys.path.insert(0, SCRIPTS)
import project_step_claim  # noqa: E402
import project_run  # noqa: E402


class RepairSplit(StepLayout2):
    """A started split whose status holds a repair item."""

    def holding_repair(self):
        """Add a repair item to the started split's status.json; return its path."""
        self.started()
        path = os.path.join(self.project, self.SPLIT, "status.json")
        with open(path, encoding="utf-8") as handle:
            status = json.load(handle)
        status["items"]["repair-1"] = {**status["items"]["alpha"], "state": "ready"}
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(status, handle, indent=2)
        return path

    def args(self, feature):
        """Return the arguments split_to_drive reads."""
        return types.SimpleNamespace(repo=self.repo, specs=self.specs, feature=feature)

    def test_a_repair_item_finds_its_split_without_split(self):
        self.holding_repair()
        self.assertEqual(project_step_claim.split_to_drive(self.args("repair-1")), self.SPLIT)
        self.assertEqual(project_step_claim.split_to_drive(self.args("alpha")), self.SPLIT)

    def test_a_name_no_status_holds_is_still_refused(self):
        self.holding_repair()
        with self.assertRaises(project_run.Refused) as caught:
            project_step_claim.split_to_drive(self.args("repair-9"))
        self.assertIn("there is no feature 'repair-9'", str(caught.exception))

    def test_run_of_a_repair_item_without_split_is_no_longer_refused_as_no_feature(self):
        self.holding_repair()
        got, out, err = self.step("run", "--feature", "repair-1", split=False)
        self.assertNotIn("there is no feature", out + err)
