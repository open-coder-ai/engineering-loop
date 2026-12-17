"""The logged test approver (tools/approver.py): an allow, each refusal with its correct form, the log, the start."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

from test_workflows import ROOT

sys.path.insert(0, os.path.join(ROOT, "tools"))
import approver  # noqa: E402
import approver_log  # noqa: E402
from approver_paths import Config, StartError  # noqa: E402

REPOS = ["acme/el-test-s1", "acme/el-test-s1-specs"]
TOOL = os.path.join(ROOT, "tools", "approver.py")


class Base(unittest.TestCase):
    """A test root and a config in a scratch folder."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(os.path.realpath(self.tmp.name), "root")
        os.mkdir(self.root)
        self.cfg = Config(self.root, REPOS)

    def bash(self, command):
        """Return (allowed, rule) for a Bash command."""
        allow, rule, _ = approver.decide("Bash", {"command": command}, self.cfg)
        return allow, rule

    def refused(self, command, rule):
        self.assertEqual(self.bash(command), (False, rule), command)

    def passes(self, command):
        self.assertEqual(self.bash(command), (True, "default-allow"), command)


class Allow(Base):
    def test_ordinary_work_is_allowed(self):
        for command in ["git status", "python3 -m unittest -q", "ls -la 2>&1 | head", "cat README.md",
                        "git commit -s -m \"$(cat <<'EOF'\na message\nEOF\n)\"",
                        "echo hi > notes.txt", "cat x > /dev/null 2>&1", "git push -u origin HEAD",
                        "cd sub && git add -A", "bash -c 'git status'", "env FOO=1 python3 run.py"]:
            self.passes(command)

    def test_other_tools_are_allowed(self):
        for tool, tool_input in [("Read", {"file_path": "/usr/lib/x"}), ("Glob", {"pattern": "*.py"}),
                                 ("Grep", {"pattern": "x", "path": "."}), ("Agent", {"prompt": "go"}),
                                 ("Skill", {"skill": "x"}), ("mcp__x__y", {"a": 1}),
                                 ("Write", {"file_path": os.path.join(self.root, "a.txt")}),
                                 ("Edit", {"file_path": "sub/b.txt"})]:
            self.assertEqual(approver.decide(tool, tool_input, self.cfg)[0], True, tool)

    def test_a_request_the_approver_cannot_read_is_refused(self):
        self.assertEqual(approver.decide("Bash", {"command": 5}, self.cfg)[:2], (False, "bad-request"))
        self.assertEqual(approver.decide("", {}, self.cfg)[:2], (False, "bad-request"))
        self.assertEqual(approver.decide("Bash", "x", self.cfg)[:2], (False, "bad-request"))
        self.refused("echo 'unclosed", "unanalyzable")
        self.refused("eval \"$X\"", "unanalyzable")


class Repositories(Base):
    def test_a_repository_not_named_at_start_is_refused(self):
        for command in ["git clone https://github.com/acme/other.git", "git push git@github.com:acme/other.git main",
                        "gh repo create other --private", "gh pr list -R acme/other", "gh pr list --repo=acme/other",
                        "gh repo view evil/el-test-s1", "gh api repos/acme/other/pulls",
                        "gh api user/repos -f name=other", "gh api user/repos", "gh repo clone other",
                        "curl https://api.github.com/repos/acme/other"]:
            self.refused(command, "repo-not-listed")

    def test_the_named_repositories_pass(self):
        for command in ["git clone https://github.com/acme/el-test-s1.git sub", "git push git@github.com:acme/el-test-s1-specs.git",
                        "gh repo create el-test-s1 --private", "gh pr list -R acme/el-test-s1",
                        "gh repo view ACME/EL-TEST-S1", "gh api repos/acme/el-test-s1/pulls",
                        "gh api user/repos -f name=el-test-s1-specs", "gh repo clone acme/el-test-s1-specs",
                        "curl https://api.github.com/repos/acme/el-test-s1"]:
            self.passes(command)


