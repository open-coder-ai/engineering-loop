"""GATE-FIX-2, G1 and G4 of the REVIEW-C records: each command is the record's own.

A quoted `<<EOF` or a delimiter with a `.` or `-` hid the next line (G1-1), a push from a worktree the same command
makes passed (G1-2), a backslash-quoted heredoc was judged as commands (G1-3), `$((n+1))` was called a command
substitution (G1-4), `at` and `batch` passed (G1-5), a backslash-newline in a quoted heredoc hid the next line (G4-1),
and `--approve=1` passed outside a loop folder (G4-3). The correct form of each still passes.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, bashed, run_script
from test_gate_bootstrap import Case
from test_gate_gh_writes import Hooked
from test_gate_layout2 import Layout2Base

sys.path.insert(0, SCRIPTS)
import check_backlog_command  # noqa: E402
import loop_gate  # noqa: E402

PUSH = "git push origin main"
HOOKS = os.path.join(os.path.dirname(SCRIPTS), "hooks")


class HeredocReading(Case):
    """A repo on main whose split is approved: a bare push is refused, so a push the gate misses shows as None."""

    def setUp(self):
        super().setUp()
        self.draft()
        self.approve()

    def test_the_bare_push_is_refused(self):
        self.refused(PUSH)

    def test_a_quoted_heredoc_marker_in_an_echo_is_text_and_the_next_line_is_read(self):
        self.refused(f'echo "<<EOF"\n{PUSH}\nEOF')
        self.refused(f"echo '<<EOF'\n{PUSH}\nEOF")
        self.assertIsNone(self.hook('echo "<<EOF"\necho done\nEOF'))

    def test_a_delimiter_with_a_dot_or_a_dash_is_the_whole_word(self):
        self.refused(f"cat <<EOF.X > n.txt\nhi\nEOF.X\n{PUSH}\nEOF")
        self.refused(f"cat <<END-X > n.txt\nhi\nEND-X\n{PUSH}\nEND")
        self.assertIsNone(self.hook(f"cat <<EOF.X > n.txt\nuse {PUSH} here\nEOF.X"))
        self.assertIsNone(self.hook(f"cat <<END-X > n.txt\nuse {PUSH} here\nEND-X"))

    def test_the_everyday_heredoc_forms_still_hide_their_body(self):
        for opener in ("<<EOF", "<<'EOF'", '<<"EOF"', "<<-EOF", "<< EOF", "<<\\EOF", "<<E\\OF", "<<'E'OF"):
            self.assertIsNone(self.hook(f"cat {opener} > n.txt\nuse {PUSH} here\nEOF"), opener)
            self.refused(f"cat {opener} > n.txt\nhi\nEOF\n{PUSH}")

    def test_a_backslash_quoted_delimiter_is_a_quoted_one_so_its_body_is_data(self):
        self.assertIsNone(self.hook(f"cat <<\\EOF > n.txt\nuse {PUSH} here\nEOF"))
        self.assertIsNone(self.hook(f"cat <<\\EOF > n.txt\nrun $(git push origin main)\nEOF"))
        self.refused(f"cat <<\\EOF > n.txt\nhi\nEOF\n{PUSH}")

    def test_a_backslash_newline_in_a_quoted_heredoc_body_is_kept_so_the_next_line_is_read(self):
        for opener in ("<<'EOF'", '<<"EOF"', "<<\\EOF"):
            self.refused(f"cat {opener} > x.txt\na\\\nEOF\n{PUSH}")
            self.refused(f"cat {opener} > x.txt\na\\\nEOF\ngh pr merge 5")
        self.assertIsNone(self.hook("cat <<'EOF' > x.txt\na\\\nb\nEOF\necho done"))

    def test_an_unquoted_heredoc_joins_its_continuation_so_the_push_stays_inside_the_body(self):
        self.assertIsNone(self.hook(f"cat <<EOF > x.txt\na\\\nEOF\n{PUSH}\nEOF"))


class Arithmetic(Case):
    """G1-4: `$((...))` is arithmetic, which is not a command substitution."""

    def test_a_counter_in_a_loop_passes(self):
        self.assertIsNone(self.hook("n=0; while [ $n -lt 3 ]; do n=$((n+1)); done"))
        self.assertIsNone(self.hook("echo $((1<<3))"))

    def test_a_substitution_inside_the_arithmetic_is_still_refused(self):
        self.assertIn("refused", self.refused("echo $(( $(git push origin main) + 1 ))"))
        self.refused("echo $((`git push origin main`))")


class Worktrees(Case):
    """G1-2: a push from a worktree the same command adds lands on main."""

    def setUp(self):
        super().setUp()
        self.draft()
        self.approve()
        self.git("checkout", "-q", "-b", "loop/001-x")

    def test_a_push_after_a_worktree_add_in_the_same_command_is_refused(self):
        tree = self.repo + "-w"
        self.refused(f"git worktree add -q {tree} main && cd {tree} && {PUSH}")
        self.refused(f"git worktree add -q {tree} main && git -C {tree} push origin main")

    def test_a_worktree_add_alone_and_an_ordinary_push_of_the_loop_branch_pass(self):
        tree = self.repo + "-w"
        self.assertIsNone(self.hook(f"git worktree add -q {tree} main && cd {tree} && git status"))
        self.assertIsNone(self.hook(f"git worktree add -q {tree} main && cd {tree} && echo ok"))


class Launchers(Case):
    """G1-5 and C-3: programs that run a command, or a script from stdin later, are read like the wrappers beside them."""

    def setUp(self):
        super().setUp()
        self.draft()
        self.approve()

    def test_launchers_the_gate_missed_run_the_push_they_wrap(self):
        for command in (f"direnv exec . {PUSH}", f"nix-shell --run '{PUSH}'", f"npx -c '{PUSH}'",
                        f"nix-shell --command '{PUSH}'", f"npm exec -c '{PUSH}'", f"npx --call '{PUSH}'",
                        f"npm exec --call='{PUSH}'", f"direnv exec {bashed(tempfile.gettempdir())} {PUSH}", f"nix-shell -p git --run '{PUSH}'",
                        f"nix-shell --run \"{PUSH}\" shell.nix"):
            self.refused(command)

    def test_the_launchers_the_gate_already_read_are_still_refused(self):
        for command in (f"uv run {PUSH}", f"poetry run {PUSH}", f"npm exec -- {PUSH}", f"mise exec -- {PUSH}"):
            self.refused(command)

    def test_the_everyday_forms_of_these_launchers_pass(self):
        for command in ("direnv exec . pytest -q", "nix-shell --run 'pytest -q'", "npx -c 'eslint .'",
                        "npx prettier --check .", "npm exec -c 'tsc --noEmit'", "direnv allow", "nix-shell -p git"):
            self.assertIsNone(self.hook(command), command)

    def test_at_and_batch_run_their_text_later_outside_the_hook_so_they_are_refused(self):
        for command in (f"at now <<< '{PUSH}'", f"batch <<< '{PUSH}'", f"echo '{PUSH}' | at now",
                        f"at now <<EOF\n{PUSH}\nEOF", "at -f job.sh now"):
            self.refused(command)

    def test_a_word_that_only_looks_like_at_passes(self):
        for command in ("echo at now", "grep -n at README.md", "ls batch", "git log --format=%at -1"):
            self.assertIsNone(self.hook(command), command)


class AnotherAgentsFolder(Case):
    """G4-2: Gemini's `dir_path` and OpenCode's `workdir` name the folder a shell call runs in."""

    def setUp(self):
        super().setUp()
        self.draft()
        self.approve()
        plain = tempfile.TemporaryDirectory()
        self.addCleanup(plain.cleanup)
        self.plain = os.path.realpath(plain.name)

    def ask(self, agent, payload):
        """Return the hook's parsed answer for another agent's call, or None when it is silent."""
        code, out, err = run_script("loop_gate.py", "hook", "--agent", agent, env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        found = json.loads(out) if out.strip() else {}
        found = found.get("hookSpecificOutput", found)
        return found.get("permissionDecision") or found.get("decision")

    def gemini(self, command, cwd, **given):
        return self.ask("gemini", {"tool_name": "run_shell_command", "tool_input": {"command": command, **given},
                                   "cwd": cwd, "session_id": "s1"})

    def opencode(self, command, cwd, **given):
        return self.ask("opencode", {"tool": "bash", "args": {"command": command, **given}, "cwd": cwd})

    def test_a_push_in_the_folder_the_call_names_is_judged_there(self):
        self.assertEqual(self.gemini(PUSH, self.repo), "deny")
        self.assertEqual(self.gemini(PUSH, self.plain, dir_path=self.repo), "deny")
        self.assertEqual(self.opencode(PUSH, self.plain, workdir=self.repo), "deny")

    def test_a_relative_folder_is_read_against_the_session_folder(self):
        parent, name = os.path.split(self.repo)
        self.assertEqual(self.gemini(PUSH, parent, dir_path=name), "deny")
        self.assertEqual(self.opencode(PUSH, parent, workdir=name), "deny")

    def test_a_correct_command_in_the_repo_is_not_judged_by_the_session_folder(self):
        self.assertIsNone(self.gemini("git status", self.plain, dir_path=self.repo))
        self.assertIsNone(self.opencode("git status", self.plain, workdir=self.repo))
        self.assertIsNone(self.gemini(PUSH, self.repo, dir_path=self.plain))  # run in a plain folder, no repo there

    def test_a_folder_that_is_not_text_is_refused(self):
        for given in ({"dir_path": ["x"]}, {"dir_path": 5}):
            self.assertEqual(self.gemini("git status", self.plain, **given), "deny", given)
        self.assertEqual(self.opencode("git status", self.plain, workdir={"a": 1}), "deny")


class ApprovalSpellings(Hooked):
    """G4-3: gh reads a boolean flag's value as Go's ParseBool does."""

    def test_every_true_spelling_is_an_approval_in_a_plain_folder(self):
        for value in ("1", "t", "T", "TRUE", "true", "True", "yes", "x"):
            found = self.shell(f"gh pr review 5 --approve={value}", cwd=self.plain)
            self.assertIn("no agent approves a pull request", found, value)

    def test_a_false_spelling_is_no_approval_and_the_other_reviews_pass(self):
        for command in ("gh pr review 5 --approve=false", "gh pr review 5 --approve=0", "gh pr review 5 --approve=F",
                        "gh pr review 5 --approve=False", "gh pr review 5 --comment -b ok",
                        "gh pr review 5 --request-changes -b no"):
            self.assertNotIn("no agent approves", self.shell(command, cwd=self.plain), command)


class OpenCodePlugin(unittest.TestCase):
    """G4-4, the plugin's half: an `ask` answer is a refusal with the prompt's text, not "the gate could not run"."""

    def test_an_ask_answer_is_thrown_with_its_own_text(self):
        with open(os.path.join(HOOKS, "opencode-gate.js"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn('answer.permissionDecision === "ask"', text)
        self.assertIn("String(answer.permissionDecisionReason)", text)
        self.assertIn("COULD_NOT_RUN", text)  # an answer that is neither still means the gate gave no usable answer


class AttributesFile(Case):
    """G2-2: core.attributesFile can bind files to a filter or diff driver, so it is refused in every scope."""

    def setUp(self):
        super().setUp()
        self.draft()
        self.approve()
        self.git("checkout", "-q", "-b", "loop/001-x")

    def test_every_spelling_of_the_write_is_refused(self):
        for command in ("git config core.attributesFile ./a", "git config --local core.attributesFile ./a",
                        "git config --worktree core.attributesFile ./a", "git config --system core.attributesFile ./a",
                        "git config --global core.attributesFile ./a", "git config -f .git/config core.attributesFile a",
                        "git config set core.attributesFile ./a", "git config --add core.attributesfile ./a",
                        "git config --replace-all core.AttributesFile ./a"):
            self.refused(command)

    def test_a_read_a_removal_and_the_neighbouring_settings_pass(self):
        for command in ("git config --get core.attributesFile", "git config --unset core.attributesFile",
                        "git config core.autocrlf false", "git config user.name Someone", "git config core.ignorecase true",
                        "git config --global user.email a@example.com"):
            self.assertIsNone(self.hook(command), command)


class Alternates(Case):
    """C-S S-R1: gate-layers.md says a shell write of .git/objects/info/alternates is refused; it was not."""

    def setUp(self):
        super().setUp()
        self.draft()
        self.approve()

    def test_a_shell_write_is_refused_on_a_loop_branch_and_a_feature_branch(self):
        for branch in ("loop/001-export", "feature-x"):
            self.git("checkout", "-q", "-B", branch)
            for command in ("echo /x > .git/objects/info/alternates", "echo /x >> .git/objects/info/alternates",
                            "printf /x | tee .git/objects/info/alternates", "cp /tmp/a .git/objects/info/alternates",
                            "echo /x > ./.git/objects/../objects/info/alternates",
                            f"echo /x > {self.repo}/.git/objects/info/alternates"):
                self.refused(command)

    def test_a_read_a_removal_and_a_file_of_that_name_elsewhere_pass(self):
        self.git("checkout", "-q", "-B", "loop/001-export")
        for command in ("cat .git/objects/info/alternates", "echo x > alternates", "echo x > docs/objects/info/alternates",
                        "rm -f .git/objects/info/alternates", "echo x > notes.txt"):
            self.assertIsNone(self.hook(command), command)


class SpecsPull(Layout2Base):
    """C-S S-R2: the rules tell a feature session whose specs push was refused to `pull --no-rebase`."""

    def git_in_specs(self, command):
        """Return the findings for a git command on the specs repo, run from the feature session's checkout."""
        return self.refusals(f"git -C {self.specs} {command}", self.mine, self.mine)

    def test_the_merge_the_rules_name_passes(self):
        for command in ("pull --no-rebase", "pull --no-rebase origin", "pull --no-rebase origin main",
                        "pull --no-rebase --no-edit origin main", "pull -q --no-rebase"):
            self.assertEqual(self.git_in_specs(command), [], command)

    def test_a_pull_that_rebases_or_names_anything_else_is_refused(self):
        for command in ("pull", "pull --rebase", "pull --rebase origin main", "pull --ff-only", "pull origin main",
                        "pull --no-rebase --autostash", "pull --no-rebase -s ours", "pull --no-rebase origin x:y",
                        "pull --no-rebase origin +main", "pull --no-rebase origin main extra", "pull --no-rebase -X theirs",
                        "pull --no-rebase --rebase", "merge origin/main", "rebase origin/main"):
            self.assertTrue(self.git_in_specs(command), command)


