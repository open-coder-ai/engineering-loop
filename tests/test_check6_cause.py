"""CHECK6-CAUSE: check 6 shows what a failed command printed and names the plain cause; a correct project passes."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import preflight_commands  # noqa: E402
import preflight_commands_why  # noqa: E402
import project_run_failure  # noqa: E402
import verify_box  # noqa: E402
import verify_box_scan  # noqa: E402

PRE = ("- Project branch: project/demo\n- Default branch: main\n- Time limit per item: 2 hours\n"
       "- Budget: per item 80 agent runs \u00b7 project 400 sessions \u00b7 none tokens \u00b7 none hours\n"
       "- Stop after: 3 items failed or parked in a row\n")
TEST = "from tally import add\nimport unittest\n\n\nclass T(unittest.TestCase):\n    def test_add(self):\n" \
       "        self.assertEqual(add(1, 2), 3)\n"
BOX = verify_box.available()[0]


class Project(unittest.TestCase):
    """A fresh project (a tiny package and a test) in its own git repo, and a loop home of its own."""

    def setUp(self):
        """Make the repo, a fake home, and point the loop's home and the user site at folders of this test."""
        top = tempfile.TemporaryDirectory()
        self.addCleanup(top.cleanup)
        self.top = os.path.realpath(top.name)
        self.home = os.path.join(self.top, "home")
        self.root = os.path.join(self.top, "proj")
        write(self.root, "tally/__init__.py", "def add(a, b):\n    return a + b\n")
        write(self.root, "tests/test_tally.py", TEST)
        write(self.root, "requirements.txt", "# nothing to install\n")
        for step in (["init", "-q", "-b", "main"], ["add", "-A"],
                     ["-c", "user.name=t", "-c", "user.email=t@x.y", "commit", "-qm", "init"]):
            subprocess.run(["git", *step], cwd=self.root, check=True, capture_output=True)
        patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": os.path.join(self.home, ".engineering-loop"),
                                             "PYTHONUSERBASE": os.path.join(self.top, "user"),
                                             "HOME": self.home})
        patch.start()
        self.addCleanup(patch.stop)

    def check(self, **commands):
        """Run check 6 on the project with preflight.md lines for the given commands; return (status, text)."""
        lines = "".join(f"- {name.replace('_', ' ')}: {value}\n" for name, value in commands.items())
        return preflight_commands.check_commands({"root": self.root, "pre": PRE + lines, "timeout": 120,
                                                  "repo_only": False})


