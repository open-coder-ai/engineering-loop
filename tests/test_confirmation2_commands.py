"""Confirmation review 2, item R1 (Grok 5): an approved command runs as the gate read it, or is recorded unrunnable."""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import preflight  # noqa: E402
from preflight_patch import patch_preflight  # noqa: E402
import project_run  # noqa: E402
import suite_box  # noqa: E402
import suite_clone  # noqa: E402
import verify_box  # noqa: E402

EXE = sys.executable.replace("\\", "/")  # a command names the interpreter with / (a backslash is an escape to bash)


def boxed(tree, *words):
    """Return the whole argv a suite command is started as: through the box launcher where the box is available."""
    if verify_box.available()[0]:
        return [sys.executable, verify_box.__file__, "--checkout", tree, "--", *words]
    return list(words)


class RunAsJudged(unittest.TestCase):
    """Grok 5: an approved command runs as bash reads it, or as a plain argv with no shell; never through cmd.exe."""

    def popen_argv(self, command):
        """Return what run_suite hands Popen for one command."""
        with mock.patch.object(suite_box.subprocess, "Popen", side_effect=OSError("stop")) as popen:
            project_run.run_suite({"cfg": {"suite": [command], "hours": 1}}, tempfile.gettempdir())
        self.assertNotIn("shell", popen.call_args[1])
        return popen.call_args[0][0]

    def test_a_plain_program_runs_as_an_argv_and_anything_else_through_bash(self):
        python = shutil.which("python3").replace("\\", "/")  # a backslash is an escape to bash: plain only with /
        tree = tempfile.gettempdir()
        self.assertEqual(self.popen_argv(f"{python} -m unittest -q"), boxed(tree, python, "-m", "unittest", "-q"))
        for command in ('FOO=1 python3 -m unittest', "python3 -m unittest | tee x", 'python3 -c "print(1)"',
                        "cd tests && python3 -m unittest", "exit 0"):
            argv = self.popen_argv(command)
            self.assertEqual(argv[:len(boxed(tree))], boxed(tree), command)  # through the box where there is one
            words = argv[len(boxed(tree)):]
            self.assertEqual((os.path.splitext(os.path.basename(words[0]))[0], words[1:]), ("bash", ["-c", command]), command)

    def test_a_bash_only_command_and_a_normal_command_pass_in_the_suite(self):
        tree = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tree, True)
        command = '[[ -n "$BASH_VERSION" ]]'
        self.assertIsNone(project_run.run_suite({"cfg": {"suite": [command], "hours": 1}}, tree))
        self.assertIsNone(project_run.run_suite({"cfg": {"suite": [f"{EXE} -c pass"], "hours": 1}}, tree))

    def test_bash_off_path_is_found_where_it_usually_is_and_sh_is_never_used(self):
        empty = {"PATH": tempfile.gettempdir()}
        with mock.patch.object(suite_clone.os, "name", "posix"), \
                mock.patch.object(suite_clone.os, "access", return_value=True), \
                mock.patch.object(suite_clone.shutil, "which", return_value=None):
            for present, expected in ((("/usr/bin/bash", "/bin/sh"), "/usr/bin/bash"), (("/bin/sh",), None)):
                with mock.patch.object(suite_clone.os.path, "isfile", side_effect=lambda path: path in present):
                    self.assertEqual(suite_clone.shell(empty), expected, present)

    def test_with_no_bash_a_redirect_that_sh_would_pass_is_not_run_and_a_plain_command_still_runs(self):
        failing = f'{EXE} -c "import sys; sys.exit(1)" &> out.log'
        tree = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tree, True)
        with mock.patch.object(suite_clone, "shell", return_value=None):
            with self.assertRaises(project_run.Refused) as refused:
                project_run.run_suite({"cfg": {"suite": [failing], "hours": 1}}, tree)
            self.assertIn("could not run", str(refused.exception))
            self.assertIsNone(project_run.run_suite({"cfg": {"suite": [f"{EXE} -c pass"], "hours": 1}},
                                                    tree))
        self.assertEqual(project_run.run_suite({"cfg": {"suite": [failing], "hours": 1}}, tree), failing)

    def test_with_no_shell_the_command_could_not_run_which_is_not_a_failing_suite(self):
        with mock.patch.object(suite_clone, "shell", return_value=None):
            with self.assertRaises(suite_clone.NoShell) as raised:
                suite_clone.command_argv("python3 -m unittest | tee x")
            self.assertIn("could not run", str(raised.exception))
            with self.assertRaises(project_run.Refused) as refused:
                project_run.run_suite({"cfg": {"suite": ["cd tests && ls"], "hours": 1}}, tempfile.gettempdir())
        self.assertIn("not a failing suite", str(refused.exception))

    def test_check_six_fails_early_when_no_shell_can_run_a_later_command(self):
        value = f"`cd tests && ls` ({project_run.LATER})"
        with mock.patch.object(suite_clone, "shell", return_value=None), \
                patch_preflight("raw", side_effect=lambda pre, label: value if label == "Unit tests"
                                  else ""), \
                mock.patch.object(preflight.suite_clone, "checkout") as checkout:
            status, message = preflight.check_commands({"pre": "", "root": tempfile.gettempdir(), "timeout": 5})
        self.assertEqual(status, "fail")
        self.assertIn("could not run", message)
        checkout.assert_not_called()

    def test_on_windows_bash_is_git_bash_beside_git_never_wsl(self):
        found = {"git": "/Git/cmd/git.exe", "bash": "/Windows/System32/bash.exe"}
        with mock.patch.object(suite_clone.os, "name", "nt"), \
                mock.patch.object(suite_clone.shutil, "which", side_effect=lambda name, path=None: found[name]), \
                mock.patch.object(suite_clone.os.path, "isfile", side_effect=lambda p: os.path.splitdrive(p)[1].replace("\\", "/") == "/Git/bin/bash.exe"):  # a drive on Windows
            self.assertEqual(os.path.splitdrive(suite_clone.shell({"PATH": "x"}))[1].replace("\\", "/"), "/Git/bin/bash.exe")

    def test_check_six_runs_the_command_as_judged(self):
        with patch_preflight("run", return_value=(0, "")) as ran, \
                mock.patch.object(preflight.suite_clone, "checkout", return_value=tempfile.gettempdir()), \
                mock.patch.object(preflight.suite_clone, "cut"), \
                mock.patch.object(preflight.suite_clone, "git", return_value=(0, "a" * 40)), \
                patch_preflight("raw", return_value="`exit 0`"):
            status, _ = preflight.check_commands({"pre": "", "root": tempfile.gettempdir(), "timeout": 5})
        self.assertEqual(status, "pass")
        argv = ran.call_args[0][0]
        self.assertEqual(argv[:len(boxed(tempfile.gettempdir()))], boxed(tempfile.gettempdir()))
        self.assertEqual(argv[len(boxed(tempfile.gettempdir())) + 1:], ["-c", "exit 0"])
        self.assertNotIn("shell", ran.call_args[1])



if __name__ == "__main__":
    unittest.main()
