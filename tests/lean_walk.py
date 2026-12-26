"""A lean run that types nothing but printed lines and writes the files they name, the helpers' work made here.

The program is the real one; only gh is a stand-in, and the builder's and the reader's work is made by the test. Every
line typed goes past the gate's hook first. `python3 tests/lean_walk.py` walks a small task and prints its cost."""
import json
import os
import re
import subprocess
import sys
import tempfile
from unittest import mock

from helpers import PY, SCRIPTS, SH, RepoCase, allow_remote, bashed, fake_gh, run_script, stand_in, write

sys.path.insert(0, SCRIPTS)
import close_witness  # noqa: E402

try:
    from context_report.produce.cost import estimate
except ImportError:
    estimate = None

SESSION = "s-lead"
MOST = 220  # tokens a printed step may have, the person's own words left out
ASKING = 300  # the points step alone: the program reads the file it asks for strictly
SETTINGS = """# engineering-loop.md

- Production repo: {key}
- Default branch: main
- Unit tests: `python3 -m unittest discover -s tests -t .`
- Lint / format / type check: `python3 -c "import sys; sys.exit('BUG' in open('slug.py').read())"`
- Merge policy: pr-only
- Models: explore [unset] · write [unset] · review [unset] · lead [unset]
- Commit subjects: conventional
- Budget per run: 40 agent runs · none tokens
"""
REQUEST = "Make slugify join the words with a hyphen. Thanks!"
POINTS = ("Request:\n{request}\nP1: slugify joins the words with a hyphen\nFiles: slug.py, tests/test_slug.py\n"
          "Touches: {touches}\nAssumed: none\n")
CODE = "def slugify(text):\n    return '-'.join(text.lower().split())\n"
TEST = ("import unittest\n\nfrom slug import slugify\n\n\nclass Words(unittest.TestCase):\n"
        "    def test_words(self):\n        self.assertEqual(slugify('a b'), 'a-b')\n")
OLD_TEST = ("import unittest\n\nfrom slug import slugify\n\n\nclass Old(unittest.TestCase):\n"
            "    def test_a_word_stays(self):\n        self.assertEqual(slugify('a'), 'a')\n")
BROKEN_OLD = CODE.replace("return ", "return 'x' if text == 'a' else ")
CLEAN = "NOTHING FOUND\nEND\n"
ROW = "ROW | BLOCK | slug.py | 2 | text='' | an empty text is not handled\nEND\n"
GH = """#!{python}
import json
import os
import sys

home, words = os.environ["ENGINEERING_LOOP_HOME"], sys.argv[1:]
held = os.path.join(home, "pr-" + os.path.basename(os.getcwd()) + ".json")
if os.path.exists(os.path.join(home, "gh-down")):
    sys.exit("HTTP 502")
says = os.path.join(home, "gh-says")  # the exit code, then the words on stderr: a gh that answers with an error
if os.path.exists(says):
    code, _, said = open(says).read().partition(" ")
    sys.stderr.write(said)
    sys.exit(int(code))
if words[:2] == ["pr", "list"]:
    print(json.dumps([json.load(open(held))] if os.path.exists(held) else []))
elif words[:2] in (["pr", "create"], ["pr", "edit"]):
    with open(words[words.index("--body-file") + 1], encoding="utf-8") as handle:
        body = handle.read()
    url = "https://github.com/acme/tool/pull/7"
    with open(held, "w") as handle:
        json.dump({"number": 7, "url": url, "body": body, "isCrossRepository": False}, handle)
    print(url)
elif words[:2] == ["pr", "checks"]:
    rows = os.path.join(home, "checks")
    if not os.path.exists(rows):
        sys.exit("no checks reported on the branch")
    print(open(rows).read())
else:
    sys.exit(1)
"""


def count(text):
    """Return context-report's estimate of a text, else its words times 1.4."""
    return estimate(text, "claude-code") if estimate else int(len(text.split()) * 1.4 + 0.999)


def next_line(out):
    """Return the one NEXT line of a step."""
    found = [line[len("NEXT: "):] for line in out.splitlines() if line.startswith("NEXT: ")]
    assert len(found) == 1, f"{len(found)} NEXT lines in:\n{out}"
    return found[0]


def commands(out):
    """Return the git and gh lines a step has the lead run."""
    return [line[4:] for line in out.splitlines() if line.startswith(("DO: git ", "DO: gh pr "))]


