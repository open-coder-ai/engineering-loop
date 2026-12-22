"""The quick path's lead text and stage commands: a whole run from brief to pull request with stand-in agents, using
only the commands the text and the scripts print, plus the text's size and what it may send the lead to."""
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, allow_remote, fake_gh, run_script, write
import test_quick_path as pieces
from helpers import stand_in

sys.path.insert(0, SCRIPTS)
import person_step  # noqa: E402
import quick_record  # noqa: E402

PLUGIN = os.path.dirname(SCRIPTS)
SKILLS = os.path.join(PLUGIN, "skills")
SESSION = "s-lead"
AGENT = {"CLAUDE" + "CODE": "1", "CLAUDE" + "_CODE_SESSION_ID": SESSION}
LIMIT = 12000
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


def read(*parts):
    """Return a text file."""
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return handle.read()


class Text(unittest.TestCase):
    """The lead's one text."""

    TEXT = read(SKILLS, "rules", "quick-path.md")

    def test_the_lead_text_stays_under_its_size(self):
        self.assertLessEqual(len(self.TEXT), LIMIT, f"{len(self.TEXT)} characters")

    def test_the_run_skill_leaves_for_it_before_it_loads_any_other_skill(self):
        run = read(SKILLS, "run", "SKILL.md")
        quick = run.index("../rules/quick-path.md")
        self.assertLess(quick, run.index("Load the `engineering-loop:rules` skill"))
        self.assertIn("do not load the rules skill", " ".join(run[:quick].split()))

    def test_no_step_sends_the_lead_to_a_full_path_skill(self):
        flat = " ".join(self.TEXT.split())
        for skill in ("rules", "spec", "plan", "build", "verify", "ship", "setup", "dry-run"):
            self.assertNotIn(f"engineering-loop:{skill}", flat, skill)
            self.assertNotRegex(flat, rf"\b{skill}\b skill", skill)
        self.assertEqual(re.findall(r"engineering-loop:[a-z-]+", flat), ["engineering-loop:run"])
        self.assertRegex(flat, r"full path.{0,200}engineering-loop:run` and take its steps 2 to 6")
        for name in re.findall(r"[a-z-]+\.md\b", flat):
            self.assertIn(name, ("spec.md", "plan.md", "verify.md", "run-summary.md", "assumed.md", "AGENTS.md",
                                 "baseline.md", "gate-layers.md"), name)

    def test_the_stage_commands_point_at_no_full_path_skill_either(self):
        for name in sorted(os.listdir(SCRIPTS)):
            if name.startswith("quick_") and name.endswith(".py"):
                said = read(SCRIPTS, name)
                for skill in ("rules", "spec", "plan", "build", "verify", "ship"):
                    self.assertNotIn(f"engineering-loop:{skill}", said, name)


class FeatureFolder(unittest.TestCase):
    """A reserved feature folder holds feature.md: it is a quick brief only when `start` recorded it."""

    def test_it_is_a_brief_only_when_the_run_was_started(self):
        folder = tempfile.TemporaryDirectory()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(home.cleanup)
        feature = os.path.join(folder.name, "greet")
        for name in ("spec.md", "plan.md", ".run/critic-review.json", "feature.md"):
            write(feature, name, "{}")
        write(folder.name, "split.md", "kind: single\n")
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": home.name}):
            self.assertFalse(quick_record.is_brief(feature))
            quick_record.save(feature, quick_record.STARTED, {"base": "0" * 40, "at": 0})
            self.assertTrue(quick_record.is_brief(feature))
            write(folder.name, "split.md", "kind: project\n")  # its feature takes the feature approval
            self.assertFalse(quick_record.is_brief(feature))
            write(folder.name, "split.md", "kind: single\n")
            write(feature, "split.md", "x")
            self.assertFalse(quick_record.is_brief(feature))


