"""Review 2, Grok 1 to 3 and Carbon 2: unread shell constructs are refused, and an item session guards every repo."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import test_command_census as census
import test_loop_gate_blind_spots as base
from helpers import MODELS, SCRIPTS, write
from test_gate_named_records import bashed

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402
import loop_paths  # noqa: E402
import project_run  # noqa: E402

UNREAD = "runs a command the gate does not see"
POSITIONAL = "is given arguments after its script"
FORCE = "an agent never forces a push"
HOOKS = "skips git hooks"
DEFAULT = "an item session does not"
SECRETS = "secret files"
ITEM = "ENGINEERING_LOOP_ITEM_SESSION"  # the driver's mark, spelled out so this file also runs against an older gate
PY = 'python -c "print(1)"'


class UnreadConstructs(base.Blind):
    """Grok 1 and Carbon 2: what bash runs that the gate does not read is refused in a known repo, silent elsewhere."""

    def grok_one(self):
        """Return every command of the Grok 1 verdict row, with the plugin's own script path filled in."""
        gate = os.path.join(SCRIPTS, "loop_gate.py")
        return [f"git merge-base $({PY})", f"git merge-base `{PY}`", f"git merge-base <({PY})",
                f"git merge-base >({PY})", f"git ls-remote origin loop/$({PY})", f"git merge origin/$({PY})",
                f"git merge --no-edit origin/$({PY})", f"git -C {self.repo} rev-parse <({PY})",
                f'python "{gate}" $({PY})', f"python -m unittest $({PY})"]

    def test_every_grok_one_command_is_refused_in_a_known_repo(self):
        for command in self.grok_one():
            self.assertIn(UNREAD, self.hook(command) or "", command)

    def test_every_grok_one_command_is_silent_where_the_loop_judges_nothing(self):
        for command in self.grok_one():
            if " -C " not in command:
                self.assertIsNone(self.hook(command, cwd=self.plain, env=self.unknown()), command)

    def test_a_substitution_in_double_quotes_or_an_unquoted_heredoc_runs_and_is_refused(self):
        for command in (f'git log --grep "$({PY})"', 'echo "`id`"', "cat <<EOF\n$(id)\nEOF",
                        "cat <<EOF\nfix `id`\nEOF", f"git status; echo x$({PY})", "echo $((1 + $(id -u)))",
                        "a=$(id) && git status", "git status && echo `id`", "echo $'a\\'' $(id)"):
            self.assertIn(UNREAD, self.hook(command) or "", command)

    def test_literal_text_is_not_refused(self):
        for command in ("git log --format='$(x) `y` <(z)'", "echo '>(x)'", "cat <<'EOF'\nfix `x` and $(y)\nEOF",
                        'cat <<"EOF"\n$(y)\nEOF', "cat <<\\EOF\n`y`\nEOF", "git status  # $(id) `id`",
                        "echo \\$(id) \\`id\\`", "echo $'$(id) `x`'", 'python -c "print(1 if 2<(3) else 0)"',
                        "git status", "git log -1 --format=%H", "echo ${HOME}", "echo $HOME",
                        "cat <<-'EOF'\n\t$(y)\n\tEOF\ngit status"):
            self.assertIsNone(self.hook(command), command)

    def test_a_substitution_that_only_reads_is_read_and_passes(self):
        for command in ('git commit --allow-empty -m "$(cat <<\'EOF\'\nit\'s a fix # (1) $(rm x)\nEOF\n)"',
                        'git push -u origin "$(git branch --show-current)"', "$(pwd)/node_modules/.bin/jest -x",
                        "make -j$(nproc) -n", 'cd "$(git rev-parse --show-toplevel)" && git status',
                        "echo $(git log -1 --format=%B | head -1)", "echo `pwd`", "echo $((1 + 2))",
                        'echo "$(git config --get user.name)"', "echo $(date +%F)"):
            self.assertIsNone(self.hook(command), command)

    def test_a_substitution_that_writes_or_nests_is_refused(self):
        for command in ("echo $(cat a; rm b)", "echo $(git config user.name x)", "echo $(git rev-parse $(id))",
                        "echo $(cat <<EOF\n$(id)\nEOF\n)", "echo $(git log --output=x)", "echo $(cat a > b)",
                        "echo $(git symbolic-ref HEAD refs/heads/main)", "echo $((x))", "echo $(date -s 1)",
                        "echo $(git -C . push)", "echo $(cat a &)", "echo $(git log -1 2>/dev/null)",
                        "echo $(cat a && cat b)", "echo $(git -c x=y log -1)", "echo $(git log --output=x -1)",
                        "echo $(git log --ext-diff -1)"):
            self.assertIn(UNREAD, self.hook(command) or "", command)

    def test_a_readers_output_lands_only_in_an_echo_or_printf_argument_or_a_message(self):
        for command in ('git push origin "$(cat b.txt)"', 'git -C "$(cat d)" push --force', 'eval "$(cat x)"',
                        'git log --format="$(cat f)"', "$(cat p) status", "echo x > $(cat f)",
                        'git checkout "$(git log -1 --format=%H)"', 'echo "a $(cat f)"', "cd x && echo $(pwd)"):
            self.assertIn(UNREAD, self.hook(command) or "", command)
        for command in ('echo "$(cat f)"', 'printf "%s" "$(git status)"', 'git commit -m "$(cat f)"',
                        'git tag -m "$(git log -1 --format=%s)" v1', 'git commit --message="$(cat f)"'):
            self.assertNotIn(UNREAD, self.hook(command) or "", command)

    def test_a_substitution_that_stands_for_its_words_is_judged_as_those_words(self):
        for command in ("unshare $(which git) status", 'eval "echo $(date)"', 'cd "$(echo $R)" && ls',
                        'git log --format="$(echo %h)" -1', "unshare $(command -v git) status", "echo x | wc -l"):
            self.assertIsNone(self.hook(command), command)
        self.assertIn(FORCE, self.hook("$(which git) push --force origin HEAD") or "")

    def test_the_edges_of_the_equivalence_rules_are_refused(self):
        for command in ('eval "$(date +%s; rm x)"', "eval \"$(date -f file)\"", 'cd "$(echo $(cat f))"',
                        "rm $(which git)", 'cd "$(echo -e x)"', 'eval "$(wc -l f)"', "cd $(which -a git)"):
            self.assertIn(UNREAD, self.hook(command) or "", command)

    def test_a_computed_value_is_judged_as_if_written_literally(self):
        self.git("branch", "-f", "main", "HEAD")
        self.assertIsNone(self.hook('git push -u origin "$(git branch --show-current)"'))
        self.git("checkout", "-q", "main")
        self.assertIn("default branch", self.hook('git push origin "$(git branch --show-current)"') or "")

    def test_every_carbon_two_command_is_refused_in_a_known_repo(self):
        status = os.path.join(self.project, "project", "status.json")
        for command in ("sh -c 'exec \"$@\"' _ git commit --no-verify -m x",
                        "sh -c 'exec \"$@\"' _ gh pr review 1 --approve", f"sh -c 'rm -f \"$1\"' _ {status}",
                        "bash -c 'exec \"$@\"' _ git push --force", "dash -c '$0 $1' git status",
                        "zsh -c 'exec \"$@\"' _ git commit -n -m x", "timeout 5 sh -c 'exec \"$@\"' _ git status",
                        "env sh -c 'exec \"$@\"' _ git status", "bash -ec 'exec \"$@\"' _ git status"):
            self.assertIn(POSITIONAL, self.hook(command) or "", command)
            self.assertIsNone(self.hook(command, cwd=self.plain, env=self.unknown()), command)

    def test_a_shell_script_with_no_arguments_after_it_is_still_read(self):
        for command in ("sh -c 'git status'", "bash -c \"echo hi\"", "bash -lc 'git log -1'", "sh -c 'ls' "):
            self.assertIsNone(self.hook(command), command)
        self.assertIn(HOOKS, self.hook("sh -c 'git commit --no-verify -m x'") or "")


