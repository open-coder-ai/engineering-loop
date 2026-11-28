"""Tests for C2: the hook judges MultiEdit and NotebookEdit calls by their real path key, like Write and Edit."""
import json
import os

from helpers import run_script
from test_state_integrity import MARKER, StateGateBase

KEYS = {"MultiEdit": "file_path", "NotebookEdit": "notebook_path"}


class FileToolGate(StateGateBase):
    """The same repository on a loop branch, driven through the hook by MultiEdit and NotebookEdit."""

    def raw(self, tool, tool_input, **extra):
        """Send a hook event with exactly this tool_input and return (exit code, parsed answer or None)."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": self.repo, **extra}
        if tool_input is not None:
            payload["tool_input"] = tool_input
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        return code, (json.loads(out) if out.strip() else None), err

    def test_C2_each_state_file_is_refused_through_the_real_path_key_of_each_tool(self):
        for target in self.targets():
            for tool, key in KEYS.items():
                answer = self.file_tool(tool, target, key=key)
                self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny", (tool, target))
                reason = answer["permissionDecisionReason"]
                self.assertIn(MARKER, reason)
                self.assertIn(f"the {tool} tool", reason)
                self.assertIn(os.path.basename(target), reason)

    def test_C2_the_specs_repos_settings_and_key_are_refused_by_each_tool(self):
        for name in ("engineering-loop.md", ".production-key"):
            for tool, key in KEYS.items():
                answer = self.file_tool(tool, os.path.join(self.folder, name), key=key)
                self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny", (tool, name))

    def test_C2_a_state_file_is_refused_by_a_relative_path_and_a_link(self):
        for tool, key in KEYS.items():
            relative = os.path.relpath(os.path.join(self.inner, "status.json"), self.repo)
            self.assertIn(MARKER, self.file_tool(tool, relative, key=key)["permissionDecisionReason"], tool)
            link = os.path.join(self.repo, f"lnk-{tool}.json")
            try:
                os.symlink(os.path.join(self.inner, "approval.json"), link)
            except (OSError, NotImplementedError, AttributeError) as error:
                self.skipTest(f"no symbolic links here: {error}")
            self.assertIn(MARKER, self.file_tool(tool, link, key=key)["permissionDecisionReason"], tool)

    def test_C2_ordinary_shapes_of_each_tool_are_silent(self):
        notebook = os.path.join(self.repo, "analysis.ipynb")
        edit = {"old_string": "a", "new_string": "b"}
        shapes = []
        for tool, key in KEYS.items():
            paths = [os.path.join(self.repo, "src", "app.py"), os.path.join(self.repo, "README.md"), notebook,
                     os.path.join(self.spec, "spec.md"), os.path.join(self.spec, "tests-lock.json"),
                     os.path.join(self.inner, "notes.md"), os.path.join(self.spec, ".run", "progress.md"),
                     os.path.join(self.repo, "project", "status.json"), os.path.join(self.repo, "src", "item.json"),
                     "src/app.py", "analysis.ipynb", os.devnull]
            for path in paths:
                extra = {"edits": [edit]} if tool == "MultiEdit" else {"new_source": "x", "cell_id": "c1"}
                shapes.append((tool, {key: path, **extra}))
        shapes += [("MultiEdit", {"file_path": notebook, "edits": []}),
                   ("MultiEdit", {"file_path": notebook, "edits": [edit, edit, edit]}),
                   ("NotebookEdit", {"notebook_path": notebook, "new_source": "", "edit_mode": "delete", "cell_id": "c"}),
                   ("NotebookEdit", {"notebook_path": notebook, "new_source": "x", "cell_type": "markdown",
                                     "edit_mode": "insert"})]
        for tool, tool_input in shapes:
            code, answer, err = self.raw(tool, tool_input)
            self.assertEqual((code, answer), (0, None), (tool, tool_input, err))

    def test_C2_a_well_formed_call_without_a_path_is_silent_and_an_unreadable_one_is_denied(self):
        for tool in KEYS:
            self.assertEqual(self.raw(tool, {})[:2], (0, None), tool)
            self.assertEqual(self.raw(tool, {"edits": [], "new_source": "x"})[:2], (0, None), tool)
            for bad in ({KEYS[tool]: 5}, {KEYS[tool]: ["a"]}, {KEYS[tool]: "a\0b"}):
                code, answer, _ = self.raw(tool, bad)
                self.assertEqual(code, 0)
                self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny", (tool, bad))
            for missing in (None, "text", ["x"]):
                code, answer, _ = self.raw(tool, missing)
                self.assertEqual(code, 0)
                self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny", (tool, missing))

    def test_C2_a_state_file_is_refused_off_a_loop_branch_too(self):
        self.git("checkout", "-q", "main")
        for tool, key in KEYS.items():
            answer = self.file_tool(tool, os.path.join(self.inner, "status.json"), key=key) or {}
            self.assertIn(MARKER, answer.get("permissionDecisionReason", ""), tool)
            self.assertIsNone(self.file_tool(tool, os.path.join(self.repo, "src", "a.py"), key=key), tool)

    def test_C2_every_path_key_a_tool_carries_is_judged(self):
        state, ordinary = os.path.join(self.inner, "status.json"), os.path.join(self.repo, "src", "a.py")
        for tool in KEYS:
            for first, second in (("file_path", "notebook_path"), ("notebook_path", "file_path")):
                for bad, good in ((state, ordinary), (ordinary, state)):
                    code, answer, _ = self.raw(tool, {first: bad, second: good, "new_source": "x", "edits": []})
                    self.assertEqual(code, 0)
                    self.assertIn(MARKER, answer["permissionDecisionReason"], (tool, first, bad))
                self.assertEqual(self.raw(tool, {first: ordinary, second: ordinary})[:2], (0, None), (tool, first))
                for other in (5, ["a"], "a\0b"):
                    code, answer, _ = self.raw(tool, {first: ordinary, second: other})
                    self.assertEqual(answer["hookSpecificOutput"]["permissionDecision"], "deny", (tool, other))
                    self.assertIn("could not read", answer["permissionDecisionReason"])

    def test_C2_an_explicit_null_path_key_is_treated_like_an_absent_one(self):
        state, ordinary = os.path.join(self.inner, "status.json"), os.path.join(self.repo, "src", "a.py")
        for tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
            for first, second in (("file_path", "notebook_path"), ("notebook_path", "file_path")):
                self.assertEqual(self.raw(tool, {first: ordinary, second: None})[:2], (0, None), (tool, first))
                code, answer, _ = self.raw(tool, {first: state, second: None})
                self.assertEqual(code, 0)
                self.assertIn(MARKER, answer["permissionDecisionReason"], (tool, first))
