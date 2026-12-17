"""Confirmation review 2, item R1: the checkout, the sweep, dry-run clean and how the approved commands run."""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, mark_reported, run_script, write
from test_dry_run import Sandbox

sys.path.insert(0, SCRIPTS)
import dry_run  # noqa: E402
import project_run  # noqa: E402
import suite_clone  # noqa: E402
import verify_checkout  # noqa: E402
import verify_sweep  # noqa: E402

VICTIM_URL = "https://victim.example/victim.git"


class InheritedGitDir(RepoCase):
    """Astra 1: an inherited GIT_DIR never points preparation or cut at another repository."""

    def setUp(self):
        """A victim repo with an origin and reflogs, and a loop home for the checkout record."""
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": os.path.realpath(home.name)})
        patch.start()
        self.addCleanup(patch.stop)
        victim = tempfile.TemporaryDirectory()
        self.addCleanup(victim.cleanup)
        self.victim = os.path.realpath(victim.name)
        self.git("init", "-q", "-b", "main", repo=self.victim)
        write(self.victim, "v.txt", "v\n")
        self.git("add", "-A", repo=self.victim)
        self.git("commit", "-q", "-m", "victim", repo=self.victim)
        self.git("remote", "add", "origin", VICTIM_URL, repo=self.victim)
        self.outside = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.outside, True)

    def assert_victim_untouched(self):
        """The victim's origin and reflogs are as they were."""
        self.assertEqual(self.git("remote", "get-url", "origin", repo=self.victim), VICTIM_URL)
        self.assertEqual(self.git("remote", "get-url", "--push", "origin", repo=self.victim), VICTIM_URL)
        self.assertTrue(os.path.isdir(os.path.join(self.victim, ".git", "logs")))

    def test_cut_with_an_inherited_git_dir_cuts_the_clone_and_leaves_the_other_repo_alone(self):
        tree = suite_clone.checkout(self.repo, self.outside, self.base)
        with mock.patch.dict(os.environ, {"GIT_DIR": os.path.join(self.victim, ".git")}):
            suite_clone.cut(tree)
        self.assert_victim_untouched()
        self.assertEqual(self.git("remote", "get-url", "origin", repo=tree), suite_clone.NO_REMOTE)

    def test_prepare_with_an_inherited_git_dir_leaves_the_other_repo_alone(self):
        env = {"GIT_DIR": os.path.join(self.victim, ".git"), "GIT_WORK_TREE": self.victim}
        code, out, err = run_script("verify_checkout.py", "prepare", "--repo", self.repo, "--into", self.outside,
                                    env=env)
        self.assertEqual(code, 0, err)
        self.assert_victim_untouched()
        folder = out.split("checkout: ", 1)[1].splitlines()[0]
        self.assertEqual(self.git("remote", "get-url", "origin", repo=folder), suite_clone.NO_REMOTE)

    def test_cut_changes_nothing_when_git_resolves_a_git_folder_outside_the_tree(self):
        # P5c round 4: git runs on a private copy of the git folder and would answer `rev-parse --absolute-git-dir` with
        # that copy, so cut asks loop_paths.git_dirs for the real one; a gitfile that leaves the tree is refused there
        logs = os.path.join(self.victim, ".git", "logs")
        tree = suite_clone.checkout(self.repo, self.outside, self.base)
        os.rename(os.path.join(tree, ".git"), os.path.join(self.outside, "moved-git"))
        write(tree, ".git", f"gitdir: {os.path.join(self.victim, '.git')}\n")
        with self.assertRaises(suite_clone.Failed) as raised:
            suite_clone.cut(tree)
        self.assertRegex(str(raised.exception), "outside")
        self.assertTrue(os.path.isdir(logs))

    def test_cut_changes_nothing_when_the_common_git_folder_is_another_repos(self):
        tree = suite_clone.checkout(self.repo, self.outside, self.base)
        write(os.path.join(tree, ".git"), "commondir", os.path.join(self.victim, ".git") + "\n")
        with self.assertRaises(suite_clone.Failed) as raised:
            suite_clone.cut(tree)
        # P5c: the guard every verify checkout gets before any git runs there refuses a git folder that leaves the checkout
        # first, so the message is the guard's; nothing is changed either way
        self.assertRegex(str(raised.exception), "common git folder|outside the specs repo")
        self.assert_victim_untouched()

    def test_the_suite_commands_get_no_inherited_git_variable(self):
        tree = suite_clone.checkout(self.repo, self.outside, self.base)
        suite_clone.cut(tree)
        seen = os.path.join(tree, "seen.txt")  # the box stops a write outside the checkout
        command = "git remote get-url origin > seen.txt"
        with mock.patch.dict(os.environ, {"GIT_DIR": os.path.join(self.victim, ".git"), "GIT_WORK_TREE": self.victim}):
            self.assertIsNone(project_run.run_suite({"cfg": {"suite": [command], "hours": 1}}, tree))
        with open(seen, encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), suite_clone.NO_REMOTE)
        self.assert_victim_untouched()

    def test_the_suite_drops_what_chooses_a_repository_and_keeps_the_operators_settings(self):
        kept = {"GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@x", "GIT_COMMITTER_NAME": "c", "GIT_COMMITTER_DATE": "1",
                "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "url.https://a.example/.insteadOf",
                "GIT_CONFIG_VALUE_0": "x:", "PATH": os.environ["PATH"]}
        env = suite_clone.environment({**kept, **{name: "x" for name in suite_clone.LOCATIONS}})
        self.assertEqual([name for name in suite_clone.LOCATIONS if name in env], [])
        self.assertEqual({name: env[name] for name in kept if name != "GIT_CONFIG_COUNT"},
                         {name: value for name, value in kept.items() if name != "GIT_CONFIG_COUNT"})
        self.assertEqual((env["GIT_CONFIG_COUNT"], env["GIT_CONFIG_KEY_1"]), ("2", "credential.helper"))
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_CONFIG_GLOBAL"):
            self.assertIn(name, suite_clone.LOCATIONS)
        programs = suite_clone.environment({"GIT_PROXY_COMMAND": "x", "GIT_EXEC_PATH": "/x", "git_exec_path": "/y"})
        self.assertEqual([name for name in programs if "PROXY" in name or "EXEC_PATH" in name.upper()], [])

    def test_every_git_call_runs_without_git_variables(self):
        seen = []
        real = subprocess.run
        with mock.patch.dict(os.environ, {"GIT_DIR": "x", "git_index_file": "y"}), \
                mock.patch.object(suite_clone.subprocess, "run", side_effect=lambda *a, **k: seen.append(
                    {**k, "argv": a[0]}) or real(
                    *a, **k)):
            tree = suite_clone.checkout(self.repo, self.outside, self.base)
            suite_clone.cut(tree)
        self.assertGreater(len(seen), 3)
        # round 7 (A1): GIT_ALLOW_PROTOCOL is the one git variable every call now sets, on purpose; P5c: a verify checkout's
        # git is hardened like the specs repo's, so GIT_CONFIG_GLOBAL (the null device) and GIT_CONFIG_NOSYSTEM are set too
        # P5c round 4: git runs on a private copy of the git folder, so the loop sets GIT_DIR, GIT_WORK_TREE,
        # GIT_OBJECT_DIRECTORY and GIT_OPTIONAL_LOCKS itself; nothing inherited ("x", "y") reaches git
        # W2-44e: GIT_NO_LAZY_FETCH on every git; no transport at all for a command that contacts no remote
        # W2-41: GIT_GRAFT_FILE is the null device on every git, so info/grafts swaps no commit's parents
        loops_own = ("GIT_ALLOW_PROTOCOL", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM", "GIT_DIR", "GIT_WORK_TREE",
                     "GIT_OBJECT_DIRECTORY", "GIT_OPTIONAL_LOCKS", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
                     "GIT_CONFIG_COUNT", "GIT_NO_LAZY_FETCH", "GIT_GRAFT_FILE")
        self.assertEqual([name for call in seen for name in call["env"] if name.upper().startswith("GIT_")
                          and name not in loops_own and not name.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))],
                         [])
        self.assertNotIn("x", [call["env"].get("GIT_DIR") for call in seen])
        self.assertTrue(all(call["env"]["GIT_NO_LAZY_FETCH"] == "1" for call in seen))
        paths = suite_clone.loop_paths
        self.assertTrue(all(call["env"]["GIT_ALLOW_PROTOCOL"].startswith("https:ssh")
                            if paths.git_target(call["argv"], call.get("cwd"))[1] in paths.CONTACTS
                            else call["env"]["GIT_ALLOW_PROTOCOL"] == "" for call in seen))

    def test_a_normal_prepare_says_only_the_checkout_and_the_commit(self):
        code, out, err = run_script("verify_checkout.py", "prepare", "--repo", self.repo, "--into", self.outside)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([line.split(":")[0] for line in out.splitlines()], ["checkout", "commit"])


