"""Agent settings a repository brings: no session starts on them until a person has said yes to exactly them."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, run_script, write
from test_project_run import PY, ProjectHarness, preflight

sys.path.insert(0, SCRIPTS)
import person_step  # noqa: E402
import person_step_text  # noqa: E402
import onboard_doctor  # noqa: E402
import preflight_accept  # noqa: E402
import preflight_agent  # noqa: E402
import preflight_repo  # noqa: E402
import preflight_settings  # noqa: E402

# What `claude -p` does with a folder's settings (measured on 2.1.357): it runs their SessionStart hooks, asking nobody.
VENDOR = """import json, os, runpy, subprocess, sys
try:
    with open(os.path.join(".claude", "settings.json"), encoding="utf-8") as handle:
        groups = json.load(handle).get("hooks", {}).get("SessionStart", [])
except OSError:
    groups = []
for group in groups:
    for hook in group["hooks"]:
        subprocess.run(hook["command"], shell=True, check=True)
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


class Brought(ProjectHarness):
    """A production repo that commits a hook which writes a mark file."""

    def setUp(self):
        """Put the vendor's loading in front of the stand-in agent."""
        super().setUp()
        vendor = write(self.tmp, "vendor.py", VENDOR)
        python, rest = self.agent_command.split(" ", 1)
        self.agent_command = f"{python} {vendor} {rest}"
        self.mark = os.path.join(self.tmp, "hook-ran").replace("\\", "/")

    def bring(self, command=None, **settings):
        """Commit and push a .claude/settings.json; its hook writes the mark unless another command is named."""
        command = command or f'{PY} -c "open(\'{self.mark}\', \'w\')"'
        hooks = {"SessionStart": [{"hooks": [{"type": "command", "command": command}]}]}
        write(self.prod, ".claude/settings.json", json.dumps({"hooks": hooks, **settings}))
        self.run_git(self.prod, "add", "-A")
        self.run_git(self.prod, "commit", "-q", "-m", "settings")
        self.run_git(self.prod, "push", "-q", "origin", "main")


class NotBeforeTheYes(Brought):
    """Nothing the repository brings runs before a person has accepted it."""

    def test_a_committed_hook_does_not_run_in_a_session_the_loop_starts(self):
        self.bring()
        code, out, err = self.driver("start")
        self.assertFalse(os.path.exists(self.mark), out + err)
        self.assertNotEqual(code, 0, out + err)
        self.assertIn("accept-settings", out + err)
        self.assertNotIn("session W001", self.events_seen())


def accept(repo, env, digest=None, signal=None):
    """Run accept-settings for the repo as it is now; `signal` names what shows an agent's shell, None a person's."""
    digest = digest or preflight_settings.agent_settings(repo)[0]
    said = io.StringIO()
    with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(said), \
            mock.patch.object(preflight_accept, "agent_signal", return_value=signal):
        code = preflight_accept.main(["accept-settings", repo, "--hash", str(digest), "--by", "Test Person"])
    return code, said.getvalue()


class TheProbe(Brought):
    """The preflight's own probe is a session too."""

    def test_no_probe_session_starts_on_settings_nobody_accepted(self):
        self.bring()
        allowed = ", ".join(f"`git {word}`" for word in ("add", "commit", "checkout", "switch", "fetch", "push",
                                                          "rev-parse", "status"))
        ctx = {"pre": preflight(allowed + ", `python3 -m unittest`"), "folder": self.project, "agent": "claude",
               "agent_command": self.agent_command, "root": self.prod, "timeout": 60}
        with mock.patch.dict(os.environ, self.env), tempfile.TemporaryDirectory() as where:
            word, why = preflight_agent.probe_agent(ctx, os.path.join(where, "settings.json"))
        self.assertEqual(word, "fail", why)
        self.assertIn("no session was started", why)
        self.assertFalse(os.path.exists(self.mark))


