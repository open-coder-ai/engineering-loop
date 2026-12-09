"""W2-06c: at the end of a stage the gate reads the protected git settings back from the repo's config files.

The text judge cannot resolve every command (a script fed to a shell, an alias, a coprocess, run-time assembly). Such a
command can still set core.bare, core.hooksPath or core.fsmonitor. The stage-end check (`loop_gate.py check`) reads
the keys from the repo's own files, compares them with what it read when it first saw the repo, and refuses a
difference by name. Each form below is a command the hook allows (asserted first), run for real, then checked.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase

sys.path.insert(0, SCRIPTS)
import gate_confread  # noqa: E402
import loop_gate  # noqa: E402

KEYS = (("core.bare", "true"), ("core.hooksPath", "/nonexistent-hooks"), ("core.fsmonitor", "./not-a-monitor"))
# The forms of review-273r13 and the documented limits of W2-06: {c} is the whole `git config` command, {r} the repo.
FORMS = {
    "bash < file": "echo '{c}' > f.txt; bash < f.txt",
    "process substitution": "bash <(echo '{c}')",
    "temp file run with bash": "echo '{c}' > t.sh; bash t.sh",
    "temp file sourced": "echo '{c}' > t.sh; . ./t.sh",
    "here-string on fd 3": "exec 3<<< '{c}'; bash <&3",
    "alias then call": "shopt -s expand_aliases\nalias g='{c}'\ng",
    "coproc bash fed a line": "coproc bash; echo '{c}' >&${{COPROC[1]}}; exec {{COPROC[1]}}>&-; wait",
    "array": "a=({c}); \"${{a[@]}}\"",
    "IFS split": "IFS=:; c=$(echo '{c}' | tr ' ' ':'); $c",
}
ORDINARY = (
    ("user.name", "X"), ("user.email", "x@y.z"), ("branch.main.remote", "origin"), ("branch.main.merge", "refs/heads/main"),
    ("remote.origin.url", "https://example.com/a.git"), ("remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*"),
    ("core.autocrlf", "input"), ("core.filemode", "false"), ("core.ignorecase", "false"), ("pull.rebase", "true"),
    ("fetch.prune", "true"), ("gc.auto", "0"), ("commit.gpgsign", "false"), ("alias.st", "status"),
    ("color.ui", "auto"), ("diff.tool", "vimdiff"), ("merge.ff", "false"), ("rebase.autoStash", "true"),
    ("push.autoSetupRemote", "true"), ("push.followTags", "true"), ("http.sslVerify", "true"), ("init.defaultBranch", "main"),
    ("core.editor", "vim"), ("submodule.s.url", "https://example.com/s.git"), ("lfs.url", "https://example.com/lfs"),
)


class ReadBack(RepoCase):
    """A loop repo on a loop branch, its specs repo and its own loop home."""

    def setUp(self):
        """Make the repo, the specs repo and the loop's home."""
        super().setUp()
        self.git("checkout", "-q", "-b", "loop/001-export")
        with open(os.path.join(self.repo, ".git", "info", "exclude"), "a", encoding="utf-8") as handle:
            handle.write("f.txt\nt.sh\n")  # what the forms write in the folder they run in
        specs, _ = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = home.name
        self.env = {"ENGINEERING_LOOP_SPECS": specs, "ENGINEERING_LOOP_HOME": home.name}
        self.away = os.path.realpath(tempfile.mkdtemp(prefix="confread-away-"))
        self.addCleanup(os.rmdir, self.away)

    def hook(self, command, cwd):
        """Return the hook's refusal text for a Bash command, or None when it is silent."""
        loop_gate.known.cache_clear()
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": cwd, "permission_mode": "default",
                   "session_id": "s1", "tool_use_id": "t1",                   "tool_input": {"command": command}}
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.env), mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), \
                contextlib.redirect_stdout(out):
            self.assertEqual(loop_gate.main(["hook"]), 0)
        return out.getvalue().strip() or None

    def stage_end(self, event="commit", extra_env=None):
        """Run the stage-end check; return (exit code, output)."""
        loop_gate.known.cache_clear()
        out = io.StringIO()
        with mock.patch.dict(os.environ, {**self.env, **(extra_env or {})}), contextlib.redirect_stdout(out):
            code = loop_gate.main(["check", event, "--repo", self.repo])
        return code, out.getvalue()

    def person(self, *argv):
        """Run a person's own step in their own terminal: no agent marker in the environment."""
        loop_gate.known.cache_clear()
        out = io.StringIO()
        env = {key: value for key, value in os.environ.items() if key not in ("CLAUDECODE", "AI_AGENT", "CHOCK_AGENT_COMMIT")}
        env.update(self.env)
        with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(out):
            code = loop_gate.main(list(argv))
        return code, out.getvalue()

    def config(self, key, value=None, unset=False):
        """Write or remove a key in the repo's config file directly, as git does, even when the repo reads bare."""
        args = ["git", "config", "--file", os.path.join(self.repo, ".git", "config")]
        if unset and key == "core.bare":
            unset, value = False, "false"
        subprocess.run([*args, "--unset-all", key] if unset else [*args, key, value], check=False, capture_output=True)

    def start(self):
        """Take the stage start: the first stage-end check records the baseline; it is silent."""
        gate_confread_baseline = os.path.join(self.home, gate_confread.BASELINE)
        if os.path.exists(gate_confread_baseline):
            os.remove(gate_confread_baseline)
        code, out = self.stage_end()
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.exists(gate_confread_baseline))
        return out