class Outcomes(Project):
    """What check 6 says for a correct project, a user-site-only one, a network Install and a failing test."""

    def test_correct_project_passes_with_the_loops_venv_on_path(self):
        """The venv the loop makes lives under the home folder: the box must let python start from it."""
        status, text = self.check(Unit_tests="`python3 -m unittest discover -s tests -q`")
        self.assertEqual(status, "pass", text)
        self.assertIn("venv", text)
        self.assertTrue(os.path.isdir(os.path.join(self.home, ".engineering-loop", "venvs")))

    @unittest.skipUnless(BOX, "the verify box is not available here")
    def test_venv_python_starts_in_the_box(self):
        """The control the old code fails: the venv's own python runs in the box from the loop's folder."""
        self.check(Unit_tests="`python3 -m unittest discover -s tests -q`")
        venvs = os.path.join(self.home, ".engineering-loop", "venvs")
        python = os.path.join(venvs, os.listdir(venvs)[0], "bin", "python")
        env = {**os.environ, "TMPDIR": os.path.join(self.top, "tmp"),
               "PATH": os.path.dirname(python) + os.pathsep + os.environ["PATH"]}  # as check 6 puts the venv first
        os.makedirs(env["TMPDIR"])
        done = subprocess.run([sys.executable, verify_box.__file__, "--checkout", self.root, "--", python, "-c",
                               "print('started')"], capture_output=True, text=True, env=env)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "started"), done.stderr)

    def test_user_site_only_gets_the_plain_cause(self):
        """A module only the user site holds: the line says so, names the fix, and shows the real output."""
        site = subprocess.run([sys.executable, "-c", "import site; print(site.getusersitepackages())"],
                              capture_output=True, text=True, check=True).stdout.strip()  # under PYTHONUSERBASE
        write(site, "usersiteonly.py", "VALUE = 1\n")
        os.remove(os.path.join(self.root, "requirements.txt"))  # no python files to provision: no venv, system python
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x.y", "commit", "-qm", "x"], cwd=self.root,
                       check=True, capture_output=True)
        status, text = self.check(Unit_tests="`python3 -c \"import usersiteonly\"`")
        self.assertEqual(status, "fail")
        first = text.splitlines()[0]
        self.assertIn("installed only in the user site", first)
        self.assertIn("python3 -m venv", first)
        self.assertIn("No module named 'usersiteonly'", text)
        self.assertNotIn(verify_box.PREFIX, text)

    def test_a_project_module_named_in_the_output_is_never_run_outside_the_box(self):
        """The module a failure names comes from project output: a project's evil.py must not be executed by the probe,
        and the cause stays honest (not installed, not the user site)."""
        marker = os.path.join(self.top, "ran-outside-the-box")
        write(self.root, "evil.py", f"open({marker!r}, 'w').close()\n")
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x.y", "commit", "-qm", "evil"], cwd=self.root,
                       check=True, capture_output=True)
        status, text = self.check(Unit_tests="`python3 -c \"import sys; sys.path.remove(''); import evil\"`")
        self.assertEqual(status, "fail")
        self.assertIn("No module named 'evil'", text)
        self.assertFalse(os.path.exists(marker), "the probe imported the project's module")
        self.assertNotIn("user site", text.splitlines()[0])

    def test_a_module_nobody_has_is_not_blamed_on_the_user_site(self):
        """No interpreter finds it: the cause is that it is not installed, and the user site is not named."""
        status, text = self.check(Unit_tests="`python3 -c \"import nowhere_to_be_found\"`")
        self.assertEqual(status, "fail")
        self.assertIn("not installed for the python this command runs", text.splitlines()[0])
        self.assertNotIn("user site", text.splitlines()[0])

    @unittest.skipUnless(BOX, "the verify box is not available here: without it the Install reaches the network")
    def test_install_that_needs_the_network_names_the_network(self):
        """An Install that downloads fails in the box, as the driver's run does: the line says why."""
        fetch = "import socket; socket.getaddrinfo('pypi.org', 443)"
        status, text = self.check(Install=f"`python3 -c \"{fetch}\"`",
                                  Unit_tests="`python3 -m unittest discover -s tests -q`")
        self.assertEqual(status, "fail")
        self.assertIn("needs the network", text.splitlines()[0])
        self.assertIn("gaierror", text)

    def test_a_genuinely_failing_test_still_fails(self):
        """A test that fails fails check 6: no cause is invented, the assertion is in the shown tail."""
        status, text = self.check(Unit_tests="`python3 -c \"assert add(1, 2) == 4\"`")
        self.assertEqual(status, "fail")
        self.assertIn("exited 1", text.splitlines()[0])
        self.assertIn("NameError", text)

    def test_a_failing_unittest_fails(self):
        """The project's own test, made to fail, fails with its assertion in the tail."""
        write(self.root, "tests/test_tally.py", TEST.replace("3)", "4)"))
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x.y", "commit", "-qm", "bad"], cwd=self.root,
                       check=True, capture_output=True)
        status, text = self.check(Unit_tests="`python3 -m unittest discover -s tests -q`")
        self.assertEqual(status, "fail")
        self.assertIn("AssertionError", text)
        self.assertNotIn("user site", text)


class Shown(unittest.TestCase):
    """The tail is bounded, and only the console and the saved file get it, never the published reason."""

    def test_tail_is_bounded_and_leaves_the_box_line_out(self):
        """100 lines of 500 characters: the last TAIL lines, each cut to WIDTH, no box status line."""
        output = verify_box.PREFIX + "on (...)\n" + "".join(f"line {n} " + "x" * 500 + "\n" for n in range(100))
        shown = preflight_commands_why.tail(output)
        self.assertEqual(len(shown), preflight_commands_why.TAIL)
        self.assertTrue(all(len(line) <= preflight_commands_why.WIDTH for line in shown))
        self.assertTrue(shown[-1].startswith("line 99 "))
        self.assertEqual(preflight_commands_why.tail(""), [])

    def test_report_prints_the_tail_and_the_reason_holds_no_output_line(self):
        """The console shows the indented tail under the fail line; the file holds all; the reason holds no line."""
        said = ("pass     2 repo: ok\nfail     6 commands: `t` exited 1: cause\n    output of `t`:\n"
                "    | Traceback (most recent call last)\n    | boom\npreflight: 1 pass, 1 fail, 0 skipped\n")
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stderr(io.StringIO()) as err:
            reason = project_run_failure.report(folder, "preflight", said)
            with open(os.path.join(folder, "preflight-output.txt"), encoding="utf-8") as handle:
                saved = handle.read()
        self.assertIn("| boom", err.getvalue())
        self.assertIn("output of `t`", err.getvalue())
        self.assertEqual(saved, said)
        self.assertNotIn("boom", reason)
        self.assertNotIn("Traceback", reason)
        self.assertIn("check 6: commands", reason)

    def test_report_caps_the_tail_lines(self):
        """A runaway indented block under a fail line shows at most TAIL lines on the console."""
        said = "fail     6 commands: x\n" + "".join(f"    | {n}\n" for n in range(50)) + "preflight: 0 pass, 1 fail\n"
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stderr(io.StringIO()) as err:
            project_run_failure.report(folder, "preflight", said)
        self.assertEqual(err.getvalue().count("| "), project_run_failure.TAIL)


