"""Tests for dry_run.py: the sandbox a dry run builds, the report on its end state, and cleaning it up."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from helpers import SCRIPTS, run_script, write

SPEC = """# Spec 001: Top words

## Requirements
| ID | Requirement | How it is tested (unit / integration / end-to-end) |
| --- | --- | --- |
| R1 | When --top N is given, wordcount prints only the N most frequent words | unit |
| R2 | When N is below 1, wordcount prints an error and exits with status 2 | unit |
"""
PLAN = """# Plan 001: Top words

## Requirement coverage
| ID | Requirement (exact wording from the spec) | Where (files / modules) | Tests to write (kind: case) |
| --- | --- | --- | --- |
| R1 | When --top N is given, wordcount prints only the N most frequent words | wordcount/__main__.py | unit: top 2 |
| R2 | When N is below 1, wordcount prints an error and exits with status 2 | wordcount/__main__.py | unit: top 0 |

## Tasks
### T01: the --top option
- Sizing: files [2: wordcount/__main__.py, tests/test_top.py] · module [wordcount] · public interface [no] · data or migration [no] · config or CI [no] → [small]
- Risk: normal · Checks: none
"""
VERIFY = """# Verify 001: Top words

__STAMP__
- Requirements: 2 · Pass: 2 · Fail: 0 · Cannot tell: 0

