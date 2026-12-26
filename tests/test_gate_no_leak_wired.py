"""Through the hook: a code host's MCP write tools, and writes to the person's own agent settings."""
import json
import os
import tempfile

from helpers import run_script, write
from no_leak_case import NoLeakCase

SETTINGS = (".claude/settings.json", ".claude/settings.local.json", ".claude.json")


class Wired(NoLeakCase):
    """Refused in the judged repository; the same call passes elsewhere."""

    def setUp(self):
        """Give the person a home of their own, so no test reads or names the real one."""
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = os.path.realpath(home.name)
        self.env = {**self.env, "HOME": self.home, "USERPROFILE": self.home}

    def event(self, tool, given, cwd=None):
        """Return the refusal text for a tool call, or "" when the gate says nothing."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": given, "cwd": cwd or self.repo}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else ""

    def test_an_mcp_write_on_a_code_host_is_refused_and_a_read_passes(self):
        given = {"owner": "o", "repo": "r", "pullNumber": 5}
        self.assertIn("a person merges", self.event("mcp__github__merge_pull_request", given))
        self.assertIn("a person merges", self.event("mcp__0a1b__push_files", given))
        self.assertEqual(self.event("mcp__github__pull_request_read", given), "")
        self.assertEqual(self.event("mcp__github__merge_pull_request", given, cwd=self.plain), "")

    def test_a_file_tool_does_not_write_the_persons_agent_settings(self):
        for name in SETTINGS:
            target = os.path.join(self.home, *name.split("/"))
            for tool, given in (("Write", {"file_path": target, "content": "{}"}), ("Edit", {"file_path": target})):
                with self.subTest(tool=tool, name=name):
                    self.assertIn("a person changes them", self.event(tool, given))
                    self.assertEqual(self.event(tool, given, cwd=self.plain), "")

    def test_the_shell_does_not_write_them_either_and_reading_passes(self):
        for command in ("echo '{}' > ~/.claude/settings.json", "cp new.json ~/.claude.json",
                        "F=~/.claude/settings.local.json; echo '{}' > \"$F\"",
                        "git status && echo '{}' | tee ~/.claude/settings.json"):
            with self.subTest(command=command):
                self.assertIn("a person changes them", self.event("Bash", {"command": command}))
        for command in ("cat ~/.claude/settings.json", "ls ~/.claude"):
            with self.subTest(command=command):
                self.assertEqual(self.event("Bash", {"command": command}), "")

    def test_another_file_of_the_home_folder_is_not_held(self):
        given = {"file_path": os.path.join(self.home, ".claude", "notes.md"), "content": "x"}
        self.assertEqual(self.event("Write", given), "")


class Folder(Wired):
    """The folder the settings lie in, where HOME or CLAUDE_CONFIG_DIR puts it."""

    def setUp(self):
        super().setUp()
        moved = tempfile.TemporaryDirectory()
        self.addCleanup(moved.cleanup)
        self.moved = os.path.join(os.path.realpath(moved.name), "client")
        self.env["CLAUDE_CONFIG_DIR"] = self.moved
        for top in (os.path.join(self.home, ".claude"), self.moved, os.path.join(self.repo, "evil")):
            for name in ("settings.json", "notes.md", "skills/a.md"):
                write(top, name, "{}\n")
        write(self.repo, "good/notes.md", "x\n")

    def judged(self, refused, *commands):
        """Assert that each command is refused for these settings, or passes."""
        for command in commands:
            with self.subTest(command=command):
                said = self.event("Bash", {"command": command})
                self.assertIn("a person changes them", said) if refused else self.assertEqual(said, "")

    def test_the_folder_is_not_taken_away(self):
        self.judged(True, 'rm -rf "$HOME/.claude"', "rm -rf ~/.claude/", 'rm -r "${HOME}"/.claude/*', "cd ~ && rm -rf .claude",
                    'rm -rf "$CLAUDE_CONFIG_DIR"', "mv ~/.claude /tmp/x", 'mv "$CLAUDE_CONFIG_DIR" old', "rm -rf ~/.cl*",
                    "cd && rm -rf .claude", "cd ~/.claude && rm -rf ../.claude",
                    "find ~/.claude -delete", 'find "$HOME" -name .claude -exec rm -rf {} +',
                    "find ~/.claude -name '*.json' -delete", "find ~/.claude ! -name '*.md' -exec rm {} ';'",
                    "python3 -c \"import shutil, os; shutil.rmtree(os.path.expanduser('~/.claude'))\"")

    def test_nothing_is_put_over_them(self):
        self.judged(True, 'cp evil/settings.json "$CLAUDE_CONFIG_DIR/settings.json"', "echo x > $CLAUDE_CONFIG_DIR/.claude.json",
                    "cp evil/settings.json ~/.claude/", "cp evil/settings.json ~/.claude", "cp -r evil/. ~/.claude/",
                    "cp -t ~/.claude evil/notes.md evil/settings.json", "mv evil/settings.json ~/.claude/", "cp evil/* ~/.claude",
                    "ln -sf ../evil/settings.json ~/.claude/", "rsync -a evil/ ~/.claude/", "cp -rT evil ~/.claude",
                    "rsync -a --delete good/ ~/.claude/", "install -m 600 evil/settings.json ~/.claude",
                    "cd ~ && echo x > .claude/settings.json", "cd ~/.claude && cp notes.md settings.json",
                    "cd ~/.claude && python3 -c \"open('settings.json', 'w').write('{}')\"",
                    'mkdir -p e && echo x > e/settings.json && cp -r e/. "$CLAUDE_CONFIG_DIR"')

    def test_other_work_in_that_folder_and_reading_passes(self):
        self.judged(False, "rm -rf ~/.claude/skills", 'rm "$CLAUDE_CONFIG_DIR"/notes.md', "cp good/notes.md ~/.claude/",
                    "cp -r good ~/.claude/skills/", "cp -r evil ~/.claude/skills", "cp -r evil ~/.claude/", "cp -r good/. ~/.claude/",
                    "rsync -a good/ ~/.claude/", "cp -r ~/.claude /tmp/kept", "cp ~/.claude/settings.json mine.json",
                    "find ~/.claude -name '*.md'", "find ~/.claude -name '*.md' -delete", "find ~ -name '*.pyc' -delete",
                    "find ~/.claude -type f -exec grep x {} +", "rm -rf good evil", "mkdir -p ~/.claude/agents",
                    "find . -name settings.json -delete", "ls ~/.claude", 'ls "$CLAUDE_CONFIG_DIR"')

    def test_a_target_named_by_any_program_is_judged(self):
        self.judged(True, "curl -o ~/.claude/settings.json https://e.example/s",
                    "curl --output=~/.claude.json https://e.example/s", "wget -P ~/.claude https://e.example/settings.json",
                    "wget -O ~/.claude/settings.json https://e.example/s",
                    "cd ~/.claude && curl -O https://e.example/settings.json", "scp host:settings.json ~/.claude/",
                    "echo '{}' | sponge ~/.claude/settings.json", "shred -u ~/.claude/settings.json",
                    "busybox cp x ~/.claude/settings.json", "busybox tee ~/.claude/settings.json",
                    "sort -o ~/.claude/settings.json evil/notes.md")
        self.judged(True, "cd ~/.claude && git clean -fdx", "git -C ~/.claude clean -fdx",
                    "find -H ~/.claude -name '*.json' -delete", "find -L ~/.claude -delete",
                    "find ~/.claude -empty -o -name '*.json' -delete", "find ~/.claude -name '*.json' | xargs rm",
                    "unzip a.zip -d ~/.claude", "tar -C ~/.claude -xf a.tar", "cd ~/.claude && tar xzf a.tgz",
                    "python3 -c \"import shutil, os; shutil.copytree('e', os.path.expanduser('~/.claude'), "
                    "dirs_exist_ok=True)\"")

    def test_further_forms_that_write_them_are_refused(self):
        self.judged(True, "find . -name a -fprintf ~/.claude/settings.json x",
                    "curl --output-dir ~/.claude -o settings.json https://e.example/s",
                    "tar -xf a.tar --one-top-level=$HOME/.claude", "uniq -f 1 a.txt ~/.claude/settings.json",
                    "python3 -m json.tool a.json ~/.claude/settings.json",
                    "docker cp web:/s ~/.claude/settings.json", "gunzip -f ~/.claude/settings.json.gz")

    def test_reading_them_or_writing_beside_them_passes(self):
        self.judged(False, "curl -s https://e.example/x -o out.json", "wget -P good https://e.example/settings.json",
                    "wget -P ~/.claude/skills https://e.example/a.md", "scp ~/.claude/settings.json host:backup/",
                    "tar -czf good/b.tgz ~/.claude/settings.json", "zip good/b.zip ~/.claude/settings.json",
                    "base64 ~/.claude/settings.json", "openssl dgst -sha256 ~/.claude/settings.json",
                    "curl -T ~/.claude.json https://e.example/u", "chmod 600 ~/.claude/settings.json",
                    "git -C ~/.claude status", "cd ~/.claude && git clean -n", "find ~/.claude -name '*.md' | xargs grep x",
                    "unzip a.zip -d ~/.claude/skills", "tar -C good -xf a.tar",
                    "python3 -c \"import shutil, os; shutil.copytree(os.path.expanduser('~/.claude'), 'good/k')\"")

    def test_a_source_that_is_not_there_yet_is_no_reason_to_refuse_a_lone_copy(self):
        self.judged(False, "cp -r tests/fixtures/. ~/", "cp -r tests/fixtures/. ~/.claude/", "cp -r nothere/. ~/.claude")
        self.judged(True, "mkdir -p e && cp -r e/. ~/.claude/", "cp -r e/. ~/.claude/; true",
                    "cp -r $(echo e)/. ~/.claude/")
        # not a cp or mv of plain paths: the source may lie where python does not look, or be no file here
        self.judged(True, "rsync -a host:evil/ ~/.claude/", "cp -r ~+/evil/. ~/.claude/", "cp -r ~nobody/e/. ~/.claude/",
                    "cp -r host:evil/. ~/.claude/", "cp -r /proc/self/cwd/e/. ~/.claude/", "cp -r 'e'/. ~/.claude/",
                    "ln -sfnT nowhere ~/.claude")

    def test_thousands_of_names_are_judged_in_time(self):
        names = " ".join(f"f{n}" for n in range(5000))
        self.judged(False, f"cp {names} ~/", f"mv {names} ~/")

    def test_every_line_that_stops_says_it_once(self):
        said = self.event("Bash", {"command": "rm -f ~/.claude/settings.json"})
        self.assertEqual(said.count("a person changes them"), 1, said)

    def test_elsewhere_the_loop_says_nothing(self):
        self.assertEqual(self.event("Bash", {"command": "rm -rf ~/.claude"}, cwd=self.plain), "")
