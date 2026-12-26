"""F-EL-GATE-HOOKS: no fail-open path in the git hooks, the patch tools or the PowerShell call, and each guard still
lets the correct form through (gate_hooks.py, gate_agents.py, gate_unlinked.py, loop_gate_hook.py)."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from helpers import SCRIPTS, run_script
from test_state_integrity import MARKER, StateGateBase

import gate_agents  # noqa: E402
import loop_gate  # noqa: E402

POSIX_ONLY = unittest.skipIf(os.name == "nt", "the git hook is a POSIX shell script")
PATCH = "*** Begin Patch\n*** Update File: {path}\n@@\n-a\n+b\n*** End Patch\n"


def make_repo(folder, branch):
    """Return a new git repo in folder whose HEAD names this branch (no commit needed)."""
    repo = tempfile.mkdtemp(dir=folder)
    subprocess.run(["git", "init", "-q", repo], check=True)
    subprocess.run(["git", "-C", repo, "symbolic-ref", "HEAD", f"refs/heads/{branch}"], check=True)
    return repo


def hook_text(gate):
    """Return the git hook the plugin writes, naming this gate script."""
    return loop_gate.HOOK_SCRIPT.replace("__MARK__", "# test").replace("__VERSION__", str(loop_gate.HOOK_VERSION)) \
        .replace("__GATE__", f'"{gate}"').replace("__ARGS__", "check")


@POSIX_ONLY
class GitHookWithMissingGate(unittest.TestCase):
    """The hook names the gate by an absolute path: when a plugin move or update loses it, a loop branch refuses."""

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        # a plugin that is there: a guard missing from it is not a guard that is gone (test_remove_hook_gone)
        self.scripts = os.path.join(self.folder, "plugin", "scripts")
        os.makedirs(self.scripts)
        os.mkdir(os.path.join(self.folder, "plugin", ".claude-plugin"))
        with open(os.path.join(self.folder, "plugin", ".claude-plugin", "plugin.json"), "w", encoding="utf-8") as handle:
            handle.write("{}")

    def stub(self, name):
        """Write a gate script that exits 0, and return its path."""
        path = os.path.join(self.scripts, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("import sys\nsys.exit(0)\n")
        return path

    def run_hook(self, repo, gate):
        """Run the hook text for this gate path in repo; return (exit code, stderr)."""
        script = os.path.join(self.folder, "hook.sh")
        with open(script, "w", encoding="utf-8") as handle:
            handle.write(hook_text(gate))
        done = subprocess.run(["sh", script], cwd=repo, capture_output=True, text=True, check=False)
        return done.returncode, done.stderr

    def test_a_missing_gate_refuses_on_a_loop_or_project_branch(self):
        for branch in ("loop/001-x", "loop/csv-export", "project/big"):
            with self.subTest(branch=branch):
                code, err = self.run_hook(make_repo(self.folder, branch), os.path.join(self.scripts, "g.py"))
                self.assertEqual(code, 1, err)
                self.assertIn("git-hooks install", err)

    def test_a_missing_gate_lets_every_other_branch_through_and_still_says_so(self):
        for branch in ("main", "feature/x", "loops/x", "projects/x"):
            with self.subTest(branch=branch):
                code, err = self.run_hook(make_repo(self.folder, branch), os.path.join(self.scripts, "g.py"))
                self.assertEqual(code, 0, err)
                self.assertIn("git-hooks install", err)

    def test_a_present_gate_decides_on_a_loop_branch(self):
        repo = make_repo(self.folder, "loop/001-x")
        self.assertEqual(self.run_hook(repo, self.stub("gate.py"))[0], 0)

    def test_a_reinstall_from_the_new_folder_links_again(self):
        repo = make_repo(self.folder, "loop/001-x")
        old = self.stub("old.py")
        os.rename(old, old + ".moved")
        self.assertEqual(self.run_hook(repo, old)[0], 1)
        self.assertEqual(self.run_hook(repo, self.stub("new.py"))[0], 0)

    def test_the_hook_version_moved_so_an_old_hook_reads_as_stale(self):
        self.assertGreaterEqual(loop_gate.HOOK_VERSION, 4)


class Gate(StateGateBase):
    """Hook calls on a linked repo on a loop branch."""

    def hook(self, event, agent=None, env=None):
        """Run the hook for one event (as the agent's input when agent is named); return the parsed answer or None."""
        args = ("hook", "--agent", agent) if agent else ("hook",)
        code, out, err = run_script("loop_gate.py", *args, env={**self.env, **(env or {})}, stdin=json.dumps(event))
        self.assertEqual(code, 0, err)
        return json.loads(out) if out.strip() else None

    def denied(self, event, agent=None, env=None):
        """Say whether the answer is a refusal that names the loop's own state."""
        return MARKER in json.dumps(self.hook(event, agent, env) or {})

    def shape(self, agent, tool, args, cwd=None):
        """Return an agent's pre-tool input for one tool call."""
        cwd = cwd or self.repo
        if agent == "opencode":
            return {"tool": tool, "args": args, "cwd": cwd}
        if agent == "copilot":
            return {"sessionId": "s", "cwd": cwd, "toolName": tool, "toolArgs": args}
        return {"session_id": "s", "cwd": cwd, "tool_name": tool, "tool_input": args}


class PatchTools(Gate):
    """One patch reader for every agent's patch tool and for a patch given to a shell."""

    CALLS = (("droid", "ApplyPatch", "patch"), ("droid", "ApplyPatch", "input"), ("copilot", "apply_patch", "input"),
             ("opencode", "patch", "patchText"), ("opencode", "apply_patch", "patchText"),
             ("cursor", "ApplyPatch", "input"), ("codex", "apply_patch", "command"))

    def test_a_patch_to_state_is_refused_in_every_agents_tool_and_key(self):
        target = self.targets()[0]
        for agent, tool, key in self.CALLS:
            with self.subTest(agent=agent, tool=tool, key=key):
                self.assertTrue(self.denied(self.shape(agent, tool, {key: PATCH.format(path=target)}), agent))

    def test_the_spellings_a_header_can_take_are_read(self):
        target = self.targets()[0]
        for text in (f"  *** Update File: {target}\n", f'*** Update File: "{target}"\n', f"*** Add File: '{target}'\n",
                     f"\t*** Delete File: {target}\n", f"*** Update File: a.txt\n*** Move to: {target}\n",
                     f"--- a/x\n+++ {target}\n"):
            with self.subTest(text=text):
                self.assertTrue(self.denied(self.shape("codex", "apply_patch", {"command": text}), "codex"))

    def test_a_patch_given_to_a_shell_is_refused_for_every_agent(self):
        target = self.targets()[0]
        command = f"apply_patch <<'EOF'\n{PATCH.format(path=target)}EOF\n"
        self.assertTrue(self.denied(self.shape("claude", "Bash", {"command": command})))
        for agent, tool in (("codex", "Bash"), ("droid", "Execute"), ("cursor", "Shell"), ("gemini", "run_shell_command"),
                            ("kimi", "Shell"), ("opencode", "bash"), ("copilot", "bash")):
            with self.subTest(agent=agent):
                self.assertTrue(self.denied(self.shape(agent, tool, {"command": command}), agent))

    def test_cursor_delete_and_notebook_edit_are_judged_as_writes(self):
        target = self.targets()[0]
        self.assertTrue(self.denied(self.shape("cursor", "Delete", {"path": target}), "cursor"))
        self.assertTrue(self.denied(self.shape("cursor", "EditNotebook", {"target_notebook": target}), "cursor"))

    def test_the_correct_form_still_passes(self):
        other = os.path.join(self.repo, "src", "a.py")
        for agent, tool, key in self.CALLS:
            with self.subTest(agent=agent, tool=tool):
                self.assertIsNone(self.hook(self.shape(agent, tool, {key: PATCH.format(path=other)}), agent))
        command = f"apply_patch <<'EOF'\n{PATCH.format(path=other)}EOF\n"
        self.assertIsNone(self.hook(self.shape("claude", "Bash", {"command": command})))
        self.assertIsNone(self.hook(self.shape("claude", "Bash", {"command": "echo apply_patch is a tool"})))
        self.assertIsNone(self.hook(self.shape("cursor", "Delete", {"path": other}), "cursor"))
        self.assertIsNone(self.hook(self.shape("codex", "apply_patch", {"command": "*** Begin Patch\n*** End Patch"}),
                                    "codex"))

    def test_a_patch_tool_call_with_no_text_is_refused_unread(self):
        for given in ({}, {"n": 3}):
            with self.subTest(given=given), self.assertRaises(TypeError):
                gate_agents.calls("droid", {"tool_name": "ApplyPatch", "tool_input": given})

    def test_one_reader_for_the_paths(self):
        text = "  *** Add File: a\n*** Update File: \"b c\"\n--- a/d\t2020\n+++ /dev/null\ndiff --git a/e b/e"
        self.assertEqual(gate_agents.patch_paths(text), ["a", "b c", "d", "e"])


class UnlinkedAndPowerShell(Gate):
    """A loop branch the gate has no link for, and a PowerShell call that names the repo from outside it."""

    def setUp(self):
        super().setUp()
        self.nowhere = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.nowhere, True)
        self.unlinked = {"ENGINEERING_LOOP_HOME": self.nowhere, "ENGINEERING_LOOP_SPECS": ""}

    def test_a_git_call_on_a_loop_branch_with_no_link_is_refused_with_a_message(self):
        for command in ("git push -f origin loop/001-export", "git status", "sh -c 'git status'", "gh pr list"):
            with self.subTest(command=command):
                answer = self.hook(self.shape("claude", "Bash", {"command": command}), env=self.unlinked)
                self.assertIn("no link record", json.dumps(answer))
                self.assertIn("loop_paths.py", json.dumps(answer))

    def test_other_commands_and_other_branches_stay_silent_without_a_link(self):
        self.assertIsNone(self.hook(self.shape("claude", "Bash", {"command": "ls -la"}), env=self.unlinked))
        self.git("checkout", "-q", "-b", "feature/x")
        self.assertIsNone(self.hook(self.shape("claude", "Bash", {"command": "git status"}), env=self.unlinked))

    def test_a_project_branch_in_a_repo_the_loop_does_not_know_stays_silent(self):
        self.git("checkout", "-q", "-b", "project/x")
        self.assertIsNone(self.hook(self.shape("claude", "Bash", {"command": "git status"}), env=self.unlinked))

    def test_a_linked_repo_is_judged_by_its_rules_not_by_the_link_message(self):
        self.assertIsNone(self.hook(self.shape("claude", "Bash", {"command": "git status"})))

    def test_powershell_naming_the_repo_from_outside_is_refused(self):
        for command in (f"git -C {self.repo} push --force origin loop/001-export", f"Set-Location {self.repo}; git status",
                        f"cd '{self.repo}'", f'Get-Content "{self.repo}/a.txt"'):
            with self.subTest(command=command):
                answer = self.hook(self.shape("claude", "PowerShell", {"command": command}, cwd=self.nowhere))
                self.assertIn("PowerShell", json.dumps(answer))

    def test_powershell_naming_a_state_file_from_outside_is_refused(self):
        answer = self.hook(self.shape("claude", "PowerShell", {"command": f"Set-Content {self.targets()[0]} '{{}}'"},
                                      cwd=self.nowhere))
        self.assertIn(MARKER, json.dumps(answer))

    def test_powershell_that_names_no_known_folder_stays_silent(self):
        for command in ("Get-Date", f"Get-ChildItem {self.nowhere}/x", "Write-Output 'a/b'", "Get-Item ~/notes.txt"):
            with self.subTest(command=command):
                self.assertIsNone(self.hook(self.shape("claude", "PowerShell", {"command": command}, cwd=self.nowhere)))

    def test_powershell_inside_the_repo_is_still_refused_by_its_folder(self):
        answer = self.hook(self.shape("claude", "PowerShell", {"command": "Get-Date"}))
        self.assertIn("PowerShell", json.dumps(answer))


if __name__ == "__main__":
    unittest.main()
