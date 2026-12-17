"""VERIFY-FIX V6 to V8: a verify checkout's status sees hidden edits, a rewritten marker, planted code and links."""
import os
import shutil
import subprocess
import sys
import tempfile
from unittest import mock

from helpers import SCRIPTS, SYMLINKS, RepoCase, run_script, write
import test_verify_folder as folder_mode

sys.path.insert(0, SCRIPTS)
import verify_checkout  # noqa: E402

PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}  # the person's own shell, as a snapshot needs
MARKER = os.path.join(".git", "engineering-loop-verify-checkout")


class GitStatus(RepoCase):
    """status on a git-mode checkout of a real repository."""

    def setUp(self):
        """A repository with one commit and a loop home of its own."""
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": os.path.realpath(home.name)})
        patch.start()
        self.addCleanup(patch.stop)
        write(self.repo, "mod.py", "def value():\n    return 1\n")
        self.head = self.commit("first")

    def prepare(self):
        """Run prepare on the repository; return (code, checkout folder or None, stdout, stderr)."""
        code, out, err = run_script("verify_checkout.py", "prepare", "--repo", self.repo)
        folder = next((line[len("checkout: "):] for line in out.splitlines() if line.startswith("checkout: ")), None)
        if folder:
            self.addCleanup(shutil.rmtree, folder, True)
        return code, folder, out, err

    def status(self, folder):
        """Run status; return (code, output)."""
        code, out, err = run_script("verify_checkout.py", "status", folder)
        return code, out + err

    def prepared(self):
        """Prepare a checkout of the repository and return its folder."""
        code, folder, out, err = self.prepare()
        self.assertEqual(code, 0, out + err)
        return folder

    def test_v6_an_edit_hidden_by_skip_worktree_or_assume_unchanged_is_named(self):
        for flag in ("--skip-worktree", "--assume-unchanged"):
            folder = self.prepared()
            write(folder, "mod.py", "def value():\n    return 99\n")
            self.assertEqual(subprocess.run(["git", "-C", folder, "update-index", flag, "mod.py"],
                                            capture_output=True).returncode, 0)
            code, out = self.status(folder)
            self.assertEqual(code, 1, (flag, out))
            self.assertIn("mod.py", out)

    def test_v6_a_flag_with_no_edit_is_still_refused_and_a_clean_checkout_is_not(self):
        folder = self.prepared()
        self.assertEqual(self.status(folder)[0], 0)
        subprocess.run(["git", "-C", folder, "update-index", "--skip-worktree", "mod.py"], capture_output=True)
        self.assertEqual(self.status(folder)[0], 1)

    def test_v7_a_marker_rewritten_to_a_new_commit_is_not_the_recorded_commit(self):
        folder = self.prepared()
        write(folder, "mod.py", "def value():\n    return 99\n")
        subprocess.run(["git", "-C", folder, "-c", "user.name=a", "-c", "user.email=a@example.org", "commit", "-q",
                        "-am", "planted"], capture_output=True, check=True)
        new = subprocess.run(["git", "-C", folder, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        marker = os.path.join(folder, MARKER)
        with open(marker, encoding="utf-8") as handle:
            token = handle.read().split()[1]
        with open(marker, "w", encoding="utf-8") as handle:
            handle.write(f"{new}\n{token}\n")
        code, out = self.status(folder)
        self.assertEqual(code, 1, out)
        self.assertIn(self.head[:12], out)
        run = run_script("run_in_checkout.py", folder, "--", sys.executable, "-c", "pass")
        self.assertNotEqual(run[0], 0, run)
        self.assertNotIn("Traceback", run[2])

    def test_v7_an_untouched_checkout_still_runs_and_is_clean(self):
        folder = self.prepared()
        self.assertEqual(self.status(folder), (0, ""))
        entry = verify_checkout.read_record()[os.path.realpath(folder)]
        self.assertEqual(entry["commit"], self.head)


class FolderStatus(folder_mode.FolderCase):
    """status on a folder-mode copy."""

    def snapshot(self):
        """Take a snapshot as the person does."""
        code, out, err = run_script("folder_backend.py", "--state", self.state, "snapshot", self.folder, env=PERSON)
        self.assertEqual((code, err), (0, ""), out)

    def status(self, path):
        """Run status; return (code, output)."""
        code, out, err = self.verify("status", path)
        return code, out + err

    def test_v8_a_planted_pyc_with_no_source_is_not_build_output(self):
        path = self.prepared()
        write(path, "src/evil.pyc", "planted")
        code, out = self.status(path)
        self.assertEqual(code, 1, out)
        self.assertIn("src/evil.pyc", out)

    def test_v8_a_link_into_the_system_or_back_to_the_project_is_not_ignored(self):
        if not SYMLINKS:
            self.skipTest("this system cannot make symbolic links")
        for target in (os.path.join(os.sep, "etc", "passwd"), self.folder):
            path = self.prepared()
            os.symlink(target, os.path.join(path, "src", "link.py"))
            code, out = self.status(path)
            self.assertEqual(code, 1, (target, out))
            self.assertIn("src/link.py", out)

    def test_v8_a_named_pipe_is_not_ignored(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("this system has no named pipes")
        path = self.prepared()
        os.mkfifo(os.path.join(path, "src", "pipe"))
        code, out = self.status(path)
        self.assertEqual(code, 1, out)
        self.assertIn("src/pipe", out)

    def test_v8_build_output_with_its_source_and_an_untouched_copy_stay_clean(self):
        write(self.folder, "src/m.py", "x = 1\n")
        self.snapshot()
        path = self.prepared()
        self.assertEqual(self.status(path), (0, ""))
        write(path, "build/out.txt", "built")
        write(path, "src/__pycache__/m.cpython-313.pyc", "compiled")
        code, out = self.status(path)
        self.assertEqual(code, 0, out)
        self.assertIn("build output", out)
