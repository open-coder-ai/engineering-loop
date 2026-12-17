"""Tests for the split of loop_gate.py into gate_* modules: import order, re-exports, and where a patch takes effect."""
import ast
import os
import subprocess
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402
from gate_patch import GATE_MODULES, binding_modules, patch_gate

ORDER = ("gate_base", "gate_ghwords", "gate_shell", "gate_gitconfig", "gate_gitrepo", "gate_gitrefs", "gate_rules",
         "gate_hooks", "gate_judge_core", "gate_judge_git", "gate_judge_specs", "gate_judge_gh", "gate_judge_l2",
         "loop_gate")


def tree(module):
    """Return the parsed source of a gate module."""
    with open(os.path.join(SCRIPTS, module + ".py"), encoding="utf-8") as handle:
        return ast.parse(handle.read())


def defined(module):
    """Return the names a module defines at its top level."""
    names = set()
    for node in tree(module).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(target.id for target in node.targets if isinstance(target, ast.Name))
    return names


def global_uses(module, name):
    """Return whether a function or class body of the module reads the name as a global (not a local or argument)."""
    for node in ast.walk(tree(module)):
        if isinstance(node, ast.FunctionDef):
            local = {arg.arg for arg in ast.walk(node) if isinstance(arg, ast.arg)}
            local |= {item.id for item in ast.walk(node) if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)}
            if name not in local and any(isinstance(item, ast.Name) and item.id == name and isinstance(item.ctx, ast.Load)
                                         for item in ast.walk(node)):
                return True
    return False


class Layers(unittest.TestCase):
    """The modules import only the ones before them, and loop_gate is the one entry point."""

    def test_each_module_imports_only_earlier_gate_modules(self):
        for index, module in enumerate(ORDER[:-1]):
            for node in tree(module).body:
                if isinstance(node, ast.ImportFrom) and node.module in ORDER:
                    self.assertLess(ORDER.index(node.module), index, f"{module} imports {node.module}")
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(alias.name, ORDER, f"{module} imports {alias.name}")

    def test_every_name_a_module_defines_is_in_loop_gate_as_the_same_object(self):
        for module in ORDER[:-1]:
            owner = sys.modules[module]
            for name in defined(module):
                if name in ("JudgeCore", "JudgeGit", "JudgeSpecs", "JudgeGh", "JudgeL2"):
                    continue
                self.assertIs(getattr(loop_gate, name), getattr(owner, name), f"{module}.{name}")

    def test_judge_has_every_method_of_its_mixins(self):
        for module, mixin in (("gate_judge_core", "JudgeCore"), ("gate_judge_core_run", "JudgeCoreRun"),
                              ("gate_judge_core_hidden", "JudgeCoreHidden"), ("gate_judge_core_roots", "JudgeCoreRoots"),
                              ("gate_judge_core_simple", "JudgeCoreSimple"), ("gate_judge_core_item", "JudgeCoreItem"),
                              ("gate_judge_git", "JudgeGit"),
                              ("gate_judge_git_rules", "JudgeGitRules"), ("gate_judge_git_home", "JudgeGitHome"),
                              ("gate_judge_git_push", "JudgeGitPush"),
                              ("gate_judge_specs", "JudgeSpecs"),
                              ("gate_judge_specs_runs", "JudgeSpecsRuns"), ("gate_judge_specs_files", "JudgeSpecsFiles"),
                              ("gate_judge_specs_words", "JudgeSpecsWords"), ("gate_judge_specs_shell", "JudgeSpecsShell"),
                              ("gate_judge_gh", "JudgeGh"),
                              ("gate_judge_gh_api", "JudgeGhApi"), ("gate_judge_gh_rules", "JudgeGhRules"),
                              ("gate_judge_l2", "JudgeL2")):
            for name, value in vars(getattr(sys.modules[module], mixin)).items():
                if callable(value) or isinstance(value, staticmethod):
                    self.assertIn(name, dir(loop_gate.Judge), f"{mixin}.{name}")

    def test_the_hook_configs_still_call_loop_gate_py(self):
        with open(os.path.join(SCRIPTS, "..", "hooks", "claude-hooks.json"), encoding="utf-8") as handle:
            self.assertIn("scripts/loop_gate.py", handle.read())
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "loop_gate.py"), "--help"], capture_output=True,
                              text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)


class Patches(unittest.TestCase):
    """A patch of a gate name reaches every module that reads it: each module looks a name up in its own globals."""

    NAMES = ("WINDOWS", "HOOK_BUDGET", "SECRET_FILES", "RUN_PROCESS", "git", "drive_path", "watching",
             "mark_hook_seen", "write_json_atomically")

    def test_patch_gate_replaces_the_name_in_every_module_that_reads_it(self):
        for name in self.NAMES:
            readers = [module for module in GATE_MODULES if global_uses(module, name)]
            self.assertTrue(readers, name)
            sentinel = object()
            with patch_gate(name, sentinel):
                for module in readers:
                    self.assertIs(getattr(sys.modules[module], name), sentinel, f"{module}.{name}")
            for module in readers:
                self.assertIsNot(getattr(sys.modules[module], name), sentinel, f"{module}.{name} restored")

    def test_patching_only_loop_gate_would_miss_the_readers_in_other_modules(self):
        for name in self.NAMES:
            others = [module for module in GATE_MODULES[:-1] if global_uses(module, name)]
            if not others:
                continue
            sentinel = object()
            with mock.patch.object(loop_gate, name, sentinel):
                for module in others:
                    self.assertIsNot(getattr(sys.modules[module], name), sentinel, f"{module}.{name}")

    def test_the_patched_name_is_what_the_moved_function_calls(self):
        with patch_gate("WINDOWS", True):
            self.assertEqual(loop_gate.program_name("MAKE"), "make")
        with patch_gate("WINDOWS", False):
            self.assertEqual(loop_gate.program_name("MAKE"), "MAKE")
        self.assertEqual(loop_gate.program_name("GIT"), "git")  # git and gh are folded on every platform
        calls = []
        with patch_gate("RUN_PROCESS", lambda *args, **kwargs: calls.append(args) or "done"):
            self.assertEqual(loop_gate.run_in_time(["git", "version"]), "done")
        self.assertEqual(len(calls), 1)
        with patch_gate("git", return_value="refs/heads/loop/x\n") as fake:
            self.assertEqual(loop_gate.head_branch("/nowhere"), "loop/x")
        self.assertTrue(fake.called)
        with patch_gate("drive_path", side_effect=lambda value: "mapped") as fake:
            self.assertEqual(loop_gate.git_folder("/work", ["-C", "/c/x"])[0], os.path.join("/work", "mapped"))
        self.assertTrue(fake.called)

    def test_the_modules_that_hold_a_name_include_its_owner(self):
        self.assertIn(sys.modules["gate_base"], binding_modules("SECRET_FILES"))
        self.assertIn(sys.modules["gate_hooks"], binding_modules("write_json_atomically"))
        self.assertIn(sys.modules["gate_hooks"], binding_modules("HOOK_BUDGET"))
        self.assertIn(sys.modules["loop_gate"], binding_modules("HOOK_BUDGET"))
        with self.assertRaises(AttributeError):
            with patch_gate("no_such_name_anywhere", 1):
                pass


if __name__ == "__main__":
    unittest.main()
