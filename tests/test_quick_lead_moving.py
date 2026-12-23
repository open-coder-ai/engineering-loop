"""The default branch moves during a quick run: only what origin's default branch holds leaves the run's diff."""
import os
import shlex
import tempfile
import unittest

from helpers import SCRIPTS, write
from quick_walk import Walk

LONG = "def slugify(text):\n    return text\n" + "\n" * 8 + "def other():\n    return 1\n"


class Moving(Walk):
    """Someone else merges into the default branch while the run is open."""

    def push_to_main(self, name, text):
        """Commit a file on origin's main from another clone."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        origin = self.git("remote", "get-url", "origin")
        self.git("clone", "-q", "-b", "main", origin, folder.name)
        write(folder.name, name, text)
        self.git("add", "-A", repo=folder.name)
        self.git("commit", "-q", "-m", "someone else's work", repo=folder.name)
        self.git("push", "-q", "origin", "HEAD:main", repo=folder.name)

    def committed(self):
        """Take a run to its reviewed commit; return the spec folder."""
        spec = self.approved()
        self.build(spec)
        self.commit_reviewed()
        return spec

    def merge(self):
        """Do what verify says when main moved."""
        out = self.q("verify", code=1)
        self.run_printed(out, "git merge")
        self.asked = None  # the verify asked before the merge is not this commit's

    def test_an_unrelated_file_on_main_does_not_stop_the_run(self):
        spec = self.committed()
        self.push_to_main("other.py", "x = 1\n")
        self.merge()
        self.verified(spec)
        create = self.open_pr()
        self.assertIn("gh pr create", create)
        code, said = self.shell(f"python3 {shlex.quote(os.path.join(SCRIPTS, 'loop_gate.py'))} check pr")
        self.assertEqual(code, 0, said)

    def test_a_clean_merge_into_a_file_of_the_run_is_no_change_to_review(self):
        write(self.repo, "slug.py", LONG)
        self.commit("a longer slug")
        self.git("push", "-q", "origin", "main")
        ours = LONG.replace("return text", "return '-'.join(text.lower().split())")
        self.code_files = lambda: write(self.repo, "slug.py", ours)  # the builder changes its own function only
        self.committed()
        self.push_to_main("slug.py", LONG.replace("return 1", "return 2"))
        self.merge()
        self.assertIn("Start engineering-loop:verifier-agent", self.q("verify"))

    def test_a_file_the_run_added_stays_refused_after_the_merge(self):
        self.committed()
        write(self.repo, "extra.py", "y = 2\n")
        self.commit("not in the plan")
        self.push_to_main("other.py", "x = 1\n")
        self.merge()
        out = self.q("check-task", "--tests", "Ran 1 test in 0.001s OK", code=1)
        self.assertIn("extra.py is changed but the plan does not declare it", out)
        self.assertNotIn("other.py", out)


if __name__ == "__main__":
    unittest.main()