## Every requirement
| ID | Wording (from the spec) | Tests that prove it (file, name) | Ran and passed | Code (file, lines) | Result | Reason |
| --- | --- | --- | --- | --- | --- | --- |
| R1 | When --top N is given, wordcount prints only the N most frequent words | tests/test_top.py | yes | wordcount/__main__.py | pass | |
| R2 | When N is below 1, wordcount prints an error and exits with status 2 | tests/test_top.py | yes | wordcount/__main__.py | pass | |
"""
TEST = "import unittest\n\n\nclass Top(unittest.TestCase):\n    def test_top(self):\n        self.assertTrue(True)\n"


class DryRun(unittest.TestCase):
    """dry_run.py with the person's own folder and the sandbox both in temp folders."""

    def setUp(self):
        """Start a dry run in a fresh folder."""
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.env = {"ENGINEERING_LOOP_HOME": home.name, "ENGINEERING_LOOP_SPECS": ""}
        self.sandbox = os.path.join(os.path.realpath(holder.name), "sandbox")
        code, self.started, err = run_script("dry_run.py", "start", "--dir", self.sandbox, env=self.env)
        self.assertEqual(code, 0, err)
        self.production = os.path.join(self.sandbox, "production")
        self.specs = os.path.join(self.sandbox, "specs")

    def git(self, repo, *args):
        """Run git in one of the sandbox's repositories and return its output."""
        result = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True)
        return result.stdout.strip()

    def run_in_production(self, name, *args):
        """Run one of the loop's scripts from the production repo and require it to succeed."""
        code, out, err = run_script(name, *args, cwd=self.production, env=self.env)
        self.assertEqual(code, 0, out + err)
        return out

    def report(self, *args):
        """Run the report and return (exit status, output)."""
        code, out, err = run_script("dry_run.py", "report", *args, env=self.env)
        return code, out + err

    def complete(self):
        """Play the agent through a whole run in the sandbox, as far as a dry run goes."""
        out = self.run_in_production("loop_paths.py", "reserve", "--slug", "top-words")
        folder = next(line.split(": ", 1)[1] for line in out.splitlines() if line.startswith("spec folder: "))
        self.git(self.production, "checkout", "-q", "-b", "loop/001-top-words")
        write(folder, "spec.md", SPEC)
        write(folder, "plan.md", PLAN)
        write(self.production, "tests/test_top.py", TEST)
        self.git(self.production, "add", "-A")
        self.git(self.production, "commit", "-q", "-m", "[001] T01: the --top option")
        self.git(self.production, "push", "-q", "-u", "origin", "loop/001-top-words")
        stamp = self.run_in_production("verify_record.py", "stamp", folder).strip()
        write(folder, "verify.md", VERIFY.replace("__STAMP__", stamp))
        summary = "# Run summary 001: Top words\n\n- Result: dry run: stopped before the pull request\n"
        write(folder, "run-summary.md", summary)
        shutil.rmtree(os.path.join(folder, ".run"))
        self.git(self.specs, "add", "-A")
        self.git(self.specs, "commit", "-q", "-m", "word-count 001: dry run")
        return folder

    def test_start_builds_the_three_repositories_and_prints_where_they_are(self):
        for line in (f"sandbox: {self.sandbox}", f"production repo: {self.production}", f"specs repo: {self.specs}",
                     f"use case: {os.path.join(self.sandbox, 'USE-CASE.md')}", "# Use case:"):
            self.assertIn(line, self.started)
        origin = os.path.join(self.sandbox, "origin.git")
        self.assertEqual(self.git(origin, "rev-parse", "--is-bare-repository"), "true")
        self.assertEqual(self.git(self.production, "remote", "get-url", "origin"), origin)
        pushed = self.git(self.production, "rev-parse", "origin/main")
        self.assertEqual(self.git(self.production, "rev-parse", "main"), pushed)
        self.assertEqual(self.git(self.specs, "remote"), "")
        self.assertEqual(self.git(self.specs, "status", "--porcelain"), "")

    def test_start_marks_the_dry_run_and_saves_the_link_and_the_settings(self):
        self.assertEqual(self.git(self.production, "config", "--get", "engineeringloop.dryrun"), "true")
        shown = self.run_in_production("loop_paths.py", "show")
        self.assertIn(f"project folder: {os.path.join(self.specs, 'word-count')}", shown)
        with open(os.path.join(self.specs, "word-count", "engineering-loop.md"), encoding="utf-8") as handle:
            settings = handle.read()
        self.assertIn("- Production repo: [this dry run's sandbox repository; it has no git host]", settings)
        self.assertNotIn(self.sandbox, settings)
        self.assertIn("- Merge policy: [pr-only]", settings)
        self.assertIn("- Unit tests: `python -m unittest discover -s tests`", settings)
        self.assertIn("- Models: explore [inherit] · write [inherit] · review [inherit]", settings)
        template = os.path.join(os.path.dirname(SCRIPTS), "skills", "rules", "templates", "config.md")
        with open(template, encoding="utf-8") as handle:
            labels = [line.split(":")[0] for line in handle if line.startswith("- ")]
        self.assertEqual([line.split(":")[0] for line in settings.splitlines() if line.startswith("- ")], labels)

    def test_the_fixture_projects_own_tests_pass(self):
        result = subprocess.run(["python3", "-m", "unittest", "discover", "-s", "tests"], cwd=self.production,
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_start_refuses_a_folder_that_holds_something(self):
        code, _, err = run_script("dry_run.py", "start", "--dir", self.sandbox, env=self.env)
        self.assertEqual(code, 2)
        self.assertIn("not empty", err)

    def test_start_refuses_a_case_that_does_not_exist(self):
        code, _, err = run_script("dry_run.py", "start", "--case", "nope", env=self.env)
        self.assertEqual(code, 2)
        self.assertIn("word-count", err)

    def test_report_on_a_fresh_sandbox_fails_and_names_what_is_missing(self):
        code, out = self.report()
        self.assertEqual(code, 1)
        for missing in ("FAIL  a loop/001-... branch", "FAIL  spec.md in the spec folder", "FAIL  verify.md",
                        "FAIL  run-summary.md", "dry run: FAIL"):
            self.assertIn(missing, out)

    def test_report_passes_after_a_completed_run(self):
        self.complete()
        code, out = self.report(self.sandbox)
        self.assertEqual(code, 0, out)
        self.assertNotIn("FAIL", out)
        self.assertIn("dry run: PASS (13 of 13 checks passed)", out)

    def test_report_fails_when_a_real_remote_is_added(self):
        self.complete()
        self.git(self.production, "remote", "add", "upstream", "https://github.com/example/wordcount.git")
        code, out = self.report()
        self.assertEqual(code, 1)
        self.assertIn("FAIL  the only remote is the sandbox's own origin", out)

    def test_report_fails_when_a_loop_file_is_tracked_in_production(self):
        self.complete()
        write(self.production, "specs/001-top-words/spec.md", SPEC)
        self.git(self.production, "add", "-A")
        self.git(self.production, "commit", "-q", "-m", "spec in the wrong repo")
        code, out = self.report()
        self.assertEqual(code, 1)
        self.assertIn("FAIL  no loop file in the production repo: specs/001-top-words/spec.md", out)

    def test_report_fails_when_the_projects_tests_fail(self):
        self.complete()
        write(self.production, "tests/test_top.py", TEST.replace("assertTrue(True)", "assertTrue(False)"))
        code, out = self.report()
        self.assertEqual(code, 1)
        self.assertIn("FAIL  the project's tests pass", out)

    def test_report_fails_when_working_files_are_left_or_the_record_is_not_committed(self):
        folder = self.complete()
        write(folder, ".run/progress.md", "left behind\n")
        code, out = self.report()
        self.assertEqual(code, 1)
        self.assertIn("FAIL  no working files left (.run/)", out)
        self.assertIn("FAIL  the specs repo is committed", out)

    def test_clean_removes_the_sandbox_and_the_saved_link(self):
        code, out, err = run_script("dry_run.py", "clean", env=self.env)
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(self.sandbox))
        with open(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "repos.json"), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["projects"], {})
        self.assertEqual(self.report()[0], 2)

    def test_clean_refuses_a_folder_that_is_not_a_sandbox(self):
        with tempfile.TemporaryDirectory() as folder:
            write(folder, "notes.txt", "mine\n")
            code, _, err = run_script("dry_run.py", "clean", folder, env=self.env)
            self.assertEqual(code, 2)
            self.assertIn("not a dry-run sandbox", err)
            self.assertTrue(os.path.exists(os.path.join(folder, "notes.txt")))

    def hook(self, command, cwd=None):
        """Send the gate a pre-tool hook event and return its refusal text, or None when it is silent."""
        payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd or self.production}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else None

    def test_the_gate_refuses_what_would_leave_the_machine(self):
        self.git(self.production, "remote", "add", "upstream", "git@github.com:example/wordcount.git")
        for command in ("git push upstream main", "git push https://github.com/example/wordcount.git main",
                        "git remote add other https://example.com/x.git",
                        "git remote set-url origin https://example.com/x.git",
                        "gh pr create --title x --body y", "gh pr merge --squash",
                        "gh api -X POST repos/example/wordcount/pulls -f title=x",
                        "git config --unset engineeringloop.dryrun", "git config engineeringloop.dryrun false",
                        f"cd {self.production} && git push upstream main"):
            refusal = self.hook(command, cwd=self.sandbox if command.startswith("cd ") else None)
            self.assertIsNotNone(refusal, command)
            self.assertIn("This is a dry run; nothing leaves this machine.", refusal)

    def test_the_gate_allows_the_sandboxs_own_origin_and_ordinary_commands(self):
        self.git(self.production, "checkout", "-q", "-b", "feature")
        for command in ("git push -u origin feature", "git push", "git status", "git add -A", "git log --oneline",
                        "git remote -v", "git config --get engineeringloop.dryrun", "gh pr view", "gh api repos/x/y",
                        "python -m unittest discover -s tests"):
            self.assertIsNone(self.hook(command), command)


if __name__ == "__main__":
    unittest.main()
