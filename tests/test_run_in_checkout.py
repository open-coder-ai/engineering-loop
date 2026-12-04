"""Tests that verify's commands in the checkout are allowed in strict mode, and run only as the preflight allows."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import test_headless_rules as headless
from helpers import SCRIPTS, RepoCase, run_script, write

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import run_in_checkout  # noqa: E402

SHOW = ("import json, os, sys; json.dump({'cwd': os.getcwd(), 'vars': sorted(n for n in os.environ if n in "
        "('PYTHONPATH', 'PYTHONHOME', 'NODE_PATH') or n.startswith('GIT_'))}, open(sys.argv[1], 'w'))")


class StrictRules(unittest.TestCase):
    """The rules an item session gets allow the skill's form and nothing wider (Carbon 8)."""

    def setUp(self):
        """Build the rules the driver gives the built-in case's item sessions."""
        self.rules = headless.session_rules()
        self.script = f"{headless.ROOT}/skills/verify/../../scripts/run_in_checkout.py"

    def test_the_skills_command_in_the_checkout_is_allowed(self):
        commands = [command for _, command in headless.skill_commands() if "run_in_checkout.py" in command]
        self.assertTrue(commands, "the verify skill gives no run_in_checkout.py command")
        for command in commands:
            self.assertTrue(headless.allowed(command, self.rules), command)
        self.assertTrue(headless.allowed(f'python "{self.script}" /specs/.run/verify/x python -m unittest',
                                         self.rules))

    def test_cd_and_env_stay_refused_and_no_other_skill_folder_reaches_the_script(self):
        build = f"{headless.ROOT}/skills/build/../../scripts/run_in_checkout.py"
        plain = f"{headless.ROOT}/scripts/run_in_checkout.py"
        for command in (f'python "{plain}" x python -m unittest', f"python {plain} x python -m unittest"):
            self.assertTrue(headless.allowed(command, self.rules), command)  # dry run 8: the verifier's plain path
        for command in (f'python "{build}" x python -m unittest',
                        "cd /specs/.run/verify/x", "cd /specs/.run/verify/x && python -m unittest",
                        "env -u PYTHONPATH python -m unittest", "env python -m unittest"):
            self.assertFalse(headless.allowed(command, self.rules), command)

    def test_the_skill_and_the_verifier_say_to_use_it_and_not_cd_or_env(self):
        for parts in (("skills", "verify", "SKILL.md"), ("skills", "verify", "agents", "verifier-agent.md")):
            text = " ".join(headless.read(*parts).split())
            self.assertIn("run_in_checkout.py", text, parts)
            self.assertIn("never `cd` or `env`", text, parts)

    def test_the_driver_passes_the_allowed_commands_to_the_session(self):
        ctx = {"agent": "claude", "commands": ["python -m unittest"], "agent_command": None, "specs": headless.SPECS,
               "production": tempfile.gettempdir(), "cfg": {"session_limits": {"turns": None, "usd": None}},
               "sessions_dir": tempfile.mkdtemp()}
        self.addCleanup(shutil.rmtree, ctx["sessions_dir"], True)
        with mock.patch.object(project_run, "budget_stop"), mock.patch.object(project_run, "check_plugin"), \
                mock.patch.object(project_run, "session_argv", return_value=["x"]), \
                mock.patch.object(project_run.subprocess, "Popen", side_effect=OSError(2, "no")) as popen:
            with self.assertRaises(project_run.Refused):
                project_run.run_session(ctx, {"totals": {"sessions": 0}}, "p")
        env = popen.call_args[1]["env"]
        self.assertEqual(json.loads(env[run_in_checkout.ALLOWED]), ["python -m unittest"])


class Helper(RepoCase):
    """run_in_checkout.py on a real verify checkout."""

    def setUp(self):
        """Prepare a recorded checkout of a one-file repo, in a loop home of its own."""
        super().setUp()
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        write(self.repo, "a.txt", "a\n")
        self.commit("one file")
        self.env = {"ENGINEERING_LOOP_HOME": self.home, "ENGINEERING_LOOP_SPECS": "",
                    run_in_checkout.ALLOWED: json.dumps([f"{sys.executable} -c"])}
        code, out, err = run_script("verify_checkout.py", "prepare", "--repo", self.repo, "--into", self.home,
                                    env=self.env)
        self.assertEqual(code, 0, out + err)
        self.checkout = next(line[len("checkout: "):] for line in out.splitlines() if line.startswith("checkout: "))
        self.seen = os.path.join(self.home, "seen.json")

    def run_it(self, folder, *words, **env):
        """Run the helper; return (exit code, error text)."""
        code, _, err = run_script("run_in_checkout.py", folder, *words, env={**self.env, **env})
        return code, err

    def test_an_allowed_command_runs_in_the_checkout_with_a_clean_environment(self):
        dirty = {"PYTHONPATH": "/elsewhere", "NODE_PATH": "/n", "GIT_DIR": "/g", "GIT_WORK_TREE": "/w"}
        code, err = self.run_it(self.checkout, sys.executable, "-c", SHOW, self.seen, **dirty)
        self.assertEqual(code, 0, err)
        with open(self.seen, encoding="utf-8") as handle:
            found = json.load(handle)
        ours = ["GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0", "GIT_TERMINAL_PROMPT"]  # the reset
        self.assertEqual((os.path.realpath(found["cwd"]), found["vars"]), (os.path.realpath(self.checkout), ours))

    def test_the_exit_code_is_the_commands(self):
        self.assertEqual(self.run_it(self.checkout, sys.executable, "-c", "raise SystemExit(3)")[0], 3)

    def test_a_command_the_preflight_does_not_allow_is_refused_unrun(self):
        for words in (("sh", "-c", "true"), (sys.executable, "-m", "unittest"), (sys.executable + "x", "-c", "1")):
            code, err = self.run_it(self.checkout, *words)
            self.assertEqual(code, 2, words)
            self.assertIn("not a command the preflight allows", err)

    def test_a_folder_prepare_did_not_record_is_refused(self):
        code, err = self.run_it(self.repo, sys.executable, "-c", "1")
        self.assertEqual(code, 2)
        self.assertIn("not a verify checkout", err)
        os.remove(os.path.join(self.home, "verify-checkouts.json"))
        code, err = self.run_it(self.checkout, sys.executable, "-c", "1")
        self.assertEqual(code, 2)
        self.assertIn("prepare recorded", err)

    def test_a_checkout_whose_head_moved_from_the_recorded_commit_runs_nothing(self):
        """C8: the commit prepare recorded was read and dropped, so a moved HEAD was never noticed."""
        write(self.checkout, "b.txt", "b\n")
        for words in (("add", "b.txt"), ("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m",
                                         "moved")):
            subprocess.run(["git", "-C", self.checkout, *words], check=True, capture_output=True)
        code, err = self.run_it(self.checkout, sys.executable, "-c", "open('ran', 'w').close()")
        self.assertEqual(code, 2)
        self.assertIn("not at the commit prepare recorded", err)
        self.assertFalse(os.path.exists(os.path.join(self.checkout, "ran")))

    def test_outside_an_item_session_nothing_runs(self):
        code, err = self.run_it(self.checkout, sys.executable, "-c", "1", **{run_in_checkout.ALLOWED: ""})
        self.assertEqual(code, 2)
        self.assertIn("outside an item session", err)


if __name__ == "__main__":
    unittest.main()