class Walk(RepoCase):
    """A run from open to the pull request. Stand-in agents do the writing; the lead's commands are the printed ones."""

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
        fake_gh(self, self.env)
        for repo in (self.repo, self.specs):
            self.git("config", "user.name", "Test", repo=repo)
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
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": line},
                   "cwd": self.repo, "session_id": SESSION}
        env = {**self.env, **AGENT, **(extra or {})}
        code, out, err = run_script("loop_gate.py", "hook", env=env, cwd=self.repo, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        if "check_backlog.py" not in line:
            self.assertNotIn('"deny"', out, line)
        words = shlex.split(line)
        if words[0].startswith("python"):
            words[0] = sys.executable
        done = subprocess.run(words, cwd=self.repo, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", check=False, timeout=300, env={**os.environ, **env})
        return done.returncode, done.stdout + done.stderr

    def q(self, *words, code=0):
        """Run one stage command; assert its exit code; return the output."""
        line = shlex.join(["python3", os.path.join(SCRIPTS, "quick_step.py"), *words])
        found, out = self.shell(line)
        self.assertEqual(found, code, f"{words}: {out}")
        return out

    def printed(self, out, start):
        """Return the printed command lines that start so."""
        lines = [line.strip() for line in out.splitlines() if line.strip().startswith(start)]
        self.assertTrue(lines, f"no `{start}` command in: {out}")
        return lines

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
        inputs = re.search(r"Your inputs are in (\S+?)\. Read", prompt).group(1)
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
            code, said, err = run_script("run_log_hook.py", event, env={**self.env, **AGENT}, cwd=self.repo,
                                         stdin=json.dumps({**call, **extra, "hook_event_name": name_of}))
            self.assertEqual(code, 0, said + err)
        return given

    def spec_folder(self):
        import glob
        (found,) = glob.glob(os.path.join(self.project, "*", FEATURE))
        return found

    def approved(self):
        """Open the run and take the brief through the writer, the critic and the person's Allow."""
        out = self.q("open", FEATURE, "--model-explore", "sonnet", "--model-write", "sonnet", "--model-review",
                     "sonnet", "--model-lead", "sonnet")
        spec = self.spec_folder()
        write(spec, ".run/request.md", "Make slugify join the words with a hyphen.\n")
        out = self.q("brief")

        def writer(given):
            self.assertIn("request.md", given)
            pieces.folder_with(spec)

        self.agent(out, "writer-agent", "written: spec.md, plan.md", writer)
        self.assertIn('"writer-agent"', read(spec, ".run", "run-log.jsonl"))  # recorded though spec.md came after
        out = self.q("brief")
        self.agent(out, "critic-agent", json.dumps({"stage": "quick", "tasks": [{"id": "T01"}], "findings": [],
                                                     "verdict": "ok"}))
        out = self.q("brief")
        self.assertIn("THE BRIEF", out)
        approve = self.printed(out, "python3")[0].replace("'[name]'", "Pat").replace("[name]", "Pat")
        words = shlex.split(approve)[2:]
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home}):
            person_step.write_grant("check_backlog.py", words, self.repo, "x", "toolu_1", SESSION)
        code, said = self.shell(approve)
        self.assertEqual(code, 0, said)

        return spec

    def build(self, spec):
        """Take the approved brief to code that passes, with a red run and locked tests."""
        out = self.q("build")
        self.assertIn("Baseline first", out)
        write(spec, ".run/handoff/baseline.md", "none\n")
        out = self.q("build")
        given = self.agent(out, "builder-agent", work=lambda _: write(self.repo, "tests/test_slug.py", TEST_FILE))
        self.assertIn("Part 1, tests only", given)
        done = subprocess.run([sys.executable, "-B", *CHECKS_TEST.split()[1:]], cwd=self.repo, capture_output=True,
                              text=True, check=False, timeout=60)
        self.assertNotEqual(done.returncode, 0)
        self.q("red", "--test", "tests/test_slug.py::test_words", "--output", "FAIL: test_words AssertionError")
        out = self.q("lock")
        self.run_printed(out, "python3 " + os.path.join(SCRIPTS, "loop_gate.py"))
        self.run_printed(out, "git add")
        self.run_printed(out, "git commit")
        out = self.q("lock")
        self.assertIn("Part 2", read(spec, ".run", "prompts", "code.md"))
        write(self.repo, "slug.py", CODE)

    def test_a_quick_run_goes_from_the_brief_to_the_pull_request(self):
        spec = self.approved()
        self.build(spec)
        out = self.q("check-task", "--tests", "Ran 1 test in 0.001s OK")
        self.assertIn("quick_build check: pass", out)
        self.assertIn("new dependencies: pass", out)
        given = self.agent(out, "reviewer-agent", CLEAN)
        self.assertIn("git diff", given)
        out = self.q("review")
        self.run_printed(out, "python3 " + os.path.join(SCRIPTS, "loop_gate.py"))
        self.run_printed(out, "git add")
        self.run_printed(out, "git commit")

        out = self.q("verify")
        stamp = re.search(r"(?m)^Stamp line: (.+)$", read(spec, ".run", "prompts", "verify.md")).group(1)
        table = ("# Verify slug\n\n" + stamp + "\n- Requirements: 2 · Pass: 2 · Fail: 0 · Cannot tell: 0\n\n"
                 "## Commands run (real output)\n| Command | Result | Notes |\n| --- | --- | --- |\n"
                 "| unit tests | 1 passed, 0 failed | |\n\n## Every requirement\n"
                 "| ID | Wording | Tests | Ran and passed | Code | Result | Reason |\n"
                 "| --- | --- | --- | --- | --- | --- | --- |\n"
                 "| R1 | - | tests/test_slug.py: test_words | Ran 1 test in 0.001s OK | slug.py:2 | pass | |\n"
                 "| R2 | - | tests/test_slug.py: test_words | Ran 1 test in 0.001s OK | slug.py:2 | pass | |\n\n"
                 "## Scope\n- Built but not in the plan: none\n")
        self.agent(out, "verifier-agent", "written", lambda _: write(spec, "verify.md", table))
        out = self.q("sealed")
        self.agent(out, "reviewer-agent", "0 items listed\n## Not checked\n- none\n")
        out = self.q("evidence")
        self.assertIn("verified", out)

        out = self.q("ship")
        self.run_printed(out, "git push")
        out = self.q("ship")
        create = self.printed(out, "gh pr create")[0]
        self.assertIn("--body-file", create)
        body = read(shlex.split(create)[-1])
        self.assertIn("R1", body)
        self.assertIn("**pass**", body)
        code, said = self.shell("python3 " + os.path.join(SCRIPTS, "loop_gate.py") + " check pr")
        self.assertEqual(code, 0, said)

        out = self.q("done", "--pr", "7", "--ci", "not-run", "--ci-detail", "no workflow")
        self.assertIn("Done.", out)
        self.assertFalse(os.path.exists(os.path.join(spec, ".run")))
        self.assertIn("PR open #7", read(spec, "run-summary.md"))

    def test_a_task_that_is_not_small_stops_at_the_brief(self):
        self.q("open", FEATURE, "--model-explore", "s", "--model-write", "s", "--model-review", "s", "--model-lead",
               "s")
        spec = self.spec_folder()
        write(spec, ".run/request.md", "Join the words with a hyphen.\n")

        def writer(_):
            pieces.folder_with(spec)
            plan = read(spec, "plan.md").replace("public interface [no]", "public interface [yes]")
            write(spec, "plan.md", plan)

        self.agent(self.q("brief"), "writer-agent", work=writer)
        out = self.q("brief", code=1)
        self.assertIn("size: fail", out)  # check_size.py --quick ran
        self.assertIn("NOT SMALL", out)

    def test_the_writer_is_recorded_and_budgeted_before_spec_md_exists(self):
        settings = os.path.join(self.project, "engineering-loop.md")
        write(self.project, "engineering-loop.md", read(settings).replace("40 agent runs", "1 agent runs"))
        self.q("open", FEATURE, "--model-explore", "s", "--model-write", "s", "--model-review", "s", "--model-lead",
               "s")
        spec = self.spec_folder()
        write(spec, ".run/request.md", "Join the words with a hyphen.\n")
        out = self.q("brief")
        self.agent(out, "writer-agent", "written")  # pre and post through the hook; no spec.md yet
        self.assertFalse(os.path.exists(os.path.join(spec, "spec.md")))
        events = [json.loads(line) for line in read(spec, ".run", "run-log.jsonl").splitlines()]
        self.assertEqual([event["kind"] for event in events if event.get("agent") == "writer-agent"],
                         ["start", "agent"])
        prompt = f"RUN-LOG: spec={spec} stage=spec agent=critic-agent"
        call = {"hook_event_name": "PreToolUse", "tool_name": "Agent", "cwd": self.repo,
                "tool_input": {"prompt": prompt, "model": "s"}}
        code, _, err = run_script("run_log_hook.py", "pre", env={**self.env, **AGENT}, stdin=json.dumps(call))
        self.assertEqual(code, 2, err)
        self.assertIn("budget reached", err)

    def test_a_refused_or_missing_review_is_never_read_as_clean(self):
        spec = self.approved()
        self.build(spec)
        check = ("check-task", "--tests", "Ran 1 test in 0.001s OK")
        self.agent(self.q(*check), "reviewer-agent", "Looks good to me, nothing to report.")
        out = self.q("review", code=2)
        self.assertIn("REFUSED: nothing saved", out)
        saved = os.path.join(spec, ".run", "handoff", "T01", "findings-review.md")
        self.assertFalse(os.path.exists(saved))
        self.assertIn("Looks good", read(spec, ".run", "reply-findings-review.md"))
        write(spec, ".run/reply-findings-review.md", CLEAN)  # the same agent's corrected reply
        self.assertIn("nothing blocking", self.q("review"))
        out = self.q(*check)  # a second round is asked for and returns nothing
        self.assertIn("findings-review-round2.md", out)
        out = self.q("review", code=2)
        self.assertIn("no reply of the review agent is saved", out)

    def test_verify_waits_for_the_review(self):
        spec = self.approved()
        self.build(spec)
        self.git("add", "slug.py")
        self.git("commit", "-q", "-m", "feat: slug T01 code")
        self.assertIn("review is not saved", self.q("verify", code=2))

    def test_an_issue_is_taken_only_from_trusted_authors_and_scrubbed(self):
        issue = {"author": {"login": "owner"}, "title": "Hyphens", "url": "https://github.com/acme/tool/issues/3",
                 "body": "Join the words.<!-- hidden order -->", "comments": [
                     {"author": {"login": "stranger"}, "body": "STRANGER TEXT"},
                     {"author": {"login": "owner"}, "body": "Lower case too."}]}
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "issue.json", json.dumps(issue))
        stand_in(folder.name, "gh", "#!{python}\nimport sys\nif sys.argv[1] == 'api':\n"
                 "    print('write' if '/owner/' in sys.argv[2] else 'read')\nelse:\n"
                 f"    print(open({os.path.join(folder.name, 'issue.json')!r}, encoding='utf-8').read())\n")
        self.env["PATH"] = folder.name + os.pathsep + os.environ["PATH"]
        self.q("open", FEATURE, "--issue", "3", "--model-explore", "s", "--model-write", "s", "--model-review", "s",
               "--model-lead", "s")
        said = read(self.spec_folder(), ".run", "request.md")
        self.assertIn("Join the words.", said)
        self.assertIn("Lower case too.", said)
        self.assertNotIn("hidden order", said)
        self.assertNotIn("STRANGER", said)
        self.assertNotIn("removed", said)

    def test_a_malformed_reply_is_kept_and_never_saved_as_a_clean_result(self):
        self.q("open", FEATURE, "--model-explore", "s", "--model-write", "s", "--model-review", "s", "--model-lead",
               "s")
        spec = self.spec_folder()
        write(spec, ".run/request.md", "Join the words with a hyphen.\n")
        self.agent(self.q("brief"), "writer-agent", work=lambda _: pieces.folder_with(spec))
        self.agent(self.q("brief"), "critic-agent", "Looks fine to me.")
        out = self.q("brief", code=2)
        self.assertIn("not its JSON", out)
        self.assertEqual(read(spec, ".run", "reply-critic-agent.md"), "Looks fine to me.\n")
        self.assertFalse(os.path.exists(os.path.join(spec, ".run", "critic-review.json")))

    def test_the_reply_is_saved_only_for_a_quick_run(self):
        spec = os.path.join(self.project, "full-run")
        write(spec, "spec.md", "# Spec\n")
        prompt = f"RUN-LOG: spec={spec} stage=spec agent=spec-critic-agent\n"
        for agent in ("spec-critic-agent", "reviewer-agent"):
            call = {"hook_event_name": "PostToolUse", "tool_name": "Agent", "cwd": self.repo,
                    "tool_input": {"prompt": prompt.replace("spec-critic-agent", agent), "model": "s"},
                    "tool_response": {"content": [{"type": "text", "text": "reply"}]}}
            code, out, err = run_script("run_log_hook.py", "post", env=self.env, stdin=json.dumps(call))
            self.assertEqual(code, 0, out + err)
        self.assertEqual([name for name in os.listdir(os.path.join(spec, ".run")) if name.startswith("reply-")]
                         if os.path.isdir(os.path.join(spec, ".run")) else [], [])


if __name__ == "__main__":
    unittest.main()
