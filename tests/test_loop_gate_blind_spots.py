"""Tests for loop_gate.py's reach: run-time commands, script files, git aliases, merges by number, git hooks."""
import json
import os
import shlex
import subprocess
import tempfile
import unittest

from helpers import RepoCase, SYMLINKS, accept_config, fake_gh, run_script, seal, write
from test_loop_gate import SPEC, VERIFY
from helpers import person_only  # noqa: E402

UNREADABLE = "the gate cannot read this command; write git and gh out in full"


class Blind(RepoCase):
    """A production repo on loop/001-export that is finished and clean, its specs repo, and a stand-in gh."""

    def setUp(self):
        """Branch from main for spec 001, with a spec, a plan, a commit and a verify record."""
        super().setUp()
        self.git("checkout", "-q", "-b", "loop/001-export")
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-export")
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        tools = tempfile.TemporaryDirectory()
        self.addCleanup(tools.cleanup)
        self.tools = os.path.realpath(tools.name)
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": home.name}
        fake_gh(self, self.env)
        plain = tempfile.TemporaryDirectory()
        self.addCleanup(plain.cleanup)
        self.plain = os.path.realpath(plain.name)
        subprocess.run(["git", "init", "-q", "-b", "main", self.plain], check=True)
        write(self.spec, "spec.md", SPEC)
        write(self.spec, "plan.md", "# Plan 001: Export\n")
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "001 spec and plan", repo=self.specs)
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        self.commit("[001] T01 tests: export")
        write(self.repo, "src/export.py", "def export(): return 1\n")
        self.commit("[001] T01: export")

    def dirty(self):
        """Leave a change in the production repo that a commit would take, so a commit is judged and refused.

        It is staged: a plain `git commit` holds the index, and an unstaged change is no part of it."""
        write(self.repo, "src/other.py", "x = 1\n")
        self.git("add", "src/other.py")
        os.remove(os.path.join(self.spec, "spec.md"))

    def hook(self, command, cwd=None, env=None):
        """Send a pre-tool hook event and return the refusal's reason, or None when the hook is silent."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                   "cwd": cwd or self.repo}
        code, out, err = run_script("loop_gate.py", "hook", env=env or self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else None

    def unknown(self):
        """Return an environment in which the loop knows no production repo."""
        empty = tempfile.TemporaryDirectory()
        self.addCleanup(empty.cleanup)
        return {**self.env, "ENGINEERING_LOOP_SPECS": "", "ENGINEERING_LOOP_HOME": empty.name}

    def script(self, name, text, mode=0o755):
        """Write a script in the tools folder, outside the production repo, and return its path."""
        path = write(self.tools, name, text)
        os.chmod(path, mode)
        return path

    def refused_in_known_silent_elsewhere(self, command, says=UNREADABLE):
        """The command is refused in the known repo, and silent in a folder that is no repo or one the loop lacks."""
        self.assertIn(says, self.hook(command) or "", command)
        self.assertIsNone(self.hook(command, cwd=self.tools), command)
        self.assertIsNone(self.hook(command, cwd=self.plain, env=self.unknown()), command)
        if says == UNREADABLE:
            said = self.hook(command, env=self.unknown())  # no link: never the unreadable refusal; a git or gh call
            self.assertTrue(said is None or "no link record" in said, command)  # gets the link message instead


class BuiltAtRunTime(Blind):
    """Blind spot 1: the program, or git's or gh's subcommand, is built when the command runs."""

    def test_a_program_or_subcommand_built_at_run_time_is_refused_as_unreadable(self):
        commands = (
            "$G commit -m x", "${GIT} push origin HEAD", "git $SUB", 'git "$@"',
            '"$(which git)" commit -m x', "`echo git` commit -m x", "$(which git) commit -m x", "$GH pr merge",
            "gh $SUB", 'gh pr "$ACTION"', "xargs $GIT commit",
            "printf 'git commit -m x' | sh", "echo 'git commit -m x' | bash", "sh <<EOF\ngit commit -m x\nEOF",
            "bash <<'EOF'\ngit status\nEOF",
        )
        for command in commands:
            self.refused_in_known_silent_elsewhere(command)

    def test_a_git_c_command_with_a_variable_after_the_c_folder_is_refused_in_any_folder_of_a_linked_machine(self):
        for command in ('git -C "$NOWHERE" $SUB', "git -C x $x-c core.fsmonitor=x status", 'git -C "$NOT_SET_DIR" commit -m x',
                        'git -C "$DIR" status'):
            for cwd in (None, self.tools, self.plain):
                self.assertIn("built at run time", self.hook(command, cwd=cwd) or "", (command, cwd))
            self.assertNotIn("built at run time", self.hook(command, cwd=self.plain, env=self.unknown()) or "", command)

    def test_launchers_and_wrappers_are_read_through(self):
        self.dirty()
        commands = (
            "env -S 'git commit -m x'", "env -u HOME git commit -m x", "sudo -u root git commit -m x",
            "echo a | xargs git commit -m x", "xargs -n1 -I{} git commit -m x",
            "find . -maxdepth 0 -exec git commit -m x \\;",
            "find . -maxdepth 0 -execdir sh -c 'git commit -m x' \\;", "parallel git commit -m x ::: a b",
            "G=git; $G commit -m x", "export G=git; ${G} commit -m x", "command git commit -m x",
        )
        for command in commands:
            self.refused_in_known_silent_elsewhere(command, says="spec first")

    def test_a_git_c_folder_that_the_environment_sets_is_judged_against_that_folder(self):
        self.dirty()
        self.env["DIR"] = self.repo
        elsewhere = self.tools
        self.assertIn("spec first", self.hook('git -C "$DIR" commit -m x', cwd=elsewhere))
        self.assertIsNone(self.hook('git -C "$DIR" status', cwd=elsewhere))
        self.assertIn("built at run time", self.hook('git -C "$UNSET" status'))

    EVERYDAY = (
        "python -m pytest", "python3 -m unittest discover -s tests -q", "make test", "npm test", "pytest -q tests",
        "ruff check .", "git status", "git status --short", "git diff --stat", "git log --oneline -5", "git add -A",
        "git fetch origin", "git commit -m \"$MSG\"", "git -C . log -1", "echo $HOME",
        "cat <<EOF > notes.txt\nhello\nEOF", "ls -la", 'grep -rn "git commit" docs', "$PYTHON -m pytest",
        '"$VENV/bin/python" -m pytest', "xargs rm < list.txt", "find . -name '*.pyc' -exec rm {} \\;",
        "find . -name x -exec grep foo {} +", "parallel echo ::: a b", "sh <<EOF\necho hi\nEOF", "bash -c 'echo hi'",
        "env FOO=1 python -c 'print(1)'", "sudo -u nobody ls", "time make", "cd src && ls", "(cd src; ls)",
        "git commit -m \"$MSG\" 2>&1", "git push -n origin HEAD", "gh pr view 5", "gh pr list", "git branch -a",
        "git remote -v", "git stash list", "git show HEAD", "git rev-parse HEAD", "python scripts/release.py",
        "node build.js", "$(pwd)/node_modules/.bin/jest", "git commit --allow-empty -m 'x $(date)'",
    )

    def test_everyday_commands_stay_silent_in_a_known_repo_on_a_loop_branch(self):
        write(self.tools, "scripts/test.sh", "#!/bin/sh\npython -m pytest -q\n")
        self.assertGreaterEqual(len(self.EVERYDAY), 25)
        for command in (*self.EVERYDAY, f"bash {self.tools}/scripts/test.sh"):
            self.assertIsNone(self.hook(command), command)


class ScriptFiles(Blind):
    """Blind spot 2: a script file is read and judged like a typed command."""

    def test_a_script_that_commits_is_judged_and_one_that_does_not_is_silent(self):
        commits = self.script("commits.sh", "#!/bin/bash\n# git commit in a comment\ngit add -A\ngit commit -m wip\n")
        quiet = self.script("quiet.sh", "#!/bin/sh\npython -m pytest -q\necho done\n")
        for how in ("bash {}", "sh {}", "zsh {}", "source {}", ". {}", "{}", "exec bash {}", "sudo bash {}"):
            self.assertIsNone(self.hook(how.format(quiet)), how)
            self.assertIsNone(self.hook(how.format(commits)), how)
        self.dirty()
        for how in ("bash {}", "sh {}", "source {}", ". {}", "{}", "cd src; bash {}"):
            self.assertIn("spec first", self.hook(how.format(commits)) or "", how)
            self.assertIsNone(self.hook(how.format(commits), cwd=self.tools), how)
            self.assertIsNone(self.hook(how.format(commits), cwd=self.plain, env=self.unknown()), how)

    def test_a_script_with_no_shebang_is_a_shell_script_by_its_name_and_other_interpreters_are_not_read(self):
        self.dirty()
        plain = self.script("plain.sh", "git commit -m wip\n")
        named = self.script("plain", "git commit -m wip\n")
        python = self.script("tool.py", "#!/usr/bin/env python3\nimport subprocess\nsubprocess.run(['git', 'commit'])")
        self.assertIn("spec first", self.hook(plain))
        self.assertIsNone(self.hook(named))
        self.assertIsNone(self.hook(python))
        self.assertIsNone(self.hook(f"python3 {python}"))
        self.assertIsNone(self.hook(f"node {python}"))

    def test_nested_scripts_are_judged_to_depth_three_and_deeper_ones_only_when_they_name_git(self):
        self.dirty()
        last = self.script("d.sh", "git commit -m wip\n")
        chain = [self.script("c.sh", f"bash {last}\n")]
        chain.append(self.script("b.sh", f"bash {chain[-1]}\n"))
        chain.append(self.script("a.sh", f"bash {chain[-1]}\n"))
        self.assertIn(UNREADABLE, self.hook(f"bash {chain[-1]}"))
        self.assertIn("nested more than 3", self.hook(f"bash {chain[-1]}"))
        self.script("d.sh", "echo no tool needed here\n")
        self.assertIsNone(self.hook(f"bash {chain[-1]}"))
        self.script("c.sh", f"git commit -m wip\nbash {last}\n")
        self.assertIn("spec first", self.hook(f"bash {chain[-1]}"))
        self.assertIsNone(self.hook(f"bash {chain[-1]}", cwd=self.plain, env=self.unknown()))

    @SYMLINKS
    def test_a_script_that_cannot_be_read_is_refused_only_when_it_may_hold_git(self):
        outside = self.script("outside.sh", "git commit -m wip\n")
        os.makedirs(os.path.join(self.tools, "links"))
        os.symlink(outside, os.path.join(self.tools, "links", "run.sh"))
        os.symlink(os.path.join(self.tools, "links", "run.sh"), os.path.join(self.tools, "links", "again.sh"))
        self.assertIn(UNREADABLE, self.hook(f"bash {self.tools}/links/run.sh"))
        self.assertIsNone(self.hook(f"bash {self.tools}/links/run.sh", cwd=self.plain, env=self.unknown()))
        quiet = self.script("quiet-outside.sh", "echo hi\n")
        os.symlink(quiet, os.path.join(self.tools, "links", "quiet.sh"))
        self.assertIsNone(self.hook(f"bash {self.tools}/links/quiet.sh"))
        script = self.script("tool.js", "#!/usr/bin/env node\nconsole.log(1)\n")
        os.symlink(script, os.path.join(self.tools, "links", "jest"))
        self.assertIsNone(self.hook(f"{self.tools}/links/jest --ci"))
        huge_git = self.script("huge-git.sh", "echo hi\n" * 40000 + "git commit -m wip\n")
        huge_quiet = self.script("huge-quiet.sh", "echo hi\n" * 40000)
        self.assertIn("names git", self.hook(f"bash {huge_git}"))
        self.assertIsNone(self.hook(f"bash {huge_quiet}"))
        self.assertIsNone(self.hook(f"bash {self.tools}/missing.sh commit"))
        self.assertIsNone(self.hook("bash $NOT_SET/run.sh"))
        self.assertIn(UNREADABLE, self.hook("printf 'git commit -m wip' > r.sh && bash r.sh"))
        self.assertIsNone(self.hook("printf 'echo hi' > r.sh && bash r.sh"))
        self.assertIsNone(self.hook("chmod +x run.sh; ./run.sh; git status"))
        self.assertIsNone(self.hook("bash --version"))
        self.assertIsNone(self.hook("cat setup.txt | sh"))

    @SYMLINKS
    def test_a_symlink_inside_the_folder_it_lives_in_is_followed(self):
        self.dirty()
        real = self.script("real.sh", "git commit -m wip\n")
        os.symlink(real, os.path.join(self.tools, "alias.sh"))
        self.assertIn("spec first", self.hook(f"bash {self.tools}/alias.sh"))


class Aliases(Blind):
    """Blind spot 3: a git alias is expanded, and judged as what it says."""

    def test_aliases_are_expanded_from_the_config_the_command_line_and_chains(self):
        self.dirty()
        self.git("config", "alias.ci", "commit")
        self.git("config", "alias.sc", "!git commit -am")
        self.git("config", "alias.one", "two")
        self.git("config", "alias.two", "ci -v")
        self.git("config", "alias.loop", "back")
        self.git("config", "alias.back", "loop")
        for command in ("git ci -m x", "git sc x", "git one -m x", "git -c alias.x=commit x -m y",
                        "git -c alias.x='!git commit' x", "git -C . ci -m x", "git -c alias.p=q -c alias.q=ci p"):
            self.refused_in_known_silent_elsewhere(command, says="spec first")
        self.assertIsNone(self.hook("git loop"))
        self.git("config", "alias.st", "status")
        self.git("config", "alias.status", "commit")
        for command in ("git st", "git status", "git -c alias.y=log y"):
            self.assertIsNone(self.hook(command), command)

    def test_an_alias_chain_longer_than_five_is_refused_as_unreadable(self):
        names = [f"a{number}" for number in range(8)]
        for name, following in zip(names, [*names[1:], "commit"]):
            self.git("config", f"alias.{name}", following)
        self.assertIn(UNREADABLE, self.hook("git a0 -m x"))
        self.assertIsNone(self.hook("git a0 -m x", cwd=self.plain, env=self.unknown()))

    def test_a_shell_function_alias_is_judged_as_a_shell_command(self):
        self.dirty()
        self.git("config", "alias.fn", '!f() { git commit -am "$1"; }; f')
        self.assertIn("spec first", self.hook("git fn x"))


class Bypass(Blind):
    """Skipping git hooks is refused where the loop judges commits."""

    def test_no_verify_n_and_hooks_path_are_refused_on_a_commit_and_a_push(self):
        for command in ("git commit --no-verify -m x", "git commit -n -m x", "git commit -anm x", "git commit -am x -n",
                        "git push --no-verify", "git push origin HEAD --no-verify", "git commit --no-verif -m x",
                        "git -c core.hooksPath=/dev/null commit -m x", "git -c core.hooksPath=/dev/null push"):
            self.refused_in_known_silent_elsewhere(command, says="skips git hooks")
        for command in ("git commit -m -n", "git commit -m 'no-verify' --allow-empty", "git push -n", "git push",
                        "git commit --allow-empty -m x", "git status -n"):
            self.assertNotIn("skips git hooks", self.hook(command) or "", command)

    def test_B5_attached_c_and_capital_c_options_are_read_like_the_separate_ones(self):
        for command in ("git -ccore.hooksPath=/dev/null commit -m x", "git -ccore.hookspath=/dev/null push",
                        "git -c user.name=x -ccore.hooksPath=/dev/null commit -m x", "git -ccore.hooksPath=x merge f"):
            self.refused_in_known_silent_elsewhere(command, says="skips git hooks")
        self.dirty()
        for command in ("git -calias.zz=commit zz -m x", "git -cuser.name=x commit -m x"):
            self.assertIn("spec first", self.hook(command) or "", command)
        repo, tools = shlex.quote(self.repo), shlex.quote(self.tools)  # a Windows path's backslashes need quotes
        for command in (f"git -C{repo} commit -m x", f"git -C{repo} -cuser.name=x commit -m x"):
            self.assertIn("spec first", self.hook(command, cwd=self.tools) or "", command)
        for command in (f"git -C{tools} commit -m x", "git -cuser.name=x status", "git -calias.zz=status zz"):
            self.assertIsNone(self.hook(command, cwd=self.tools), command)
        self.assertIsNone(self.hook("git -calias.zz=status zz"))

    def test_B5_git_config_in_the_environment_that_names_the_hooks_path_is_refused_on_a_commit_and_a_push(self):
        key = "GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null"
        for command in (f"GIT_CONFIG_COUNT=1 {key} git commit -m x", f"GIT_CONFIG_COUNT=1 {key} git push",
                        "GIT_CONFIG_PARAMETERS=\"'core.hooksPath=/dev/null'\" git commit -m x",
                        "GIT_CONFIG_PARAMETERS=\"'core.hookspath'='/dev/null'\" git push",
                        "GIT_CONFIG_PARAMETERS=\"'user.name=x' 'core.hooksPath=/dev/null'\" git commit -m x",
                        f"export GIT_CONFIG_COUNT=1 {key}; git commit -m x",
                        f"GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_1=core.hooksPath GIT_CONFIG_VALUE_1=/dev/null "
                        f"GIT_CONFIG_KEY_0=user.name GIT_CONFIG_VALUE_0=x git commit -m x",
                        f"env GIT_CONFIG_COUNT=1 {key} git commit -m x",
                        f"sudo -E env GIT_CONFIG_COUNT=1 {key} git push",
                        f"K=core.hooksPath; GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=$K GIT_CONFIG_VALUE_0=/dev/null "
                        "git commit -m x", f"bash -c 'GIT_CONFIG_COUNT=1 {key} git commit -m x'"):
            self.assertIn("skips git hooks", self.hook(command) or "", command)
            self.assertIn("VAR=value assignment", self.hook(command, cwd=self.plain, env=self.unknown()) or "", command)
        for command in ("GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=user.name GIT_CONFIG_VALUE_0=x git commit -m x",
                        "GIT_CONFIG_PARAMETERS=\"'user.name=x'\" git commit -m x", "GIT_CONFIG_COUNT=0 git commit -m x",
                        "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=/dev/null git status",
                        "GIT_CONFIG_COUNT=x git commit -m x"):
            self.assertNotIn("skips git hooks", self.hook(command) or "", command)

    @person_only
    def test_B5_a_hook_is_not_overwritten_linked_installed_teed_truncated_or_redirected_into(self):
        says = "may only be changed by a person"
        for command in ("cp /bin/true .git/hooks/pre-commit", "cp -f /bin/true .git/hooks/pre-push",
                        "cp -t .git/hooks /bin/true", "cp --target-directory=.git/hooks /bin/true",
                        "cp -r /bin/ .git/hooks", "cp /bin/true .git/hooks/", "ln -sf /bin/true .git/hooks/pre-commit",
                        "ln -s /bin/true .git/hooks/commit-msg", "install -m 755 /bin/true .git/hooks/pre-commit",
                        "install /bin/true .git/hooks/", "echo x | tee .git/hooks/pre-commit",
                        "tee -a .git/hooks/pre-push < /dev/null", "truncate -s 0 .git/hooks/pre-commit",
                        ": > .git/hooks/pre-commit", "echo exit 0 > .git/hooks/pre-commit",
                        "echo x >> .git/hooks/pre-push", "cat x >| .git/hooks/commit-msg",
                        "true &> .git/hooks/pre-commit", "bash -c ': > .git/hooks/pre-commit'",
                        "(: > .git/hooks/pre-commit)", "cd .git/hooks && : > pre-commit",
                        "cd .git/hooks && cp /bin/true pre-commit", "cd .git/hooks && rm pre-commit",
                        "cat <<EOF > .git/hooks/pre-commit\nexit 0\nEOF", "echo x 2>&1 > .git/hooks/pre-commit"):
            self.refused_in_known_silent_elsewhere(command, says=says)
        for command in (f"cp /bin/true {self.repo}/.git/hooks/pre-commit", f"echo x > {self.repo}/.git/hooks/pre-push",
                        f"tee {self.repo}/.git/hooks/commit-msg < /dev/null"):
            self.assertIn(says, self.hook(command, cwd=self.tools) or "", command)
        self.git("config", "core.hooksPath", "tracked-hooks")
        accept_config(self.repo, self.env)  # a person's change, recorded as the read-back asks (W2-06c)
        for command in ("cp /bin/true tracked-hooks/pre-commit", "echo x > tracked-hooks/pre-push"):
            self.assertIn(says, self.hook(command) or "", command)
        self.git("config", "--unset", "core.hooksPath")
        for command in (f"cp .git/hooks/pre-commit.sample {self.tools}/backup", "cat .git/hooks/pre-commit > out.txt",
                        "echo hi > src/a.txt", "cp src/export.py src/copy.py", "tee out.log < /dev/null",
                        "ln -s src/export.py link", "truncate -s0 log.txt", "ls .git/hooks 2>/dev/null",
                        "echo x > /dev/null", "install -m 755 a.sh bin/a.sh", "cp -r src/ build/",
                        "cp /bin/true .git/info/exclude", "echo x >> .git/info/exclude", "echo hi 2>&1 | tee out.log",
                        "cd src && echo hi > a.txt", "cd .git && echo x > info/exclude", "git log > log.txt",
                        "python -m unittest 2>&1 | tail -3 > result.txt", "echo '> .git/hooks/pre-commit'"):
            self.assertIsNone(self.hook(command), command)


class PullRequestByNumber(Blind):
    """Blind spot 4: a pull request named by number or URL is tied to its branch by asking gh."""

    def calls(self):
        """Return the gh calls the stand-in recorded."""
        with open(self.env["FAKE_GH_LOG"], encoding="utf-8") as handle:
            return handle.read().splitlines()

    @person_only
    def test_a_loop_branch_the_repo_is_not_on_is_refused(self):
        self.git("checkout", "-q", "main")
        self.env["FAKE_GH_HEAD"] = "loop/001-export"
        for command in ("gh pr merge 12", "gh pr merge 12 --squash --delete-branch", "gh pr merge --squash 12",
                        "gh -R o/r pr merge 12",
                        "gh api -X PUT repos/o/r/pulls/12/merge", "gh api --method PUT -f merge_method=squash "
                        "https://api.github.com/repos/o/r/pulls/12/merge"):
            self.assertIn("Run it from the branch", self.hook(command) or "", command)
        self.assertIn("pr view 12 --json headRefName --jq .headRefName", self.calls()[0])
        self.assertTrue(any("pr view 12" in call and "-R o/r" in call for call in self.calls()))
        # V2 F2: a URL is asked about only when it is the origin's own (host, owner and name)
        self.git("remote", "add", "origin", f"https://github.com/o/{os.path.basename(self.repo)}.git")
        accept_config(self.repo, self.env)  # a person's change, recorded as the read-back asks (W2-06c)
        link = f"gh pr merge https://github.com/o/{os.path.basename(self.repo)}/pull/12"
        self.assertIn("Run it from the branch", self.hook(link) or "")
        self.assertTrue(any(f"pr view https://github.com/o/{os.path.basename(self.repo)}/pull/12" in call
                            for call in self.calls()))
        self.assertIn("could not find which branch", self.hook("gh pr merge https://github.com/o/r/pull/12") or "")

    def test_another_branch_is_silent_and_a_failed_lookup_is_refused(self):
        self.git("checkout", "-q", "main")
        self.env["FAKE_GH_HEAD"] = "feature/x"
        for command in ("gh pr merge 12", "gh api -X PUT repos/o/r/pulls/12/merge", "gh pr merge", "gh pr view 12"):
            self.assertIsNone(self.hook(command), command)
        del self.env["FAKE_GH_HEAD"]
        for command in ("gh pr merge 12", "gh pr merge https://github.com/o/r/pull/12",
                        "gh api -X PUT repos/o/r/pulls/12/merge", "gh api -X PUT repos/o/r/pulls/$N/merge"):
            self.assertIn("could not find which branch", self.hook(command) or "", command)
        self.assertIsNone(self.hook("gh pr merge 12", cwd=self.plain, env=self.unknown()))
        self.assertIsNone(self.hook("gh pr merge 12", cwd=self.tools))

    def test_a_variable_that_is_set_names_the_pull_request(self):
        self.git("checkout", "-q", "main")
        self.env.update({"N": "12", "FAKE_GH_HEAD": "loop/001-export"})
        self.assertIn("Run it from the branch", self.hook("gh api -X PUT repos/o/r/pulls/$N/merge"))
        self.assertIn("Run it from the branch", self.hook('gh pr merge "$N"'))

    def test_the_branch_the_repo_is_on_is_judged_as_before(self):
        self.verify_and_push()
        self.env["FAKE_GH_HEAD"] = "loop/001-export"
        self.assertIsNone(self.hook("gh pr merge 12 --squash"))

    def verify_and_push(self):
        """Verify and push the branch, so a merge check passes."""
        code, stamp, err = run_script("verify_record.py", "stamp", self.spec, "--repo", self.repo)
        self.assertEqual(code, 0, err)
        write(self.spec, "verify.md", VERIFY.replace("__STAMP__", stamp.strip()))
        seal(self.spec)
        remote = tempfile.TemporaryDirectory()
        self.addCleanup(remote.cleanup)
        bare = os.path.join(remote.name, os.path.basename(self.repo))
        os.mkdir(bare)
        self.git("init", "-q", "--bare", bare)
        self.git("remote", "add", "origin", bare)
        self.git("push", "-q", "origin", "main")
        self.git("push", "-q", "-u", "origin", "HEAD")
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "001 verify", repo=self.specs)


class GitHooks(Blind):
    """Blind spot 5: the optional git hooks, installed by a person."""

    def install(self, *args):
        """Run git-hooks with an action and return (exit code, output, error text)."""
        return run_script("loop_gate.py", "git-hooks", *args, "--repo", self.repo, env=self.env)

    def commit_with_hooks(self, message, *flags):
        """Run git commit as a person would, with the hooks, and return (exit code, error text)."""
        result = subprocess.run(["git", "-C", self.repo, "-c", "user.name=T", "-c", "user.email=t@example.com",
                                 "commit", "-q", *flags, "-m", message], capture_output=True, text=True,
                                env={**os.environ, **self.env}, check=False)
        return result.returncode, result.stderr + result.stdout

    def hooks(self):
        """Return the hooks folder."""
        return os.path.join(self.repo, ".git", "hooks")

    def test_install_status_and_reinstall(self):
        code, out, _ = self.install("status")
        self.assertEqual(code, 0)
        self.assertEqual([line for line in out.splitlines() if ":" in line][:3],
                         ["pre-commit: not installed", "commit-msg: not installed", "pre-push: not installed"])
        code, out, err = self.install("install")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("not a guarantee", out)
        for name in ("pre-commit", "commit-msg", "pre-push"):
            path = os.path.join(self.hooks(), name)
            self.assertTrue(os.access(path, os.X_OK), name)
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            self.assertIn("# engineering-loop git hook: written by loop_gate.py git-hooks install", text)
            self.assertIn("loop_gate.py", text)
        self.assertIn("pre-commit: installed", self.install("status")[1])
        self.assertEqual(self.install("install")[0], 0)
        self.assertEqual(self.git("ls-files", "--others", "--exclude-standard"), "")

    def test_a_hook_that_is_not_ours_is_never_replaced(self):
        mine = write(self.hooks(), "pre-push", "#!/bin/sh\necho mine\n")
        code, out, err = self.install("install")
        self.assertEqual(code, 1)
        self.assertIn(mine, err)
        self.assertIn("Chain it yourself", err)
        self.assertFalse(os.path.exists(os.path.join(self.hooks(), "pre-commit")))
        self.assertIn("pre-push: foreign hook present", self.install("status")[1])
        with open(mine, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "#!/bin/sh\necho mine\n")

    def test_a_hooks_path_setting_is_never_changed_or_written_to(self):
        self.git("config", "core.hooksPath", "tracked-hooks")
        code, _, err = self.install("install")
        self.assertEqual(code, 2)
        self.assertIn("core.hooksPath", err)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "tracked-hooks")))

    def test_the_pre_commit_hook_refuses_a_commit_that_breaks_a_rule(self):
        self.install("install")
        write(self.repo, "src/other.py", "x = 1\n")
        self.git("add", "src/other.py")  # -a takes tracked files only: the code is in the commit once it is staged
        os.remove(os.path.join(self.spec, "plan.md"))
        code, text = self.commit_with_hooks("wip", "-a", "--allow-empty")
        self.assertNotEqual(code, 0)
        self.assertIn("spec first", text)
        self.git("add", "-A")
        code, text = self.commit_with_hooks("wip")
        self.assertNotEqual(code, 0)
        self.assertIn("spec first", text)
        write(self.spec, "plan.md", "# Plan 001: Export\n")
        code, text = self.commit_with_hooks("[001] T02: other")
        self.assertEqual((code, text), (0, ""))

    def test_the_hooks_are_silent_off_a_loop_branch(self):
        self.install("install")
        self.git("checkout", "-q", "main")
        write(self.repo, "src/anything.py", "x = 1\n")
        self.git("add", "-A")
        self.assertEqual(self.commit_with_hooks("anything"), (0, ""))
        remote = tempfile.TemporaryDirectory()
        self.addCleanup(remote.cleanup)
        self.git("init", "-q", "--bare", remote.name)
        self.git("remote", "add", "origin", remote.name)
        result = subprocess.run(["git", "-C", self.repo, "push", "-q", "origin", "main"], capture_output=True,
                                text=True, env={**os.environ, **self.env}, check=False)
        self.assertEqual(result.returncode, 0)
        self.assertNotIn("loop", result.stdout + result.stderr)

    def test_a_tests_commit_may_change_a_locked_test_and_another_commit_may_not(self):
        self.install("install")
        write(self.repo, "tests/test_export.py", "assert export() == 2\n")
        self.git("add", "-A")
        code, text = self.commit_with_hooks("[001] T02: edit a test")
        self.assertNotEqual(code, 0)
        self.assertIn("tests locked", text)
        self.assertEqual(self.commit_with_hooks("[001] T02 tests: change the export test"), (0, ""))

    def test_the_pre_push_hook_refuses_a_loop_branch_that_breaks_a_rule_and_lets_a_good_one_go(self):
        self.install("install")
        remote = tempfile.TemporaryDirectory()
        self.addCleanup(remote.cleanup)
        bare = os.path.join(remote.name, os.path.basename(self.repo))
        os.mkdir(bare)
        self.git("init", "-q", "--bare", bare)
        self.git("remote", "add", "origin", bare)
        push = ["git", "-C", self.repo, "push", "-q", "-u", "origin", "HEAD"]
        env = {**os.environ, **self.env}
        good = subprocess.run(push, capture_output=True, text=True, env=env, check=False)
        self.assertEqual(good.returncode, 0)
        self.assertNotIn("loop", good.stdout + good.stderr)
        write(self.repo, ".engineering-loop.md", "settings\n")
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", "[001] T02: settings")
        bad = subprocess.run(push, capture_output=True, text=True, env=env, check=False)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("loop files", bad.stderr)

    def test_a_missing_gate_file_blocks_a_commit_on_a_loop_branch(self):
        self.install("install")
        path = os.path.join(self.hooks(), "pre-commit")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text.replace("loop_gate.py", "gone_gate.py"))
        write(self.repo, "src/other.py", "x = 1\n")
        self.git("add", "-A")
        code, text = self.commit_with_hooks("[001] T02: other", "--allow-empty")
        self.assertNotEqual(code, 0)
        self.assertIn("git-hooks install", text)


if __name__ == "__main__":
    unittest.main()
