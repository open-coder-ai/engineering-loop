"""The commit-hygiene step, run as Actions runs it: a failed commit listing fails the job."""
import os
import shutil
import subprocess
import tempfile
import unittest
import helpers  # noqa: F401  (sets the suite's own HOME and git config)
from helpers import BASH

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "commit-hygiene.yml")
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]


def step_script():
    """Return the body of the workflow's one `run: |` block, its YAML indentation removed."""
    with open(WORKFLOW, encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    start = next(index for index, line in enumerate(lines) if line.strip() == "run: |") + 1
    indent = len(lines[start]) - len(lines[start].lstrip())
    body = []
    for line in lines[start:]:
        if line.strip() and len(line) - len(line.lstrip()) < indent:
            break
        body.append(line[indent:])
    return "\n".join(body) + "\n"


@unittest.skipUnless(shutil.which("bash"), "the step runs in bash")
class CommitHygiene(unittest.TestCase):
    """Run the step in a scratch repo with the shell Actions gives a bash step."""

    def setUp(self):
        """Make a repo with a base commit."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = folder.name
        self.git("init", "-q")
        self.base = self.commit("base")

    def git(self, *args):
        """Run git in the scratch repo and return its output."""
        return subprocess.run([*GIT, "-C", self.repo, *args], capture_output=True, text=True, check=True).stdout.strip()

    def commit(self, message):
        """Commit an empty change with the message; return its SHA."""
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def step(self, base, head):
        """Run the step for base..head; return (exit code, output)."""
        script = os.path.join(self.repo, ".step.sh")
        with open(script, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(step_script())
        env = {**os.environ, "BASE_SHA": base, "HEAD_SHA": head, "ACTOR": "someone"}
        done = subprocess.run([BASH, "--noprofile", "--norc", "-eo", "pipefail", ".step.sh"], cwd=self.repo, env=env,
                              capture_output=True, text=True, check=False)
        return done.returncode, done.stdout + done.stderr

    def test_signed_commits_pass_silently(self):
        head = self.commit("change\n\nSigned-off-by: A Person <a@example.com>")
        self.assertEqual(self.step(self.base, head), (0, ""))

    def test_an_unsigned_commit_fails(self):
        head = self.commit("change")
        code, out = self.step(self.base, head)
        self.assertEqual(code, 1, out)
        self.assertIn("has no Signed-off-by trailer", out)

    def test_an_empty_range_passes(self):
        self.assertEqual(self.step(self.base, self.base), (0, ""))

    def test_a_commit_listing_that_fails_fails_the_job(self):
        head = self.commit("change\n\nSigned-off-by: A Person <a@example.com>")
        code, out = self.step("review-missing-base", head)
        self.assertNotEqual(code, 0, out)
        self.assertIn("so none was checked", out)


if __name__ == "__main__":
    unittest.main()
