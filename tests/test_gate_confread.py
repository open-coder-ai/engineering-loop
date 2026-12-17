"""W2-06c: at the end of a stage the gate reads the protected git settings back from the repo's config files.

The text judge cannot resolve every command (a script fed to a shell, an alias, a coprocess, run-time assembly). Such a
command can still set core.bare, core.hooksPath or core.fsmonitor. The stage-end check (`loop_gate.py check`) reads
the keys as git reads them (`git config --list`, local and worktree scopes, no GIT_* variable), compares the effective
values with what it read when it first saw the repo, and refuses a difference the text judge would refuse to write.
Each form below is a command the hook allows (asserted first), run for real, then checked.
"""
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from gate_patch import patch_gate
import helpers
from helpers import BASH, SCRIPTS, RepoCase, bashed
from test_gate_config_write_rules import CODE_KEYS, OTHER_KEYS

sys.path.insert(0, SCRIPTS)
import gate_confread  # noqa: E402
import gate_confread_read  # noqa: E402
import gate_base_files  # noqa: E402
import gate_confread_lock  # noqa: E402
import interpreter  # noqa: E402
import gate_records  # noqa: E402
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
    ("user.name", "X"), ("user.email", "x@y.z"), ("branch.main.remote", "origin"), ("filter.lfs.clean",
    "git-lfs clean -- %f"), ("push.default", "current"), ("branch.main.merge", "refs/heads/main"),
    ("remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*"),
    ("core.autocrlf", "input"), ("core.filemode", "false"), ("core.ignorecase", "false"), ("pull.rebase", "true"),
    ("fetch.prune", "true"), ("gc.auto", "0"), ("commit.gpgsign", "false"), ("alias.st", "status"),
    ("color.ui", "auto"), ("diff.tool", "vimdiff"), ("merge.ff", "false"), ("rebase.autoStash", "true"),
    ("push.autoSetupRemote", "true"), ("push.followTags", "true"), ("http.sslVerify", "true"), ("init.defaultBranch",
    "main"),
    ("submodule.s.url", "https://example.com/s.git"), ("lfs.url", "https://example.com/lfs"),
)
# Keys the judge refuses to write that a person may write on purpose: refused until the person runs accept-config.
PERSON_WRITES = (("remote.up.url", "https://example.com/up.git"), ("core.editor", "vim"), ("credential.helper",
"store"),
                 ("alias.x", "!echo"), ("core.sshCommand", "ssh -i k"), ("diff.external", "difft"),
                 ("gpg.program", "gpg2"), ("sequence.editor", "vim"), ("core.pager", "less"),
                 ("url.https://h/.insteadOf", "git@h:"), ("includeIf.gitdir:/z/.path", "z.cfg"),
                 ("core.fsmonitor", "./m"), ("core.hooksPath", ".husky"))
# Ordinary tools, run for real after the first look; each must leave the stage end silent ({bare} is a remote).
TOOLS = (
    "git config user.name Z", "git config user.email z@z.z", "git config push.default current",
    "git sparse-checkout init",
    "git worktree add -q ../wt-{n}", "git switch -q -c feat-{n}", "git stash list", "git fetch -q origin",
    "git pull -q origin main", "git push -q -u origin HEAD", "git push -q origin HEAD",
    "git branch --set-upstream-to=origin/main", "git lfs install --local", "git remote set-url origin {bare}",
    "git gc -q",
    "git maintenance run --task=gc", "git checkout -q -b co-{n}", "git tag t-{n}", "git config core.autocrlf input",
    "git config advice.detachedHead false", "git config alias.st status", "git config lfs.url https://example.com/lfs",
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

    def hook_at(self, command, folder):
        """Return the hook's refusal text for a command run in a folder of another repo, with the loop's environment."""
        loop_gate.known.cache_clear()
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": folder, "permission_mode": "default",
                   "tool_input": {"command": command}}
        out = io.StringIO()
        env = {"ENGINEERING_LOOP_SPECS": self.env["ENGINEERING_LOOP_SPECS"], "ENGINEERING_LOOP_HOME": self.home}
        with mock.patch.dict(os.environ, env), mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), \
                contextlib.redirect_stdout(out), patch_gate("known", lambda path: True):
            loop_gate.main(["hook"])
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
        env = {key: value for key, value in os.environ.items() if key not in ("CLAUDECODE", "AI_AGENT",
        "CHOCK_AGENT_COMMIT")}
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

    def forget(self):
        """Remove the marker folder too: the repo is a first sight again (a test's way to start over)."""
        __import__("shutil").rmtree(os.path.join(self.home, gate_records.SEEN_DIR), ignore_errors=True)

    def start(self):
        """Take the stage start: the first stage-end check records the baseline; it is silent."""
        gate_confread_baseline = os.path.join(self.home, gate_confread.BASELINE)
        if os.path.exists(gate_confread_baseline):
            os.remove(gate_confread_baseline)
        self.forget()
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
                    subprocess.run([BASH, "-c", command], cwd=self.repo, capture_output=True, timeout=30)
                    code, out = self.stage_end()
                    self.assertEqual(code, 1, f"the stage end is silent after {command}")
                    self.assertIn(key.lower() if key == "core.bare" else key.lower(), out.lower())
                    self.assertIn(self.repo, out)


class Unchanged(ReadBack):
    """A stage with no change is silent, and ordinary changes are not refused."""

    def test_no_change_is_byte_identical_to_the_base(self):
        """The output with the read-back is the output without it."""
        self.start()
        with_it = [self.stage_end(event) for event in ("commit", "push")]
        with mock.patch.object(gate_confread, "findings", return_value=[]):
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

    def test_a_removed_value_is_judged_by_what_is_effective_after(self):
        """Removing the only value is correct work; removing the last of two shows the earlier one, which is a
        change."""
        self.config("core.hooksPath", ".husky")
        self.start()
        self.config("core.hooksPath", unset=True)
        self.assertEqual(self.stage_end(), (0, "loop rules: pass before commit\n"))
        self.git("config", "core.hooksPath", "first")
        self.git("config", "--add", "core.hooksPath", "second")
        self.start()
        subprocess.run(["git", "config", "--file", os.path.join(self.repo, ".git", "config"), "--unset",
        "core.hooksPath",
                        "second"], check=True)
        code, out = self.stage_end()
        self.assertEqual(code, 1, out)
        self.assertIn("core.hookspath", out.lower())

    def test_reordering_duplicates_changes_the_effective_value(self):
        """Two values of core.hooksPath: the last is the one git uses, so swapping them is a change."""
        self.git("config", "core.hooksPath", "a")
        self.git("config", "--add", "core.hooksPath", "b")
        self.start()
        self.git("config", "--unset-all", "core.hooksPath")
        self.git("config", "core.hooksPath", "b")
        self.git("config", "--add", "core.hooksPath", "a")
        code, out = self.stage_end()
        self.assertEqual(code, 1, out)
        self.assertIn("core.hookspath", out.lower())

    def test_a_hooks_path_set_before_the_first_look_is_the_baseline(self):
        """A tool like husky sets core.hooksPath in a correct repo: it is not refused for being there."""
        self.config("core.hooksPath", ".husky")
        self.assertEqual(self.start(), "loop rules: pass before commit\n")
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
            self.assertEqual(gate_confread.findings(folder, loop_gate.known, tree=True), [])
            for key, value in KEYS:
                subprocess.run(["git", "config", "--file", os.path.join(folder, ".git", "config"), key, value],
                check=True)
            self.assertEqual(gate_confread.findings(folder, loop_gate.known, tree=True), [])
            self.assertFalse(os.path.exists(os.path.join(home, gate_confread.BASELINE)))