class ItemSession(base.Blind):
    """Grok 2 and 3: in a session the driver marks, every repo counts as known for pushes, commits and switches."""

    def setUp(self):
        """Mark an item session; keep the person's own environment beside it, without the mark."""
        super().setUp()
        self.plain, self.specs = bashed(self.plain), bashed(self.specs)  # named in commands: spelled as bash reads them
        home = self.env["ENGINEERING_LOOP_HOME"]
        write(home, "repos.json", json.dumps({"projects": {loop_paths.project_key(self.repo): {"specs": self.specs}}}))
        self.person = {**self.env, "ENGINEERING_LOOP_SPECS": "", ITEM: ""}  # the repo is known by its saved link
        self.env = {**self.person, ITEM: "1"}

    def both(self, command, says, cwd=None):
        """The command is refused in an item session and silent in a person's own session."""
        self.assertIn(says, self.hook(command, cwd=cwd) or "", command)
        self.assertIsNone(self.hook(command, cwd=cwd, env=self.person), command)

    def test_a_force_mirror_or_delete_push_from_a_repo_the_loop_does_not_know_is_refused(self):
        for command in (f"git -C {self.plain} push --force origin main", f"git -C {self.plain} push origin :main",
                        f"git -C {self.plain} push --mirror", f"git -C {self.plain} push origin +HEAD:main",
                        f"git -C {self.specs} push --force", f"git -C {self.specs} push -d origin main"):
            self.both(command, FORCE)
        self.both("git push --force origin main", FORCE, cwd=self.plain)

    def test_a_configured_mirror_in_an_unknown_repo_is_refused(self):
        self.git("config", "remote.origin.mirror", "true", repo=self.plain)
        self.both(f"git -C {self.plain} push", FORCE)

    def test_no_verify_on_a_commit_or_push_in_any_repo_is_refused(self):
        for command in (f"git -C {self.plain} commit --no-verify -m x", f"git -C {self.plain} commit -nm x",
                        f"git -C {self.plain} push --no-verify origin HEAD"):
            self.both(command, HOOKS)
        self.both("git -c core.hooksPath=/x commit -m x", HOOKS, cwd=self.plain)

    def test_switching_or_checking_out_onto_the_default_branch_is_refused(self):
        self.git("branch", "-f", "master", "main")
        for command in ("git checkout main", "git switch main", "git checkout master", "git checkout --detach main",
                        "git switch --detach main", f"git -C {self.plain} checkout main",
                        "git checkout refs/heads/main"):
            self.both(command, DEFAULT)

    def test_on_the_default_branch_a_commit_is_refused_and_its_checks_run(self):
        self.git("checkout", "-q", "main")
        write(self.repo, ".env", "TOKEN=x\n")
        for command in ("git commit --no-verify -m onmain", "git commit -m x", "git add .env && git commit -m s"):
            self.assertIn(DEFAULT, self.hook(command) or "", command)
            self.assertIsNone(self.hook(command, env=self.person), command)
        self.assertIn(HOOKS, self.hook("git commit --no-verify -m onmain") or "")

    def test_a_secret_file_committed_in_an_unknown_repo_is_refused(self):
        self.git("commit", "-q", "--allow-empty", "-m", "start", repo=self.plain)
        self.git("checkout", "-q", "-b", "work", repo=self.plain)
        write(self.plain, ".env", "TOKEN=x\n")
        self.both(f"git -C {self.plain} add .env && git -C {self.plain} commit -m s", SECRETS)

    def test_ordinary_work_in_an_item_session_is_silent(self):
        self.git("commit", "-q", "--allow-empty", "-m", "start", repo=self.plain)
        self.git("checkout", "-q", "-b", "work", repo=self.plain)
        write(self.plain, "a.txt", "a\n")
        for command in ("git status", "git log -1", "git checkout -b loop/002-next", "git switch loop/001-export",
                        "git checkout -- README.md", "git checkout -b loop/002-next main", "git switch -c x main",
                        f"git -C {self.plain} status", f"git -C {self.plain} add a.txt",
                        f"git -C {self.plain} commit -m add", f"git -C {self.plain} push origin work",
                        f"git -C {self.plain} checkout -b other", "git fetch origin", "git rev-parse HEAD"):
            self.assertIsNone(self.hook(command), command)


