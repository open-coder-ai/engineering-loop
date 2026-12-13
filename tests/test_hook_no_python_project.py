"""The plugin's pre-tool hook command with no python on PATH refuses on a project/* branch, as on loop/*.

Added with the owner's change to hooks/claude-hooks.json (org-plan handoff/patches/w2-30-part3); the rows for main,
loop/* and every other branch are in test_hook_no_python.py and hold with or without that change.
"""
import tempfile
import unittest

from test_hook_no_python import POSIX_ONLY, git, hook_text, make_repo, run_hook


class NoPythonProjectBranch(unittest.TestCase):
    """The no-python branch of the hook fails closed on project/*, and only on project/* besides loop/*."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.text = hook_text()

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def on(self, branch):
        """In a fresh repo on this branch, run the hook with no python on PATH."""
        repo = make_repo(self.folder.name)
        git(repo, "checkout", "-q", "-b", branch)
        return run_hook(self.text, repo, {}, self.folder.name)

    @POSIX_ONLY
    def test_a_project_branch_is_refused_with_the_reason(self):
        for branch in ("project/demo", "project/a/b"):
            code, out, err = self.on(branch)
            self.assertEqual((code, out), (2, ""), (branch, err))
            self.assertIn("No python is on PATH", err, branch)

    @POSIX_ONLY
    def test_the_match_is_project_slash_and_no_wider(self):
        for branch in ("projects/x", "xproject/y", "feature/project/x", "projec/x", "Project/x"):
            self.assertEqual(self.on(branch), (0, "", ""), branch)


if __name__ == "__main__":
    unittest.main()