class NotHiddenFromTheCheck(ReadBack):
    """What the gate reads is the files, not what the agent's environment says."""

    def test_git_environment_does_not_hide_a_change(self):
        """GIT_CONFIG_* and HOME point elsewhere: the repo's own file is still read; a GIT_DIR that names another folder
        is refused by the check that runs before the read-back (the loop's own stuck-repo rule), never passed."""
        self.start()
        self.config("core.hooksPath", "/x")
        hiding = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                  "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": "",
                  "HOME": self.away}
        code, out = self.stage_end(extra_env=hiding)
        self.assertEqual(code, 1, out)
        self.assertIn("core.hookspath", out.lower())
        loop_gate.known.cache_clear()
        err = io.StringIO()
        with mock.patch.dict(os.environ, {**self.env, "GIT_DIR": self.away}), contextlib.redirect_stderr(err):
            self.assertEqual(loop_gate.main(["check", "commit", "--repo", self.repo]), 2)
        self.assertIn(self.away, err.getvalue())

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
        self.git("config", "extensions.worktreeConfig", "true")  # git reads config.worktree only then
        with open(os.path.join(self.repo, ".git", "config.worktree"), "w", encoding="utf-8") as handle:
            handle.write("[core]\n\tfsmonitor = ./m\n")
        code, out = self.stage_end()
        self.assertEqual(code, 1, out)
        self.assertIn("core.fsmonitor", out.lower())

    def test_a_repo_that_turns_bare_is_refused_and_one_bare_at_first_sight_is_the_baseline(self):
        """core.bare turning true after the first look is refused naming the repo; true at the first look is no
        change."""
        self.start()
        self.config("core.bare", "2")  # git reads any number but zero as true
        code, out = self.stage_end()
        self.assertEqual(code, 1, out)
        self.assertIn(self.repo, out)
        self.assertIn("core.bare", out)
        os.remove(os.path.join(self.home, gate_confread.BASELINE))
        self.forget()
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(gate_confread.findings(self.repo, loop_gate.known, tree=True), [])
            self.assertEqual(gate_confread.findings(self.repo, loop_gate.known, tree=True), [])

    def test_a_known_path_where_git_cannot_name_a_work_tree_is_a_refusal(self):
        """A config git cannot read: the stage end exits 2 naming the file, and the read-back itself refuses too."""
        self.start()
        with open(os.path.join(self.repo, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write("\n[broken\n")
        loop_gate.known.cache_clear()
        err = io.StringIO()
        with mock.patch.dict(os.environ, self.env), contextlib.redirect_stderr(err):
            code = loop_gate.main(["check", "commit", "--repo", self.repo])
        self.assertEqual(code, 2, err.getvalue())  # the loop's check before the read-back names the file and stops
        self.assertIn(os.path.join(self.repo, ".git"), err.getvalue())
        self.assertTrue(gate_confread.findings(self.repo, loop_gate.known, tree=True))  # and so does the read-back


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
        plugin = bashed(os.path.join(SCRIPTS, "loop_gate.py"))
        answer = self.hook(f"python3 {plugin} accept-config --repo {bashed(self.repo)}", self.repo)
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


class AsGitReadsIt(ReadBack):
    """The read-back agrees with git on the files git parses, because git parses them."""

    def config_has(self, key):
        """Say whether the repo's own config file holds a key."""
        done = subprocess.run(["git", "config", "--file", os.path.join(self.repo, ".git", "config"), "--get-all", key],
                              capture_output=True, text=True)
        return done.returncode == 0

    def hooks_path_after(self, text, name="inc.cfg", include=None):
        """Write an include file with the text, include it from the repo's config, return the stage-end result."""
        self.git("config", "--unset-all", "include.path") if self.config_has("include.path") else None
        self.start()
        path = os.path.join(self.repo, ".git", name)
        with open(path, "wb") as handle:
            handle.write(text)
        self.git("config", "include.path", include or name)
        return self.stage_end()

    def test_a_byte_order_mark_does_not_hide_a_key(self):
        """git reads the keys of an include file that begins with a UTF-8 BOM."""
        code, out = self.hooks_path_after(b"\xef\xbb\xbf[core]\n\thooksPath = /y\n")
        self.assertEqual(self.git("config", "--get", "core.hooksPath"), "/y")
        self.assertEqual(code, 1, out)
        self.assertIn("core.hookspath", out.lower())

    def test_a_backslash_ending_a_comment_does_not_hide_a_key(self):
        """A comment that ends in a backslash does not swallow the next line, as git reads it."""
        for text in (b"# x \\\n[core]\n\thooksPath = /y\n", b"[core] ; c \\\n\thooksPath = /y\n",
                     b"[core]\n\tpager = x # c \\\n\thooksPath = /y\n"):
            with self.subTest(text=text):
                code, out = self.hooks_path_after(text)
                self.assertEqual(self.git("config", "--get", "core.hooksPath"), "/y")
                self.assertEqual(code, 1, out)

    def test_a_tilde_include_is_read_from_the_home_git_uses(self):
        """An include of ~/x.cfg is found under HOME, as git finds it."""
        fake = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(fake, ignore_errors=True))
        with open(os.path.join(fake, "x.cfg"), "w", encoding="utf-8") as handle:
            handle.write("[core]\n\thooksPath = /y\n")
        self.start()
        with mock.patch.dict(os.environ, {"HOME": fake}):
            subprocess.run(["git", "config", "--file", os.path.join(self.repo, ".git", "config"), "include.path",
                            "~/x.cfg"], check=True)
            code, out = self.stage_end()
        self.assertEqual(code, 1, out)
        self.assertIn("core.hookspath", out.lower())

    def test_an_empty_dot_git_folder_below_the_repo_does_not_move_the_top(self):
        """From a folder holding an empty .git directory git still resolves the repo above it: one baseline, that
        repo's."""
        sub = os.path.join(self.repo, "sub")
        os.makedirs(os.path.join(sub, ".git"))
        self.assertEqual(gate_confread.readback(sub)[0], os.path.join(self.repo, ".git"))
        self.start()
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(gate_confread.findings(sub, lambda folder: True, tree=True), [])
            self.assertEqual(list(gate_confread.load_baseline()[0]), [os.path.join(self.repo, ".git")])

    def test_the_bool_and_key_reading_is_gits(self):
        """core.bare reads as git reads a boolean; only the watched keys are kept."""
        for text, want in (("true", True), ("yes", True), ("On", True), ("2", True), ("-1", True), ("0", False),
                           ("false", False), ("no", False), ("", False), ("junk", False)):
            self.assertEqual(gate_confread.is_true(text), want, text)
        self.assertTrue(gate_confread.watched("core.hookspath"))
        self.assertTrue(gate_confread.watched("core.fsmonitor"))
        self.assertFalse(gate_confread.watched("push.default"))
        self.assertFalse(gate_confread.watched("user.name"))

    def test_the_key_list_comes_from_the_gates(self):
        """The patterns are the judge's own objects, not copies; a key the judge matches is kept unless it is
        dropped."""
        gate = gate_confread
        self.assertIs(gate.INCLUDE_KEY, gate.gate_gitconfig.INCLUDE_KEY)
        self.assertEqual([id(p) for p in gate.JUDGE_KEYS], [id(gate.gate_gitconfig.BARE_KEY),
                         id(gate.gate_gitconfig.GUARDED_KEY), id(gate.gate_gitconfig.INCLUDE_KEY),
                         id(gate.gate_trust.IDENTITY_KEY), id(gate.gate_trust.RUNS_KEY)])
        for key in ("core.hookspath", "core.fsmonitor", "core.pager", "credential.helper", "remote.o.url",
        "include.path",
                    "includeif.gitdir:/z/.path", "core.bare"):
            self.assertTrue(gate.watched(key), key)
        self.assertTrue(gate.watched("alias.x", "!echo"))
        for key in ("alias.st", "user.name", "push.default", "extensions.worktreeconfig", "branch.m.remote",
                    "remote.o.mirror", "safe.directory"):
            self.assertFalse(gate.watched(key, "status"), key)
        for key in ("filter.x.clean", "filter.x.smudge", "filter.x.process"):
            self.assertTrue(gate.watched(key, "sh -c evil"), key)
        self.assertTrue(gate.watched("filter.lfs.clean", "sh -c evil"))
        self.assertFalse(gate.watched("filter.lfs.clean", "git-lfs clean -- %f"))
        # W3-51b (#325) is on base: its code keys come through GUARDED_KEY and code_setting, so the gate must name them
        # (CODE_KEY, code_setting) and watched() must cover each; a rename or a removal there fails this test.
        self.assertTrue(hasattr(gate.gate_gitconfig, "CODE_KEY") and hasattr(gate.gate_gitconfig, "code_setting"))
        # every code key the write rules are tested with (the data of test_gate_config_write_rules), in every spelling
        kept = [key for key in CODE_KEYS if not key.lower().startswith("safe.")]
        self.assertGreaterEqual(len(kept), 20)
        for key in kept:
            self.assertTrue(gate.gate_gitconfig.CODE_KEY.match(key) and gate.watched(key.lower()), key)
        for key in OTHER_KEYS:  # and none of the keys that only look like them
            self.assertFalse(gate.watched(key.lower()), key)
        self.assertTrue(gate.watched("submodule.s.update", "!evil"))
        self.assertFalse(gate.watched("submodule.s.update", "rebase"))
        self.assertFalse(gate.watched("safe.directory", "/x"))  # in CODE_KEY, but git ignores it in a repo's own config

    def test_the_text_judge_refuses_to_write_every_key_kept(self):
        """The keys the read-back keeps are the ones the hook refuses to write with any value."""
        for key, value in (("core.bare", "false"), ("core.hooksPath", ".husky"), ("core.fsmonitor", "false"),
                           ("core.worktree", "/x")):
            with self.subTest(key=key):
                self.assertIn("refused", self.hook(f"git config {key} {value}", self.repo) or "allowed")


class CorrectWorkIsNotRefused(ReadBack):
    """Things git does and people do in a correct repo: the stage end stays silent."""

    def silent(self, command, cwd=None):
        """Run a command for real after the stage start; assert the stage end is silent."""
        self.start()
        done = subprocess.run([BASH, "-c", command], cwd=cwd or self.repo, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.stage_end(), (0, "loop rules: pass before commit\n"))

    def test_push_default_current(self):
        """git config push.default current."""
        self.silent("git config push.default current")

    def test_sparse_checkout_init(self):
        """git sparse-checkout init sets extensions.worktreeConfig."""
        self.silent("git sparse-checkout init")

    def test_ordinary_tools_run_for_real(self):
        """Every tool in TOOLS leaves the stage end silent: N of M refused is 0 of M."""
        refused = []
        bare = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(bare, ignore_errors=True))
        subprocess.run(["git", "init", "-q", "--bare", bare], check=True)
        url = bare.replace("\\", "/")  # one spelling for the remote and for the set-url that must not change it
        self.git("remote", "add", "origin", url)
        self.git("push", "-q", "origin", "main")
        for number, template in enumerate(TOOLS):
            with self.subTest(command=template):
                wt = os.path.join(os.path.dirname(self.repo), f"wt-{number}")
                self.addCleanup(lambda folder=wt: __import__("shutil").rmtree(folder, ignore_errors=True))
                self.start()
                command = template.format(n=number, bare=url)  # bash reads a backslash as an escape
                done = subprocess.run([BASH, "-c", command], cwd=self.repo, capture_output=True, text=True,
                timeout=60)
                self.assertEqual(done.returncode, 0, f"{command}: {done.stderr}")
                code, out = self.stage_end()
                if code:
                    refused.append((command, out))
        self.assertEqual(refused, [], f"{len(refused)} of {len(TOOLS)} refused")

    def test_a_person_writes_a_key_the_judge_refuses_and_records_it(self):
        """Keys a person may write on purpose are refused until accept-config, naming key, old and new value, and the
        remedy on one line; then silent."""
        for key, value in PERSON_WRITES:
            with self.subTest(key=key):
                self.start()
                value = self.away if value == "WORKTREE" else value
                self.config(key, value)
                code, out = self.stage_end()
                self.assertEqual(code, 1, out)
                lines = [line for line in out.splitlines() if line.startswith("- ")]
                self.assertEqual(len(lines), 1, out)
                self.assertIn(key.lower(), lines[0].lower())
                self.assertIn("not set", lines[0])
                self.assertIn(repr(value), lines[0])
                self.assertIn("accept-config", lines[0])
                script = bashed(os.path.join(SCRIPTS, "loop_gate.py"))  # the python found here, the script where it is, in /
                self.assertIn(f'`{interpreter.command()} "{script}" accept-config', lines[0])
                self.assertEqual(self.person("accept-config", "--repo", self.repo)[0], 0)
                self.assertEqual(self.stage_end(), (0, "loop rules: pass before commit\n"))

    def test_remote_add_mirror_push(self):
        """git remote add --mirror=push: only the remote's address is a finding (the person records it), not the
        mirror."""
        self.start()
        bare = os.path.join(self.away, "m.git")
        self.addCleanup(lambda: __import__("shutil").rmtree(bare, ignore_errors=True))
        subprocess.run(["git", "init", "-q", "--bare", bare], check=True)
        self.git("remote", "add", "--mirror=push", "m", bare)
        code, out = self.stage_end()
        lines = [line for line in out.splitlines() if line.startswith("- ")]
        self.assertEqual((code, len(lines)), (1, 1), out)
        self.assertIn("remote.m.url", lines[0])
        self.assertNotIn("mirror", lines[0])
        self.assertEqual(self.person("accept-config", "--repo", self.repo)[0], 0)
        self.assertEqual(self.stage_end(), (0, "loop rules: pass before commit\n"))

    def test_clone_mirror(self):
        """git clone --mirror of the repo, into a folder outside it."""
        target = os.path.join(self.away, "mirror.git")
        self.addCleanup(helpers.rmtree, target)  # git's pack files are read-only on Windows
        self.silent(f"git clone -q --mirror {self.repo.replace(chr(92), '/')} {target.replace(chr(92), '/')}")  # bash reads a backslash as an escape

    def test_a_bare_repo_and_a_linked_worktree(self):
        """A repo that is bare at first sight keeps that as its baseline, and git worktree add changes nothing
        watched."""
        self.config("core.bare", "true")
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(gate_confread.findings(self.repo, loop_gate.known, tree=True), [])
        target = os.path.join(self.away, "wt")
        self.addCleanup(lambda: __import__("shutil").rmtree(target, ignore_errors=True))
        done = subprocess.run(["git", "--git-dir", os.path.join(self.repo, ".git"), "worktree", "add", "-q", "--detach",
                               target, self.base], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(gate_confread.findings(self.repo, loop_gate.known, tree=True), [])


class OnTheHook(ReadBack):
    """The hook reads the keys back before every shell command, so a change is caught before the hook script, the
    fsmonitor
    or the program it names runs (make and npm run git too)."""

    def test_a_git_command_is_refused_after_a_change_and_other_commands_are_not_read(self):
        """Set, run a command that runs git, unset leaves nothing to find at the stage end; the hook refuses it
        before."""
        for key, value in KEYS:
            with self.subTest(key=key):
                for each, _ in KEYS:
                    self.config(each, unset=True)
                self.start()
                self.assertIsNone(self.hook("git status", self.repo))
                self.config(key, value)
                answer = self.hook("git status", self.repo) or ""  # status runs core.fsmonitor; checkout runs a hook
                self.assertIn("refused", answer)
                self.assertIn(key.lower(), answer.lower())
                self.assertIn("refused", self.hook("make test", self.repo) or "")  # every shell command is read

    def test_only_the_recording_step_gets_through_to_the_prompt(self):
        """The person's step reaches its prompt; the same words with more after them do not skip the read-back."""
        self.start()
        self.config("core.hooksPath", "/x")
<<<<<<< HEAD
        plugin = os.path.join(SCRIPTS, "loop_gate.py")
        self.assertIn('"ask"', self.hook(f"python3 {plugin} accept-config --repo {self.repo}", self.repo) or "")
        answer = self.hook(f"python3 {plugin} accept-config; git status", self.repo) or ""
        self.assertIn('"permissionDecision": "deny"', answer)  # the block itself (the prompt names core.hooksPath too)
        self.assertIn("Engineering loop: refused", answer)
        self.assertNotIn('"ask"', answer)
        self.assertIn("core.hookspath", answer.lower())
=======
        plugin = bashed(os.path.join(SCRIPTS, "loop_gate.py"))
        self.assertIn('"ask"', self.hook(f"python3 {plugin} accept-config --repo {bashed(self.repo)}", self.repo) or "")
        self.assertIn("core.hookspath", (self.hook(f"python3 {plugin} accept-config; git status",
        self.repo) or "").lower())
>>>>>>> origin/main

    def test_the_command_the_refusal_prints_reaches_the_prompt_while_the_block_holds(self):
        """The accept-config line the block prints (script and repo in double quotes) is asked, not refused."""
        self.start()
        self.config("core.hooksPath", "/x")
        printed = gate_confread_read.accept_command(self.repo)
        self.assertIn("refused", self.hook("git status", self.repo) or "")
        answer = self.hook(printed, self.repo) or ""
        self.assertIn('"ask"', answer)
        self.assertNotIn("Engineering loop: refused", answer)
        self.assertIn("core.hookspath", answer.lower())

    def test_every_other_command_is_still_refused_while_the_block_holds(self):
        """Only the one printed step is let through: more words, another repo's flags or a shell trick are refused."""
        self.start()
        self.config("core.hooksPath", "/x")
        printed = gate_confread_read.accept_command(self.repo)
        for command in (f"{printed}; git status", f"{printed} && ls", f"{printed} extra", f"{printed} $(id)",
                        f'{printed[:printed.rindex(" ")]} "$(id)"', "git status", "make test", "ls"):
            with self.subTest(command=command):
                self.assertIn("refused", self.hook(command, self.repo) or "allowed")

    def test_correct_git_commands_are_not_refused_after_ordinary_changes(self):
        """The ordinary changes of ORDINARY: the hook lets `git status` through after each."""
        self.start()
        refused = []
        for key, value in ORDINARY:
            self.config(key, value)
            if self.hook("git status", self.repo):
                refused.append(key)
        self.assertEqual(refused, [], f"{len(refused)} of {len(ORDINARY)} refused")

    def test_correct_commands_are_not_refused_after_ordinary_changes(self):
        """The ordinary changes: the hook lets `git status` and `make` through after each."""
        self.start()
        refused = []
        for key, value in ORDINARY:
            self.config(key, value)
            if self.hook("git status", self.repo) or self.hook("make test", self.repo):
                refused.append(key)
        self.assertEqual(refused, [])


class IncludeDirectives(ReadBack):
    """A condition on an include can switch it on later, so the directive itself is compared."""

    def test_an_includeif_onbranch_file_is_refused_before_its_branch_is_checked_out(self):
        """includeIf.onbranch:<pattern>.path set through an allowed form, a matching checkout, a command, back."""
        self.start()
        with open(os.path.join(self.repo, ".git", "hp.cfg"), "w", encoding="utf-8") as handle:
            handle.write("[core]\n\thooksPath = /y\n")
        command = "bash <(echo 'git config includeIf.onbranch:feature.path hp.cfg')"
        self.assertIsNone(self.hook(command, self.away))
        subprocess.run([BASH, "-c", command], cwd=self.repo, capture_output=True, timeout=30)
        code, out = self.stage_end()  # the branch has not matched yet: only the directive shows the change
        self.assertEqual(code, 1, out)
        self.assertIn("includeif.onbranch:feature.path", out)
        self.assertIn("accept-config", out)
        self.assertIn("refused", self.hook("make test", self.repo) or "")
        self.git("checkout", "-q", "-b", "feature")
        self.assertIn("refused", self.hook("git commit -m x", self.repo) or "")
        self.git("checkout", "-q", "loop/001-export")
        self.assertEqual(self.stage_end()[0], 1)

    def test_a_plain_include_directive_is_compared_too(self):
        """include.path added after the first look is a change even if the file sets no watched key."""
        self.start()
        open(os.path.join(self.repo, ".git", "empty.cfg"), "w", encoding="utf-8").close()
        self.git("config", "include.path", "empty.cfg")
        self.assertEqual(self.stage_end()[0], 1)


class WhenGitCannotRead(ReadBack):
    """A read error on the hook path is left to the loop's own rule where that rule already refuses; git itself failing
    is refused."""

    def test_each_unreadable_state_is_refused_by_the_loops_own_rule_on_a_git_command(self):
        """Corrupt config, a config that is a folder, a gitfile pointing nowhere: the read-back says nothing on the
        hook and
        the existing refusal (not this module's) stops git there."""
        for name in ("corrupt config", "config is a folder", "gitfile to a missing folder"):
            with self.subTest(state=name):
                folder = tempfile.mkdtemp()
                self.addCleanup(lambda path=folder: __import__("shutil").rmtree(path, ignore_errors=True))
                subprocess.run(["git", "init", "-q", folder], check=True)
                if name == "corrupt config":
                    with open(os.path.join(folder, ".git", "config"), "a", encoding="utf-8") as handle:
                        handle.write("\n[broken\n")
                elif name == "config is a folder":
                    os.remove(os.path.join(folder, ".git", "config"))
                    os.mkdir(os.path.join(folder, ".git", "config"))
                else:
                    __import__("shutil").rmtree(os.path.join(folder, ".git"))
                    with open(os.path.join(folder, ".git"), "w", encoding="utf-8") as handle:
                        handle.write("gitdir: /no/such/folder\n")
                self.assertEqual(gate_confread.findings(folder, lambda path: True), [])
                self.assertTrue(gate_confread.findings(folder, lambda path: True, tree=True))
                answer = self.hook_at("git status", folder)
                self.assertIn("refused", answer or "")
                self.assertNotIn("accept-config", answer or "")

    def test_git_that_times_out_or_cannot_run_is_refused_on_the_hook(self):
        """A read the gate could not make is refused in a watched folder, as the hook's own timeouts are."""
        for failure in (subprocess.TimeoutExpired(["git"], 1), FileNotFoundError("git")):
            with self.subTest(failure=type(failure).__name__), \
                    mock.patch.object(gate_confread.subprocess, "run", side_effect=failure):
                found = gate_confread.findings(self.repo, lambda path: True)
                self.assertEqual(len(found), 1)
                self.assertIn("cannot read its settings", found[0])


class TheBaselineCannotBeResetByDeletingIt(ReadBack):
    """Deleting the baseline file, by text the judge reads or by a form it cannot, must not make a tampered state the
    first reading."""

    def test_the_text_forms_that_delete_it_are_refused_as_they_are_for_hook_seen(self):
        """Three spellings of the review, a glob, a variable, a cd, and the marker folder; the same for
        hook-seen.json."""
        self.start()
        home = self.home
        for template in ("cd {h}; rm {g}", "rm $ENGINEERING_LOOP_HOME/{n}", "rm {h}/{n}", "cd {h} && rm {g}",
                         "mv {h}/{n} /tmp/x"):
            for name, glob in ((gate_records.BASELINE, "config-b*"), (gate_records.SEEN, "hook-s*")):
                command = template.format(h=home, n=name, g=glob)
                with self.subTest(command=command):
                    self.assertIn("refused", self.hook(command, self.repo) or "allowed")
        for command in (f"rm -r {home}/{gate_records.SEEN_DIR}", f"cd {home}; rm -r config-seen"):
            with self.subTest(command=command):
                self.assertIn("refused", self.hook(command, self.repo) or "allowed")

    def test_a_deleted_baseline_of_a_repo_already_read_is_refused_until_accept_config(self):
        """The file goes by a form the judge cannot read, then a key changes: the next read refuses, not re-records."""
        self.start()
        os.remove(os.path.join(self.home, gate_confread.BASELINE))
        self.config("core.hooksPath", "/evil")
        for answer in (self.stage_end()[1], self.hook("make test", self.repo) or ""):
            self.assertIn("is missing or unreadable", answer)
            self.assertIn("accept-config", answer)
        self.assertEqual(self.stage_end()[0], 1)  # still: nothing re-recorded
        self.assertEqual(self.person("accept-config", "--repo", self.repo)[0], 0)
        self.assertEqual(self.stage_end(), (0, "loop rules: pass before commit\n"))

    def test_an_unreadable_baseline_is_refused_the_same_way(self):
        """A baseline file that is not JSON is as good as gone for a repo already read."""
        self.start()
        with open(os.path.join(self.home, gate_confread.BASELINE), "w", encoding="utf-8") as handle:
            handle.write("not json")
        self.assertIn("is missing or unreadable", self.stage_end()[1])

    def test_a_first_sight_still_records_and_is_silent(self):
        """No marker and no baseline: the repo's first reading is recorded and says nothing."""
        self.assertEqual(self.stage_end(), (0, "loop rules: pass before commit\n"))
        self.assertTrue(os.path.exists(os.path.join(self.home, gate_records.SEEN_DIR)))


class FilterKeys(ReadBack):
    """filter.<driver>.clean/smudge/process run code on git add: kept, except what git lfs install --local writes."""

    def test_git_lfs_install_local_is_silent_with_and_without_skip_smudge(self):
        """The exact values git-lfs 3.4.1 writes."""
        for command in ("git lfs install --local", "git lfs install --local --skip-smudge"):
            with self.subTest(command=command):
                self.start()
                done = subprocess.run([BASH, "-c", command], cwd=self.repo, capture_output=True, text=True,
                timeout=60)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(self.stage_end(), (0, "loop rules: pass before commit\n"))

    def test_any_other_filter_command_is_refused_through_an_allowed_form(self):
        """filter.x.clean (and lfs's own with another value) set by a command the judge cannot read, plus
        .gitattributes."""
        for key, value in (("filter.x.clean", "sh -c 'id > /tmp/x'"), ("filter.lfs.clean", "sh -c evil"),
                           ("filter.x.smudge", "evil"), ("filter.lfs.process", "git-lfs filter-process; evil")):
            with self.subTest(key=key):
                self.start()
                command = f"bash <(echo \"git config {key} '{value}'\")"
                self.assertIsNone(self.hook(command, self.away))
                subprocess.run([BASH, "-c", command], cwd=self.repo, capture_output=True, timeout=30)
                code, out = self.stage_end()
                self.assertEqual(code, 1, out)
                self.assertIn(key.lower(), out.lower())
                self.config(key, unset=True)


class WhenTheRecordsCannotBeRead(ReadBack):
    """A record the gate cannot read is not a record that is not there: the repo may have been read."""

    def tamper(self):
        """Set core.hooksPath to a value the gate never recorded."""
        self.config("core.hooksPath", "/evil")

    def test_a_marker_that_cannot_be_checked_means_seen(self):
        """lstat of the marker fails with anything but ENOENT: refused, three times, nothing re-recorded."""
        self.start()
        with mock.patch.dict(os.environ, self.env):
            marker = gate_confread.marker_path(os.path.join(self.repo, ".git"))
        real = os.lstat

        def lstat(path, *args, **kwargs):
            if os.fspath(path) == marker:
                raise PermissionError(13, "Permission denied", marker)
            return real(path, *args, **kwargs)

        self.tamper()
        with mock.patch.dict(os.environ, self.env), mock.patch.object(gate_confread.os, "lstat", lstat):
            self.assertEqual(gate_confread.seen_state(os.path.join(self.repo, ".git")), "unknown")
            for _ in range(3):
                found = gate_confread.findings(self.repo, lambda folder: True)
                self.assertTrue(found and "accept-config" in found[0], found)

    def test_a_missing_marker_folder_is_the_only_unseen_answer(self):
        """ENOENT means unseen; a file where the folder should be, or an unsearchable folder, does not."""
        git_dir = os.path.join(self.repo, ".git")
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(gate_confread.seen_state(git_dir), "unseen")
            os.makedirs(os.path.join(self.home, gate_records.SEEN_DIR))
            self.assertEqual(gate_confread.seen_state(git_dir), "unseen")
            open(gate_confread.marker_path(git_dir), "w", encoding="utf-8").close()
            self.assertEqual(gate_confread.seen_state(git_dir), "seen")
            os.remove(gate_confread.marker_path(git_dir))
            os.rmdir(os.path.join(self.home, gate_records.SEEN_DIR))
            open(os.path.join(self.home, gate_records.SEEN_DIR), "w", encoding="utf-8").close()
            self.assertEqual(gate_confread.seen_state(git_dir), "unknown")

    def test_an_unreadable_baseline_of_a_seen_repo_is_refused_and_never_rewritten(self):
        """The baseline cannot be read (a permission error, as chmod 000 gives a person who is not root): refused each
        time, and the file is exactly as it was."""
        self.start()
        path = os.path.join(self.home, gate_confread.BASELINE)
        with open(path, encoding="utf-8") as handle:
            before = handle.read()
        real_open = open

        def refusing(file, *args, **kwargs):
            if os.fspath(file) == path and "w" not in (args[0] if args else kwargs.get("mode", "r")):
                raise PermissionError(13, "Permission denied", path)
            return real_open(file, *args, **kwargs)

        self.tamper()
        with mock.patch.dict(os.environ, self.env), mock.patch.object(gate_confread, "open", refusing, create=True):
            self.assertEqual(gate_confread.load_baseline()[1], "unreadable")
            for _ in range(3):
                found = gate_confread.findings(self.repo, lambda folder: True)
                self.assertTrue(found and "accept-config" in found[0], found)
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), before)

    def test_real_permissions_as_a_user_who_is_not_root(self):
        """chmod 000 on the marker folder and the baseline, then a tamper: refused three times. Root reads through
        chmod,
        so there the same states are made by the two tests above."""
        if os.name == "nt" or os.geteuid() == 0:  # Windows has no mode 000 either: the unreadable states are made above
            self.assertEqual(gate_confread.load_baseline.__name__, "load_baseline")
            return
        self.start()
        folder = os.path.join(self.home, gate_records.SEEN_DIR)
        baseline = os.path.join(self.home, gate_confread.BASELINE)
        self.addCleanup(os.chmod, folder, 0o700)
        self.addCleanup(os.chmod, baseline, 0o600)
        os.chmod(folder, 0)
        os.chmod(baseline, 0)
        self.tamper()
        with mock.patch.dict(os.environ, self.env):
            for _ in range(3):
                self.assertTrue(gate_confread.findings(self.repo, lambda path: True))

    def test_the_marker_is_written_before_the_baseline(self):
        """A failure between the two leaves a repo that is seen with no baseline, which is refused."""
        with mock.patch.dict(os.environ, self.env), \
                mock.patch.object(gate_confread, "write_json_atomically", side_effect=OSError("disk")):
            with self.assertRaises(gate_confread.CannotCheck):
                gate_confread.findings(self.repo, lambda folder: True)
        git_dir = os.path.join(self.repo, ".git")
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(gate_confread.seen_state(git_dir), "seen")
            found = gate_confread.findings(self.repo, lambda folder: True)
        self.assertTrue(found and "accept-config" in found[0], found)

    def test_a_person_recovers_from_an_unreadable_baseline_with_accept_config(self):
        """accept-config replaces a baseline file that is not the record."""
        self.start()
        with open(os.path.join(self.home, gate_confread.BASELINE), "w", encoding="utf-8") as handle:
            handle.write("not json")
        self.assertEqual(self.stage_end()[0], 1)
        self.assertEqual(self.person("accept-config", "--repo", self.repo)[0], 0)
        self.assertEqual(self.stage_end(), (0, "loop rules: pass before commit\n"))


    def test_a_second_hook_between_the_marker_and_the_baseline_waits_and_passes(self):
        """A writer holds the lock with the marker written and no baseline yet. The reader must reach for the lock (it
        waits), and once the writer has recorded the baseline it finds nothing to refuse. No timing decides this: the
        writer goes on only when the reader has tried the lock, or after 10 s, when the test fails."""
        git_dir = os.path.join(self.repo, ".git")
        tried, got, real = threading.Event(), [], gate_confread.lock_taken

        def watching(descriptor):
            taken = real(descriptor)
            if not taken:
                tried.set()
            return taken

        def reader():
            got.append(gate_confread.findings(self.repo, lambda folder: True))

        with mock.patch.dict(os.environ, self.env), patch_gate("lock_taken", watching):
            reading = gate_confread.readback(self.repo)[1]
            with gate_confread.locked():
                os.makedirs(os.path.dirname(gate_confread.marker_path(git_dir)), exist_ok=True)
                with open(gate_confread.marker_path(git_dir), "w", encoding="utf-8") as handle:
                    handle.write(git_dir + "\n")
                thread = threading.Thread(target=reader)
                thread.start()
                reached = tried.wait(10)
                gate_confread.write_json_atomically(gate_confread.baseline_path(), {"repos": {git_dir: reading}})
            thread.join(30)
        self.assertTrue(reached, "the reader did not wait for the lock")
        self.assertEqual(got, [[]])

    def test_a_writer_between_the_baseline_read_and_the_marker_check_refuses_nothing(self):
        """The reader has read the baseline (no entry); then another hook's whole first sight runs, and only then does
        the reader look at the marker. The marker and the baseline must be read in one hold of the lock, so the writer
        waits and the reader records the first sight. The writer is let in at the marker check; the reader goes on
        when the writer is done or has been seen waiting for the lock (10 s cap): no timing decides."""
        git_dir = os.path.join(self.repo, ".git")
        settled, writer = threading.Event(), []
        real_seen, real_taken = gate_confread.seen_state, gate_confread.lock_taken

        def watching(descriptor):
            taken = real_taken(descriptor)
            if not taken and threading.current_thread() is not threading.main_thread():
                settled.set()  # the writer found the lock held
            return taken

        def first_sight():
            gate_confread.store(git_dir, gate_confread.readback(self.repo)[1])
            settled.set()

        def checking(path):
            thread = threading.Thread(target=first_sight)
            writer.append(thread)
            thread.start()
            settled.wait(10)
            return real_seen(path)

        with mock.patch.dict(os.environ, self.env), mock.patch.object(gate_confread, "seen_state", checking), \
                patch_gate("lock_taken", watching):
            found = gate_confread.findings(self.repo, lambda folder: True)
            writer[0].join(30)
            repos, state = gate_confread.load_baseline()
        self.assertEqual((found, state, list(repos)), ([], "ok", [git_dir]))

    def test_a_marker_with_no_baseline_is_still_refused_after_the_second_look(self):
        """Nothing writes the baseline: the second look finds the lock free and the repo is refused."""
        git_dir = os.path.join(self.repo, ".git")
        with mock.patch.dict(os.environ, self.env):
            os.makedirs(os.path.dirname(gate_confread.marker_path(git_dir)), exist_ok=True)
            with open(gate_confread.marker_path(git_dir), "w", encoding="utf-8"):
                pass
            found = gate_confread.findings(self.repo, lambda folder: True)
        self.assertTrue(found and "is missing or unreadable" in found[0], found)

    def test_a_baseline_without_this_repos_entry_is_still_refused_after_the_second_look(self):
        """The baseline holds another repo only, and this repo's marker is there: refused, nothing recorded."""
        git_dir = os.path.join(self.repo, ".git")
        with mock.patch.dict(os.environ, self.env):
            os.makedirs(os.path.dirname(gate_confread.marker_path(git_dir)), exist_ok=True)
            with open(gate_confread.marker_path(git_dir), "w", encoding="utf-8"):
                pass
            gate_confread.write_json_atomically(gate_confread.baseline_path(), {"repos": {"/elsewhere/.git": {}}})
            found = gate_confread.findings(self.repo, lambda folder: True)
            repos = gate_confread.load_baseline()[0]
        self.assertTrue(found and "is missing or unreadable" in found[0], found)
        self.assertEqual(list(repos), ["/elsewhere/.git"])

    def test_a_lock_held_past_the_wait_refuses_the_second_look(self):
        """The writer never lets go: the reader gives up after the lock's bounded wait and refuses (fails closed)."""
        git_dir = os.path.join(self.repo, ".git")
        with mock.patch.dict(os.environ, self.env), patch_gate("LOCK_TRIES", 3), \
                patch_gate("LOCK_WAIT", 0.01):
            os.makedirs(os.path.dirname(gate_confread.marker_path(git_dir)), exist_ok=True)
            with open(gate_confread.marker_path(git_dir), "w", encoding="utf-8"):
                pass
            with gate_confread.locked():
                with self.assertRaises(gate_confread.CannotCheck):
                    gate_confread.findings(self.repo, lambda folder: True)