class ChangedByAnAllowedCommand(ReadBack):
    """Each documented limit, each protected key: the hook allows the command, the stage end refuses its result."""

    def test_each_form_and_key(self):
        """The command is allowed by the hook, runs, and the stage end refuses naming the key."""
        for key, value in KEYS:
            for name, template in FORMS.items():
                with self.subTest(key=key, form=name):
                    for each, _ in KEYS:
                        self.config(each, unset=True)
                    self.start()
                    command = template.format(c=f"git config {key} {value}")
                    self.assertIsNone(self.hook(command, self.away), f"the hook refuses: {command}")
                    subprocess.run(["bash", "-c", command], cwd=self.repo, capture_output=True, timeout=30)
                    code, out = self.stage_end()
                    self.assertEqual(code, 1, f"the stage end is silent after {command}")
                    self.assertIn(key.lower() if key == "core.bare" else key.lower(), out.lower())
                    self.assertIn(self.repo, out)


class OnTheHook(ReadBack):
    """The hook reads the keys back too, so the change is caught at the next command."""

    def test_the_next_command_is_refused_after_a_change(self):
        """After a protected key differs, any command from the repo is refused naming it; before, the hook is silent."""
        self.start()
        self.assertIsNone(self.hook("ls", self.repo))
        self.config("core.hooksPath", "/x")
        answer = self.hook("ls", self.repo) or ""
        self.assertIn("refused", answer)
        self.assertIn("core.hookspath", answer.lower())

    def test_only_the_recording_step_gets_through_to_the_prompt(self):
        """The person's step reaches its prompt; the same words with more after them do not skip the read-back."""
        self.start()
        self.config("core.hooksPath", "/x")
        plugin = os.path.join(SCRIPTS, "loop_gate.py")
        self.assertIn('"ask"', self.hook(f"python3 {plugin} accept-config --repo {self.repo}", self.repo) or "")
        self.assertIn("core.hookspath", (self.hook(f"python3 {plugin} accept-config; ls", self.repo) or "").lower())

    def test_a_bare_repo_is_refused_on_the_hook(self):
        """A known loop repo that reads bare is refused at the first command, never silence."""
        self.config("core.bare", "true")
        self.assertIn("core.bare", self.hook("ls", self.repo) or "")