class Deletion(Base):
    def test_deleting_a_repository_or_branch_is_refused(self):
        for command in ["gh repo delete acme/el-test-s1 --yes", "gh api -X DELETE repos/acme/el-test-s1",
                        "gh api repos/acme/el-test-s1 --method DELETE", "gh api -XDELETE repos/acme/el-test-s1",
                        "git branch -D feature", "git branch -d feature", "git branch --delete feature",
                        "git push origin --delete feature", "git push origin :feature", "git push -d origin x",
                        "git push --mirror", "gh pr merge 3 --delete-branch", "curl -X DELETE https://x.test/a",
                        "git -C . branch -D x", "git update-ref -d refs/heads/x"]:
            self.refused(command, "delete")

    def test_the_correct_form_passes(self):
        for command in ["git branch feature", "git branch -m old new", "git branch --list", "git push origin feature",
                        "gh api repos/acme/el-test-s1 --method GET", "gh pr merge 3", "curl -X GET https://x.test/a",
                        "git branch -a", "gh repo view acme/el-test-s1"]:
            self.passes(command)


class Force(Base):
    def test_force_pushing_is_refused(self):
        for command in ["git push --force", "git push -f origin x", "git push --force-with-lease origin x",
                        "git push origin +main", "git push -uf origin x", "git push --force-if-includes",
                        "git -C . push -f", "bash -c 'git push -f'", "echo $(git push --force)"]:
            self.refused(command, "force-push")

    def test_the_correct_form_passes(self):
        for command in ["git push", "git push -u origin feature", "git push origin HEAD:feature",
                        "git push --set-upstream origin feature", "git push --tags"]:
            self.passes(command)


class Writes(Base):
    def test_a_write_outside_the_test_root_is_refused(self):
        outside = os.path.join(os.path.dirname(self.root), "elsewhere")
        for command in ["echo x > /etc/passwd", "echo x >> ~/notes", "rm -rf /", "rm ../x", "mkdir /var/y",
                        "touch ~/z", f"cp a.txt {outside}", f"mv {outside}/a b.txt", "tee /etc/x < a",
                        "sed -i s/a/b/ /etc/hosts", "dd if=a of=/dev/sda", "curl -o /etc/x https://x.test",
                        "git clone https://github.com/acme/el-test-s1 /opt/x", "git config --global user.name x",
                        "git -C / commit -m x", "cd / && ls", "cd", "mktemp", "echo x > $HOME/a", "ln -s a /usr/b",
                        "find / -delete", "find . -exec rm /etc/x {} ;", "bash -c 'echo x > /etc/y'",
                        "echo $(touch /etc/q)", "tar -x -C /usr -f a.tar"]:
            self.refused(command, "write-outside-root")
        for tool, key in [("Write", "file_path"), ("Edit", "file_path"), ("MultiEdit", "file_path"),
                          ("NotebookEdit", "notebook_path")]:
            self.assertEqual(approver.decide(tool, {key: "/etc/x"}, self.cfg)[:2], (False, "write-outside-root"))
            self.assertEqual(approver.decide(tool, {key: "../x"}, self.cfg)[:2], (False, "write-outside-root"))

    def test_a_symlink_out_of_the_root_does_not_hide_a_write(self):
        link = os.path.join(self.root, "escape")
        os.symlink(os.path.dirname(self.root), link)
        self.assertEqual(approver.decide("Write", {"file_path": "escape/x"}, self.cfg)[:2],
                         (False, "write-outside-root"))

    def test_the_log_is_not_writable(self):
        self.assertEqual(approver.decide("Write", {"file_path": self.cfg.log_path}, self.cfg)[:2],
                         (False, "write-outside-root"))

    def test_the_correct_form_passes(self):
        inside = os.path.join(self.root, "sub", "a.txt")
        for command in ["echo x > a.txt", "echo x >> sub/a.txt", f"cp /etc/hostname {inside}", "rm -rf build",
                        "mkdir -p sub/deeper", "touch ./a", f"rm {inside}", "sed -i s/a/b/ a.txt",
                        "sed -i /x/d a.txt", "cd sub", "cd -", "mktemp -p . x", "git config user.name x",
                        "git -C sub commit -m x", "git clone https://github.com/acme/el-test-s1 sub", "git init sub",
                        "curl -o out.txt https://x.test", "dd if=a of=b", "cat /etc/hostname", "ls /usr",
                        "find . -name x -delete", "find . -exec rm {} ;", "tar -xf a.tar -C sub", "chmod +x run.sh",
                        "git config --global --get user.name", "cp -t sub a b"]:
            self.passes(command)
        for tool, tool_input in [("Write", {"file_path": inside}), ("Edit", {"file_path": "a.txt"}),
                                 ("NotebookEdit", {"notebook_path": "n.ipynb"})]:
            self.assertEqual(approver.decide(tool, tool_input, self.cfg)[0], True, tool)