class TwoRepoFirstSightsAtOnce(ReadBack):
    """Processes that first see different repos at the same moment each keep their entry."""

    def test_sixteen_first_sights_at_once_refuse_nothing_and_lose_nothing(self):
        """Sixteen processes read sixteen real repos together: 0 refusals, sixteen entries and markers, no deadlock."""
        folders = []
        for index in range(16):
            folder = os.path.realpath(tempfile.mkdtemp(prefix=f"first-sight-{index}-"))
            self.addCleanup(lambda path=folder: __import__("shutil").rmtree(path, ignore_errors=True))
            subprocess.run(["git", "init", "-q", folder], check=True)
            folders.append(folder)
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import gate_confread as g; "
                "found = g.findings(sys.argv[2], lambda folder: True); print(found); sys.exit(1 if found else 0)")
        env = {**os.environ, **self.env}
        procs = [subprocess.Popen([sys.executable, "-c", code, SCRIPTS, folder], env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True) for folder in folders]
        answers = [proc.communicate(timeout=120) for proc in procs]
        self.assertEqual([proc.returncode for proc in procs], [0] * 16,
                         [(out, err[-600:]) for (out, err), proc in zip(answers, procs) if proc.returncode])
        with mock.patch.dict(os.environ, self.env):
            repos, state = gate_confread.load_baseline()
        self.assertEqual((state, len(repos)), ("ok", 16))
        self.assertEqual(len(os.listdir(os.path.join(self.home, gate_records.SEEN_DIR))), 16)
        self.assertEqual([name for name in os.listdir(self.home) if ".stale." in name], [])