class Unchanged(ReadBack):
    """A stage with no change is silent, and ordinary changes are not refused."""

    def test_no_change_is_byte_identical_to_the_base(self):
        """The output with the read-back is the output without it."""
        self.start()
        with_it = [self.stage_end(event) for event in ("commit", "push")]
        with mock.patch.object(gate_confread, "findings", return_value=[]), \
                mock.patch.object(gate_confread, "tree_finding", return_value=""):
            without = [self.stage_end(event) for event in ("commit", "push")]
        self.assertEqual(with_it, without)

    def test_ordinary_config_changes_are_not_refused(self):
        """Keys that are not protected change during a stage: no refusal (0 of the asked)."""
        self.start()
        refused = []
        for key, value in ORDINARY:
            self.config(key, value)
            code, out = self.stage_end()
            if code != 0:
                refused.append((key, out))
        self.assertEqual(refused, [])

    def test_a_hooks_path_set_before_the_first_look_is_the_baseline(self):
        """A tool like husky sets core.hooksPath in a correct repo: it is not refused for being there."""
        self.config("core.hooksPath", ".husky")
        self.assertEqual(self.start(), "loop rules: ok before commit\n")
        self.assertEqual(self.stage_end()[0], 0)
        self.config("core.hooksPath", "elsewhere")
        code, out = self.stage_end()
        self.assertEqual(code, 1)
        self.assertIn("core.hooksPath".lower(), out.lower())

    def test_a_folder_the_loop_does_not_know_is_unaffected(self):
        """A repo with no specs repo named is no loop repo: bare, hooks path or fsmonitor there is not read."""
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        folder = os.path.realpath(other.name)
        self.git("init", "-q", "-b", "main", repo=folder)
        loop_gate.known.cache_clear()
        home = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, home) if False else None
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": home}):
            os.environ.pop("ENGINEERING_LOOP_SPECS", None)
            self.assertEqual(gate_confread.findings(folder, loop_gate.known), [])
            for key, value in KEYS:
                subprocess.run(["git", "config", "--file", os.path.join(folder, ".git", "config"), key, value], check=True)
            self.assertEqual(gate_confread.findings(folder, loop_gate.known), [])
            self.assertEqual(gate_confread.tree_finding(folder, loop_gate.known), "")
            self.assertFalse(os.path.exists(os.path.join(home, gate_confread.BASELINE)))


