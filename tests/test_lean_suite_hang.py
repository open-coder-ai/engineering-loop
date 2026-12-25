"""A walk: a change that hangs opens no pull request, also when no fix try is left."""
import os
import unittest

from helpers import write
from lean_walk import CODE, LeanWalk, next_line

HANGS = CODE.replace("    return ", "    if text == 'a':\n        import time\n        time.sleep(60)\n    return ")


class Hanging(LeanWalk):
    """The old test calls the word the change hangs on."""

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.project, "engineering-loop.md"), encoding="utf-8") as handle:
            text = handle.read()
        write(self.project, "engineering-loop.md", text + "- Command time limit: 5\n")

    def test_it_opens_none_after_the_tries(self):
        out = self.step(self.first())
        self.points(out, touches="none")
        out = self.step(next_line(out))
        for used in range(4):
            self.build(out, code=HANGS + f"# {used}\n")
            out = self.step(next_line(out))
        self.assertEqual(self.record()["step"], "end", out)
        out = self.finish(out)
        self.assertIn("No pull request was opened", out)
        self.refused("git push -u origin loop/slug", "does not end")


if __name__ == "__main__":
    unittest.main()