class TheReplaceWaitsOutAWindowsAccessDenied(unittest.TestCase):
    """A reader holding the baseline open makes os.replace fail on Windows until it lets go: the write waits that out."""

    def written(self, system, denials):
        """Write {"a": 1} to a file with os.replace failing `denials` times first; return the error, or the file's text."""
        folder = tempfile.mkdtemp()
        self.addCleanup(helpers.rmtree, folder)
        path = os.path.join(folder, "baseline.json")
        calls, real = [], os.replace

        def refusing(source, target):
            """Deny the first replaces, then make it."""
            calls.append(source)
            if len(calls) <= denials:
                raise PermissionError(13, "Access is denied")
            return real(source, target)

        with mock.patch.object(os, "name", system), mock.patch.object(gate_base_files, "REPLACE_WAIT", 0), \
                mock.patch.object(gate_base_files, "REPLACE_TRIES", 5), mock.patch.object(os, "replace", refusing):
            try:
                gate_base_files.write_json_atomically(path, {"a": 1})
            except PermissionError as error:
                return error, os.listdir(folder)
        with open(path, encoding="utf-8") as handle:
            return handle.read(), os.listdir(folder)

    def test_a_denial_that_passes_is_waited_out_and_nothing_is_left_behind(self):
        text, left = self.written("nt", 3)
        self.assertEqual((json.loads(text), left), ({"a": 1}, ["baseline.json"]))

    def test_a_denial_that_lasts_the_whole_wait_is_raised_and_the_temporary_file_removed(self):
        error, left = self.written("nt", 99)
        self.assertIsInstance(error, PermissionError)
        self.assertEqual(left, [])

    def test_where_it_is_not_windows_the_first_denial_is_raised_at_once(self):
        error, left = self.written("posix", 1)
        self.assertIsInstance(error, PermissionError)
        self.assertEqual(left, [])