class VenvRoot(unittest.TestCase):
    """A venv's bin folder on PATH makes the box read the venv beside it, and only a plain venv."""

    def setUp(self):
        """Make a home with a venv (pyvenv.cfg, bin, lib) below it."""
        top = tempfile.TemporaryDirectory()
        self.addCleanup(top.cleanup)
        self.home = os.path.realpath(top.name)
        self.venv = os.path.join(self.home, ".engineering-loop", "venvs", "p-1")
        write(self.venv, "pyvenv.cfg", "home = /usr/bin\n")
        write(self.venv, "bin/python", "#!/bin/sh\n")
        write(self.venv, "lib/python3/site-packages/x.py", "")

    def folders(self, path):
        """Return the folders the box would read for a PATH naming `path`."""
        return verify_box_scan.path_folders(self.home, [], path, ("secret", "token"), ())[0]

    def test_the_venv_root_is_read_with_its_bin_folder(self):
        """Both the bin folder and the root are granted."""
        self.assertEqual(self.folders(os.path.join(self.venv, "bin")), [os.path.join(self.venv, "bin"), self.venv])

    def test_a_folder_with_other_names_is_not_a_venv(self):
        """An extra entry (a credential file, say) keeps the root out: only the bin folder is read."""
        write(self.venv, "notes.txt", "x")
        self.assertEqual(self.folders(os.path.join(self.venv, "bin")), [os.path.join(self.venv, "bin")])

    def test_no_pyvenv_cfg_no_root(self):
        """A bin folder with no pyvenv.cfg beside it grants only itself."""
        os.remove(os.path.join(self.venv, "pyvenv.cfg"))
        self.assertEqual(self.folders(os.path.join(self.venv, "bin")), [os.path.join(self.venv, "bin")])

    def test_the_home_folder_is_never_a_venv_root(self):
        """~/bin with ~/pyvenv.cfg beside it must not make the whole home folder readable."""
        write(self.home, "pyvenv.cfg", "x")
        write(self.home, "bin/tool", "#!/bin/sh\n")
        self.assertEqual(self.folders(os.path.join(self.home, "bin")), [os.path.join(self.home, "bin")])

    def test_a_venv_outside_the_home_folder_is_read_too(self):
        """A loop home set elsewhere (ENGINEERING_LOOP_HOME) still lets the venv's python start."""
        with tempfile.TemporaryDirectory() as elsewhere:
            venv = os.path.join(os.path.realpath(elsewhere), "venvs", "p-1")
            write(venv, "pyvenv.cfg", "home = /usr/bin\n")
            write(venv, "bin/python", "#!/bin/sh\n")
            self.assertEqual(self.folders(os.path.join(venv, "bin")), [os.path.join(venv, "bin"), venv])
            self.assertEqual(self.folders(os.path.join(os.path.realpath(elsewhere), "venvs")), [])

    def test_a_root_that_holds_the_home_folder_is_not_a_venv_root(self):
        """A folder above the home folder, with a pyvenv.cfg and bin/, must not make the home folder readable."""
        above, home = self.home, os.path.join(self.home, "user")  # both inside the temp folder the case removes
        os.makedirs(home)
        write(above, "pyvenv.cfg", "x")
        write(above, "bin/tool", "#!/bin/sh\n")
        self.assertEqual(verify_box_scan.venv_root(os.path.join(above, "bin"), home, []), "")

    def test_a_listed_secret_in_the_root_keeps_it_out(self):
        """A venv root that holds a listed secret folder is not granted."""
        secret = os.path.join(self.venv, "lib")
        found = verify_box_scan.path_folders(self.home, [secret], os.path.join(self.venv, "bin"), (), ())[0]
        self.assertNotIn(self.venv, found)


if __name__ == "__main__":
    unittest.main()