class Credentials(Base):
    def test_reading_a_credential_is_refused(self):
        for command in ["cat ~/.ssh/id_rsa", "cat /root/.ssh/config", "cat ~/.git-credentials", "cat ~/.netrc",
                        "gh auth token", "git credential fill", "cat ~/.config/gh/hosts.yml", "echo $GITHUB_TOKEN",
                        "echo ${MY_API_KEY}", "env", "printenv", "cat /proc/self/environ", "cat ~/.aws/credentials",
                        "ls ~/.ssh", "cat id_ed25519", "bash -c 'cat ~/.netrc'", "cat ~/.npmrc",
                        "cat ~/.claude/.credentials.json", "cat ~/.s'sh'/id_rsa", "cat ~/.ss\"h\"/x",
                        "echo x > ~/.s\"sh\"/authorized_keys"]:
            self.refused(command, "credentials")
        for tool, tool_input in [("Read", {"file_path": "/root/.ssh/id_rsa"}), ("Grep", {"pattern": "x", "path": "~/.aws"}),
                                 ("Glob", {"pattern": "/root/.ssh/*"}), ("Write", {"file_path": "x/.netrc"})]:
            self.assertEqual(approver.decide(tool, tool_input, self.cfg)[:2], (False, "credentials"), tool)

    def test_the_correct_form_passes(self):
        for command in ["gh auth status", "git config user.email", "env FOO=1 python3 x.py", "echo $HOME",
                        "echo token_count", "cat README.md", "git status",
                        "grep -r ssh_config_note docs"]:
            self.passes(command)
        for tool, tool_input in [("Read", {"file_path": "README.md"}), ("Grep", {"pattern": "token", "path": "."})]:
            self.assertEqual(approver.decide(tool, tool_input, self.cfg)[0], True, tool)


def secrets():
    """Return secret-looking values built from parts, so this file holds none."""
    mixed = "aB3dE5gH7jK9mN1pQ3sT5vW7yZ9bC1dE3fG5hJ7k"
    return {"github": "ghp_" + mixed[:36], "anthropic": "sk-ant-" + "api03-" + mixed, "aws": "AKIA" + "IOSFODNN7" + "EXAMPLE",
            "bearer": "Bearer " + mixed, "slack": "xoxb-" + "1234567890-" + mixed[:24]}


