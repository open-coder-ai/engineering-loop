"""CHECK6-2: an Install that writes into the loop's venv says why in the box; the push text gives one instruction."""
import os
import sys
import unittest

from helpers import SCRIPTS, write
from test_check6_cause import BOX, Project
from test_onboard_all_or_nothing import Base

sys.path.insert(0, SCRIPTS)
import interpreter  # noqa: E402
import onboard_remote  # noqa: E402
import preflight_commands_why  # noqa: E402

PIP = ("Using cached cowsay-6.1-py3-none-any.whl (25 kB)\nInstalling collected packages: cowsay\n"
       "ERROR: Could not install packages due to an OSError: [Errno 13] Permission denied: "
       "'/home/x/.engineering-loop/venvs/p/lib/python3.13/site-packages/cowsay'\nCheck the permissions.")
WRITE_VENV = ("import pathlib, sysconfig; pathlib.Path(sysconfig.get_paths()['purelib'], 'planted.txt')"
              ".write_text('x')")


class Cause(unittest.TestCase):
    """The plain cause for pip's cached-then-denied output, and no cause invented for other denials."""

    def test_pip_denied_on_site_packages_names_the_read_only_environment(self):
        said = preflight_commands_why.cause("python3 -m pip install cowsay", PIP, {}, "")
        self.assertIn("writes into the loop's python environment", said)
        self.assertIn("requirements.txt or pyproject.toml", said)

    def test_a_denial_elsewhere_is_not_blamed_on_the_environment(self):
        text = "PermissionError: [Errno 13] Permission denied: '/etc/shadow'"
        self.assertEqual(preflight_commands_why.cause("cat", text, {}, ""), "")


@unittest.skipUnless(BOX, "the verify box is not available here")
class InTheBox(Project):
    """The box still reads the venv and nothing more: an Install cannot write it, a secret and the home stay shut."""

    def test_a_command_that_writes_the_venv_fails_with_the_cause_and_writes_nothing(self):
        status, text = self.check(Install=f"`python3 -c \"{WRITE_VENV}\"`")
        self.assertEqual(status, "fail")
        self.assertIn("writes into the loop's python environment", text.splitlines()[0])
        venvs = os.path.join(self.home, ".engineering-loop", "venvs")
        planted = [name for base, _, names in os.walk(venvs) for name in names if name == "planted.txt"]
        self.assertEqual(planted, [])

    def test_a_secret_and_a_file_in_the_home_stay_unreadable_with_the_venv_on_path(self):
        write(self.home, ".ssh/id_rsa", "key\n")
        write(self.home, "notes.txt", "private\n")
        for name in (".ssh/id_rsa", "notes.txt"):
            with self.subTest(name):
                status, text = self.check(Unit_tests=f"`python3 -c \"open({os.path.join(self.home, name)!r}).read()\"`")
                self.assertEqual(status, "fail")
                self.assertIn("PermissionError", text)


class OneInstruction(Base):
    """S1a F1: after a failed push the message gives one instruction, the push to finish, never 'run this again'."""

    both = ("--git-init", "--remote", "github", "--project-remote", "github")

    def test_a_failed_push_never_says_to_run_this_again(self):
        self.fake_gh()
        specs = os.path.join(self.top, "proj-specs")
        code, said = self.main(*self.both, fail_push=[specs, self.project])
        self.assertEqual(code, 1, said)
        self.assertNotIn("run this again", said)
        self.assertIn("run setup again with the same answers and it finishes the pushes", said)
        self.assertIn(f"git -C {interpreter.path_word(specs)} push -u origin HEAD", said)  # as the message writes it

    def test_the_doctor_fix_still_says_to_run_again(self):
        """Nothing was made yet when doctor reads a remote it cannot use: running it again is the right step."""
        self.assertIn("run this again", onboard_remote.fix("<specs>", "https://github.com/o/n.git"))
        self.assertNotIn("run this again", onboard_remote.fix("<specs>", "https://github.com/o/n.git", pushed=True))