class StuckRepoRevParse(RepoCase):
    """C-S S-R3: guardrails.md has a sub-agent read git's stderr of `git -C <path> rev-parse --git-dir` in a repo git
    cannot read, and the gate refused it with every other git command there."""

    def setUp(self):
        """A loop repo whose config git cannot parse, with a folder two levels down."""
        super().setUp()
        self.git("checkout", "-q", "-b", "loop/001-export")
        specs, _ = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {"ENGINEERING_LOOP_SPECS": specs, "ENGINEERING_LOOP_HOME": home.name}
        self.deep = os.path.join(self.repo, "src", "pkg")
        os.makedirs(self.deep)

    def ask(self, command, cwd):
        """Return the hook's refusal text for a Bash command, or None when it is silent."""
        loop_gate.known.cache_clear()
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": cwd,
                   "tool_input": {"command": command}}
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.env), mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), \
                contextlib.redirect_stdout(out):
            self.assertEqual(loop_gate.main(["hook"]), 0)
        return json.loads(out.getvalue())["permissionDecisionReason"] if out.getvalue().strip() else None

    def corrupt(self):
        """Append a line git cannot parse to the repo's config."""
        with open(os.path.join(self.repo, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write("[broken\n")

    def test_the_one_read_the_rules_name_passes_from_the_repo_a_scratch_folder_and_below(self):
        self.corrupt()
        with tempfile.TemporaryDirectory() as scratch:
            for cwd in (self.repo, self.deep, scratch):
                self.assertIsNone(self.ask(f"git -C {self.repo} rev-parse --git-dir", cwd), cwd)
            self.assertIsNone(self.ask("git rev-parse --git-dir", self.repo))

    def test_every_other_git_command_there_is_still_refused(self):
        self.corrupt()
        for command in ("git status", "git rev-parse HEAD", "git rev-parse --git-dir --show-toplevel",
                        "git rev-parse --git-dir HEAD", "git -c core.pager=x rev-parse --git-dir",
                        f"git --git-dir={self.repo}/.git rev-parse --git-dir", "git rev-parse --git-dir && git status",
                        "git rev-parse --git-dir; git push origin main", "git commit -am x", "gh pr list"):
            reason = self.ask(command, self.repo)
            self.assertIsNotNone(reason, command)


class SpecsRepoCreate(Case):
    """INTAKE-FIX found it: `gh repo create ... --source . --push` in a specs repo adds the remote that
    `git remote add` is refused for, and pushes."""

    def hook_in(self, command, cwd):
        """Return the hook's parsed answer for a Bash command run in a folder, or None when it is silent."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                   "cwd": cwd, "permission_mode": "default", "session_id": "s1", "tool_use_id": "t1"}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out) if out.strip() else None

    def test_git_remote_add_is_refused_in_a_specs_repo(self):
        self.assertEqual(self.hook_in("git remote add origin https://example.invalid/x.git", self.specs)[
            "permissionDecision"], "deny")

    def test_a_repo_create_that_adds_the_remote_or_pushes_the_specs_repo_is_refused(self):
        for command in ("gh repo create demo --private --source . --push", "gh repo create demo --private --source=. --push",
                        "gh repo create demo --private -s . --push", "gh repo create demo --source . --remote origin",
                        f"gh repo create demo --private --source {self.specs} --push", "gh repo create demo --push -s.",
                        "gh repo create demo --public --source ./ --remote upstream"):
            answer = self.hook_in(command, self.specs)
            self.assertEqual((answer or {}).get("permissionDecision"), "deny", command)
            self.assertIn("specs", answer["permissionDecisionReason"], command)
        self.assertEqual(self.hook_in(f"gh repo create demo --private --source {self.specs} --push", self.repo)[
            "permissionDecision"], "deny")

    def test_a_repo_create_that_leaves_the_specs_repo_alone_passes(self):
        for command in ("gh repo create demo --private", "gh repo view", "gh repo list", "gh repo create demo --clone"):
            self.assertIsNone(self.hook_in(command, self.specs), command)
        self.assertIsNone(self.hook_in(f"gh repo create demo --private --source {self.plain_folder()} --push", self.specs))

    def plain_folder(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, folder)
        return os.path.realpath(folder)

    def test_a_source_folder_other_than_the_cwd_is_the_one_judged(self):
        elsewhere = self.plain_folder()
        self.assertEqual(self.hook_in(f"gh repo create demo --source {self.specs} --push", elsewhere)[
            "permissionDecision"], "deny")
        self.assertIsNone(self.hook_in(f"gh repo create demo --source {elsewhere} --push", self.specs))


class BroadLauncherPrefixes(unittest.TestCase):
    """C-C C-4: a launcher that runs any command is no more a plain prefix than env or xargs are."""

    def findings(self, entry):
        return check_backlog_command.command_findings(f"- Commands allowed without a prompt: `{entry}`\n")

    def test_launchers_that_run_any_command_are_named_as_too_broad(self):
        for entry in ("npx", "uvx", "bunx", "uv run", "poetry run", "pipenv run", "pdm run", "hatch run", "conda run",
                      "pixi run", "npm exec", "pnpm dlx", "yarn dlx", "pipx run", "mise exec", "direnv exec",
                      "nix-shell", "docker run", "strace", "flock", "chrt", "taskset", "unbuffer", "firejail",
                      "systemd-run", "ssh"):
            found = self.findings(entry)
            self.assertEqual(len(found), 1, entry)
            self.assertIn("too broad", found[0], entry)

    def test_a_launcher_with_the_program_named_and_the_everyday_prefixes_pass(self):
        for entry in ("uv run pytest", "poetry run pytest", "npm run test", "npm test", "docker compose config",
                      "docker build", "git status", "python3 -m unittest", "pytest", "uv sync", "poetry install"):
            self.assertEqual(self.findings(entry), [], entry)


class CommitMessageHeredoc(Case):
    """G4-1 in its commonest spelling: the commit message is a quoted heredoc inside $(...) inside double quotes."""

    def setUp(self):
        super().setUp()
        self.draft()
        self.approve()

    def test_a_trailing_backslash_in_the_message_does_not_hide_the_next_line(self):
        message = "git commit -q --allow-empty -m \"$(cat <<'EOF'\nfix: a path C:\\\nEOF\n)\""
        self.assertIsNone(self.hook(message))
        self.refused(f"{message}\n{PUSH}")
        self.refused(f"{message} && {PUSH}")
        self.refused(f"{message}\ngh pr merge 5")

    def test_the_everyday_commit_message_form_passes(self):
        message = "git commit -q --allow-empty -m \"$(cat <<'EOF'\nfix: use git push origin main in the note\nEOF\n)\""
        self.assertIsNone(self.hook(message))