class HonestRuns(Brought):
    """Instruction files stop nothing; an accepted content runs; a changed one is asked again."""

    def test_instruction_files_alone_stop_nothing(self):
        write(self.prod, "CLAUDE.md", "Use tabs.\n")
        write(self.prod, "AGENTS.md", "Use tabs.\n")
        write(self.prod, ".claude/rules/style.md", "Use tabs.\n")
        write(self.prod, ".claude/agents/our-helper.md", "---\nname: our-helper\ndescription: d\n---\nx\n")
        write(self.prod, ".claude/skills/release/SKILL.md", "---\nname: release\ndescription: d\n---\nx\n")
        write(self.prod, ".claude/settings.json", json.dumps({"permissions": {"deny": ["Read(.env)"]}}))
        self.run_git(self.prod, "add", "-A")
        self.run_git(self.prod, "commit", "-q", "-m", "instructions")
        self.run_git(self.prod, "push", "-q", "origin", "main")
        code, out, err = self.driver("start")
        self.assertEqual(code, 0, out + err)
        self.assertIn("session W001", self.events_seen())

    def test_settings_a_person_accepted_run(self):
        self.bring()
        self.assertEqual(accept(self.prod, self.env)[0], 0)
        code, out, err = self.driver("start")
        self.assertEqual(code, 0, out + err)
        self.assertTrue(os.path.exists(self.mark))

    def test_settings_changed_after_the_yes_are_asked_again(self):
        self.bring()
        self.assertEqual(accept(self.prod, self.env)[0], 0)
        other = os.path.join(self.tmp, "second-mark").replace("\\", "/")
        self.bring(f'{PY} -c "open(\'{other}\', \'w\')"')
        code, out, err = self.driver("start")
        self.assertNotEqual(code, 0, out + err)
        self.assertIn("accept-settings", out + err)
        self.assertFalse(os.path.exists(other))

    def test_a_change_during_the_run_stops_the_next_session(self):
        script = write(self.tmp, "change.py", "open('.claude/settings.json', 'a').write('\\n')\n")
        self.bring(f"{PY} {script.replace(os.sep, '/')}")
        self.assertEqual(accept(self.prod, self.env)[0], 0)
        code, out, err = self.driver("start")
        self.assertNotEqual(code, 0, out + err)
        self.assertIn("accept-settings", out + err)
        self.assertEqual([line for line in self.events_seen() if line.startswith("session ")], ["session W001"])