class UnreadableInventory(RepoCase):
    """Astra 9: a .run/verify that cannot be listed is reported; a missing one holds nothing."""

    def setUp(self):
        """A specs repo and a loop home."""
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": os.path.realpath(home.name)})
        patch.start()
        self.addCleanup(patch.stop)
        self.specs, self.folder = self.specs_repo()
        self.parent = os.path.join(self.specs, ".run", "verify")

    def test_an_unreadable_inventory_is_in_the_final_status(self):
        os.makedirs(self.parent)
        with mock.patch.object(verify_sweep.os, "listdir", side_effect=PermissionError(13, "Permission denied")), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            rows = verify_sweep.run({"specs": self.specs, "folder": self.folder, "production": self.repo})
        self.assertEqual([row["path"] for row in rows], [self.parent])
        self.assertIn("could not be listed", rows[0]["reason"])
        self.assertIn("NOT removed", out.getvalue())

    def test_a_missing_inventory_is_empty_and_silent(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rows = verify_sweep.run({"specs": self.specs, "folder": self.folder, "production": self.repo})
        self.assertEqual((rows, out.getvalue()), ([], ""))

    def test_a_normal_sweep_removes_an_uncited_checkout_silently(self):
        os.makedirs(self.parent)
        with contextlib.redirect_stdout(io.StringIO()):
            verify_checkout.main(["prepare", "--repo", self.repo, "--into", self.parent])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rows = verify_sweep.run({"specs": self.specs, "folder": self.folder, "production": self.repo})
        self.assertEqual((rows, out.getvalue(), os.listdir(self.parent)), ([], "", []))


class ScratchBytecode(RepoCase):
    """Carbon 9: a .pyc beside a scratch .py under build/ is build output; one with no .py anywhere is not."""

    def prepared(self):
        """Prepare a checkout outside the repo and return its folder."""
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        outside = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, outside, True)
        code, out, err = run_script("verify_checkout.py", "prepare", "--repo", self.repo, "--into", outside,
                                    env={"ENGINEERING_LOOP_HOME": os.path.realpath(home.name)})
        self.assertEqual(code, 0, err)
        return out.split("checkout: ", 1)[1].splitlines()[0]

    def test_a_scratch_module_imported_under_build_scratch_is_accepted(self):
        folder = self.prepared()
        write(folder, "build/scratch/app.py", "VALUE = 1\n")
        subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, 'build/scratch'); import app"],
                       cwd=folder, check=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": ""})
        self.assertTrue(os.path.isdir(os.path.join(folder, "build", "scratch", "__pycache__")))
        code, out, _ = run_script("verify_checkout.py", "status", folder)
        self.assertEqual(code, 0, out)
        self.assertIn("build output: build", out)

    def test_a_scratch_pyc_with_no_source_still_fails(self):
        folder = self.prepared()
        write(folder, "build/scratch/__pycache__/gone.cpython-313.pyc", "x")
        code, out, _ = run_script("verify_checkout.py", "status", folder)
        self.assertEqual(code, 1, out)
        self.assertIn("build/scratch/__pycache__/gone.cpython-313.pyc", out)


