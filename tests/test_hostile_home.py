"""Round 7 (E): the suite does not depend on the person's own git setup.

tests/helpers.py gives every test process its own HOME, XDG_CONFIG_HOME, GIT_CONFIG_GLOBAL (an empty file) and
GIT_CONFIG_NOSYSTEM. This test runs a sample of the suite twice in fresh processes, once with a plain home and once
with a hostile one (commit signing with ssh, a clean filter, a pager, an alias that runs a program), and wants the same
tests to run and pass both times and none of the planted programs to run.
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest

from helpers import write

TESTS = os.path.dirname(os.path.abspath(__file__))
SAMPLE = ("test_loop_paths", "test_verify_checkout", "test_specs_hooks", "test_suite_clone", "test_gate_own_specs",
          "test_specs_round7")
HOSTILE = """[commit]
\tgpgsign = true
[tag]
\tgpgsign = true
[gpg]
\tformat = ssh
[gpg "ssh"]
\tprogram = {program}
[user]
\tsigningkey = /nonexistent/key.pub
[core]
\tpager = {program}
\tfsmonitor = {program}
\thooksPath = {hooks}
[filter "lfs"]
\tclean = {program}
\tsmudge = {program}
\trequired = true
[alias]
\tstatus = !{program}
\tcommit = !{program}
[url "https://invalid.example/"]
\tinsteadOf = file://
"""


def run_sample(env):
    """Run the sample in a fresh process with `env`; return (the 'Ran N tests' count, whether it was OK, the output)."""
    done = subprocess.run([sys.executable, "-m", "unittest", *SAMPLE], cwd=TESTS, env=env, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", check=False, timeout=1500)
    output = done.stdout + done.stderr
    ran = re.search(r"^Ran (\d+) tests?", output, re.MULTILINE)
    return (int(ran.group(1)) if ran else None), done.returncode == 0, output


class HostileHome(unittest.TestCase):
    """A sample of the suite gives the same result under a hostile HOME as under a plain one."""

    def environment(self, home, config):
        """Return the process environment of a person whose git config is `config` in `home`."""
        kept = {name: value for name, value in os.environ.items()
                if not name.startswith(("GIT_", "XDG_")) and name not in ("HOME", "USERPROFILE")}
        return {**kept, "HOME": home, "USERPROFILE": home, "XDG_CONFIG_HOME": os.path.join(home, ".config"),
                "GIT_CONFIG_GLOBAL": config}

    def test_a_sample_runs_the_same_under_a_hostile_home(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = os.path.realpath(folder.name)
        marker = os.path.join(root, "ran")
        program = write(root, "program.sh", f"#!/bin/sh\necho \"$0 $*\" >> {marker}\nexit 1\n")
        os.chmod(program, 0o755)
        hooks = os.path.join(root, "hooks")
        write(hooks, "pre-commit", f"#!/bin/sh\necho hook >> {marker}\nexit 1\n")
        os.chmod(os.path.join(hooks, "pre-commit"), 0o755)
        plain, hostile = os.path.join(root, "plain"), os.path.join(root, "hostile")
        plain_config = write(plain, ".gitconfig", "")
        hostile_config = write(hostile, ".gitconfig", HOSTILE.format(program=program, hooks=hooks))
        write(hostile, ".config/git/config", HOSTILE.format(program=program, hooks=hooks))
        expected = run_sample(self.environment(plain, plain_config))
        self.assertTrue(expected[1], expected[2][-3000:])
        self.assertGreater(expected[0], 100, "the sample is a real one")
        found = run_sample(self.environment(hostile, hostile_config))
        self.assertEqual(found[:2], expected[:2], found[2][-3000:])
        self.assertFalse(os.path.exists(marker), "a program of the hostile config ran: " + (
            open(marker, encoding="utf-8").read()[:500] if os.path.exists(marker) else ""))


if __name__ == "__main__":
    unittest.main()