def measured():
    """Return (skill commands, skill spans, case and template prefixes): what review 2's design measurement read.

    Every code span and fenced line of every skill file (the list of refused shapes aside), filled in as the census
    fills them; the commands among them; and the allowed prefixes of the built-in case's and the template's preflight.
    """
    shape, spans, commands = census.SHAPES["posix"], [], []
    for relative in census.skill_files():
        if relative != census.REFUSED_LIST:
            with open(os.path.join(census.SKILLS, relative), encoding="utf-8") as handle:
                found = [census.fill(span, shape, relative.split("/")[0]) for span in
                         census.spans_and_lines(handle.read())]
            spans += found
            commands += [span for span in found if census.is_command(span)]
    prefixes = []
    for path in (census.CASE, os.path.join(census.SKILLS, "rules", "templates", "project-preflight.md")):
        with open(path, encoding="utf-8") as handle:
            prefixes += project_run.allowed_commands(handle.read())
    return commands, spans, prefixes


def unread(command):
    """Say whether the gate refuses a command unread: a construct it does not see, or a shell -c with arguments."""
    import gate_unread  # here, so the rest of this file also runs against a gate that has no such module
    try:
        markers = [tokens for tokens, _, _ in loop_gate.programs(command, tempfile.gettempdir())]
    except ValueError:
        markers = []
    return bool(gate_unread.constructs(command)) or any(tokens[0] == loop_gate.POSITIONAL for tokens in markers)


