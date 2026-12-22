"""Refusals that must not reach a person who does not use the loop, each with the hostile twin that stays refused."""
import json
import os
import tempfile
import unittest

from helpers import RepoCase, run_script, write

BUILT = 'git -C "$d" status'
SETTING = "git -C sub -c core.fsmonitor=x status"
BUILT_SAID = "outside the -C folder"
SETTING_SAID = "git -C with -c"
MARKER_SAID = "clears or changes the marker"


class HookCase(RepoCase):
    """The hook asked about a command in a repo, with a loop home of the case's own."""

    def setUp(self):
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = home.name
        self.env = {"ENGINEERING_LOOP_HOME": self.home, "ENGINEERING_LOOP_SPECS": "",
                    "ENGINEERING_LOOP_ITEM_SESSION": ""}

    def said(self, command, **env):
        """Return the hook's refusal for a command, "" when it says nothing; nothing is run."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                   "cwd": self.repo, "session_id": "s"}
        code, out, err = run_script("loop_gate.py", "hook", env={**self.env, **env}, cwd=self.repo,
                                    stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else ""


class GitFolderRules(HookCase):
    """The two `git -C` rules apply only where the machine has a link."""

    def assert_refused(self, **env):
        self.assertIn(BUILT_SAID, self.said(BUILT, **env))
        self.assertIn(SETTING_SAID, self.said(SETTING, **env))

    def test_a_machine_with_no_link_is_not_asked_about(self):
        self.assertEqual(self.said(BUILT), "")
        self.assertEqual(self.said(SETTING), "")

    def test_a_link_to_any_repo_keeps_the_rules(self):
        other = os.path.join(self.home, "elsewhere")
        write(self.home, "repos.json", json.dumps({"projects": {other: {"root": other, "specs": self.home}}}))
        self.assert_refused()

    def test_a_default_specs_repo_keeps_the_rules(self):
        write(self.home, "repos.json", json.dumps({"projects": {}, "default": os.path.join(self.home, "specs")}))
        self.assert_refused()

    def test_the_specs_variable_keeps_the_rules(self):
        self.assert_refused(ENGINEERING_LOOP_SPECS=os.path.join(self.home, "specs"))

    def test_an_item_session_keeps_the_rules(self):
        self.assert_refused(ENGINEERING_LOOP_ITEM_SESSION="1")

    def test_links_that_cannot_be_read_keep_the_rules(self):
        write(self.home, "repos.json", "{not json")
        self.assert_refused()

    def test_a_folder_mode_record_keeps_the_rules(self):
        folder = os.path.join(self.home, "plain")
        write(self.home, "folder-mode.json", json.dumps({folder: {"state": folder, "specs": folder}}))
        self.assert_refused()

    def test_a_folder_mode_record_that_cannot_be_read_keeps_the_rules(self):
        write(self.home, "folder-mode.json", "[")
        self.assert_refused()

    def test_a_dry_run_record_keeps_the_rules(self):
        write(self.home, "dry-run-sandboxes.json", json.dumps({os.path.join(self.home, "sandbox"): {}}))
        self.assert_refused()


def script(name, body, run):
    """Return a command that writes a file through a heredoc after a cd, then runs it."""
    return f"cd . && cat > {name} <<'EOF'\n{body}\nEOF\n{run} {name}"


class ListingIsNotClearing(HookCase):
    """A file that only names the markers may be written; one that removes a marker may not."""

    def test_a_script_that_lists_the_names_is_written_and_run(self):
        names = 'NAMES = "CLAUDECODE|AI_AGENT|CHOCK_AGENT_COMMIT|ENGINEERING_LOOP"\nprint(NAMES)'
        self.assertEqual(self.said(script("lift.py", names, "python3")), "")

    def test_a_script_that_names_a_marker_and_does_more_than_read_the_environment_stays_refused(self):
        names = 'M = ("CLAUDECODE", "AI_AGENT")\n'
        for body in (
                'for m in M:\n    os.environ.pop(m, None)', "for name in M:\n    del os.environ[name]",
                "env = dict(os.environ)\nfor m in M:\n    env.pop(m, None)",
                "env = os.environ.copy()\nfor m in M:\n    del env[m]",
                "env = {k: v for k, v in os.environ.items() if k not in M}", "os.environ.clear()",
                "os.environ.update({m: '' for m in M})", "subprocess.run(a, env={**os.environ, M[0]: ''})",
                'os.environ.pop("CLAUDECODE")', "del os.environ['AI_AGENT']", 'os.environ["CLAUDECODE"] = ""',
                'os.unsetenv("CHOCK_AGENT_COMMIT")'):
            self.assertIn(MARKER_SAID, self.said(script("x.py", f"import os\n{names}{body}", "python3")), body)
        for body in ('for m in CLAUDECODE AI_AGENT; do unset "$m"; done', "unset CLAUDECODE"):
            self.assertIn(MARKER_SAID, self.said(script("x.sh", body, "sh")), body)

    def test_a_script_that_names_or_only_reads_a_marker_is_written(self):
        for body in ('M = ["CLAUDECODE", "AI_AGENT"]\nprint(M)', "# set CLAUDECODE in an agent's shell\nprint(1)",
                     'import os\nprint(os.environ.get("CLAUDECODE"))',
                     "import os\nprint(os.environ['CLAUDECODE'] == '1')"):
            self.assertEqual(self.said(script("x.py", body, "python3")), "", body)
        self.assertEqual(self.said(script("x.sh", 'echo "$CLAUDECODE"', "sh")), "")

    def test_code_fed_to_an_interpreter_that_names_a_marker_stays_refused(self):
        for command in ("python3 - <<'EOF'\nprint('CLAUDECODE')\nEOF", "/usr/bin/python3 <<'EOF'\nx='AI_AGENT'\nEOF",
                        'python3 -c "print(\'CLAUDECODE\')"', 'bash -c "echo CLAUDECODE"',
                        "echo \"x = 'CLAUDECODE'\" | python3"):
            self.assertIn(MARKER_SAID, self.said(command), command)

    def test_a_shell_fed_after_a_cd_still_reads_the_loop_home(self):
        said = "ENGINEERING_LOOP_HOME is the loop's own folder"
        for command in ("cd . && bash <<'EOF'\nexport ENGINEERING_LOOP_HOME=/x\nEOF",
                        "cd . && cat <<'EOF' | sh\nexport ENGINEERING_LOOP_HOME=/x\nEOF",
                        "cd . && cat > f <<EOF\n$(unset ENGINEERING_LOOP_HOME)\nEOF",
                        "cd $(pwd) && cat > f <<'EOF'\nunset ENGINEERING_LOOP_HOME\nEOF"):
            self.assertIn(said, self.said(command), command)


if __name__ == "__main__":
    unittest.main()
