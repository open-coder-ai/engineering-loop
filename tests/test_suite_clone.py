"""Tests that every place the approved commands run gets the same cut-off clone and environment (review round 1)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import test_preflight
from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import preflight  # noqa: E402
import project_run  # noqa: E402
import suite_box  # noqa: E402
import suite_clone  # noqa: E402

OBSERVE = ("import json, os, subprocess, sys; out = lambda *a: subprocess.run(['git', *a], capture_output=True, "
           "text=True); json.dump({'cwd': os.getcwd(), 'origin': out('remote', 'get-url', 'origin').stdout.strip(), "
           "'push': out('push', 'origin', 'HEAD:refs/heads/reached-from-check6').returncode, "
           "'tokens': sorted(n for n in os.environ if n in ('GH_TOKEN', 'GITHUB_TOKEN'))}, sys.stdout)")


class CheckSix(test_preflight.Case):
    """H1: preflight check 6 runs the commands in the shared clone, as the driver's suites do."""

    def observe(self):
        """Point origin at a local bare remote; return (the check's result, what the command saw, the remote)."""
        remote = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, remote, True)
        self.git("init", "-q", "--bare", "-b", "main", repo=remote)
        self.git("remote", "set-url", "origin", remote)
        write(self.repo, "observe.py", OBSERVE + "\n")  # in the clone: the box hides a script left in the real temp folder
        self.set_preflight(**{"Unit tests": f"`{sys.executable} observe.py`"})
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "preflight")
        outputs, real = [], suite_box.boxed_run  # the box stops a write outside the clone: the command prints it

        def spy(*args, **kwargs):
            """Keep the command's output, which the check does not print on a pass."""
            result = real(*args, **kwargs)
            outputs.append(result[1])
            return result

        with mock.patch.dict(os.environ, {"GH_TOKEN": "leak", "GITHUB_TOKEN": "leak"}), \
                mock.patch.object(suite_box, "boxed_run", spy):
            found = self.status(preflight.check_commands)
        return found, json.loads(outputs[0].splitlines()[-1]), remote

    def test_check_six_runs_in_a_cut_off_clone_without_tokens(self):
        (status, message), seen, remote = self.observe()
        self.assertEqual(status, "pass", message)
        self.assertNotEqual(os.path.realpath(seen["cwd"]), os.path.realpath(self.repo))
        self.assertEqual(seen["origin"], suite_clone.NO_REMOTE)
        self.assertNotEqual(seen["push"], 0)
        self.assertEqual(self.git("for-each-ref", "refs/heads/reached-from-check6", repo=remote), "")
        self.assertEqual(seen["tokens"], [])

    def test_a_command_that_needs_a_dropped_variable_fails_naming_it(self):
        need = f"{sys.executable} -c \"import os, sys; sys.exit(0 if os.environ.get('GITHUB_TOKEN') else 5)\""
        self.set_preflight(**{"Unit tests": f"`{need}`"})
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "x"}):
            status, message = self.status(preflight.check_commands)
        self.assertEqual(status, "fail")
        self.assertIn("without", message)
        self.assertIn("GITHUB_TOKEN", message)
        self.assertIn("cannot be an approved command", message)


class Clone(RepoCase):
    """M3: the clone shares no object file with the production clone and keeps no record of its path."""

    def setUp(self):
        """Commit a file and make a cut-off clone of it, after a fetch from the production path as deliver does."""
        super().setUp()
        write(self.repo, "a.txt", "a\n")
        self.head = self.commit("one")
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.tree = suite_clone.checkout(self.repo, self.folder, self.head, (
            ("fetch", "--quiet", self.repo, f"+{self.head}:refs/remotes/origin/loop/x"),
            ("checkout", "--quiet", "-B", "loop/x", self.head)))
        suite_clone.cut(self.tree)

    def test_no_object_file_is_shared(self):
        objects = os.path.join(self.tree, ".git", "objects")
        for root, _, names in os.walk(objects):
            for name in names:
                self.assertEqual(os.stat(os.path.join(root, name)).st_nlink, 1, name)

    def test_the_production_path_is_written_nowhere_in_the_clones_git_folder(self):
        needles = {self.repo.encode(), os.path.realpath(self.repo).encode()}
        for root, _, names in os.walk(os.path.join(self.tree, ".git")):
            for name in names:
                with open(os.path.join(root, name), "rb") as handle:
                    data = handle.read()
                self.assertFalse(any(needle in data for needle in needles), os.path.join(root, name))
        self.assertEqual(suite_clone.git(self.tree, "remote", "get-url", "--push", "origin")[1], suite_clone.NO_REMOTE)