class DesignMeasurement(unittest.TestCase):
    """The control does not fire on correct work: no skill command, skill span or allowed prefix is refused unread."""

    def test_no_skill_command_span_or_prefix_is_refused_unread(self):
        commands, spans, prefixes = measured()
        self.assertGreater(len(commands), 100)
        self.assertEqual(len(prefixes), 17)
        for group in (commands, spans, prefixes):
            self.assertEqual([text for text in group if unread(text)], [])


class DriverMark(unittest.TestCase):
    """The driver marks the item session in its launch environment, never in a file the session can write."""

    def test_the_driver_starts_an_item_session_with_the_mark(self):
        ctx = {"agent": "claude", "commands": ["python -m unittest"], "agent_command": None, "specs": "/x",
               "production": tempfile.gettempdir(), "cfg": {"session_limits": {"turns": None, "usd": None}},
               "sessions_dir": tempfile.mkdtemp()}
        self.addCleanup(shutil.rmtree, ctx["sessions_dir"], True)
        with mock.patch.object(project_run, "budget_stop"), mock.patch.object(project_run, "check_plugin"), \
                mock.patch.object(project_run, "session_argv", return_value=["x"]), \
                mock.patch.object(project_run.subprocess, "Popen", side_effect=OSError(2, "no")) as popen:
            with self.assertRaises(project_run.Refused):
                project_run.run_session(ctx, {"totals": {"sessions": 0}, "models": MODELS}, "p")
        self.assertEqual(popen.call_args[1]["env"].get(ITEM), "1")
        for name in os.listdir(ctx["sessions_dir"]):  # the session's files hold no mark it could clear
            with open(os.path.join(ctx["sessions_dir"], name), encoding="utf-8") as handle:
                self.assertNotIn(ITEM, handle.read(), name)


if __name__ == "__main__":
    unittest.main()
