"""The quick path's results seal: the verifier's return seals verify.md, and nothing seals it a second time."""
import unittest

from helpers import write
from quick_seal_walk import Sealing
from quick_walk import read


class Seal(Sealing):
    """What happens to a sealed table."""

    def test_nothing_seals_a_changed_table_a_second_time(self):
        prompt = self.verifier(fail=("R2",))
        self.q("sealed", code=1)
        self.rewrite_to_pass()
        with self.subTest("a failed row rewritten to pass"):
            self.refused()
        with self.subTest("a hand seal"):
            code, said = self.record("seal", self.spec)
            self.assertEqual(code, 1, said)
            self.assertIn("REFUSED", self.q("seal", code=2))
            self.refused()
        with self.subTest("the same call returns again"):
            self.hook("post", prompt)
            self.refused()
        with self.subTest("the agent is called again without a new verify"):
            self.hook("pre", prompt)
            self.hook("post", prompt)
            self.refused()
        with self.subTest("a resumed verifier writes a new table: no Agent hook runs"):
            self.verifier(fail=("R2",))
            write(self.spec, "verify.md", self.table(self.spec))
            self.refused()
        with self.subTest("a fresh verify seals its own verifier's table"):
            self.verifier()
            self.assertIn("verified", self.q("sealed"))


if __name__ == "__main__":
    unittest.main()
