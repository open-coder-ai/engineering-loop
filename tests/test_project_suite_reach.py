"""Tests that the approved test commands run in a fresh clone of the exact commit, with no route to a remote."""
import base64
import os
import shutil
import sys
import tempfile
from unittest import mock

from helpers import SCRIPTS, write
from test_project_deliver import DeliverCase
from test_project_item import BASE, ItemRepo

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import project_run  # noqa: E402

TOKENS = {"GH_TOKEN": "gh-leak", "GITHUB_TOKEN": "github-leak", "SSH_AUTH_SOCK": "/agent.sock",
          "GIT_ASKPASS": "askpass-leak"}
HELPER = "!f() { echo username=u; echo password=helper-leak; }; f"
OBSERVE = r'''import os, subprocess, sys
def git(*args, stdin=None):
    done = subprocess.run(["git", *args], input=stdin, capture_output=True, text=True)
    return done.returncode, done.stdout.strip()
found = {"origin": git("remote", "get-url", "origin")[1], "push_url": git("remote", "get-url", "--push", "origin")[1],
         "push": git("push", "origin", "HEAD:refs/heads/reached")[0],
         "common": os.path.abspath(git("rev-parse", "--git-common-dir")[1]), "head": git("rev-parse", "HEAD")[1],
         "fill": git("credential", "fill", stdin="protocol=https\nhost=example.com\n\n")[1],
         "env": sorted(name for name in %r if name in os.environ)}
forbidden, repo, head = %r, %r, %r
wrong = [name for name, bad in (
    ("a remote url", found["origin"] in forbidden or found["push_url"] in forbidden),
    ("a plain git push succeeded", found["push"] == 0),
    ("the production .git", found["common"].startswith(repo)),
    ("a credential helper answered", "helper-leak" in found["fill"]),
    ("a token in the environment", found["env"] != []),
    ("not the commit checked", found["head"] != head)) if bad]
sys.exit("the suite reached: " + ", ".join(wrong) if wrong else 0)
'''


class Reach:
    """What a suite observed, and the checks every path's suite must pass."""

    def scratch(self):
        """Return a temporary folder removed after the test."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        return folder

    def observe(self, head):
        """Return the suite command that checks, inside the checkout, that nothing outside it was reached and that it
        stands at head (it exits 1 naming what was). It carries its code on the command line: the box hides a script
        left in the real temp folder, and a file it wrote there would be stopped."""
        forbidden = (self.bare, self.repo, self.git("remote", "get-url", "origin"))
        code = OBSERVE % (sorted(TOKENS), forbidden, os.path.realpath(self.repo), head)
        encoded = base64.b64encode(code.encode("utf-8")).decode("ascii")
        return f"{sys.executable} -c \"import base64; exec(base64.b64decode('{encoded}'))\""

    def credentials(self):
        """Return the environment of a driver that holds tokens, an agent and a git credential helper."""
        config = write(self.scratch(), "gitconfig", f"[credential]\n\thelper = \"{HELPER}\"\n")
        return {**TOKENS, "GIT_CONFIG_GLOBAL": config}

    def assert_nothing_pushed(self):
        """Check the suite's push reached neither the bare remote nor the production repo."""
        for repo in (self.bare, self.repo):
            self.assertEqual(self.git("for-each-ref", "refs/heads/reached", repo=repo), "", repo)


class ProjectBranchSuite(Reach, ItemRepo):
    """suite_state(): the suite on the project branch between items (finding 1)."""

    def setUp(self):
        """Hold the context the driver holds for the project branch."""
        super().setUp()
        self.link_env = mock.patch.dict(os.environ, self.env)
        self.link_env.start()
        self.addCleanup(self.link_env.stop)
        self.ctx = {**loop_paths.resolve(self.repo, self.specs), "cfg": {"suite": [], "hours": 1.0}}
        self.status = {"branch": BASE, "items": {}}

    def test_the_project_branch_suite_reaches_no_remote_no_production_git_and_no_credential(self):
        self.ctx["cfg"]["suite"] = [self.observe(self.project_tip)]
        with mock.patch.dict(os.environ, self.credentials()):
            self.assertIsNone(project_run.suite_state(self.ctx, self.status))
        self.assert_nothing_pushed()
        self.assertEqual(self.ctx["suite_tip"], self.project_tip)
        self.assertEqual(self.git("worktree", "list", "--porcelain").count("worktree "), 1)

    def test_an_ordinary_suite_that_runs_git_in_its_own_checkout_still_passes(self):
        self.git("checkout", "-q", BASE)
        write(self.repo, "tests/test_history.py", (
            "import subprocess, unittest\n\n\nclass History(unittest.TestCase):\n"
            "    def test_log_and_status(self):\n"
            "        out = subprocess.run(['git', 'log', '-1', '--format=%s'], capture_output=True, text=True)\n"
            "        self.assertEqual((out.returncode, out.stdout.strip()), (0, 'a test that reads git'))\n"
            "        status = subprocess.run(['git', 'status', '--porcelain'], capture_output=True, text=True)\n"
            "        self.assertEqual(status.returncode, 0)\n"))
        tip = self.commit("a test that reads git")
        self.git("push", "-q", "origin", BASE)
        self.git("checkout", "-q", "main")
        self.ctx["cfg"]["suite"] = [f"{sys.executable} -m unittest discover -s tests -q"]
        with mock.patch.dict(os.environ, self.credentials()):
            self.assertIsNone(project_run.suite_state(self.ctx, self.status))
        self.assertEqual(self.ctx["suite_tip"], tip)


class ItemSuite(Reach, DeliverCase):
    """deliver(): the suite on an item's tip (findings 1 and 2)."""

    def test_the_item_suite_reaches_no_remote_no_production_git_and_no_credential(self):
        self.ctx["cfg"]["suite"] = [self.observe(self.tip)]
        with mock.patch.dict(os.environ, self.credentials()):
            self.assertIsNone(self.deliver())
        self.assert_nothing_pushed()
        self.assertEqual(self.project_head(), self.tip)

    def test_the_suite_runs_on_the_commit_checked_even_when_the_item_ref_moves_meanwhile(self):
        self.ctx["cfg"]["suite"] = [self.observe(self.tip)]
        ref = f"refs/remotes/origin/loop/{os.path.basename(self.spec)}"
        moved = self.git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "moved after the check")
        checked = project_run.lock_refusal

        def move_then_check(*args):
            """Move the item's tracking ref, as a fetch elsewhere would, after deliver() compared it."""
            self.git("update-ref", ref, moved)
            return checked(*args)
        with mock.patch.object(project_run, "lock_refusal", move_then_check):
            self.assertIsNone(self.deliver())
        self.assert_nothing_pushed()
        self.assertEqual(self.git("rev-parse", ref), moved)
        self.assertEqual(self.ctx["suite_green"][0], self.tip)
        self.assertEqual((self.status["delivered_tip"], self.project_head()), (self.tip, self.tip))

    def test_a_checkout_that_is_not_at_the_commit_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(project_run.Refused, "not " + self.project_tip[:12]):
                project_run.suite_checkout(self.ctx, folder, self.project_tip,
                                           (("checkout", "--quiet", "--detach", self.tip),))