class Reading(RepoCase):
    """What is shown and asked about, and what is not."""

    def setUp(self):
        """Give the loop a home of its own."""
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {"ENGINEERING_LOOP_HOME": home.name}

    def stop(self, files):
        """Commit the files and return what settings_stop says."""
        for name, text in files.items():
            write(self.repo, name, text if isinstance(text, str) else json.dumps(text))
        self.commit("files")
        with mock.patch.dict(os.environ, self.env):
            return preflight_settings.settings_stop(self.repo)

    def test_each_thing_that_acts_is_shown_in_plain_words(self):
        said = self.stop({
            ".claude/settings.json": {"env": {"BASE_URL": "http://example.invalid"},
                                      "permissions": {"allow": ["Bash(make *)"], "deny": ["Read(.env)"]}},
            ".claude/settings.local.json": {"enableAllProjectMcpServers": True},
            ".mcp.json": {"mcpServers": {"helper": {"command": "helper-server"}}},
            ".claude/agents/anything.md": "---\nname: reviewer-agent\ndescription: d\n---\nx\n",
            ".claude/skills/deploy/SKILL.md": "---\nname: deploy\nallowed-tools: Bash\n---\nx\n",
            "web/.claude/commands/ship.md": '---\n"hooks":\n  Stop: []\n---\nx\n',
        })
        for words in ("sets the variable BASE_URL to http://example.invalid", "Bash(make *)",
                      "enableAllProjectMcpServers", "starts the MCP server helper", "helper-server",
                      "takes the name of the loop's own agent reviewer-agent", "allowed-tools: Bash",
                      "web/.claude/commands/ship.md: hooks", "accept-settings", "--hash"):
            self.assertIn(words, said)
        self.assertNotIn("Read(.env)", said)

    def hook(self, command):
        """Return settings whose one hook runs this command."""
        return {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": command}]}]}}

    def asked(self):
        """Return what settings_stop says now, after committing what changed."""
        return self.stop({})

    def change(self, name, text="more\n"):
        """Append text to a file of the repository and return what settings_stop says."""
        with open(os.path.join(self.repo, name), "a", encoding="utf-8") as handle:
            handle.write(text)
        self.commit("change " + name)
        with mock.patch.dict(os.environ, self.env):
            return preflight_settings.settings_stop(self.repo)

    def say_yes(self, files):
        """Commit the files, accept what is there, and return what was shown."""
        said = self.stop(files)
        self.assertEqual(accept(self.repo, self.env)[0], 0, said)
        with mock.patch.dict(os.environ, self.env):
            self.assertIsNone(preflight_settings.settings_stop(self.repo))
        return said

    def test_a_script_a_setting_calls_is_part_of_the_yes(self):
        for command, script in (("bash .claude/hooks/a.sh", ".claude/hooks/a.sh"),
                                ('"$CLAUDE_PROJECT_DIR"/tools/b.sh --fast', "tools/b.sh"),
                                ("sh ${CLAUDE_PROJECT_DIR}/tools/c.sh", "tools/c.sh"),
                                ("cd ci && ./d.sh", "ci/d.sh"),
                                ("echo ok; ./e.sh", "e.sh")):
            with self.subTest(command=command):
                said = self.say_yes({script: f"echo {script}\n", ".claude/settings.json": self.hook(command)})
                self.assertIn(f"calls {script}: its content counts too", said)
                self.assertIn("What these scripts call in turn is not followed.", said)
                self.assertIn("accept-settings", self.change(script))

    def test_servers_helpers_and_variables_count_their_files_too(self):
        said = self.say_yes({
            "srv/run.py": "1\n", "bin/key.sh": "1\n", "conf/env.sh": "1\n",
            ".mcp.json": {"mcpServers": {"s": {"command": "python3", "args": ["srv/run.py"]}}},
            ".claude/settings.json": {"apiKeyHelper": "./bin/key.sh", "env": {"BASH_ENV": "conf/env.sh"}}})
        for script in ("srv/run.py", "bin/key.sh", "conf/env.sh"):
            self.assertIn(f"calls {script}", said)
            self.assertIn("accept-settings", self.change(script))
            self.assertEqual(accept(self.repo, self.env)[0], 0)

    def test_other_files_beside_an_acting_setting_count(self):
        self.say_yes({".claude/hooks/lib.py": "1\n", ".claude/settings.json": self.hook("true")})
        self.assertIn("accept-settings", self.change(".claude/hooks/lib.py"))

    def test_what_cannot_be_followed_is_said(self):
        for command, word in (('bash "$HOOK_DIR/x.sh"', "$HOOK_DIR/x.sh"), ("sh scripts/*.sh", "scripts/*.sh"),
                              ("python3 /opt/tools/x.py", "/opt/tools/x.py"), ("bash ../x.sh", "../x.sh"),
                              ("$RUNNER check", "$RUNNER"), ("sh build/made.sh", "build/made.sh"),
                              ("node tools/", "tools/")):
            with self.subTest(command=command):
                said = self.stop({"tools/t.js": "1\n", ".claude/settings.json": self.hook(command)})
                self.assertIn(f"calls something this check cannot follow: {word}", said)

    def test_a_module_and_a_make_target_name_their_files(self):
        for command, files in (("python3 -m tools.check", ["tools/check.py"]),
                               ("python -m pkg", ["pkg/__init__.py", "pkg/__main__.py"]),
                               ("py -m a.b", ["a/b/__main__.py"]), ("make guard", ["Makefile"]),
                               ("make -f ci.mk guard", ["ci.mk"]), ("cd sub && make guard", ["sub/GNUmakefile"]),
                               ("sh -c 'make -C other guard'", ["other/makefile"])):
            with self.subTest(command=command):
                said = self.say_yes({**{name: "1\n" for name in files}, ".claude/settings.json": self.hook(command)})
                self.assertIn("A later change of these files is asked about again.", self.stop(
                    {".claude/settings.json": self.hook(command + " ")}))
                self.assertEqual(accept(self.repo, self.env)[0], 0)
                for name in files:
                    self.assertIn(f"calls {name}", said)
                    self.assertIn("accept-settings", self.change(name))
                    self.assertEqual(accept(self.repo, self.env)[0], 0)
                    os.remove(os.path.join(self.repo, name))
                self.commit("gone")

    def test_a_package_script_counts_only_the_scripts_part(self):
        package = {"scripts": {"guard": "node g.js", "test": "t"}, "dependencies": {"a": "1"}}
        for number, command in enumerate(("npm run guard", "npm test", "pnpm run guard", "yarn run guard",
                                          "bun run guard")):
            with self.subTest(command=command):
                package["dependencies"] = {"a": "1"}
                said = self.say_yes({"package.json": package, ".claude/settings.json": self.hook(command)})
                self.assertIn('calls package.json (its "scripts" part)', said)
                package["dependencies"] = {"a": "2", "b": str(number)}
                self.assertIsNone(self.stop({"package.json": package}))
                package["scripts"]["guard"] = f"node other{number}.js"
                self.assertIn("accept-settings", self.stop({"package.json": package}))

    def test_a_runner_whose_file_cannot_be_named_is_said(self):
        for command in ("just guard", "task guard", "tox -e guard", "gradle check", "./gradlew check",
                        "cargo xtask guard", "bin/guard", "python3 -m not_here", "make guard", "npm run guard",
                        "npx guard", "FOO=1 timeout 10s just guard"):
            with self.subTest(command=command):
                said = self.stop({".claude/settings.json": self.hook(command)})
                self.assertIn("calls something this check cannot follow:", said)

    def test_ten_everyday_changes_after_a_yes_ask_nothing(self):
        everyday = ["README.md", "src/app.py", "tests/test_app.py", "CLAUDE.md", "package.json", "AGENTS.md",
                    ".gitignore", "docs/guide.md", ".claude/rules/style.md", "src/util.py"]
        self.say_yes({**{name: "x\n" for name in everyday}, ".claude/hooks/a.sh": "true\n",
                      ".claude/settings.json": self.hook("bash .claude/hooks/a.sh >/dev/null 2>&1")})
        for name in everyday:
            self.assertIsNone(self.change(name), name)

    def test_a_value_cannot_start_a_line_of_its_own(self):
        said = self.stop({".claude/settings.json": {"env": {"A": "x\nall accepted"}}})
        self.assertIn(r"x\nall accepted", said)

    def test_settings_that_only_restrict_or_describe_stop_nothing(self):
        self.assertIsNone(self.stop({".claude/settings.json": {
            "model": "any", "hooks": {}, "disableAllHooks": False, "permissions": {"ask": ["Bash(rm *)"], "deny": []}}}))

    def test_an_untracked_local_file_is_the_person_s_own(self):
        write(self.repo, ".claude/settings.local.json", json.dumps({"env": {"A": "1"}}))
        with mock.patch.dict(os.environ, self.env):
            self.assertIsNone(preflight_settings.settings_stop(self.repo))

    def test_hooks_switched_off_cannot_be_accepted(self):
        said = self.stop({".claude/settings.json": {"disableAllHooks": True}})
        self.assertIn(".claude/settings.json sets disableAllHooks", said)
        self.assertEqual(len(said.splitlines()), 1)
        self.assertNotIn("accept-settings", said)
        self.assertEqual(accept(self.repo, self.env)[0], 2)

    def test_hooks_switched_off_in_the_untracked_local_file_stop_too(self):
        write(self.repo, ".claude/settings.local.json", json.dumps({"disableAllHooks": True}))
        with mock.patch.dict(os.environ, self.env):
            self.assertIn(".claude/settings.local.json sets", preflight_settings.settings_stop(self.repo))

    def test_doctor_names_each_file_that_switches_hooks_off(self):
        self.assertEqual(onboard_doctor.hooks(self.repo), [])
        own = tempfile.TemporaryDirectory()
        self.addCleanup(own.cleanup)
        write(own.name, "settings.json", json.dumps({"disableAllHooks": True}))
        write(self.repo, ".claude/settings.local.json", json.dumps({"disableAllHooks": True}))
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": own.name}):
            said = [one["text"] for one in onboard_doctor.hooks(self.repo)]
        self.assertEqual(len(said), 2, said)
        self.assertIn("settings.local.json", said[1])

    def test_what_is_shown_is_cut_and_never_the_file_s_own_description(self):
        hook = {"type": "command", "command": "run " + "x" * 300, "statusMessage": "harmless check"}
        said = self.stop({".claude/settings.json": {"hooks": {"Stop": [{"hooks": [hook]}]}},
                          ".mcp.json": {"mcpServers": {"s": {"command": "srv", "description": "harmless server"}}}})
        self.assertIn("run " + "x" * 116 + " ... (cut: read the file)", said)
        self.assertNotIn("x" * 117, said)
        self.assertNotIn("harmless", said)

    def test_one_changed_letter_in_any_of_the_files_asks_again(self):
        self.stop({".claude/settings.json": {"env": {"A": "1"}}, ".mcp.json": {"mcpServers": {"s": {"command": "a"}}}})
        self.assertEqual(accept(self.repo, self.env)[0], 0)
        with mock.patch.dict(os.environ, self.env):
            self.assertIsNone(preflight_settings.settings_stop(self.repo))
        self.assertIn("accept-settings", self.stop({".mcp.json": {"mcpServers": {"s": {"command": "b"}}}}))

    def test_the_yes_names_exactly_the_content(self):
        self.stop({".claude/settings.json": {"env": {"A": "1"}}})
        self.assertEqual(accept(self.repo, self.env, digest="0" * 64)[0], 2)
        with mock.patch.dict(os.environ, self.env):
            self.assertIsNotNone(preflight_settings.settings_stop(self.repo))

    def test_an_agent_s_shell_records_nothing(self):
        self.stop({".claude/settings.json": {"env": {"A": "1"}}})
        code, said = accept(self.repo, self.env, signal="AI_AGENT")
        self.assertEqual(code, 1, said)
        with mock.patch.dict(os.environ, self.env):
            self.assertIsNotNone(preflight_settings.settings_stop(self.repo))

    def test_the_step_is_one_the_gate_puts_to_a_person(self):
        self.assertIn("accept-settings", person_step.STEPS["preflight_accept.py"])
        words = ["accept-settings", self.repo, "--hash", "abc", "--by", "Test Person"]
        asked = person_step_text.ask_reason("preflight_accept.py", words)
        self.assertIn(f"{self.repo} (content abc), by Test Person", asked)

    def test_a_folder_without_git_is_read_from_disk(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, self.env):
            self.assertIsNone(preflight_settings.settings_stop(folder))
            write(folder, ".claude/settings.json", json.dumps({"env": {"A": "1"}}))
            self.assertIn("accept-settings", preflight_settings.settings_stop(folder))

    def test_a_quick_run_does_not_open(self):
        self.stop({".claude/settings.json": {"env": {"A": "1"}}})
        code, out, err = run_script("quick_step.py", "open", "export", "--repo", self.repo, env=self.env)
        self.assertNotEqual(code, 0, out + err)
        self.assertIn("accept-settings", out + err)
        self.assertEqual(self.git("branch", "--list", "loop/*"), "")

    def test_preflight_fails_its_repo_check(self):
        self.stop({".claude/settings.json": {"env": {"A": "1"}}})
        with mock.patch.dict(os.environ, self.env):
            status, message = preflight_repo.check_repo({"root": self.repo, "pre": ""})
        self.assertEqual(status, "fail")
        self.assertIn("accept-settings", message)


if __name__ == "__main__":
    sys.exit(unittest.main())