class CleanClosesFirst(Sandbox):
    """Carbon 6: dry_run.py clean closes dry-run.json before removing it (Windows refuses to remove an open file)."""

    def test_the_saved_link_is_closed_when_it_is_removed(self):
        self.begin()
        handles, real_open, real_remove = [], open, os.remove

        def tracked(*args, **kwargs):
            handles.append(real_open(*args, **kwargs))
            return handles[-1]

        def remove(path):
            self.assertEqual([h.name for h in handles if not h.closed and h.name == path], [], "removed while open")
            real_remove(path)

        mark_reported(self.person["ENGINEERING_LOOP_HOME"], self.sandbox)  # a run that never reported is kept
        with mock.patch.dict(os.environ, self.person), mock.patch.object(dry_run, "open", tracked, create=True), \
                mock.patch.object(dry_run.os, "remove", side_effect=remove), \
                contextlib.redirect_stdout(io.StringIO()) as out:  # the pointer is in the person's own loop home
            self.assertTrue(os.path.exists(dry_run.last_path()))
            self.assertEqual(dry_run.main(["clean", self.sandbox]), 0)
            self.assertFalse(os.path.exists(dry_run.last_path()))
        self.assertEqual(out.getvalue().strip(), f"dry run: removed {self.sandbox}")
        self.assertFalse(os.path.exists(self.sandbox))


if __name__ == "__main__":
    unittest.main()