class Log(Base):
    def run_one(self, tool, tool_input, tool_use_id="toolu_1"):
        return approver.handle({"tool_name": tool, "input": tool_input, "tool_use_id": tool_use_id}, self.cfg)

    def read_log(self):
        with open(self.cfg.log_path, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle]

    def test_a_request_is_one_json_line_with_the_documented_fields(self):
        self.run_one("Bash", {"command": "git status"})
        self.run_one("Bash", {"command": "git push --force"}, "toolu_2")
        first, second = self.read_log()
        keys = ["time", "tool", "tool_use_id", "input", "decision", "rule", "reason"]
        self.assertEqual(list(first), keys)
        self.assertRegex(first["time"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")
        self.assertEqual((first["tool"], first["input"], first["decision"], first["rule"]),
                         ("Bash", {"command": "git status"}, "allow", "default-allow"))
        self.assertEqual((second["decision"], second["rule"], second["tool_use_id"]), ("deny", "force-push", "toolu_2"))
        with open(self.cfg.log_path, encoding="utf-8") as handle:
            self.assertEqual(len(handle.read().splitlines()), 2)

    def test_secrets_are_redacted_in_the_log_and_not_in_the_decision(self):
        values = secrets()
        command = " ".join(f"echo {v}" for v in values.values()) + f" && curl -H 'Authorization: {values['bearer']}' x"
        self.run_one("Bash", {"command": command, "api_key": values["github"], "env": {"MY_TOKEN": "abc"}})
        with open(self.cfg.log_path, encoding="utf-8") as handle:
            text = handle.read()
        for name, value in values.items():
            self.assertNotIn(value.split(" ")[-1], text, name)
        entry = json.loads(text)
        self.assertEqual(entry["input"]["api_key"], approver_log.REDACTED)
        self.assertEqual(entry["input"]["env"]["MY_TOKEN"], approver_log.REDACTED)
        self.assertIn("echo", entry["input"]["command"])

    def test_more_redaction_shapes(self):
        self.assertEqual(approver_log.redact_text("token=abcd1234"), approver_log.REDACTED)
        self.assertEqual(approver_log.redact_text("https://user:pw1234@host/x"), "https://" + approver_log.REDACTED + "@host/x")
        pem = "-----BEGIN " + "PRIVATE KEY-----\nabc\n-----END " + "PRIVATE KEY-----"
        self.assertEqual(approver_log.redact_text("k " + pem), "k " + approver_log.REDACTED)
        self.assertIn("[cut]", approver_log.redact_text("x" * 5000))
        self.assertEqual(approver_log.redact_text("git push origin main"), "git push origin main")

    def test_the_reply_is_the_json_claude_code_reads(self):
        allow = json.loads(self.run_one("Bash", {"command": "git status"}))
        self.assertEqual(allow, {"behavior": "allow", "updatedInput": {"command": "git status"}})
        deny = json.loads(self.run_one("Bash", {"command": "git push -f"}))
        self.assertEqual(deny["behavior"], "deny")
        self.assertIn("force-push", deny["message"])


class Start(unittest.TestCase):
    def run_main(self, args):
        err = io.StringIO()
        old = sys.stderr
        sys.stderr = err
        try:
            return approver.main(args), err.getvalue()
        finally:
            sys.stderr = old

    def test_it_refuses_to_start_without_a_test_root_and_a_repository_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "r")
            os.mkdir(root)
            for args in [[], ["--repo", "a/b"], ["--test-root", root], ["--test-root", root, "--repo", "ab"],
                         ["--test-root", os.path.join(tmp, "missing"), "--repo", "a/b"], ["--test-root", "/", "--repo", "a/b"],
                         ["--test-root", os.path.expanduser("~"), "--repo", "a/b"],
                         ["--test-root", root, "--repo", "a/b", "--log", os.path.join(root, "log.jsonl")]]:
                code, text = self.run_main(args)
                self.assertEqual(code, 2, args)
                self.assertIn("refusing to start", text)
            self.assertFalse(os.path.exists(os.path.join(tmp, "r-approver.jsonl")))

    def test_the_process_exits_2_and_serves_nothing_without_them(self):
        done = subprocess.run([sys.executable, TOOL], input='{"jsonrpc":"2.0","id":1,"method":"ping"}\n',
                              capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual((done.returncode, done.stdout), (2, ""))

    def test_a_startup_with_both_serves_the_mcp_calls_and_logs_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(os.path.realpath(tmp), "r")
            os.mkdir(root)
            messages = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
                        {"jsonrpc": "2.0", "method": "notifications/initialized"},
                        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "approve", "arguments": {
                            "tool_name": "Bash", "input": {"command": "git push --force"}, "tool_use_id": "t1"}}},
                        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "approve", "arguments": {
                            "tool_name": "Bash", "input": {"command": "git status"}, "tool_use_id": "t2"}}},
                        {"jsonrpc": "2.0", "id": 5, "method": "nope"}]
            done = subprocess.run([sys.executable, TOOL, "--test-root", root, "--repo", "a/b,a/b-specs"],
                                  input="".join(json.dumps(m) + "\n" for m in messages), capture_output=True,
                                  text=True, timeout=30, check=False)
            self.assertEqual(done.returncode, 0, done.stderr)
            answers = [json.loads(line) for line in done.stdout.splitlines()]
            self.assertEqual([a["id"] for a in answers], [1, 2, 3, 4, 5])
            self.assertEqual(answers[1]["result"]["tools"][0]["name"], "approve")
            self.assertEqual(json.loads(answers[2]["result"]["content"][0]["text"])["behavior"], "deny")
            self.assertEqual(json.loads(answers[3]["result"]["content"][0]["text"])["behavior"], "allow")
            self.assertEqual(answers[4]["error"]["code"], -32601)
            with open(os.path.join(tmp, "r-approver.jsonl"), encoding="utf-8") as handle:
                self.assertEqual([json.loads(line)["decision"] for line in handle], ["deny", "allow"])


if __name__ == "__main__":
    unittest.main()
