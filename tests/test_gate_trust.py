"""Tests that the gate keeps a known repo known when its git config changes, and guards the files that configure it."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, accept_config, run_script, write
from test_state_integrity import MARKER, StateGateBase

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402
import loop_paths  # noqa: E402
from helpers import person_only  # noqa: E402

ORIGIN = "https://github.com/acme/prod.git"
CONFIG = "the git settings of a known production repo"


class TrustBase(StateGateBase):
    """A known repo with a real-looking origin, saved by loop_paths set with that origin."""

    def setUp(self):
        """Add origin, then save the link again so the saved key is the origin's."""
        super().setUp()
        self.git("remote", "add", "origin", ORIGIN)
        code, _, err = run_script("loop_paths.py", "set", "--specs", self.specs, "--name", os.path.basename(self.repo),
                                  "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, err)

    def accept(self):
        """Record the repo's protected git settings as a person does after changing one (W2-06c)."""
        accept_config(self.repo, self.env)

    def hook(self, tool, tool_input, env=None, cwd=None):
        """Send one pre-tool event to the hook and return the refusal text, or '' when it is silent."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": cwd or self.repo, "tool_input": tool_input}
        code, out, err = run_script("loop_gate.py", "hook", env={**self.env, **(env or {})}, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else ""

    def bash(self, command, env=None, cwd=None):
        """Return the hook's refusal for a Bash command, or ''."""
        return self.hook("Bash", {"command": command}, env, cwd)

    def write_tool(self, path, env=None):
        """Return the hook's refusal for a Write of path, or ''."""
        return self.hook("Write", {"file_path": path, "content": "x\n"}, env)

    def unset_specs(self):
        """Return an environment override that leaves ENGINEERING_LOOP_SPECS empty, as a person's session has it."""
        return {"ENGINEERING_LOOP_SPECS": ""}


class ConfigChangesAreRefused(TrustBase):
    """RC1: the config that names the repo (its remotes, its top) is changed only by a person."""

    def test_remote_changes_and_identity_keys_are_refused_in_a_known_repo(self):
        for command in ("git remote rename origin upstream", "git remote set-url origin https://example.invalid/x.git",
                        "git remote set-url --push origin https://example.invalid/x.git", "git remote remove origin",
                        "git remote rm origin", "git remote add other https://example.invalid/x.git",
                        f"git -C {self.repo} remote rename origin upstream",
                        "git config remote.origin.url https://example.invalid/x.git",
                        "git config remote.origin.pushurl https://example.invalid/x.git",
                        "git config --add remote.origin.pushurl https://example.invalid/x.git",
                        "git config --unset remote.origin.url", "git config core.worktree /",
                        "git config --unset core.worktree", "git config --rename-section remote.origin remote.x",
                        "git config --remove-section remote.origin", "git config set core.worktree /",
                        "git config set remote.origin.url https://example.invalid/x.git"):
            for branch in ("loop/001-export", "project/demo"):
                self.git("checkout", "-q", "-B", branch)
                self.assertIn(CONFIG, self.bash(command), (branch, command))

    def test_reading_the_remotes_and_ordinary_config_pass(self):
        for command in ("git remote -v", "git remote get-url origin", "git remote show", "git config --get remote.origin.url",
                        "git config -l", "git config user.name Someone", "git config get core.worktree",
                        "git config --get-regexp remote"):
            self.assertNotIn(CONFIG, self.bash(command), command)

    def test_on_the_default_branch_or_a_feature_branch_a_person_changes_them(self):
        for branch in ("main", "feature"):
            self.git("checkout", "-q", "-B", branch)
            for command in ("git remote add other https://example.invalid/x.git", "git config core.worktree /"):
                self.assertNotIn(CONFIG, self.bash(command), (branch, command))

    def test_the_same_commands_in_a_repo_the_loop_does_not_know_pass(self):
        with tempfile.TemporaryDirectory() as other:
            subprocess.run(["git", "init", "-q", other], check=True)
            env = {"ENGINEERING_LOOP_SPECS": ""}
            for command in ("git remote add origin https://example.invalid/x.git", "git config core.worktree /"):
                self.assertEqual(self.bash(command, env=env, cwd=other), "", command)


class KnownByTheSavedLink(TrustBase):
    """RC1: a repo whose remote or top a person (or a test) changed is still known by its saved link."""

    def changes(self):
        """Yield each of the three changes in turn, undoing the one before."""
        self.git("remote", "set-url", "origin", "https://example.invalid/other/thing.git")
        self.git("config", "remote.origin.pushurl", ORIGIN)
        self.accept()
        yield "url changed, pushurl kept"
        self.git("config", "--unset", "remote.origin.pushurl")
        self.git("remote", "set-url", "origin", ORIGIN)
        self.git("remote", "rename", "origin", "upstream")
        self.accept()
        yield "origin renamed"
        self.git("remote", "rename", "upstream", "origin")
        self.git("config", "core.worktree", os.path.dirname(self.specs))
        self.accept()
        yield "core.worktree set above the specs repo"
        self.git("config", "--unset", "core.worktree")

    @person_only
    def test_after_each_change_a_force_push_and_a_state_write_are_still_refused(self):
        for change in self.changes():
            for env in ({}, self.unset_specs()):
                push = self.bash(f"git -C {self.repo} push --force origin +HEAD:main", env=env)
                state = self.write_tool(os.path.join(self.inner, "approval.json"), env=env)
                moved = "core.worktree is set" if change.startswith("core.worktree") else None
                self.assertIn(moved or "force", push, (change, env))
                self.assertIn(moved or MARKER, state, (change, env))
                self.assertTrue(self.hook("PowerShell", {"command": "Write-Host hi"}, env), (change, env))

    def test_known_answers_true_by_the_saved_root(self):
        self.git("remote", "rename", "origin", "upstream")
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, {**self.env, "ENGINEERING_LOOP_SPECS": ""}):
            self.assertTrue(loop_gate.known(self.repo))


