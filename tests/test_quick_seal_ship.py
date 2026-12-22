"""A sealed table edited after `verify` stops `ship`, and no hand seal cures it."""
import unittest

from helpers import write
from quick_seal_walk import Sealing
from quick_walk import read


class Ship(Sealing):
    """The table is read again at `ship`."""

    def test_an_edit_after_verify_stops_ship_and_no_hand_seal_cures_it(self):
        self.verified(self.spec)
        text = read(self.spec, "verify.md").replace("| pass |  |", "| cannot tell | no proof |", 1)
        write(self.spec, "verify.md", text)
        self.run_printed(self.q("ship"), "git push")
        self.assertIn("changed after its table was sealed", self.q("ship", code=2))
        self.assertIn("sealed by the verifier's return", self.record("seal", self.spec)[1])
        self.assertIn("only the verifier's return seals", self.q("seal", code=2))
        self.assertNotIn("gh pr create", self.q("ship", code=2))


if __name__ == "__main__":
    unittest.main()
