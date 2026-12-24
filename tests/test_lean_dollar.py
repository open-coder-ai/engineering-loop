"""A `$` in a file's name (a route such as `$postId.tsx`) in the program's own commit line, and the count a repair
after the end prints."""
import os
import unittest

from helpers import bashed, write
from lean_walk import CODE, LeanWalk, named, next_line

BUILT = "built at run time"
NAME = "app/routes/$postId.tsx"


class Dollar(LeanWalk):
    """The gate and a name with a `$`."""

    def test_the_programs_own_commit_line_takes_the_name(self):
        out = self.step(self.first())
        self.points(out)
        out = self.step(next_line(out))
        self.build(out, shown=f"P1: tests/test_slug.py::test_words\nAlso: {NAME}\n")
        write(self.repo, NAME, "x = 1")
        last = self.finish(self.step(next_line(out)))
        self.assertIn("/pull/7", last)
        self.assertEqual(self.git("show", f"origin/loop/slug:{NAME}"), "x = 1")

    def test_a_dollar_in_single_quotes_is_a_letter_and_nowhere_else(self):
        top = f"git -C {bashed(self.repo)}"
        for line in (f"{top} add -- 'a$HOME' && {top} commit -s -m 'price in $' -- 'a$HOME'",
                     f"{top} add -- 'über $x '\"'\"'q'\"'\"'.py' && {top} commit -s -m 'x' -- 'a`b'"):
            with self.subTest(line):
                self.judge(line)
        for line in (f'{top} add -- "$x"', f"{top} add -- $(cat names)", f"{top} add -- 'a'$x'b'",
                     f"{top} add -- `cat names`", f"{top} commit -s -m \"$(cat m)\" -- 'a'",
                     f"bash -c \"{top} add -- '$x'\"", f"{top} add -- 'a$b' && {top} add -- $b",
                     f"{top} rebase -x 'echo $x' main", f"{top} add -- 'a$b'; {top} status"):
            with self.subTest(line):
                self.refused(line, BUILT)


class Counted(LeanWalk):
    """A hook that rewrites the commit into code that fails."""

    def test_each_round_is_a_try_that_is_counted_and_the_run_ends(self):
        out = self.step(self.first())
        self.points(out)
        out = self.step(next_line(out))
        shown = named(out, "shown.md")
        self.build(out)
        out = self.step(next_line(out))
        write(self.repo, ".git/hooks/pre-commit",
              "#!/bin/sh\nprintf 'def slugify(text):\\n    return text\\n' > slug.py\ngit add slug.py\n")
        os.chmod(os.path.join(self.repo, ".git", "hooks", "pre-commit"), 0o700)
        rounds = []
        for turn in range(16):
            if next_line(out).startswith("nothing"):
                break
            if "to fix" in out:
                rounds.append(out.splitlines()[0])
                write(self.repo, "slug.py", CODE)
                self.put(shown, "P1: tests/test_slug.py::test_words\n" + "\n" * turn)
                out = self.step(next_line(out))
            else:
                out = self.follow(out)
        self.assertEqual(rounds, [f"1 to fix (tries used: {n} of 3)." for n in (1, 2, 3)])
        self.assertIn("No pull request was opened", out)
        self.assertIn("Red on the change", out)


def load_tests(loader, tests, pattern):
    """Run this module's cases, not the fixtures they stand on."""
    return unittest.TestSuite(loader.loadTestsFromTestCase(case) for case in (Dollar, Counted))


if __name__ == "__main__":
    unittest.main()
