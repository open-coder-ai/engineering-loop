"""The whole walks of a new test that fails: sent back while tries are left, then no pull request and nothing done."""
import unittest

from helpers import write
from lean_walk import CODE, LeanWalk, next_line

TWO = ("import unittest\n\nfrom slug import slugify\n\n\nclass Words(unittest.TestCase):\n"
       "    def test_words(self):\n        self.assertEqual(slugify('a b'), 'a-b')\n\n"
       "    def test_empty(self):\n        self.assertEqual(slugify(''), 'x')\n")
FIXED = TWO.replace("slugify(''), 'x'", "slugify(''), ''")


class NewRedWalk(LeanWalk):
    """The found walk: the builder adds two tests and names only the one that passes."""

    def built(self, out, test, code=CODE):
        """Do the builder's work with this test file."""
        self.build(out, code=code)
        write(self.repo, "tests/test_slug.py", test)

    def to_build(self):
        """Open the run and give its points; return the build step."""
        out = self.step(self.first())
        self.points(out)
        return self.step(next_line(out))

    def test_it_is_sent_back_and_a_repair_goes_on_to_the_pull_request(self):
        out = self.to_build()
        self.built(out, TWO)
        out = self.step(next_line(out))
        self.assertIn("1 to fix (tries used: 1 of 3)", out)
        self.built(out, FIXED, code=CODE + "# handled\n")
        out = self.finish(self.step(next_line(out)))
        self.assertIn("The one point is done and shown", out)
        self.assertIn("https://github.com/acme/tool/pull/7", out)

    def test_with_no_tries_left_nothing_says_done_and_no_pull_request_opens(self):
        out = self.to_build()
        for used in range(4):
            self.built(out, TWO, code=CODE + f"# {used}\n")
            out = self.step(next_line(out))
        self.assertEqual((self.record()["tries"], self.record()["step"]), (3, "end"))
        out = self.finish(out)
        self.assertIn("No pull request was opened", out)
        self.assertIn("Red on the change: tests/test_slug.py::Words::test_empty", out)
        self.assertIn("The one point is not shown by a test", out)
        self.assertNotIn("done and shown", out)
        self.assertFalse([line for line in self.typed if line.startswith(("gh pr create", "git push"))])
        self.assertIn("slug", self.git("log", "--oneline", "main..loop/slug").lower())
        self.refused("git push -u origin loop/slug", "a new test is red")
        self.assertTrue(self.says("All tests pass and the work is done."))


if __name__ == "__main__":
    unittest.main()