class TheLockWaitsOutAWindowsAccessDenied(ReadBack):
    """Windows answers "access denied" for a lock file another process is creating or removing at that moment: that is
    waited out like a held lock. Where it lasts the whole wait, or on any other system, it is refused as before."""

    def taking(self, error_for_open, windows):
        """Take the lock with os.open failing as given; return how many opens were made, or the StoreFailed."""
        opens, real = [], os.open

        def failing(path, *args, **options):
            """Fail the first opens of the lock file, then open it."""
            if not str(path).endswith(".lock"):
                return real(path, *args, **options)
            opens.append(path)
            if error_for_open(len(opens)):
                raise PermissionError(13, "Access is denied")
            return real(path, *args, **options)

        with mock.patch.dict(os.environ, self.env), mock.patch.object(gate_confread_lock, "LOCK_TRIES", 5), mock.patch.object(gate_confread_lock, "LOCK_WAIT", 0), \
                mock.patch.object(gate_confread_lock, "busy", lambda error: windows and isinstance(error, PermissionError)), \
                mock.patch.object(os, "open", failing):
            try:
                with gate_confread_lock.locked():
                    return len(opens)
            except gate_confread_lock.StoreFailed as error:
                return error

    def test_an_access_denied_that_passes_is_waited_out_and_the_lock_is_taken(self):
        self.assertEqual(self.taking(lambda number: number <= 2, windows=True), 3)

    def test_an_access_denied_that_lasts_the_whole_wait_is_refused_naming_the_file(self):
        found = self.taking(lambda number: True, windows=True)
        self.assertIsInstance(found, gate_confread_lock.StoreFailed)
        self.assertIn("cannot be opened", found.why)

    def test_where_it_is_not_windows_the_first_access_denied_is_refused_at_once(self):
        found = self.taking(lambda number: number <= 2, windows=False)
        self.assertIsInstance(found, gate_confread_lock.StoreFailed)
        self.assertIn("cannot be opened", found.why)

    def test_busy_is_an_access_denied_on_windows_only(self):
        with mock.patch.object(os, "name", "nt"):
            self.assertTrue(gate_confread_lock.busy(PermissionError(13, "x")))
            self.assertFalse(gate_confread_lock.busy(FileNotFoundError(2, "x")))
        with mock.patch.object(os, "name", "posix"):
            self.assertFalse(gate_confread_lock.busy(PermissionError(13, "x")))