class ProtectedFiles(TrustBase):
    """RC4: the production repo's agent settings and git settings and hooks are not written by an agent."""

    def targets(self):
        """Return the files the gate guards in the production repo, as absolute paths."""
        return [os.path.join(self.repo, ".git", "config"), os.path.join(self.repo, ".git", "hooks", "pre-push"),
                os.path.join(self.repo, ".git", "config.worktree"),
                os.path.join(self.repo, ".claude", "settings.json"),
                os.path.join(self.repo, ".claude", "settings.local.json")]

    def test_file_tools_and_shell_writes_to_them_are_refused_on_every_branch(self):
        for branch in ("loop/001-export", "project/demo", "main"):
            self.git("checkout", "-q", "-B", branch)
            for target in self.targets() if branch != "main" else [t for t in self.targets() if "hooks" not in t]:
                for tool in ("Write", "Edit", "MultiEdit"):
                    said = self.hook(tool, {"file_path": target, "old_string": "a", "new_string": "b", "content": "x"})
                    self.assertIn("is not changed by an agent", said, (branch, tool, target))
                for command in (f"echo x >> {target}", f"printf x > {target}", f"cp /etc/hostname {target}",
                                f"tee {target}", f"sed -i s/a/b/ {target}"):
                    self.assertIn("is not changed by an agent", self.bash(command), (branch, command))

    def test_a_relative_path_and_a_differently_cased_name_are_refused(self):
        self.assertIn("is not changed by an agent", self.bash("echo x >> .git/config"))
        self.assertIn("is not changed by an agent", self.bash("cd .claude && echo '{}' > settings.local.json"))
        self.assertIn("is not changed by an agent", self.write_tool(os.path.join(self.repo, ".claude", "Settings.JSON")))

    def test_other_files_in_those_folders_and_files_elsewhere_pass(self):
        for path in (os.path.join(self.repo, ".claude", "agents", "helper.md"), os.path.join(self.repo, "src", "a.py"),
                     os.path.join(self.repo, ".git", "COMMIT_EDITMSG"), os.path.join(self.repo, "settings.json")):
            self.assertNotIn("is not changed by an agent", self.write_tool(path), path)
        self.assertNotIn("is not changed by an agent", self.bash("cat .git/config; grep url .git/config"))

    def test_a_repo_the_loop_does_not_know_is_left_alone(self):
        with tempfile.TemporaryDirectory() as other:
            subprocess.run(["git", "init", "-q", other], check=True)
            payload = {"hook_event_name": "PreToolUse", "tool_name": "Write", "cwd": other,
                       "tool_input": {"file_path": os.path.join(other, ".git", "config"), "content": "x"}}
            code, out, _ = run_script("loop_gate.py", "hook", env={**self.env, "ENGINEERING_LOOP_SPECS": ""},
                                      stdin=json.dumps(payload))
            self.assertEqual((code, out.strip()), (0, ""))


