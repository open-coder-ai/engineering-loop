"""A quick run with stand-in agents, driven only by the commands the lead text and the scripts print: the fixture the
test_quick_lead modules start from."""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, allow_remote, bashed, fake_gh, run_script, write
import test_quick_path as pieces
from helpers import stand_in

sys.path.insert(0, SCRIPTS)
import person_step  # noqa: E402
import quick_record  # noqa: E402

PLUGIN = os.path.dirname(SCRIPTS)
SKILLS = os.path.join(PLUGIN, "skills")
SESSION = "s-lead"
AGENT = {"CLAUDE" + "CODE": "1", "CLAUDE" + "_CODE_SESSION_ID": SESSION}
LIMIT = 9800
FEATURE = "slug"
CHECKS_TEST = "python3 -m unittest discover -s tests -t ."
SETTINGS = """# engineering-loop.md

- Production repo: {key}
- Default branch: main
- Unit tests: `python3 -m unittest discover -s tests -t .`
- Merge policy: pr-only
- Models: explore [unset] · write [unset] · review [unset] · lead [unset]
- Commit subjects: conventional
- Budget per run: 40 agent runs · none tokens
"""
TEST_FILE = ("import unittest\nfrom slug import slugify\n\n\nclass T(unittest.TestCase):\n"
             "    def test_words(self):\n        self.assertEqual(slugify('A b'), 'a-b')\n")
CODE = "def slugify(text):\n    return '-'.join(text.lower().split())\n"
CLEAN = "none: the diff does what the plan says and the test fails on a single-space split\n" \
        "findings: 0 blocking, 0 non-blocking\n"


GH = """#!{python}
import os, sys
words = " ".join(sys.argv[1:])
made = os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "opened")
if words.startswith("pr create"):
    open(made, "w").close()
    print("https://github.com/acme/tool/pull/7")
elif words.startswith("pr list"):
    print("7" if os.path.exists(made) else "")
elif words.startswith("pr checks"):
    found = os.environ.get("FAKE_GH_CHECKS", "")
    print(found.replace(" ", chr(10))) if found else sys.exit("no checks reported on the branch")
else:
    sys.exit(1)
"""


def body_file(create):
    """Return the pull request body file the printed `gh pr create` line names."""
    words = shlex.split(create)
    return words[words.index("--body-file") + 1]


def read(*parts):
    """Return a text file."""
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return handle.read()


