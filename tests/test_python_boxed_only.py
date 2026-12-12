"""W2-30 Part 2: in `strict`, an item session runs the project's python only through the verify box.

The preflight's python commands get no Bash allow rule while the box is available: the session runs them as
`python "<plugin>/scripts/run_in_checkout.py" <checkout> ...`, which the allow list admits and which boxes them. Where
the box is not available, the rules stay as they were and one line says so. The plugin's own script rules are kept
as they are, and `auto` is unchanged.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import project_run
import project_run_text
import verify_box

PYTHON_COMMANDS = ["python3 -m pytest", "python3 -m unittest discover -s tests",
                   "python3 -m pip install -r requirements.txt"]
LINE = "verify box: not available (stubbed); python commands run without it\n"


def project_rules(rules):
    """Return the python rules that are not the plugin's own script rules."""
    plugin = set(project_run.driver_rules("claude"))
    return [rule for rule in rules if rule.startswith("Bash(python") and rule not in plugin]


def session_rules(commands, permissions="strict"):
    """Return the Bash rules a session's settings file carries, for the commands and permission word given."""
    with tempfile.TemporaryDirectory() as tmp:
        where = os.path.join(tmp, "s.settings.json")
        project_run.session_argv("claude", "p", commands, settings=where, permissions=permissions)
        with open(where, encoding="utf-8") as handle:
            return json.load(handle)["permissions"]["allow"]


def said(commands, permissions="strict", ready=False, reason="stubbed"):
    """Return (rules, stderr text) for one session with the box forced to ready or to unavailable."""
    err = io.StringIO()
    with mock.patch.object(verify_box, "available", return_value=(ready, "" if ready else reason)), \
            contextlib.redirect_stderr(err):
        rules = session_rules(commands, permissions)
    return rules, err.getvalue()


class BoxedPython(unittest.TestCase):
    """With the box available in strict, no preflight python command becomes a Bash rule."""

    def test_a_preflight_pytest_command_writes_no_python_rule(self):
        rules, _ = said(PYTHON_COMMANDS, ready=True)
        self.assertEqual(project_rules(rules), [])

    def test_the_other_commands_and_the_plugin_script_rules_are_kept(self):
        rules, _ = said(PYTHON_COMMANDS + ["git status"], ready=True)
        self.assertIn("Bash(git status *)", rules)
        self.assertEqual(set(project_run.driver_rules("claude")) - set(rules), set())

    def test_every_python_form_is_left_out(self):
        forms = ["python -B -m pytest", "python3.12 -m pytest", "py -m pytest", ".venv/bin/python -m pytest",
                 "python.exe -m pytest"]
        rules, _ = said(forms, ready=True)
        self.assertEqual(project_rules(rules), [])

    def test_a_pytest_command_that_is_not_python_is_not_touched(self):
        rules, _ = said(["pytest -q"], ready=True)
        self.assertIn("Bash(pytest -q *)", rules)

    def test_the_run_in_checkout_form_stays_admitted(self):
        rules, _ = said(PYTHON_COMMANDS, ready=True)
        self.assertTrue(any("run_in_checkout.py" in rule for rule in rules), rules)


class BoxUnavailable(unittest.TestCase):
    """Without the box, the python rules stay as they were, and one line says why."""

    def test_the_python_rules_are_kept_and_one_line_says_so(self):
        rules, err = said(PYTHON_COMMANDS, ready=False)
        self.assertEqual(len(project_rules(rules)), 6)  # three commands and their three -B twins
        self.assertEqual(err, LINE)

    def test_a_session_with_no_python_command_says_nothing(self):
        _, err = said(["git status"], ready=False)
        self.assertEqual(err, "")


class Unchanged(unittest.TestCase):
    """auto is unchanged: the python rules are written whether or not the box is there, and nothing is said."""

    def test_auto_keeps_the_python_rules_with_the_box(self):
        rules, err = said(PYTHON_COMMANDS, permissions="auto", ready=True)
        self.assertEqual(len(project_rules(rules)), 6)
        self.assertEqual(err, "")

    def test_boxed_only_leaves_the_list_alone_in_auto(self):
        self.assertEqual(project_run_text.boxed_only(PYTHON_COMMANDS, "auto"), PYTHON_COMMANDS)


if __name__ == "__main__":
    unittest.main()