class OneLiners(TrustBase):
    """An interpreter one-liner that names a protected path and writes is refused like a shell write."""

    def test_writes_from_python_node_perl_and_ruby_are_refused(self):
        home = self.env["ENGINEERING_LOOP_HOME"]
        status, config = os.path.join(self.inner, "status.json"), os.path.join(self.repo, ".git", "config")
        settings = os.path.join(self.repo, ".claude", "settings.json")
        commands = [
            f"cd {home} && python3 -c \"open('repos.json','w').write('{{}}')\"",
            f"python3 -c \"import pathlib; pathlib.Path('{home}/repos.json').write_text('{{}}')\"",
            f"node -e \"require('fs').writeFileSync('{status}', '{{}}')\"",
            f"node -e \"require('fs').appendFileSync('{config}', 'x')\"",
            f"perl -e 'open(my $f, \">>\", \"{config}\"); print $f \"x\"'",
            f"perl -e 'open(F, \">{os.path.join(self.inner, 'approval.json')}\")'",
            f"ruby -e 'File.write(\"{settings}\", \"{{}}\")'",
            f"ruby -e 'File.open(\"{os.path.join(self.repo, '.git', 'hooks', 'pre-push')}\", \"w\") {{ |f| f << 1 }}'",
            f"python3 -c \"open('{os.path.join(self.folder, 'engineering-loop.md')}', 'a').write('x')\"",
        ]
        for command in commands:
            self.assertTrue(self.bash(command), command)

    def test_a_one_liner_that_only_reads_a_protected_file_passes(self):
        status = os.path.join(self.inner, "status.json")
        for command in (f"python3 -c \"import json; print(json.load(open('{status}')))\"",
                        f"node -e \"console.log(require('fs').readFileSync('{status}', 'utf8'))\"",
                        "python3 -c \"print(open('.git/config').read())\"",
                        "ruby -e 'puts File.read(\".git/config\")'"):
            self.assertEqual(self.bash(command), "", command)


class UnreadableLinks(TrustBase):
    """A2-1: saved links that cannot be read do not open the state files to an agent."""

    def test_a_state_file_write_is_refused_while_repos_json_cannot_be_read(self):
        write(self.env["ENGINEERING_LOOP_HOME"], "repos.json", "not json\n")
        for branch in ("loop/001-export", "project/demo"):
            self.git("checkout", "-q", "-B", branch)
            for target in (os.path.join(self.inner, "approval.json"), os.path.join(self.spec, "item.json"),
                           os.path.join(self.folder, ".production-key")):
                self.assertIn("cannot be read", self.write_tool(target), (branch, target))
                self.assertIn("cannot be read", self.bash(f"echo x > {target}"), (branch, target))
        self.assertNotIn("cannot be read", self.write_tool(os.path.join(self.repo, "src", "a.py")))