class Walk(RepoCase):
    """A run from open to the pull request. Stand-in agents do the writing; the lead's commands are the printed ones."""

    scripts, python = SCRIPTS, ["python3"]  # where the stage commands run from, and how the interpreter is spelled
    asked = None  # what the commit line's `verify` printed, until the verifier is started
    transcript = None  # the session transcript the app names in a hook's input, where a test keeps one

    def setUp(self):
        super().setUp()
        write(self.repo, "slug.py", "def slugify(text):\n    return text\n")
        write(self.repo, "tests/__init__.py", "")
        write(self.repo, ".gitignore", "__pycache__/\n")
        self.commit("slug as it is")
        self.specs, self.project = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = home.name
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home}
        stand_in(fake_gh(self, self.env), "gh", GH)
        for repo in (self.repo, self.specs):
            self.git("config", "user.name", "Pat", repo=repo)  # the person who approves
            self.git("config", "user.email", "test@example.com", repo=repo)
            self.git("config", "commit.gpgsign", "false", repo=repo)
        remote = tempfile.TemporaryDirectory()
        self.addCleanup(remote.cleanup)
        bare = os.path.join(remote.name, os.path.basename(self.repo))
        os.mkdir(bare)
        self.git("init", "-q", "--bare", repo=bare)
        self.git("remote", "add", "origin", allow_remote(bare, self.home))
        self.git("push", "-q", "origin", "main")
        code, out, err = run_script("loop_paths.py", "show", env=self.env, cwd=self.repo)
        self.assertEqual(code, 0, out + err)
        key = re.search(r"production key: (.+)", out).group(1)
        write(self.project, "engineering-loop.md", SETTINGS.format(key=key))
        self.typed = []

    def shell(self, line, extra=None):
        """Run one command line as the lead types it, after the gate's hook has read it; return (exit code, output)."""
        self.typed.append(line)
        out = self.judge(line, extra)
        if "check_backlog.py" not in line:
            self.assertNotIn('"deny"', out, line)
        return self.run_words(shlex.split(line), extra)

    def q(self, *words, code=0):
        """Run one stage command; assert its exit code; return the output."""
        line = shlex.join([*self.python, bashed(os.path.join(self.scripts, "quick_step.py")), *words])
        found, out = self.shell(line)
        self.assertEqual(found, code, f"{words}: {out}")
        return out

    def printed(self, out, start):
        """Return the printed command lines that start so."""
        lines = [line.strip() for line in out.splitlines() if line.strip().startswith(start)]
        self.assertTrue(lines, f"no `{start}` command in: {out}")
        return lines

    def run_line(self, out, start):
        """Run the printed line that starts so (after a `then: `), its parts in order as `&&` does; return all
        output. The gate's hook reads the whole line, once, as the lead's one shell call."""
        line = next(line.split("then: ", 1)[-1].strip() for line in out.splitlines()
                    if line.split("then: ", 1)[-1].strip().startswith(start))
        self.typed.append(line)
        self.assertNotIn('"deny"', self.judge(line), line)
        said = ""
        for part in line.split(" && "):
            words = shlex.split(part)
            code, out = self.run_words(words)
            self.assertEqual(code, 0, f"{part}: {out}")
            said += out
        return said

    def judge(self, line, extra=None):
        """Return what the gate's hook answers to one command line of the lead."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": line},
                   "cwd": self.repo, "session_id": SESSION}
        if self.transcript:
            payload["transcript_path"] = self.transcript
        code, out, err = run_script(os.path.join(self.scripts, "loop_gate.py"), "hook",
                                    env={**self.env, **AGENT, **(extra or {})}, cwd=self.repo, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return out

    def run_words(self, words, extra=None):
        """Run one command's words as the lead's shell does; return (exit code, output)."""
        words = [sys.executable, *words[1:]] if words[0].startswith("python") else words
        env = {**os.environ, **self.env, **AGENT, **(extra or {})}
        if os.name == "nt":  # the lead's shell searches the PATH it is given; CreateProcess searches this process's
            words = [shutil.which(words[0], path=env.get("PATH")) or words[0], *words[1:]]
        done = subprocess.run(words, cwd=self.repo, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", check=False, timeout=300, env=env)
        return done.returncode, done.stdout + done.stderr

    def run_printed(self, out, start):
        """Run each printed command that starts so."""
        for line in self.printed(out, start):
            code, said = self.shell(line)
            self.assertEqual(code, 0, f"{line}: {said}")

    def agent(self, out, name, reply="done", work=None):
        """Stand in for one Agent call a command printed: the hook before, the agent's work, the hook after."""
        lines = out.splitlines()
        at = next(i for i, line in enumerate(lines) if line.startswith(f"Start engineering-loop:{name},"))
        prompt = "\n".join(lines[at + 1:at + 3])
        (inputs,) = shlex.split(re.search(r"Your inputs are in (.+?)\. Read", prompt).group(1))
        self.typed.append(prompt)
        given = read(inputs)
        call = {"tool_name": "Agent", "tool_input": {"prompt": prompt, "model": "sonnet"}, "cwd": self.repo}
        for event, extra in (("pre", {}), ("post", None)):
            if event == "post":
                if work:
                    work(given)
                extra = {"tool_response": {"content": [{"type": "text", "text": reply}], "totalDurationMs": 1000,
                                           "totalTokens": 100}}
            name_of = "PreToolUse" if event == "pre" else "PostToolUse"
            code, said, err = run_script(os.path.join(self.scripts, "run_log_hook.py"), event,
                                         env={**self.env, **AGENT}, cwd=self.repo,
                                         stdin=json.dumps({**call, **extra, "hook_event_name": name_of}))
            self.assertEqual(code, 0, said + err)
        return given

    def spec_folder(self):
        import glob
        (found,) = glob.glob(os.path.join(self.project, "*", FEATURE))
        return found

    def brief_files(self, spec):
        """Write the spec and plan the stand-in writer returns."""
        pieces.folder_with(spec)

    def code_files(self):
        """Write what the stand-in builder writes in part 2."""
        write(self.repo, "slug.py", CODE)

    def gate_script(self):
        """Return how a printed gate command starts."""
        return shlex.join([*self.python, bashed(os.path.join(self.scripts, "loop_gate.py"))])

    def rewrite(self, spec, name, text):
        """Write a file of the spec folder, as an agent does."""
        write(spec, name, text)

    def approved(self):
        """Open the run and take the brief through the writer, the critic and the person's Allow."""
        out = self.q("open", FEATURE, "--model-explore", "sonnet", "--model-write", "sonnet", "--model-review",
                     "sonnet", "--model-lead", "sonnet")
        spec = self.spec_folder()
        write(spec, ".run/request.md", "Make slugify join the words with a hyphen.\n")
        out = self.q("brief")

        def writer(given):
            self.assertIn("request.md", given)
            self.brief_files(spec)

        self.agent(out, "writer-agent", "written: spec.md, plan.md", writer)
        self.assertIn('"writer-agent"', read(spec, ".run", "run-log.jsonl"))  # recorded though spec.md came after
        out = self.q("brief")
        self.agent(out, "critic-agent", json.dumps({"stage": "quick", "tasks": [{"id": "T01"}], "findings": [],
                                                     "verdict": "ok"}))
        out = self.q("brief")
        self.assertIn("THE BRIEF", out)
        self.approval = self.allow(self.printed(out, shlex.join(self.python))[0])
        return spec

    def allow(self, line):
        """Run a printed approval line as after the person's Allow at the permission prompt; return the line."""
        line = line.replace("'[name]'", "Pat").replace("[name]", "Pat")
        split = shlex.split(line)
        words = split[next(i for i, word in enumerate(split) if word.endswith("check_backlog.py")) + 1:]
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home}):
            person_step.write_grant("check_backlog.py", words, self.repo, "x", "toolu_1", SESSION)
        code, said = self.shell(line)
        self.assertEqual(code, 0, said)
        return line

    def build(self, spec):
        """Take the approved brief to code that passes, with a red run and locked tests."""
        out = self.q("build")
        self.assertIn("ran `", out)
        given = self.agent(out, "builder-agent", work=lambda _: write(self.repo, "tests/test_slug.py", TEST_FILE))
        self.assertIn("Part 1, tests only", given)
        out = self.q("red", "--test", "tests/test_slug.py::test_words")
        self.run_line(out, "git add")
        self.assertIn("Part 2", read(spec, ".run", "prompts", "code.md"))
        self.code_files()

    def table(self, spec, fail=()):
        """Return the verify.md a stand-in verifier writes; the requirements in fail are marked so."""
        stamp = re.search(r"(?m)^Stamp line: (.+)$", read(spec, ".run", "prompts", "verify.md")).group(1)
        rows = "".join(
            f"| {name} | - | tests/test_slug.py: test_words | Ran 1 test in 0.001s OK | slug.py:2 | "
            f"{'fail' if name in fail else 'pass'} | {'the test does not show it' if name in fail else ''} |\n"
            for name in ("R1", "R2"))
        return ("# Verify slug\n\n" + stamp + f"\n- Requirements: 2 · Pass: {2 - len(fail)} · Fail: {len(fail)} · "
                "Cannot tell: 0\n\n## Commands run (real output)\n| Command | Result | Notes |\n| --- | --- | --- |\n"
                "| unit tests | 1 passed, 0 failed | |\n\n## Every requirement\n"
                "| ID | Wording | Tests | Ran and passed | Code | Result | Reason |\n"
                "| --- | --- | --- | --- | --- | --- | --- |\n" + rows
                + "\n## Scope\n- Built but not in the plan: none\n")

    def reviewed(self, reply=CLEAN):
        """Check the task, have the reviewer answer; return what `review` printed."""
        out = self.q("check-task")
        self.assertIn("quick_build check: pass", out)
        self.assertIn("new dependencies: pass", out)
        given = self.agent(out, "reviewer-agent", reply)
        self.assertRegex(given, r"loop_git\.py\S* diff ")
        return self.q("review")

    def commit_reviewed(self, reply=CLEAN):
        """Commit the reviewed code with the printed line, which also starts verify."""
        self.asked = self.run_line(self.reviewed(reply), "git add")
        return self.asked

    def verified(self, spec):
        """Take the committed task through the verifier, whose return seals its table; return `sealed`'s output."""
        asked, self.asked = self.asked, None
        self.agent(asked or self.q("verify"), "verifier-agent", "written",
                   lambda _: write(spec, "verify.md", self.table(spec)))
        out = self.q("sealed")
        self.assertIn("verified", out)
        return out

    def open_pr(self, sealed=None):
        """Push and ship with the printed line; return the printed `gh pr create` line."""
        out = self.run_line(sealed or self.q("sealed"), "git push")
        return self.printed(out, "gh pr create")[0]
