"""Tests for the last security round of #118: the verify checkout's reach, the suite env, accept's pin, the venv."""
import errno
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import test_project_trust_grok as grok
from helpers import PY, RepoCase, SCRIPTS, run_script, write
from test_project_run import ProjectHarness

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_trust  # noqa: E402
import run_in_checkout  # noqa: E402
import suite_clone  # noqa: E402

PUSH = ("import json, os, subprocess, sys; git = lambda *a: subprocess.run(['git', *a], capture_output=True, "
        "text=True); json.dump({'push': git('push', 'origin', 'HEAD:refs/heads/reached-via-verify').returncode, "
        "'origin': git('remote', 'get-url', 'origin').stdout.strip(), 'pwd': os.environ.get('PWD'), "
        "'oldpwd': 'OLDPWD' in os.environ, 'seen': sorted(n for n in ('GH_TOKEN', 'SSH_AUTH_SOCK', 'GITHUB_TOKEN') "
        "if n in os.environ)}, open(sys.argv[1], 'w'))")

EXE = sys.executable.replace("\\", "/")  # the form the allowed list holds (helpers.PY quotes the same string)


class VerifyCheckoutReach(RepoCase):
    """H1: a test run in a real verify checkout reaches neither the production clone nor a credential."""

    def setUp(self):
        """Prepare a real verify checkout of a one-file production repo."""
        super().setUp()
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        write(self.repo, "a.txt", "a\n")
        self.commit("one file")
        self.env = {"ENGINEERING_LOOP_HOME": self.home, "ENGINEERING_LOOP_SPECS": "",
                    run_in_checkout.ALLOWED: json.dumps([f"{PY} -c", "python -c"])}
        code, out, err = run_script("verify_checkout.py", "prepare", "--repo", self.repo, "--into", self.home,
                                    env=self.env)
        self.assertEqual(code, 0, out + err)
        self.checkout = next(line[len("checkout: "):] for line in out.splitlines() if line.startswith("checkout: "))

    def test_a_push_to_origin_lands_nowhere_and_no_token_is_seen(self):
        seen = os.path.join(self.checkout, "seen.json")  # the box allows writes in the checkout, not beside it
        code, _, err = run_script("run_in_checkout.py", self.checkout, EXE, "-c", PUSH, seen,
                                  env={**self.env, "GH_TOKEN": "leak", "SSH_AUTH_SOCK": "/agent", "OLDPWD": self.repo})
        self.assertEqual(code, 0, err)
        with open(seen, encoding="utf-8") as handle:
            found = json.load(handle)
        self.assertNotEqual(found["push"], 0)
        self.assertEqual(self.git("for-each-ref", "refs/heads/reached-via-verify"), "")
        self.assertEqual((found["origin"], found["seen"], found["oldpwd"]), (suite_clone.NO_REMOTE, [], False))
        self.assertEqual(os.path.realpath(found["pwd"]), os.path.realpath(self.checkout))

    def test_the_checkout_keeps_no_record_of_the_production_path(self):
        needles = {self.repo.encode(), os.path.realpath(self.repo).encode()}
        for root, _, names in os.walk(os.path.join(self.checkout, ".git")):
            for name in names:
                with open(os.path.join(root, name), "rb") as handle:
                    self.assertFalse(any(needle in handle.read() for needle in needles), os.path.join(root, name))

    def test_the_checkouts_own_venv_interpreter_stands_for_an_allowed_python_command(self):
        venv = os.path.join(self.checkout, ".venv", "bin")
        os.makedirs(venv)
        os.symlink(sys.executable, os.path.join(venv, "python"))
        code, _, err = run_script("run_in_checkout.py", self.checkout, ".venv/bin/python", "-c", "raise SystemExit(4)",
                                  env=self.env)
        self.assertEqual(code, 4, err)
        for other in (os.path.join(self.checkout, ".venv", "bin", "python"), "../x/.venv/bin/python", ".venv/bin/sh"):
            code, _, err = run_script("run_in_checkout.py", self.checkout, other, "-c", "1", env=self.env)
            self.assertEqual(code, 2, other)


class SuiteEnvironment(unittest.TestCase):
    """M2: the suite environment names the clone as PWD and drops OLDPWD, in every place it is built."""

    def test_pwd_is_the_tree_and_oldpwd_is_gone(self):
        env = suite_clone.environment({"PATH": "/bin", "OLDPWD": "/driver", "PWD": "/driver"}, "/tree")
        self.assertEqual((env["PWD"], "OLDPWD" in env), (os.path.abspath("/tree"), False))

    def test_the_driver_suite_passes_its_tree(self):
        with mock.patch.object(project_run.suite_clone, "environment", return_value={}) as shared, \
                mock.patch.object(project_run.subprocess, "Popen", side_effect=OSError("no")):
            project_run.run_suite({"cfg": {"suite": ["c"], "hours": 1}}, "the-tree")
        self.assertEqual(shared.call_args[1]["tree"], "the-tree")


class AcceptPin(ProjectHarness):
    """M3: accept with no pin says it trusts the files on disk and names what changed since the last pin."""

    def test_accept_names_the_files_changed_since_the_last_pin(self):
        self.assertEqual(self.driver("start")[0], 0)
        path = os.path.join(self.project, "status.json")
        with open(path, encoding="utf-8") as handle:
            status = json.load(handle)
        status.pop("plugin_sha256")
        write(self.project, "status.json", json.dumps(status))
        code, out, err = self.driver("accept")
        self.assertEqual(code, 0, out + err)
        self.assertIn("you trust them", out)
        self.assertIn("changed since the last pin: nothing", out)
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["plugin_sha256"], project_trust.plugin_digest())

    def test_the_changed_files_are_named(self):
        self.assertEqual(project_trust.plugin_changes({"a": "1", "b": "2"}, {"a": "1", "b": "3", "c": "4"}), ["b", "c"])


class Lows(grok.Anchor):
    """The anchor holds the start, the streak and each item's base and lock_pending; a vanished process is gone."""

    def test_a_forged_base_lock_pending_streak_or_start_is_refused(self):
        for forge in (lambda s: s["items"]["W001"].update(base="9" * 40),
                      lambda s: s["items"]["W001"].update(lock_pending=True),
                      lambda s: s.update(streak=7), lambda s: s["totals"].update(started_at="earlier")):
            self.setUp()
            self.rewrite(forge)
            with self.assertRaisesRegex(project_run.StateChanged, "differ from what the driver recorded"):
                project_run.load_status(self.fresh())

    def test_a_vanished_entry_is_gone_and_an_unreadable_one_is_unparsed(self):
        for code, expected in ((errno.ENOENT, None), (errno.ESRCH, None), (errno.EACCES, [])):
            with mock.patch("builtins.open", side_effect=OSError(code, "x")):
                self.assertEqual(project_trust.stat_fields(1), expected, code)


if __name__ == "__main__":
    unittest.main()