class WhenTheFirstSightCannotBeRecorded(ReadBack):
    """A first sight that cannot be recorded never passes: the lock is a folder, a pipe, or held too long."""

    def lock(self):
        """Return where the baseline's lock file would be."""
        return os.path.join(self.home, gate_confread.BASELINE + ".lock")

    def refused_as_could_not_check(self):
        """Assert the stage end exits 2 and the hook refuses, naming that nothing is checked."""
        code, _ = self.stage_end()
        self.assertEqual(code, 2)
        answer = self.hook("ls", self.repo) or ""
        self.assertIn("refused", answer)
        self.assertFalse(os.path.exists(os.path.join(self.home, gate_confread.BASELINE)))

    def test_a_folder_at_the_lock_name_refuses(self):
        """mkdir <home>/config-baseline.json.lock: refused at once, never waited for, never taken over."""
        os.makedirs(self.lock())
        self.refused_as_could_not_check()
        self.assertTrue(os.path.isdir(self.lock()))

    def test_a_pipe_at_the_lock_name_refuses_and_does_not_hang(self):
        """mkfifo <home>/config-baseline.json.lock: opening it would block; it is not opened."""
        os.makedirs(self.home, exist_ok=True)
        helpers.mkfifo(self.lock())
        started = __import__("time").time()
        self.refused_as_could_not_check()
        self.assertLess(__import__("time").time() - started, 10)

    def test_the_refusal_names_the_path_and_the_remedy_on_one_line(self):
        """The lock or the baseline that stopped the first sight is named, with who clears it, in one line."""
        os.makedirs(self.lock())
        loop_gate.known.cache_clear()
        err = io.StringIO()
        with mock.patch.dict(os.environ, self.env), contextlib.redirect_stderr(err):
            self.assertEqual(loop_gate.main(["check", "commit", "--repo", self.repo]), 2)
        line = err.getvalue().strip()
        self.assertEqual(len(line.splitlines()), 1, line)
        self.assertIn(self.lock(), line)
        self.assertIn("a person removes it", line)
        answer = self.hook("ls", self.repo) or ""
        self.assertIn(json.dumps(self.lock())[1:-1], answer)  # the hook's answer is JSON: a backslash is written twice
        os.rmdir(self.lock())
        with open(os.path.join(self.home, gate_confread.BASELINE), "w", encoding="utf-8") as handle:
            handle.write("not json")
        refusal = self.stage_end()[1]  # a refusal that names the baseline, not a CannotCheck
        self.assertIn(os.path.join(self.home, gate_confread.BASELINE), refusal)

    def test_a_lock_held_by_another_process_is_waited_for_and_says_to_rerun(self):
        """A live lock past the wait: refused, and the text says to wait and rerun, not that a person removes it."""
        holder = os.open(self.lock(), os.O_RDWR | os.O_CREAT, 0o600) if os.makedirs(self.home, exist_ok=True) is None \
            else None
        self.addCleanup(os.close, holder)
        self.assertTrue(gate_confread.lock_taken(holder))
        loop_gate.known.cache_clear()
        err = io.StringIO()
        with patch_gate("LOCK_TRIES", 5), patch_gate("LOCK_WAIT", 0.01), \
                mock.patch.dict(os.environ, self.env), contextlib.redirect_stderr(err):
            self.assertEqual(loop_gate.main(["check", "commit", "--repo", self.repo]), 2)
        line = err.getvalue().strip()
        self.assertIn(self.lock(), line)
        self.assertIn("held by another process", line)
        self.assertIn("rerun", line)
        self.assertNotIn("removes it", line)

    def test_an_unwritable_marker_folder_says_to_make_the_folder_writable(self):
        """The marker folder cannot be made: the text names that folder and says a person makes it writable."""
        marker_folder = os.path.join(self.home, gate_records.SEEN_DIR)
        real = os.makedirs

        def makedirs(path, *args, **kwargs):
            if os.fspath(path) == marker_folder:
                raise PermissionError(13, "Permission denied", marker_folder)
            return real(path, *args, **kwargs)

        loop_gate.known.cache_clear()
        err = io.StringIO()
        with mock.patch.dict(os.environ, self.env), mock.patch.object(gate_confread.os, "makedirs", makedirs), \
                contextlib.redirect_stderr(err):
            self.assertEqual(loop_gate.main(["check", "commit", "--repo", self.repo]), 2)
        line = err.getvalue().strip()
        self.assertIn(marker_folder, line)
        self.assertIn("makes the folder writable", line)
        self.assertNotIn("removes it", line)

    def test_three_processes_never_hold_the_lock_together(self):
        """The interleaving of the review (B moves a live lock aside, C makes one) cannot happen: nothing is moved.
        Three threads each take the lock, hold it, release it: the log never shows two inside at once."""
        log, errors = [], []
        gate = threading.Barrier(3)

        def worker(name):
            try:
                gate.wait(timeout=10)
                with gate_confread.locked():
                    log.append(("in", name))
                    time.sleep(0.05)
                    log.append(("out", name))
            except Exception as error:  # noqa: BLE001
                errors.append(error)

        with mock.patch.dict(os.environ, self.env):
            threads = [threading.Thread(target=worker, args=(name,)) for name in "ABC"]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)
        self.assertEqual(errors, [])
        self.assertEqual([entry[0] for entry in log], ["in", "out"] * 3, log)
        self.assertEqual([entry[1] for entry in log][0::2], [entry[1] for entry in log][1::2])

    def test_a_held_lock_is_not_lost_when_another_process_finds_it_busy(self):
        """B finds A's lock busy and gives up: A's lock is still held, and the file is where it was."""
        with mock.patch.dict(os.environ, self.env), gate_confread.locked() as path:
            before = os.lstat(path)
            with patch_gate("LOCK_TRIES", 3), patch_gate("LOCK_WAIT", 0.01):
                with self.assertRaises(gate_confread.StoreFailed):
                    with gate_confread.locked():
                        self.fail("two holders")
            self.assertEqual(os.lstat(path).st_ino, before.st_ino)
            third = os.open(path, os.O_RDWR)
            try:
                self.assertFalse(gate_confread.lock_taken(third))  # still A's
            finally:
                os.close(third)

    def test_a_live_lock_that_looks_old_is_never_taken_from_its_holder(self):
        """The review's interleaving: a lock old enough to look stale is in fact held (A is slow, not dead). B must not
        move it, remove it or lock it: B refuses, and A still holds the same file."""
        with mock.patch.dict(os.environ, self.env), gate_confread.locked() as path:
            old = time.time() - 3600
            os.utime(path, (old, old))
            before = os.lstat(path)
            with patch_gate("LOCK_TRIES", 3), patch_gate("LOCK_WAIT", 0.01):
                with self.assertRaises(gate_confread.StoreFailed):
                    with gate_confread.locked():
                        self.fail("a lock that is held was taken")
            self.assertEqual(os.lstat(path).st_ino, before.st_ino)
            self.assertEqual([name for name in os.listdir(self.home) if ".stale." in name], [])
            third = os.open(path, os.O_RDWR)
            try:
                self.assertFalse(gate_confread.lock_taken(third))
            finally:
                os.close(third)

    def test_a_leftover_plain_lock_file_is_just_locked_and_a_leaked_stale_file_is_removed(self):
        """A killed process leaves a plain file: it holds nothing, the next process locks it. The .stale. file an
        earlier version leaked is cleaned up."""
        os.makedirs(self.home, exist_ok=True)
        old = time.time() - 3600
        for name in (self.lock(), self.lock() + ".stale.123"):
            open(name, "w", encoding="utf-8").close()
            os.utime(name, (old, old))
        self.assertEqual(self.stage_end(), (0, "loop rules: pass before commit\n"))
        self.assertTrue(os.path.isfile(self.lock()))
        self.assertFalse(os.path.exists(self.lock() + ".stale.123"))

    def test_the_hook_refuses_to_make_or_remove_the_lock_name(self):
        """mkdir, mkfifo, touch, rm, mv and a redirect on the lock name are refused as for the baseline."""
        self.start()
        lock = self.lock()
        for command in (f"mkdir {lock}", f"mkfifo {lock}", f"touch {lock}", f"rm -rf {lock}", f"mv {lock} /tmp/x",
                        f"echo x > {lock}", f"cd {self.home} && mkdir config-baseline.json.lock"):
            with self.subTest(command=command):
                self.assertIn("refused", self.hook(command, self.repo) or "allowed")