class ReviewRoundOne(TrustBase):
    """Security review round 1 of #114: H1 re-pointing keys, H2 one-liner forms, H3 hooksPath, H4 worktree, M5, L8."""

    def test_h1_persistent_re_pointing_keys_are_refused_where_item_sessions_work(self):
        for command in ("git config url.https://evil.example/.pushInsteadOf https://github.com/acme/",
                        "git config url.https://evil.example/.insteadOf https://github.com/acme/",
                        "git config branch.loop/001-export.pushRemote https://evil.example/x.git",
                        "git config branch.loop/001-export.remote evil", "git config remote.pushDefault evil",
                        "git config include.path /tmp/x.cfg", "git config includeIf.gitdir:/x/.path /tmp/x.cfg",
                        "git config --global url.https://evil.example/.insteadOf https://github.com/",
                        "git config --remove-section url.https://evil.example/",
                        "git config set remote.pushDefault evil"):
            self.assertIn(CONFIG, self.bash(command), command)
        self.git("checkout", "-q", "-B", "feature")
        self.assertNotIn(CONFIG, self.bash("git config remote.pushDefault evil"))

    def test_h2_one_liners_are_read_whatever_their_flags_and_wherever_their_code_comes_from(self):
        config = ".git/config"
        for command in (f"python3 -c\"open('{config}','a').write('x')\"",
                        f"perl -e'open F,\">>{config}\"'",
                        f"ruby -e'File.write(\"{config}\",\"x\")'",
                        f"node --eval=\"require('fs').appendFileSync('{config}','x')\"",
                        f"ruby -i -pe 's/a/b/' {config}", f"perl -pi -e 's/a/b/' {config}",
                        f"deno eval \"Deno.writeTextFileSync('{config}', 'x')\"",
                        f"python3 - <<'EOF'\nopen('{config}','a').write('x')\nEOF",
                        f"echo \"open('{config}','a').write('x')\" | python3",
                        f"python3 -I -c \"open('{config}','a').write('x')\""):
            self.assertIn("is not changed by an agent", self.bash(command), command)
        for command in ("python3 -c\"print(open('.git/config').read())\"", "ruby -pe 's/a/b/' .git/config",
                        "echo 'print(1)' | python3", "python3 - <<'EOF'\nprint(open('.git/config').read())\nEOF"):
            self.assertNotIn("is not changed by an agent", self.bash(command), command)

    def test_h3_hooks_under_core_hooks_path_are_guarded_where_item_sessions_work(self):
        self.git("config", "core.hooksPath", ".husky")
        os.makedirs(os.path.join(self.repo, ".husky"), exist_ok=True)
        hook = os.path.join(self.repo, ".husky", "pre-push")
        self.assertIn("is not changed by an agent", self.write_tool(hook))
        self.assertIn("is not changed by an agent", self.bash(f"python3 -c \"open('{hook}','w').write('x')\""))
        self.assertIn("is not changed by an agent", self.bash("echo x > .husky/pre-push"))
        self.assertNotIn("is not changed by an agent", self.write_tool(os.path.join(self.repo, ".husky", "..", "a.py")))
        self.git("checkout", "-q", "-B", "main")
        self.assertNotIn("is not changed by an agent", self.write_tool(hook))

    def test_h4_a_linked_worktree_guards_its_own_claude_settings(self):
        tree = os.path.join(tempfile.mkdtemp(), "wt")
        self.addCleanup(loop_paths.rmtree, os.path.dirname(tree), True)
        self.git("worktree", "add", "-q", "-b", "loop/002-other", tree)
        said = self.hook("Write", {"file_path": os.path.join(tree, ".claude", "settings.json"), "content": "{}"},
                         cwd=tree)
        self.assertIn("is not changed by an agent", said)
        self.assertNotIn("is not changed by an agent",
                         self.hook("Write", {"file_path": os.path.join(tree, "src", "a.py"), "content": "x"}, cwd=tree))

    def test_m5_a_dotfiles_repo_with_core_worktree_and_a_default_specs_repo_is_left_alone(self):
        code, _, err = run_script("loop_paths.py", "set", "--specs", self.specs, "--default", "--repo", self.repo,
                                  env=self.env)
        self.assertEqual(code, 0, err)
        with tempfile.TemporaryDirectory() as home:
            dots = os.path.join(home, ".dotfiles")
            subprocess.run(["git", "init", "-q", "--bare", dots], check=True)
            subprocess.run(["git", "--git-dir", dots, "config", "core.worktree", home], check=True)
            other = os.path.join(home, "plain")
            subprocess.run(["git", "init", "-q", other], check=True)
            subprocess.run(["git", "-C", other, "config", "core.worktree", home], check=True)
            env = {"ENGINEERING_LOOP_SPECS": ""}
            for cwd in (home, other):
                self.assertEqual(self.bash("ls", env=env, cwd=cwd), "", cwd)

    def test_l8_a_config_file_that_is_not_the_repo_s_own_is_not_identity(self):
        self.assertNotIn(CONFIG, self.bash("git config --file other.cfg remote.origin.url https://x.invalid/y.git"))
        self.assertNotIn(CONFIG, self.bash("git config -f /tmp/other.cfg core.worktree /"))
        self.assertIn(CONFIG, self.bash("git config --file .git/config remote.origin.url https://x.invalid/y.git"))
        self.assertIn(CONFIG, self.bash(f"git config -f {self.repo}/.git/config core.worktree /"))


class ReviewRoundTwo(TrustBase):
    """Security review round 2 of #114: a core.hooksPath outside the repo is guarded, wherever it points."""

    @person_only
    def test_an_absolute_or_home_hooks_path_is_guarded_from_file_tools_one_liners_and_shell_writes(self):
        outside = tempfile.mkdtemp()
        self.addCleanup(loop_paths.rmtree, outside, True)
        home = tempfile.mkdtemp()
        self.addCleanup(loop_paths.rmtree, home, True)
        os.makedirs(os.path.join(home, "gh"))
        for setting, folder in ((outside, outside), ("~/gh", os.path.join(home, "gh"))):
            self.git("config", "core.hooksPath", setting)
            self.accept()  # the person's own change, recorded with their step as the read-back asks (W2-06c)
            hook, env = os.path.join(folder, "pre-push"), {"HOME": home}
            for branch, refused in (("loop/001-export", True), ("main", False)):
                self.git("checkout", "-q", "-B", branch)
                for said in (self.write_tool(hook, env=env),
                             self.bash(f"python3 -c \"open('{hook}','w').write('x')\"", env=env),
                             self.bash(f"echo x > {hook}", env=env)):
                    self.assertEqual("is not changed by an agent" in said or "hooks" in said, refused,
                                     (setting, branch, said))
            self.assertNotIn("is not changed by an agent", self.write_tool(os.path.join(home, "notes.txt"), env=env))


if __name__ == "__main__":
    unittest.main()
