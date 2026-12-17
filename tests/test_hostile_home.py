"""Round 7 (E): the suite does not depend on the person's own git setup.

tests/helpers.py gives every test process its own HOME, XDG_CONFIG_HOME, GIT_CONFIG_GLOBAL (an empty file) and
GIT_CONFIG_NOSYSTEM. `HostileHome` runs a sample of the suite twice in fresh processes (one per module, both runs at
once), once with a plain home and once with a hostile one (commit signing with ssh, a clean filter, a pager, an alias
that runs a program), and wants the same tests to run and pass both times and none of the planted programs to run.
Because every module of the sample imports helpers, which overwrites the hostile HOME in the child, that class proves
only the helper.

`RunnerUnderHostileHome` proves the runner: `hostile_home_child.py` imports no helper and calls the production entry
points (`verify_checkout prepare/status/clean`, `suite_clone`, `loop_paths.run_git/run_in`, `project_verify`) under the
hostile HOME as it was set; none of the planted programs runs. The same child with the runner's neutralising of the home
switched off runs them, so the check can fail.
"""
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

from helpers import bashed, write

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
[filter "hostile"]
\tclean = {program}
\tsmudge = {program}
\trequired = true
[alias]
\tstatus = !{program}
\tcommit = !{program}
[url "https://invalid.example/"]
\tinsteadOf = file://
"""


def hostile_text(program, hooks):
    """Return the hostile config naming a program and a hooks folder: with / (a backslash escapes in a config value)."""
    return HOSTILE.format(program=program.replace("\\", "/"), hooks=hooks.replace("\\", "/"))


def run_module(module, env):
    """Run one module of the sample in a fresh process with `env`; return (its 'Ran N tests' count or None, whether it
    was OK, the output)."""
    done = subprocess.run([sys.executable, "-m", "unittest", module], cwd=TESTS, env=env, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", check=False, timeout=1500)
    output = done.stdout + done.stderr
    ran = re.search(r"^Ran (\d+) tests?", output, re.MULTILINE)
    return (int(ran.group(1)) if ran else None), done.returncode == 0, output


def run_samples(*envs):
    """Run the sample once per environment in `envs`, one fresh process per module, all at once up to the CPU count;
    return, per environment, (the tests run in all modules, or None if a module printed no count, whether every module
    was OK, the output of the modules that were not OK, else of all)."""
    jobs = [(module, env) for env in envs for module in SAMPLE]
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(len(jobs), os.cpu_count() or 1))) as pool:
        done = list(pool.map(lambda job: run_module(*job), jobs))
    results = []
    for start in range(0, len(done), len(SAMPLE)):
        part = done[start:start + len(SAMPLE)]
        counts = [count for count, _, _ in part]
        failed = [output for _, ok, output in part if not ok]
        results.append((None if None in counts else sum(counts), not failed,
                        "\n".join(failed or [output for _, _, output in part])))
    return results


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
        program = write(root, "program.sh", f"#!/bin/sh\necho \"$0 $*\" >> {bashed(marker)}\nexit 1\n")
        os.chmod(program, 0o755)
        hooks = os.path.join(root, "hooks")
        write(hooks, "pre-commit", f"#!/bin/sh\necho hook >> {bashed(marker)}\nexit 1\n")
        os.chmod(os.path.join(hooks, "pre-commit"), 0o755)
        plain, hostile = os.path.join(root, "plain"), os.path.join(root, "hostile")
        plain_config = write(plain, ".gitconfig", "")
        hostile_config = write(hostile, ".gitconfig", hostile_text(program, hooks))
        write(hostile, ".config/git/config", hostile_text(program, hooks))
        expected, found = run_samples(self.environment(plain, plain_config),
                                      self.environment(hostile, hostile_config))
        self.assertTrue(expected[1], expected[2][-3000:])
        self.assertGreater(expected[0], 100, "the sample is a real one")
        self.assertEqual(found[:2], expected[:2], found[2][-3000:])
        self.assertFalse(os.path.exists(marker), "a program of the hostile config ran: " + (
            open(marker, encoding="utf-8").read()[:500] if os.path.exists(marker) else ""))


class RunnerUnderHostileHome(unittest.TestCase):
    """The loop's own entry points, started with the person's hostile git config as HOME, run none of its programs."""

    CHILD = os.path.join(TESTS, "hostile_home_child.py")

    def child(self, *flags):
        """Run the child with a hostile home; return (its JSON results, the program's marker lines, the child's stderr)."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = os.path.realpath(folder.name)
        marker = os.path.join(root, "ran")
        program = write(root, "program.sh", f"#!/bin/sh\necho \"$0 $*\" >> {bashed(marker)}\ncat\n")
        os.chmod(program, 0o755)
        hooks = os.path.join(root, "hooks")
        write(hooks, "pre-commit", f"#!/bin/sh\necho hook >> {bashed(marker)}\nexit 1\n")
        os.chmod(os.path.join(hooks, "pre-commit"), 0o755)
        home = os.path.join(root, "hostile")
        config = write(home, ".gitconfig", hostile_text(program, hooks))
        write(home, ".config/git/config", hostile_text(program, hooks))
        kept = {name: value for name, value in os.environ.items()
                if not name.startswith(("GIT_", "XDG_", "ENGINEERING_LOOP")) and name not in ("HOME", "USERPROFILE")}
        env = {**kept, "HOME": home, "USERPROFILE": home, "XDG_CONFIG_HOME": os.path.join(home, ".config"),
               "GIT_CONFIG_GLOBAL": config}
        done = subprocess.run([sys.executable, self.CHILD, *flags], env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", check=False, timeout=600)
        ran = open(marker, encoding="utf-8").read() if os.path.exists(marker) else ""
        return json.loads(done.stdout), ran, done.stderr

    def test_the_child_starts_with_the_hostile_home_and_imports_no_helper(self):
        with open(self.CHILD, encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("import helpers", text)
        self.assertNotIn("from helpers", text)
        self.assertNotIn("hermetic_environment", text)

    def test_the_entry_points_run_none_of_the_programs_of_the_home_and_all_succeed(self):
        results, ran, error = self.child()
        self.assertEqual(ran, "", "a program of the hostile config ran: " + ran[:500])
        self.assertEqual({name: item["code"] for name, item in results.items()},
                         {"verify_checkout prepare": 0, "verify_checkout status": 0, "suite_clone checkout": 0,
                          "suite_clone git status": 0, "loop_paths run_git status": 0, "loop_paths run_in commit": 0,
                          "project_verify is_committed": 0, "verify_checkout clean": 0}, (results, error[-1500:]))

    def test_the_same_child_runs_them_when_the_runner_does_not_neutralise_the_home(self):
        results, ran, _ = self.child("leaky")
        self.assertNotEqual(ran, "", f"the hostile home was not reached, so the check above proves nothing: {results}")


if __name__ == "__main__":
    unittest.main()
