"""Confirmation review 2, item R1: the checkout, the sweep, dry-run clean and how the approved commands run."""
import contextlib
import io
import ntpath
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, run_script, write
from test_dry_run import Sandbox

sys.path.insert(0, SCRIPTS)
import dry_run  # noqa: E402
import preflight  # noqa: E402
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
        logs = os.path.join(self.victim, ".git", "logs")
        calls = []

        def fake(folder, *args):
            calls.append(args)
            return (0, os.path.join(self.victim, ".git")) if args[0] == "rev-parse" else (0, "")

        with mock.patch.object(suite_clone, "git", side_effect=fake):
            with self.assertRaises(suite_clone.Failed) as raised:
                suite_clone.cut(self.outside)
        self.assertIn("outside the checkout", str(raised.exception))
        self.assertEqual([args[0] for args in calls], ["rev-parse"])
        self.assertTrue(os.path.isdir(logs))

    def test_every_git_call_runs_without_git_variables(self):
        seen = []
        real = subprocess.run
        with mock.patch.dict(os.environ, {"GIT_DIR": "x", "git_index_file": "y"}), \
                mock.patch.object(suite_clone.subprocess, "run", side_effect=lambda *a, **k: seen.append(k) or real(
                    *a, **k)):
            tree = suite_clone.checkout(self.repo, self.outside, self.base)
            suite_clone.cut(tree)
        self.assertGreater(len(seen), 3)
        self.assertEqual([name for call in seen for name in call["env"] if name.upper().startswith("GIT_")], [])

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

        with mock.patch.dict(os.environ, self.env), mock.patch.object(dry_run, "open", tracked, create=True), \
                mock.patch.object(dry_run.os, "remove", side_effect=remove), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(dry_run.main(["clean", self.sandbox]), 0)
        self.assertEqual(out.getvalue().strip(), f"dry run: removed {self.sandbox}")
        self.assertFalse(os.path.exists(os.path.join(self.env["ENGINEERING_LOOP_HOME"], dry_run.LAST)))
        self.assertFalse(os.path.exists(self.sandbox))


class RunAsJudged(unittest.TestCase):
    """Grok 5: an approved command runs as bash reads it, or as a plain argv with no shell; never through cmd.exe."""

    def popen_argv(self, command):
        """Return what run_suite hands Popen for one command."""
        with mock.patch.object(project_run.subprocess, "Popen", side_effect=OSError("stop")) as popen:
            project_run.run_suite({"cfg": {"suite": [command], "hours": 1}}, tempfile.gettempdir())
        self.assertNotIn("shell", popen.call_args[1])
        return popen.call_args[0][0]

    def test_a_plain_program_runs_as_an_argv_and_anything_else_through_bash(self):
        python = shutil.which("python3")
        self.assertEqual(self.popen_argv(f"{python} -m unittest -q"), [python, "-m", "unittest", "-q"])
        for command in ('FOO=1 python3 -m unittest', "python3 -m unittest | tee x", 'python3 -c "print(1)"',
                        "cd tests && python3 -m unittest", "exit 0"):
            argv = self.popen_argv(command)
            self.assertEqual((os.path.basename(argv[0]), argv[1:]), ("bash", ["-c", command]), command)

    def test_a_bash_only_command_and_a_normal_command_pass_in_the_suite(self):
        tree = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tree, True)
        command = '[[ -n "$BASH_VERSION" ]]'
        self.assertIsNone(project_run.run_suite({"cfg": {"suite": [command], "hours": 1}}, tree))
        self.assertIsNone(project_run.run_suite({"cfg": {"suite": [f"{sys.executable} -c pass"], "hours": 1}}, tree))

    def test_with_no_bash_a_shell_command_is_not_run_and_the_reason_is_stated(self):
        with mock.patch.object(suite_clone, "bash", return_value=None):
            with self.assertRaises(suite_clone.Failed) as raised:
                suite_clone.command_argv("python3 -m unittest | tee x")
        self.assertIn("needs bash", str(raised.exception))

    def test_on_windows_bash_is_git_bash_beside_git_never_wsl(self):
        found = {"git": "/Git/cmd/git.exe", "bash": "/Windows/System32/bash.exe"}
        with mock.patch.object(suite_clone.os, "name", "nt"), \
                mock.patch.object(suite_clone.shutil, "which", side_effect=lambda name, path=None: found[name]), \
                mock.patch.object(suite_clone.os.path, "isfile", side_effect=lambda p: p == "/Git/bin/bash.exe"):
            self.assertEqual(suite_clone.bash({"PATH": "x"}), "/Git/bin/bash.exe")

    def test_check_six_runs_the_command_as_judged(self):
        with mock.patch.object(preflight, "run", return_value=(0, "")) as ran, \
                mock.patch.object(preflight.suite_clone, "checkout", return_value=tempfile.gettempdir()), \
                mock.patch.object(preflight.suite_clone, "cut"), \
                mock.patch.object(preflight.suite_clone, "git", return_value=(0, "a" * 40)), \
                mock.patch.object(preflight, "raw", return_value="`exit 0`"):
            status, _ = preflight.check_commands({"pre": "", "root": tempfile.gettempdir(), "timeout": 5})
        self.assertEqual(status, "PASS")
        self.assertEqual(ran.call_args[0][0][1:], ["-c", "exit 0"])
        self.assertNotIn("shell", ran.call_args[1])


class WindowsRoots(unittest.TestCase):
    """Carbon 12: on Windows the driver's rules carry each plugin root in one slash form, not both."""

    def test_a_windows_root_is_not_also_written_with_forward_slashes(self):
        here = "C:\\Users\\owner\\.claude\\plugins\\cache\\engineering-loop\\engineering-loop\\1.0.0\\scripts"
        with mock.patch.object(project_run, "HERE", here), \
                mock.patch.object(project_run.os.path, "dirname", side_effect=ntpath.dirname), \
                mock.patch.object(project_run.os.path, "isdir", return_value=True), \
                mock.patch.object(project_run.os.path, "realpath", side_effect=lambda value: value):
            rules = project_run.driver_rules("claude")
        self.assertTrue(any("C:\\Users\\owner" in rule for rule in rules))
        self.assertEqual([rule for rule in rules if "C:/Users" in rule], [])


if __name__ == "__main__":
    unittest.main()