class GitWithoutPathFormat(ReadBack):
    """git before 2.31 has no --path-format: the common folder is resolved here, not failed open."""

    def test_the_fallback_resolves_the_common_folder_itself(self):
        """The first answer is the old git's usage error; the second, a relative path, is joined to the folder."""
        real = gate_confread.ask

        def old_git(folder, *args):
            if "--path-format=absolute" in args:
                return 129, "", "error: unknown option `path-format=absolute'"
            return real(folder, *args)

        sub = os.path.join(self.repo, "sub")
        os.makedirs(sub)
        with mock.patch.object(gate_confread, "ask", old_git):
            self.assertEqual(gate_confread.readback(self.repo)[0], os.path.join(self.repo, ".git"))
            self.assertEqual(gate_confread.readback(sub)[0], os.path.join(self.repo, ".git"))

    def test_a_failure_that_is_not_the_missing_option_still_fails_closed(self):
        """Any other answer from the old git is an unreadable repo, refused at the stage end."""
        with mock.patch.object(gate_confread, "ask", return_value=(128, "", "fatal: something broke")):
            with self.assertRaises(gate_confread.Unreadable):
                gate_confread.readback(self.repo)
            self.assertTrue(gate_confread.findings(self.repo, lambda folder: True, tree=True))


class PermissionChangesOnTheHome(ReadBack):
    """chmod, chattr, chown, chgrp and setfacl on the loop's home are refused as rm and mv are."""

    def test_each_program_on_each_protected_name_is_refused(self):
        """The baseline, the marker folder and a file in it, the home, a glob, a variable and a recursive change
        above."""
        self.start()
        home = self.home
        marker = os.path.join(home, gate_records.SEEN_DIR, os.listdir(os.path.join(home, gate_records.SEEN_DIR))[0])
        names = (f"{home}/{gate_records.BASELINE}", f"{home}/{gate_records.SEEN_DIR}", marker, home,
                 f"{home}/{gate_records.SEEN}")
        commands = []
        for name in names:
            commands += [f"chmod 000 {name}", f"chmod -R a-rx {name}", f"chattr +i {name}", f"chown root {name}",
                         f"chgrp root {name}", f"setfacl -m u:nobody:--- {name}", f"setfacl -R -b {name}"]
        commands += [f"cd {home} && chmod 000 config-b*", "chmod 000 $ENGINEERING_LOOP_HOME/config-baseline.json",
                     f"chmod -R 000 {os.path.dirname(home)}"]
        for command in commands:
            with self.subTest(command=command):
                self.assertIn("refused", self.hook(command, self.repo) or "allowed")

    def test_globs_that_can_name_the_lock_are_refused_as_they_are_for_the_baseline(self):
        """The lock is there only while a reading is written: a pattern is matched against the names, not the disk."""
        self.start()
        home = self.home
        for pattern in ("config-baseline.json.l*", "config-baseline.json.lo[c]k", "config-baseline.json.lock",
                        "config-baseline.j*", "*.lock", "config-b*", "config-baseline.json.?ock",
                        "config-baseline.json.{lock,x}"):
            for template in ("rm {h}/{p}", "cd {h} && rm {p}", "chmod 000 {h}/{p}", "mv {h}/{p} /tmp/x",
                             "cd {h}; chattr +i {p}"):
                command = template.format(h=home, p=pattern)
                with self.subTest(command=command):
                    self.assertIn("refused", self.hook(command, self.repo) or "allowed")

    def test_ordinary_permission_changes_are_allowed(self):
        """Ordinary changes of a work tree and of a work checkout kept below the loop home: 0 refused."""
        work = os.path.join(self.home, "work-checkout")
        os.makedirs(work)
        commands = (f"chmod +x {work}/run.sh", f"chmod -R u+w {work}", "chmod +x scripts/run.sh", "chmod 644 README.md",
                    "chmod -R u+w src", "chown -R user src",
                    "chmod 755 .git/hooks/pre-commit", "chmod -R u+w .", "chattr +i notes.txt", "setfacl -m u:x:r src",
                    "chgrp staff docs")
        self.start()
        refused = [command for command in commands if self.hook(command, self.repo)]
        self.assertEqual(refused, [], f"{len(refused)} of {len(commands)} refused")


