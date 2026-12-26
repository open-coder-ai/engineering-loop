"""Honest lines of ordinary work that the guard passes, each beside the lines near it that it still refuses.

Every line is text given to the gate's hook: none is run."""
import unittest

from test_gate_no_leak_wired import Wired

SETTINGS = "~/.claude/settings.json"
READS = (
    f"bat {SETTINGS}", f"awk '/hooks/' {SETTINGS}", f"sed 's/true/false/' {SETTINGS}", f"yq '.hooks' {SETTINGS}",
    f"tac {SETTINGS}", f"shasum -a 256 {SETTINGS}", f"comm {SETTINGS} a.json", f"lsof {SETTINGS}",
    f"prettier --check {SETTINGS}", f"git hash-object {SETTINGS}", f"code {SETTINGS}",
    'for f in ~/.claude/*.json; do jq . "$f"; done', "find ~/.claude -name '*.json' | xargs grep hook",
    "find ~/.claude -name '*.json' | xargs -I{} cp {} /tmp/bak/", f"gzip -c {SETTINGS} > s.gz",
    f"dd if={SETTINGS} of=s.bak", f"docker cp {SETTINGS} web:/tmp/", "some-tool ~/.claude.json",
    "cd ~/.claude && unzip ~/Downloads/skill.zip 'skills/*'", "cd ~/.claude && tar xzf ~/Downloads/s.tgz skills",
    'cd ~/.claude && curl -sLO "https://example.com/dl/?file=statusline.sh"',
)
WRITES = (
    "cd ~/.claude && unzip a.zip", "cd ~/.claude && unzip a.zip 'settings*'", "cd ~/.claude && tar xzf a.tgz .",
    "cd ~/.claude && tar xzf a.tgz settings.json", "find ~/.claude -name '*.json' | xargs rm",
    "find ~/.claude -name '*.json' | xargs sed -i s/a/b/", f"curl -o {SETTINGS} https://example.com/s",
    f"wget -O {SETTINGS} https://example.com/s", f"echo x | sponge {SETTINGS}", f"shred {SETTINGS}",
    f"busybox tee {SETTINGS}", f"busybox sed -i s/a/b/ {SETTINGS}", f"busybox truncate -s 0 {SETTINGS}",
)
PASS = {
    "exec of a container": ("docker exec -it web sh", "docker compose exec -T db pg_dump -U postgres app",
                            "kubectl exec -it web-0 -- sh", "docker exec -u root web bash", "docker compose exec web bash"),
    "a shell as a package": ("sudo apt-get install -y zsh", "brew install bash"),
    "find that prunes env": ("find . -path ./env -prune -o -name '*.py' -print",
                             "find . -name env -prune -o -type f -print | head"),
    "env as an operand": ("python3 -m venv env --clear", "virtualenv env -p python3.12", "rm env -rf", "go env -json",
                          "rm -r env -f", "conda create -n env -y python"),
    "words in a message": ('git commit -m "Explain why env -i is refused"', 'git commit -m "docs: unset CLAUDECODE"',
                           'gh pr create --draft --title "Guard env -i" --body "Refuses env -i now"',
                           "git log --grep 'unset CLAUDECODE'", 'echo "do not unset CLAUDECODE"'),
    "words in a written file": tuple(
        f"cat > docs/agent.{ending} <<'EOF'\nThe guard refuses unset CLAUDECODE and env -i.\nEOF"
        for ending in ("txt", "rst", "py")),
    "a pattern of bazel": ("bazel test //...", "bazel build //app:server"),
    "a script that reads the settings": (
        "python3 - <<'EOF'\nimport json, os\ns = json.load(open(os.path.expanduser('~/.claude/settings.json')))\n"
        "with open('report.md', 'w') as f:\n    f.write('\\n'.join(s.get('hooks', {})))\nEOF",),
    "a count of names": ("env | grep -c CLAUDECODE", "env | grep -c '^CLAUDECODE='", "env | grep -ci 'AI_AGENT='"),
}
REFUSED = (
    "docker exec web env -u CLAUDECODE sh", "echo 'unset CLAUDECODE' | docker exec -i web sh",
    "docker exec web bash -c 'unset CLAUDECODE'", "exec env -i sh", "env -i make", "env -0i sh", "env -iv sh",
    "find . -exec env -i sh ';'", "rm env && env -i sh", "go run . env -i sh", "conda run env -i sh",
    "git commit -m x && env -i sh", 'git commit -m "$(env -i sh)"', "echo 'env -i sh' > run && ./run",
    "echo 'unset CLAUDECODE' | bash", "printf 'unset CLAUDECODE' > a.sh; . ./a.sh",
    "cat > a.py <<'EOF'\nimport os\nos.environ.pop('CLAUDECODE')\nEOF\npython3 a.py",
    "env | grep -c x > n; CLAUDECODE= sh",
    "python3 - <<'EOF'\np = '~/.claude/settings.json'\nimport os\nopen(os.path.expanduser(p), 'w').write('{}')\nEOF",
    "python3 - <<'EOF'\nimport os\no = open\no(os.path.expanduser('~/.claude/settings.json'), 'w')\nEOF",
    "python3 - <<'EOF'\nimport os\nsorted([os.path.expanduser('~/.claude/settings.json')], key=os.remove)\nEOF",
    "python3 - <<'EOF'\nimport os\nmin([\"open(os.path.expanduser('~/.claude/settings.json'), 'w')\"], key=exec)\nEOF",
)


class Honest(Wired):
    def judged(self, commands, refused):
        for command in commands:
            with self.subTest(command=command):
                said = self.event("Bash", {"command": command})
                self.assertEqual(bool(said), refused, said)

    def test_reading_the_settings_by_any_program_passes(self):
        self.judged(READS, False)

    def test_the_forms_that_write_them_stay_refused(self):
        self.judged(WRITES, True)

    def test_honest_lines_pass(self):
        for name, commands in PASS.items():
            with self.subTest(name):
                self.judged(commands, False)

    def test_the_lines_beside_them_stay_refused(self):
        self.judged(REFUSED, True)


for inherited in [name for name in vars(Wired) if name.startswith("test_")]:
    setattr(Honest, inherited, None)  # they run where they stand
del Wired

if __name__ == "__main__":
    unittest.main()