class Environment(unittest.TestCase):
    """M4 and L5: the operator's git settings stay; credentials go by rule; ordinary variables pass."""

    def test_the_credential_reset_comes_after_the_operators_own_entries(self):
        base = {"PATH": os.environ["PATH"], "GIT_CONFIG_COUNT": "2",
                "GIT_CONFIG_KEY_0": "url.https://a.example/.insteadOf", "GIT_CONFIG_VALUE_0": "x:",
                "GIT_CONFIG_KEY_1": "url.https://b.example/.insteadOf", "GIT_CONFIG_VALUE_1": "y:"}
        env = suite_clone.environment(base)
        self.assertEqual((env["GIT_CONFIG_COUNT"], env["GIT_CONFIG_KEY_2"], env["GIT_CONFIG_VALUE_2"]),
                         ("3", "credential.helper", ""))
        found = subprocess.run(["git", "config", "--get-regexp", r"^url\."], env=env, capture_output=True, text=True,
                               check=False, cwd=tempfile.gettempdir()).stdout.splitlines()
        self.assertEqual(len(found), 2, found)

    def test_credentials_are_dropped_by_rule_and_ordinary_variables_pass(self):
        secret = ("GITHUB_PAT", "GH_CONFIG_DIR", "GIT_SSH_COMMAND", "GIT_SSH", "NPM_TOKEN", "MY_PAT", "GITHUB_TOKEN",
                  "GH_TOKEN", "SSH_AUTH_SOCK", "GIT_ASKPASS", "SSH_ASKPASS", "GIT_CONFIG_PARAMETERS")
        ordinary = ("PATH", "HOME", "LANG", "FOO", "PYTHONPATH", "TOKENIZER", "GIT_AUTHOR_NAME")
        env = suite_clone.environment({name: "v" for name in secret + ordinary})
        self.assertEqual([name for name in secret if name in env], [])
        self.assertEqual([name for name in ordinary if name not in env], [])

    def test_the_driver_suites_use_the_shared_environment(self):
        with mock.patch.object(project_run.suite_clone, "environment", return_value={"X": "1"}) as shared, \
                mock.patch.object(project_run.subprocess, "Popen", side_effect=OSError("no")) as popen:
            self.assertEqual(project_run.run_suite({"cfg": {"suite": ["c"], "hours": 1}}, "t"), "c")
        shared.assert_called_once()
        self.assertEqual(popen.call_args[1]["env"], {"X": "1"})


class ProbeCapSeesPending(unittest.TestCase):
    """PREFLIGHT-FIX D-1 replaces M2: a probe left uncounted by a failed start no longer shrinks the next probe's cap."""

    def test_a_pending_record_leaves_the_cap_and_is_counted_later(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        write(folder, "preflight-probe-earlier.out", json.dumps({"total_cost_usd": 0.9}))
        seen = []
        ctx = {"sessions_dir": folder, "preflight": ["x"],
               "cfg": {"suite": [], "usd_cap": 1.0, "session_limits": {"turns": None, "usd": None}}}
        with mock.patch.object(project_run, "check_run", side_effect=lambda *a: seen.append(a[4])):
            project_run.run_preflight(ctx)
        self.assertEqual(seen[0][project_run.PROBE_USD], "1.0")
        self.assertTrue(os.path.exists(os.path.join(folder, "preflight-probe-earlier.out")), "counted only once, later")


if __name__ == "__main__":
    unittest.main()