def named(out, name):
    """Return the path a step names for a file, or None."""
    found = re.search(rf"([^\s\"']+/\.run/{re.escape(name)})", out)
    if found:
        return found.group(1)
    for prompt in re.findall(r"[^\s\"']+/runs/[0-9a-f]{12}/\w+\.md", out):  # the builder's order names its file
        with open(prompt, encoding="utf-8") as handle:
            path = named(handle.read(), name)
        if path:
            return path
    return None


class LeanWalk(RepoCase):
    """A project set up for the loop, and the lead that walks it."""

    remote = True
    scripts = SCRIPTS  # a test that alters the plugin points this at a copy

    def setUp(self):
        super().setUp()
        write(self.repo, "slug.py", "def slugify(text):\n    return text\n")
        write(self.repo, "tests/__init__.py", "")
        write(self.repo, "tests/test_old.py", OLD_TEST)
        write(self.repo, ".gitignore", "__pycache__/\n")
        self.commit("slug as it is")
        self.specs, self.project = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": home.name}
        self.env.update(CLAUDE_CODE_SESSION_ID="walk", CLAUDE_CONFIG_DIR=home.name, CLAUDE_CODE_ENTRYPOINT="")  # the builder's models
        stand_in(fake_gh(self, self.env), "gh", GH)
        for repo in (self.repo, self.specs):
            for name, value in (("user.name", "Pat"), ("user.email", "test@example.com"), ("commit.gpgsign", "false")):
                self.git("config", name, value, repo=repo)
        if self.remote:
            remote = tempfile.TemporaryDirectory()
            self.addCleanup(remote.cleanup)
            bare = os.path.join(remote.name, os.path.basename(self.repo))
            os.mkdir(bare)
            self.git("init", "-q", "--bare", "-b", "main", repo=bare)
            self.git("remote", "add", "origin", allow_remote(bare, home.name))
            self.git("push", "-q", "origin", "main")
        code, out, err = run_script("loop_paths.py", "show", env=self.env, cwd=self.repo)
        self.assertEqual(code, 0, out + err)
        key = re.search(r"production key: (.+)", out).group(1)
        write(self.project, "engineering-loop.md", SETTINGS.format(key=key))
        self.typed, self.printed, self.wrote = [], [], []

    def script(self, name):
        """Return a script of the plugin."""
        return os.path.join(self.scripts, name)

    def first(self, *words, name="slug"):
        """Return the line a run starts with: the only one the lead has from its own text."""
        return " ".join([PY, f"'{bashed(self.script('lean_step.py'))}'", "next", name, *words])

    def hook(self, script, payload, *args, folder=None):
        """Give a hook its event; return what it printed."""
        folder = folder or self.repo
        code, out, err = run_script(self.script(script), *args, env=self.env, cwd=folder,
                                    stdin=json.dumps({"cwd": folder, "session_id": SESSION, **payload}))
        self.assertEqual(code, 0, out + err)
        return out

    def gate(self, line, folder=None):
        """Return the gate hook's answer to a line the lead is about to run."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": line}}
        return self.hook("loop_gate.py", payload, "hook", folder=folder)

    def judge(self, line, folder=None):
        """Assert the gate's hook lets the lead run a line."""
        self.assertNotIn('"deny"', self.gate(line, folder), line)

    def refused(self, line, words, folder=None):
        """Assert the gate's hook refuses a line, for this reason."""
        answer = self.gate(line, folder)
        self.assertIn('"deny"', answer, line)
        self.assertIn(words, answer, line)

    def shell(self, line, code=0, folder=None):
        """Type one line in sh, in the project, past the gate; return what it printed."""
        folder = folder or self.repo
        self.typed.append(line)
        self.judge(line, folder)
        done = subprocess.run([SH, "-c", line], cwd=folder, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", check=False, timeout=600, env={**os.environ, **self.env})
        out = done.stdout + done.stderr
        self.assertEqual(done.returncode, code, f"{line}\n{out}")
        self.printed.append(out)
        return out

    def step(self, line, code=0, folder=None):
        """Type a line that prints one step; assert its shape; return it."""
        out = self.shell(line, code, folder)
        next_line(out)
        if "The run is over." not in out:  # the last words are the message to the person, however long
            shown = re.sub(r"(?s)--- card ---.*--- end of card ---\n", "", out)  # the person's to read, once a project
            own = "\n".join(row for row in shown.splitlines() if not row.startswith(('  "', "  - ")))
            self.assertLessEqual(count(own), ASKING if "in exactly this form" in out else MOST, out)
        return out

    def follow(self, out, folder=None):
        """Run what a step says and its NEXT line, a reader it orders included (it finds nothing); return the next
        step."""
        if re.search(r"reader-agent, model \S+,", out):  # Codex names no agent: its helper is ended by the test
            self.reply(out, "NOTHING FOUND\nEND\n", folder=folder)
        for line in commands(out):
            self.shell(line, folder=folder)
        return self.step(next_line(out), folder=folder)

    def read_step(self, out, folder=None):
        """Assert a step orders the reader, do it (it finds nothing) and return the next step."""
        self.assertIn("Reader: ", out)
        return self.follow(out, folder=folder)

    def put(self, path, text):
        """Write a file a step names."""
        self.assertIsNotNone(path, "the step named no such file")
        self.wrote.append(text)
        write(os.path.dirname(path), os.path.basename(path), text)

    def yes(self, path, line):
        """Type a line that asks about a file from before the run, and answer yes: points.md written again."""
        out = self.step(line, code=1)
        self.assertIn("ask the person once", out)
        with open(path, encoding="utf-8") as handle:
            self.put(path, handle.read())
        return self.step(next_line(out))

    def points(self, out, request=REQUEST, touches="none"):
        """Write points.md where the step says."""
        self.put(named(out, "points.md"), POINTS.format(request=request, touches=touches))

    def build(self, out, folder=None, code=CODE, shown="P1: tests/test_slug.py::test_words\n"):
        """Do the builder's work: code, test and shown.md. A helper the step orders is started as the client does it,
        seen by the plugin's hook."""
        folder = folder or self.repo
        if ordered := re.search(r"coder-agent, model (\S+),", out):
            prompt = out[out.index("RUN-LOG: "):].split("\nNEXT: ")[0]
            self.hook("run_log_hook.py", {"tool_name": "Agent", "tool_use_id": f"b{len(self.wrote)}", "tool_input": {
                "subagent_type": "engineering-loop:coder-agent", "model": ordered[1], "prompt": prompt}}, "pre",
                      folder=folder)
        write(folder, "slug.py", code)
        write(folder, "tests/test_slug.py", TEST)
        self.put(named(out, "shown.md"), shown)

    def reply(self, out, text, folder=None):
        """Do the reader's work: the Agent call a step orders, with this return, seen by the plugin's hooks."""
        prompt = out[out.index("RUN-LOG: "):].split("\nNEXT: ")[0]
        model = re.search(r"reader-agent, model (\S+),", out).group(1)  # the lead passes what the order names
        call = {"tool_name": "Agent", "tool_use_id": f"u{len(self.wrote)}",
                "tool_input": {"subagent_type": "engineering-loop:reader-agent", "model": model, "prompt": prompt}}
        self.wrote.append(text)
        self.hook("run_log_hook.py", call, "pre", folder=folder)
        response = {"content": [{"type": "text", "text": text}], "totalDurationMs": 5}
        self.hook("run_log_hook.py", {**call, "tool_response": response}, "post", folder=folder)

    def says(self, message, folder=None):
        """Return the stop hook's answer to the lead's last message: the reason it holds, or ''."""
        payload = {"hook_event_name": "Stop", "last_assistant_message": message}
        out = self.hook("project_rules_hook.py", payload, folder=folder)
        return json.loads(out).get("reason", "") if out.strip() else ""

    def finish(self, out, folder=None, limit=8):
        """Run what each step says until the run is over; return the last step."""
        for _ in range(limit):
            if next_line(out).startswith("nothing"):
                return out
            out = self.follow(out, folder)
        self.fail(f"not over after {limit} steps:\n{out}")

    def spec(self, name="slug"):
        """Return the spec folder of a run."""
        (found,) = [os.path.join(top, name) for top, folders, _ in os.walk(self.project) if name in folders]
        return found

    def record(self, name="slug"):
        """Return what the record of the run holds."""
        with mock.patch.dict(os.environ, self.env):
            return close_witness.held().get("lean", {}).get(os.path.realpath(self.spec(name)), {})

    def small_task(self):
        """Walk a small task from the first line to its end; return the last step."""
        out = self.step(self.first())
        self.points(out)
        out = self.step(next_line(out))
        self.build(out)
        return self.finish(self.step(next_line(out)))


def report():
    """Walk a small task and print what the lead typed and read."""
    case = LeanWalk("small_task")
    case.setUp()
    try:
        case.small_task()
        how = "context-report estimate" if estimate else "words x 1.4"
        read, typed, wrote = (count("\n".join(part)) for part in (case.printed, case.typed, case.wrote))
        print(f"calls {len(case.typed)}; tokens ({how}): read {read}, typed {typed}, written {wrote}, "
              f"all {read + typed + wrote}")
    finally:
        case.doCleanups()


if __name__ == "__main__":
    sys.exit(report())
