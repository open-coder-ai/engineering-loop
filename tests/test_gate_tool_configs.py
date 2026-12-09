"""`check commit` on a loop branch refuses a tool config change that no task of plan.md lists, and nothing else."""
import json
import os
import tempfile
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, fake_gh, run_script, write

sys.path.insert(0, SCRIPTS)

SIZING = ("- Sizing: files [{n}: {files}] · module [src] · public interface [no] · data or migration [no] · "
          "config or CI [no] → [small]")
PLAN = "# Plan 001: Export\n\n### T01 Export\n" + SIZING + "\n\n### T02 Lint\n" + SIZING + "\n"
RUFF = "line-length = 100\n"
PYPROJECT = '[project]\nname = "x"\n\n[tool.ruff]\nline-length = 100\n'


class ToolConfigs(RepoCase):
    """A repository on a loop branch with a spec and a plan, and a lint config already committed."""

    def setUp(self):
        """Commit ruff.toml and pyproject.toml on main, then branch for spec 001 with its spec folder."""
        super().setUp()
        write(self.repo, "ruff.toml", RUFF)
        write(self.repo, "pyproject.toml", PYPROJECT)
        self.commit("config")
        self.git("checkout", "-q", "-b", "loop/001-export")
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-export")
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": home.name}
        fake_gh(self, self.env)

    def plan(self, first="src/export.py", second="tests/test_export.py"):
        """Write and commit spec.md and a plan whose two tasks list the given files."""
        write(self.spec, "spec.md", "# Spec 001: Export\n")
        text = PLAN.replace("{n}", "1").replace("{files}", first, 1).replace("{files}", second, 1)
        write(self.spec, "plan.md", text)
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "001 spec and plan", repo=self.specs)

    def answer(self):
        """Return (exit code, output) of `check commit`."""
        code, out, err = run_script("loop_gate.py", "check", "commit", "--repo", self.repo, env=self.env)
        return code, out + err

    def refused(self):
        """Assert the tool config rule refuses and return its lines."""
        code, out = self.answer()
        self.assertEqual(code, 1, out)
        lines = [line for line in out.splitlines() if "tool configs:" in line]
        self.assertTrue(lines, out)
        return lines

    def silent(self):
        """Assert the output never mentions the tool config rule."""
        code, out = self.answer()
        self.assertNotIn("tool configs", out)
        self.assertIn(code, (0, 1), out)

    def committing(self, command):
        """Return the refusal lines of the tool config rule the commit hook gives for a git commit command."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.repo,
                   "tool_input": {"command": command}}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        reason = json.loads(out)["permissionDecisionReason"] if out.strip() else ""
        return [line for line in reason.splitlines() if "tool configs:" in line]

    def stage_export_and_edit_config(self):
        """Stage src/export.py and leave an edit of ruff.toml unstaged."""
        self.plan()
        write(self.repo, "src/export.py", "def export(): return 1\n")
        self.git("add", "src/export.py")
        write(self.repo, "ruff.toml", "line-length = 1\n")

    def test_an_unstaged_config_edit_is_not_judged_for_a_commit_of_the_index(self):
        self.stage_export_and_edit_config()
        for command in ("git commit -m x", "git commit -s -m x", "git commit --no-edit -m x"):
            with self.subTest(command=command):
                self.assertEqual(self.committing(command), [])

    def test_the_same_config_edit_staged_is_refused(self):
        self.stage_export_and_edit_config()
        self.git("add", "ruff.toml")
        for command in ("git commit -m x", "git commit -a -m x"):
            with self.subTest(command=command):
                self.assertIn("ruff.toml changed", self.committing(command)[0])

    def test_a_commit_that_takes_the_working_tree_judges_the_unstaged_config_edit(self):
        self.stage_export_and_edit_config()
        for command in ("git commit -a -m x", "git commit --all -m x", "git commit -am x", "git commit -sam x",
                        "git commit -m x ruff.toml", "git commit -m x -- ruff.toml", "git commit -o -m x ruff.toml",
                        "git commit -i -m x ruff.toml"):
            with self.subTest(command=command):
                self.assertIn("ruff.toml changed", self.committing(command)[0])

    def test_a_message_that_reads_like_a_flag_or_path_does_not_widen_the_commit(self):
        self.stage_export_and_edit_config()
        for command in ("git commit -m -a", "git commit -m ruff.toml", "git commit -F msg.txt -m x"):
            with self.subTest(command=command):
                self.assertEqual(self.committing(command), [])

    def test_an_undeclared_edit_of_a_lint_config_is_refused_naming_the_file_and_the_remedy(self):
        self.plan()
        write(self.repo, "ruff.toml", "line-length = 100\nignore = ['E501']\n")
        lines = self.refused()
        self.assertEqual(len(lines), 1)
        self.assertIn("ruff.toml changed", lines[0])
        self.assertIn("Add it to a plan task, or leave it.", lines[0])

    def test_a_declared_edit_passes_whichever_task_declares_it(self):
        self.plan(second="ruff.toml")
        write(self.repo, "ruff.toml", "line-length = 100\nignore = ['E501']\n")
        self.silent()

    def test_a_new_config_file_is_refused_undeclared_and_passes_declared(self):
        self.plan()
        write(self.repo, ".flake8", "[flake8]\nmax-line-length = 100\n")
        self.assertIn(".flake8 added", self.refused()[0])
        self.plan(first=".flake8")
        self.silent()

    def test_a_pyproject_edit_outside_the_listed_sections_passes_and_inside_one_is_refused(self):
        self.plan()
        write(self.repo, "pyproject.toml", PYPROJECT.replace('name = "x"', 'name = "y"'))
        self.silent()
        write(self.repo, "pyproject.toml", PYPROJECT.replace("100", "300"))
        self.assertIn("pyproject.toml changed tool.ruff", self.refused()[0])

    def test_a_format_only_edit_of_a_config_passes(self):
        self.plan()
        write(self.repo, "ruff.toml", "# a note\nline-length = 100\n\n")
        self.silent()

    def test_a_change_to_an_ordinary_file_passes(self):
        self.plan()
        write(self.repo, "src/export.py", "def export(): return 1\n")
        self.silent()

    def test_a_repo_with_no_plan_is_left_to_the_spec_first_rule(self):
        write(self.repo, "ruff.toml", "line-length = 80\n")
        code, out = self.answer()
        self.assertEqual(code, 1, out)
        self.assertIn("spec first", out)
        self.assertNotIn("tool configs", out)

    def test_a_rename_refuses_once_and_a_declared_rename_passes(self):
        self.plan()
        self.git("mv", "ruff.toml", ".ruff.toml")
        self.assertEqual(len(self.refused()), 1)
        self.plan(first=".ruff.toml, ruff.toml")
        self.silent()

    def test_a_list_that_cannot_be_read_is_could_not_check_never_a_pass(self):
        self.plan()
        write(self.repo, "ruff.toml", "line-length = 80\n")
        import gate_tool_configs
        with mock.patch.object(gate_tool_configs.tools, "CONFIGS_FILE", os.path.join(self.repo, "none")):
            with self.assertRaises(gate_tool_configs.CannotCheck):
                gate_tool_configs.rule_tool_configs(self.repo, PLAN)

    def test_a_staged_change_with_the_tree_reverted_is_refused(self):
        self.plan()
        write(self.repo, "ruff.toml", "line-length = 1\n")
        self.git("add", "ruff.toml")
        write(self.repo, "ruff.toml", RUFF)
        self.assertIn("ruff.toml changed", self.refused()[0])

    def test_a_staged_change_that_is_declared_passes_and_a_staged_new_file_is_judged(self):
        self.plan(first="ruff.toml")
        write(self.repo, "ruff.toml", "line-length = 1\n")
        self.git("add", "ruff.toml")
        write(self.repo, "ruff.toml", RUFF)
        self.silent()
        write(self.repo, ".flake8", "[flake8]\nmax-line-length = 1\n")
        self.git("add", ".flake8")
        os.remove(os.path.join(self.repo, ".flake8"))
        self.assertIn(".flake8 added", self.refused()[0])

    def test_a_merge_of_the_base_is_not_refused_for_a_config_the_other_side_changed(self):
        self.plan()
        self.git("checkout", "-q", "main")
        write(self.repo, "ruff.toml", "line-length = 90\n")
        self.commit("main changes the lint config")
        self.git("checkout", "-q", "loop/001-export")
        self.git("merge", "--no-commit", "--no-ff", "main")
        self.silent()
        write(self.repo, "ruff.toml", "line-length = 1\n")  # an edit made in the merge itself is still judged
        self.assertIn("ruff.toml changed", self.refused()[0])

    def test_a_merge_of_an_older_base_commit_that_made_the_config_weak_is_refused(self):
        self.plan()
        self.git("checkout", "-q", "main")
        write(self.repo, "ruff.toml", "line-length = 1\n")
        weak = self.commit("main weakens the lint config")
        write(self.repo, "ruff.toml", RUFF)
        self.commit("main restores it")
        self.git("checkout", "-q", "loop/001-export")
        self.git("merge", "--no-commit", "--no-ff", weak)
        self.assertIn("ruff.toml changed", self.refused()[0])

    def test_a_forged_merge_head_does_not_exempt_a_weak_config(self):
        self.plan()
        self.git("checkout", "-q", "main")
        write(self.repo, "ruff.toml", "line-length = 1\n")
        weak = self.commit("main weakens the lint config")
        write(self.repo, "ruff.toml", RUFF)
        self.commit("main restores it")
        self.git("checkout", "-q", "loop/001-export")
        write(self.repo, "ruff.toml", "line-length = 1\n")
        write(self.repo, ".git/MERGE_HEAD", weak + "\n")
        self.assertIn("ruff.toml changed", self.refused()[0])

    def test_a_deletion_in_a_merge_is_still_judged(self):
        write(self.repo, "sub/ruff.toml", RUFF)
        self.commit("a nested lint config")
        self.plan()
        self.git("checkout", "-q", "main")
        write(self.repo, "other.txt", "x\n")
        self.commit("main moves on")
        self.git("checkout", "-q", "loop/001-export")
        self.git("merge", "--no-commit", "--no-ff", "main")
        self.git("rm", "-q", "sub/ruff.toml")
        self.assertIn("sub/ruff.toml deleted", self.refused()[0])

    def test_an_uncommitted_plan_edit_declares_nothing(self):
        self.plan()
        write(self.spec, "plan.md", PLAN.replace("{files}", "ruff.toml").replace("{n}", "1"))
        write(self.repo, "ruff.toml", "line-length = 1\n")
        self.assertIn("ruff.toml changed", self.refused()[0])
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "plan declares it", repo=self.specs)
        self.silent()

    def test_annotated_sizing_entries_declare_the_file(self):
        for entry in ("ruff.toml (new)", "`ruff.toml` (lint)", "ruff.toml full (edited)", "full (a.py, ruff.toml)"):
            self.plan(first=entry)
            write(self.repo, "ruff.toml", f"line-length = {len(entry)}\n")
            self.silent()

    def test_an_entry_that_names_no_file_is_passed_on_in_the_refusal(self):
        self.plan(first="**")
        write(self.repo, "ruff.toml", "line-length = 1\n")
        self.assertIn("names no file", self.refused()[0])

    def test_declared_files_reads_every_task_and_survives_a_malformed_block(self):
        import gate_tool_configs
        text = PLAN.replace("{n}", "2").replace("{files}", "`a.py`, b.py", 1).replace("{files}", "c.py", 1)
        self.assertEqual(gate_tool_configs.declared_files(text), ["a.py", "b.py", "c.py"])
        self.assertEqual(gate_tool_configs.declared_files("### T01\n- Sizing: nonsense\n"), [])
        one = "### T01\n- Sizing: files [{}] · module [x] → [small]\n"
        self.assertEqual(gate_tool_configs.declared_files(one.format("2: ruff.toml (new), `a.py` (lint)")),
                         ["ruff.toml", "a.py"])
        self.assertEqual(gate_tool_configs.declared_files(one.format("1: ruff.toml full (edited)")), ["ruff.toml"])
        self.assertEqual(gate_tool_configs.declared_files(one.format("2: full (a.py, ruff.toml)")),
                         ["a.py", "ruff.toml"])


if __name__ == "__main__":
    unittest.main()