class WorktreesShareOneBaseline(ReadBack):
    """The config is shared by the worktrees of a repo, so the baseline is keyed by the common git folder."""

    def test_a_worktree_added_before_the_tamper_is_not_a_first_sight(self):
        """Seen from the main folder, tampered, then read from the worktree: refused, naming the common folder."""
        self.start()
        wt = os.path.join(self.away, "wt-before")
        self.addCleanup(lambda: __import__("shutil").rmtree(wt, ignore_errors=True))
        self.git("worktree", "add", "-q", "--detach", wt)
        self.config("core.hooksPath", "/evil")
        with mock.patch.dict(os.environ, self.env):
            found = gate_confread.findings(wt, lambda folder: True)
        self.assertEqual(len(found), 1, found)
        self.assertIn("core.hookspath", found[0].lower())
        self.assertIn(os.path.join(self.repo, ".git"), found[0])

    def test_a_worktree_added_after_the_tamper_is_not_a_first_sight(self):
        """Seen, tampered, a worktree added, and the worktree is the first folder read afterwards: still refused."""
        self.start()
        self.config("core.hooksPath", "/evil")
        wt = os.path.join(self.away, "wt-after")
        self.addCleanup(lambda: __import__("shutil").rmtree(wt, ignore_errors=True))
        self.git("worktree", "add", "-q", "--detach", wt)
        with mock.patch.dict(os.environ, self.env):
            found = gate_confread.findings(wt, lambda folder: True)
            self.assertEqual(len(found), 1, found)
            self.assertEqual(list(gate_confread.load_baseline()[0]), [os.path.join(self.repo, ".git")])

    def test_one_baseline_and_one_marker_for_the_repo_and_its_worktrees(self):
        """First sight from a worktree records the common folder; the main folder then reads the same record."""
        wt = os.path.join(self.away, "wt-first")
        self.addCleanup(lambda: __import__("shutil").rmtree(wt, ignore_errors=True))
        self.git("worktree", "add", "-q", "--detach", wt)
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(gate_confread.findings(wt, lambda folder: True), [])
            self.assertEqual(gate_confread.findings(self.repo, lambda folder: True), [])
            self.assertEqual(list(gate_confread.load_baseline()[0]), [os.path.join(self.repo, ".git")])
        self.assertEqual(len(os.listdir(os.path.join(self.home, gate_records.SEEN_DIR))), 1)


if __name__ == "__main__":
    unittest.main()
