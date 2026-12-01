"""RG: no park or stop reason the driver writes holds an angle-bracket placeholder, so the record a person reads,
which holds those reasons, passes project_verify check's HTML refusal; the tests-lock park names unpark."""
import ast
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS
from test_project_final import FinalRepo

sys.path.insert(0, SCRIPTS)
import hidden_text  # noqa: E402
import project_run  # noqa: E402
import project_trust  # noqa: E402
import project_verify  # noqa: E402

HIDDEN = "which GitHub does not show as written"
WRITERS = ("project_run.py", "project_verify.py", "project_trust.py")  # the driver, the record check, their findings
NOT_A_REASON = {"<!--", "<details>", "<pre>"}  # a marker a parser splits at; the names of what a section may not hold


def raised(call, *args):
    """Return the reason and what is needed of the stop the call raises or returns."""
    try:
        stop = call(*args)
    except project_run.Stopped as caught:
        stop = caught
    if not isinstance(stop, project_run.Stopped):
        raise AssertionError(f"{call.__name__} did not stop")
    return [stop.reason, stop.needs]


def reasons(production, home):
    """Return each park and stop reason, and what it needs, that names a command, as the driver writes it."""
    state = os.path.join(home, "x.state.json")
    with open(state, "w", encoding="utf-8") as handle:
        json.dump({"lock_update": "W001"}, handle)
    status_file = os.path.join(home, "status.json")
    with open(status_file, "w", encoding="utf-8") as handle:
        json.dump({"items": {}}, handle)
    ctx = {"production": production, "state": state, "sessions_dir": home, "status": status_file}
    found = [*raised(project_run.state_stop, ctx, [project_run.LOCK_NAME], "the changed copy is kept"),
             *raised(project_run.state_stop, ctx, ["status.json"], "the changed copy is kept")]
    with mock.patch.object(project_run, "changed_state", return_value=["status.json"]):
        found += raised(project_run.check_state, ctx, False)
    with mock.patch.object(project_run, "check_state"):
        found += raised(project_run.load_status, ctx)  # no plugin pin
        with open(status_file, "w", encoding="utf-8") as handle:
            json.dump({"items": {}, "plugin_sha256": "a" * 64}, handle)
        with mock.patch.object(project_trust, "anchor_problem", return_value="the totals went down"), \
                mock.patch.object(project_run, "finish_save"):
            found += raised(project_run.load_status, ctx)
    with mock.patch.object(project_trust, "plugin_problem", return_value="the plugin's files changed"):
        found += raised(project_run.check_plugin, {"plugin_sha256": "a" * 64}, ctx)
        found += raised(project_run.check_plugin, {"plugin_sha256": "a" * 64})  # no context: no repo path
    for content in (b"{}", None):
        with mock.patch.object(project_run.check_tests_locked, "committed_lock_bytes", return_value=content), \
                mock.patch.object(project_run.check_tests_locked, "parse_lock", return_value={}), \
                mock.patch.object(project_run, "kept_item_locks", return_value={}), \
                mock.patch.object(project_run, "unlocked_tests", return_value=[]), \
                mock.patch.object(project_run, "first_committed", return_value=[]), \
                mock.patch.object(project_trust, "lock_park", return_value="the lock records a change"):
            found.append(project_run.tests_lock_park(ctx, "W002", {}, os.path.join(home, "002-b"), "c" * 40,
                                                     "d" * 40))
    status = {"branch": "project/demo", "items": {}, "delivered_tip": "a" * 40, "orphans": [{"at": "t", "what": "x"}],
              "outside": [{"from": "b" * 40, "to": "c" * 40}]}
    with mock.patch.object(project_verify, "branch_order", return_value=[]):
        found += project_verify.delivery_problems(status, production, "d" * 40)
    return found


def fragments(name):
    """Return (line, text) of each string the module could write, f-string fields read as X; docstrings left out."""
    with open(os.path.join(SCRIPTS, name), encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    docs = {id(node.body[0].value) for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)) and node.body
            and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)}
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            yield node.lineno, "".join(one.value if isinstance(one, ast.Constant) else "X" for one in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            yield node.lineno, node.value


class NoPlaceholder(unittest.TestCase):
    """Each reason, and every string the driver and the record check hold, is free of a tag GitHub would hide."""

    def test_no_string_the_driver_or_the_record_check_writes_holds_a_tag(self):
        for name in WRITERS:
            for line, text in fragments(name):
                if text not in NOT_A_REASON:
                    with self.subTest(module=name, line=line):
                        self.assertEqual(hidden_text.hiding(text, block=False), [], text)

    def test_each_reason_names_the_production_repo_or_says_so_in_words(self):
        with tempfile.TemporaryDirectory() as home:
            production = os.path.join(home, "prod repo")
            found = reasons(production, home)
            shown = project_run.repo_arg(production)
            self.assertEqual(shown, f"'{production}'")
            self.assertEqual(len([one for one in found if f"--repo {shown}" in one]), 9, found)
            self.assertIn("project_run.py accept --repo PATH (the production repo)", "\n".join(found))
            for one in found:
                with self.subTest(reason=one):
                    self.assertNotIn("<", one)
                    self.assertEqual(hidden_text.hiding(one), [])

    def test_a_path_that_would_read_as_markup_is_written_in_words(self):
        for path in ("/a/<repo>", "/a/`b`", "/a/b|c", "/a/b\nc"):
            self.assertEqual(project_run.repo_arg(path), "PATH (the production repo)")

    def test_the_tests_lock_park_names_unpark_then_resume_not_a_hand_edit(self):
        with tempfile.TemporaryDirectory() as home:
            park = [one for one in reasons(os.path.join(home, "prod"), home) if "a person must look" in one][0]
        shown = project_run.repo_arg(os.path.join(home, "prod"))
        self.assertIn(f"a person runs project_run.py unpark --item W002 --repo {shown}, then project_run.py resume "
                      f"--repo {shown}", park)
        self.assertNotIn("tests_accepted", park)
        self.assertNotIn("accept --repo", park)


class RecordHoldsReasons(FinalRepo):
    """The record holds the item reasons from status.json; with each reason the driver writes, the check passes."""

    def test_a_record_holding_every_park_and_stop_reason_passes_the_html_refusal(self):
        found = reasons(self.repo, self.home)
        entries = {f"R{number:03d}": {"state": "parked", "commit": None, "reason": one}
                   for number, one in enumerate(found, 1)}
        self.set_status(**entries)
        self.draft()
        for one in found:
            self.assertIn(" ".join(one.replace("|", "/").split()), self.record())
        code, out = self.check()
        self.assertNotIn(HIDDEN, out)
        self.assertEqual((code, out.strip()), (0, "project verify: ok"))  # and nothing else in it is refused

    def test_a_reason_with_the_old_placeholder_is_refused(self):
        self.set_status(R001={"state": "parked", "commit": None,
                              "reason": "a person must look; run project_run.py accept --repo <repo>, then resume"})
        self.draft()
        self.refused(f"{project_verify.RECORD} holds HTML (a tag), {HIDDEN}")


if __name__ == "__main__":
    unittest.main()