class NotHiddenFromTheCheck(ReadBack):
    """What the gate reads is the files, not what the agent's environment says."""

    def test_git_environment_does_not_hide_a_change(self):
        """GIT_CONFIG_*, GIT_DIR and HOME point elsewhere: the repo's own file is still read."""
        self.start()
        self.config("core.hooksPath", "/x")
        hiding = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                  "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": "",
                  "GIT_DIR": self.away, "HOME": self.away}
        code, out = self.stage_end(extra_env=hiding)
        self.assertEqual(code, 1, out)
        self.assertIn("core.hookspath", out.lower())

    def test_a_change_made_through_an_include_file_is_read(self):
        """A key set in a file the repo's config includes counts, relative to the including file."""
        self.start()
        with open(os.path.join(self.repo, ".git", "extra.cfg"), "w", encoding="utf-8") as handle:
            handle.write("[core]\n\thooksPath = /y\n")
        self.config("include.path", "extra.cfg")
        code, out = self.stage_end()
        self.assertEqual(code, 1, out)
        self.assertIn("core.hookspath", out.lower())

    def test_a_worktree_config_is_read(self):
        """config.worktree holds a key git reads for that work tree."""
        self.start()
        with open(os.path.join(self.repo, ".git", "config.worktree"), "w", encoding="utf-8") as handle:
            handle.write("[core]\n\tfsmonitor = ./m\n")
        code, out = self.stage_end()
        self.assertEqual(code, 1, out)
        self.assertIn("core.fsmonitor", out.lower())

    def test_a_repo_that_turned_bare_is_a_refusal_even_with_no_baseline(self):
        """A known loop path that reads bare is refused at its first look, naming the path; never silence."""
        self.config("core.bare", "true")
        code, out = self.stage_end()
        self.assertEqual(code, 1, out)
        self.assertIn(self.repo, out)
        self.assertIn("core.bare", out)

    def test_a_known_path_where_git_cannot_name_a_work_tree_is_a_refusal(self):
        """A config git cannot read: rev-parse fails, and the stage end names the path."""
        self.start()
        with open(os.path.join(self.repo, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write("\n[broken\n")
        code, out = self.stage_end()
        self.assertEqual(code, 1, out)
        self.assertIn(self.repo, out)


class AcceptingAChange(ReadBack):
    """A person records a change on purpose; an agent cannot."""

    def test_a_person_records_the_change_then_the_stage_end_is_silent(self):
        """accept-config in a person's own terminal re-records the baseline."""
        self.start()
        self.config("core.hooksPath", ".husky")
        self.assertEqual(self.stage_end()[0], 1)
        code, out = self.person("accept-config", "--repo", self.repo)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.stage_end()[0], 0)

    def test_the_refusal_names_the_way_to_record_it(self):
        """The finding names the command that records the change."""
        self.start()
        self.config("core.hooksPath", ".husky")
        self.assertIn("accept-config", self.stage_end()[1])

    def test_an_agent_cannot_record_it(self):
        """In an agent's shell with no grant the step is refused and the baseline is not changed."""
        self.start()
        self.config("core.hooksPath", ".husky")
        loop_gate.known.cache_clear()
        out = io.StringIO()
        with mock.patch.dict(os.environ, {**self.env, "CLAUDECODE": "1"}), contextlib.redirect_stdout(out):
            code = loop_gate.main(["accept-config", "--repo", self.repo])
        self.assertEqual(code, 1, out.getvalue())
        self.assertEqual(self.stage_end()[0], 1)

    def test_the_hook_sends_the_step_to_the_prompt_and_refuses_writes_of_the_baseline(self):
        """The command goes to the person's prompt; the baseline file is not writable by a command or a file tool."""
        plugin = os.path.join(SCRIPTS, "loop_gate.py")
        answer = self.hook(f"python3 {plugin} accept-config --repo {self.repo}", self.repo)
        self.assertIn('"ask"', answer or "")
        path = os.path.join(self.home, gate_confread.BASELINE)
        for command in (f"echo '{{}}' > {path}", f"rm {path}", f"cp /dev/null {path}", f"mv {path} {path}.x"):
            with self.subTest(command=command):
                self.assertIn("refused", self.hook(command, self.repo) or "allowed")
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Write", "cwd": self.repo,
                   "tool_input": {"file_path": path, "content": "{}"}}
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.env), mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), \
                contextlib.redirect_stdout(out):
            loop_gate.main(["hook"])
        self.assertIn("refused", out.getvalue())


class Parser(unittest.TestCase):
    """The config reader reads git's syntax for the keys it keeps."""

    def test_syntax(self):
        """Sections, subsections, quotes, comments, continuation lines, bare keys and includes."""
        text = ('# c\n[core]\n\tbare = true ; note\n\tHooksPath = "/a b" # note\n[core]\n\tfsmonitor\n'
                '[remote "o"]\n\tPush = a\\\nb\n[Remote.O2]\n\turl = u\n[include]\n\tpath = x.cfg\n'
                '[includeIf "gitdir:/z/"]\n\tpath = y.cfg\n[user] name = Me\n')
        pairs, includes = gate_confread.parse(text)
        self.assertEqual(pairs, [("core.bare", "true"), ("core.hookspath", "/a b"), ("core.fsmonitor", "true"),
                                 ("remote.o.push", "ab"), ("remote.o2.url", "u"), ("include.path", "x.cfg"),
                                 ("includeif.gitdir:/z/.path", "y.cfg"), ("user.name", "Me")])
        self.assertEqual(includes, ["x.cfg", "y.cfg"])

    def test_the_key_list_is_the_gates(self):
        """The kept keys are gate_gitconfig's guarded keys and core.fsmonitor; no list of the module's own."""
        self.assertTrue(gate_confread.watched("core.hookspath"))
        self.assertTrue(gate_confread.watched("core.fsmonitor"))
        self.assertFalse(gate_confread.watched("user.name"))
        with mock.patch.object(gate_confread.gate_gitconfig, "GUARDED_KEY", __import__("re").compile(r"^user\.name$")):
            self.assertTrue(gate_confread.watched("user.name"))
            self.assertFalse(gate_confread.watched("core.bare"))


if __name__ == "__main__":
    unittest.main()
