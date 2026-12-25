"""A key in the change is found, and its value is never written: not by `next`, not by the guard, not in the record."""
import json
import os
import unittest

from helpers import write
from lean_walk import CODE, TEST, LeanWalk, named, next_line

KEY = "AKIA" + "QWERTYUIOP234567"


class NeverPrinted(LeanWalk):
    """A run whose builder left a made key in the source."""

    def written(self):
        """Return the text of every file the run keeps: its spec folder and the loop's home."""
        found = []
        for top in (self.spec(), self.env["ENGINEERING_LOOP_HOME"]):
            for folder, _, names in os.walk(top):
                for name in names:
                    with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as handle:
                        found.append(handle.read())
        return "".join(found)

    def test_a_commit_a_push_and_next_name_the_key_and_never_print_it(self):
        out = self.step(self.first())
        self.points(out)
        out = self.step(next_line(out))
        write(self.repo, "slug.py", f'{CODE}\nKEY = "{KEY}"\n')
        write(self.repo, "tests/test_slug.py", TEST)
        self.put(named(out, "shown.md"), "P1: tests/test_slug.py::test_words\n")
        out = self.step(next_line(out))
        judged = [self.gate("git add -A && git commit -s -m 'feat: slug'")]
        self.git("add", "slug.py", "tests/test_slug.py")
        self.git("commit", "-q", "-m", "a commit past the guard")
        judged.append(self.gate("git push -u origin loop/slug"))
        out = self.shell(self.first())
        for answer in judged:
            self.assertIn('"deny"', answer)
        seen = "".join([*self.printed, *judged, json.dumps(self.record())])
        self.assertIn("secret", seen)
        self.assertNotIn(KEY, seen)
        self.assertNotIn(KEY, self.written())


if __name__ == "__main__":
    unittest.main()
