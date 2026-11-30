"""Tests that the approved test commands run in a fresh clone of the exact commit, with no route to a remote."""
import json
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
OBSERVE = r'''import json, os, subprocess, sys
def git(*args, stdin=None):
    done = subprocess.run(["git", *args], input=stdin, capture_output=True, text=True)
    return done.returncode, done.stdout.strip()
found = {"origin": git("remote", "get-url", "origin")[1], "push_url": git("remote", "get-url", "--push", "origin")[1],
         "push": git("push", "origin", "HEAD:refs/heads/reached")[0],
         "common": os.path.abspath(git("rev-parse", "--git-common-dir")[1]), "head": git("rev-parse", "HEAD")[1],
         "fill": git("credential", "fill", stdin="protocol=https\nhost=example.com\n\n")[1],
         "env": sorted(name for name in %r if name in os.environ)}
open(sys.argv[1], "w").write(json.dumps(found))
'''


class Reach:
    """What a suite observed, and the checks every path's suite must pass."""

    def scratch(self):
        """Return a temporary folder removed after the test."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        return folder

    def observe(self):
        """Write the observer script; return (the suite command, the file it reports to)."""
        folder = self.scratch()
        script = write(folder, "observe.py", OBSERVE % (sorted(TOKENS),))
        seen = os.path.join(folder, "seen.json")
        return f"{sys.executable} {script} {seen}", seen

    def credentials(self):
        """Return the environment of a driver that holds tokens, an agent and a git credential helper."""
        config = write(self.scratch(), "gitconfig", f"[credential]\n\thelper = \"{HELPER}\"\n")
        return {**TOKENS, "GIT_CONFIG_GLOBAL": config}

    def assert_cut_off(self, seen):
        """Check the suite reached no remote, no production .git, and no credential."""
        with open(seen, encoding="utf-8") as handle:
            found = json.load(handle)
        for url in (found["origin"], found["push_url"]):
            self.assertNotIn(url, (self.bare, self.repo, self.git("remote", "get-url", "origin")))
        self.assertNotEqual(found["push"], 0, "a plain git push from the suite's checkout succeeded")
        for repo in (self.bare, self.repo):
            self.assertEqual(self.git("for-each-ref", "refs/heads/reached", repo=repo), "", repo)
        self.assertFalse(found["common"].startswith(os.path.realpath(self.repo)), found["common"])
        self.assertFalse(found["common"].startswith(self.repo), found["common"])
        self.assertNotIn("helper-leak", found["fill"])
        self.assertEqual(found["env"], [])
        return found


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
        command, seen = self.observe()
        self.ctx["cfg"]["suite"] = [command]
        with mock.patch.dict(os.environ, self.credentials()):
            self.assertIsNone(project_run.suite_state(self.ctx, self.status))
        found = self.assert_cut_off(seen)
        self.assertEqual(found["head"], self.project_tip)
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
        command, seen = self.observe()
        self.ctx["cfg"]["suite"] = [command]
        with mock.patch.dict(os.environ, self.credentials()):
            self.assertIsNone(self.deliver())
        self.assertEqual(self.assert_cut_off(seen)["head"], self.tip)
        self.assertEqual(self.project_head(), self.tip)

    def test_the_suite_runs_on_the_commit_checked_even_when_the_item_ref_moves_meanwhile(self):
        command, seen = self.observe()
        self.ctx["cfg"]["suite"] = [command]
        ref = f"refs/remotes/origin/loop/{os.path.basename(self.spec)}"
        moved = self.git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "moved after the check")
        checked = project_run.lock_refusal

        def move_then_check(*args):
            """Move the item's tracking ref, as a fetch elsewhere would, after deliver() compared it."""
            self.git("update-ref", ref, moved)
            return checked(*args)
        with mock.patch.object(project_run, "lock_refusal", move_then_check):
            self.assertIsNone(self.deliver())
        with open(seen, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["head"], self.tip)
        self.assertEqual(self.git("rev-parse", ref), moved)
        self.assertEqual(self.ctx["suite_green"][0], self.tip)
        self.assertEqual((self.status["delivered_tip"], self.project_head()), (self.tip, self.tip))

    def test_a_checkout_that_is_not_at_the_commit_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(project_run.Refused, "not " + self.project_tip[:12]):
                project_run.suite_checkout(self.ctx, folder, self.project_tip,
                                           (("checkout", "--quiet", "--detach", self.tip),))
