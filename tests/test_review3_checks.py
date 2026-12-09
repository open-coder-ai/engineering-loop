"""Review 3 findings: Astra 7, 10 and 12 (line endings, inline CI events, the item limit), Carbon 8 and 12 (prefixes)."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

from helpers import GIT_IDENTITY, SCRIPTS

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import merge_policy  # noqa: E402
import preflight  # noqa: E402
import project_run  # noqa: E402
from test_project_run import preflight as preflight_text  # noqa: E402

FIXTURE = os.path.join(SCRIPTS, "dry_run_cases", "project-three-items", "project-folder", "preflight.md")
JOB = "\njobs:\n  check:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"


class LineEndings(unittest.TestCase):
    """Finding 7: a clean checkout that converts line endings is not uncommitted work; a real edit still is."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        self.git("init", "-q", "-b", "feature/example")
        self.git("config", "core.autocrlf", "true")
        os.makedirs(os.path.join(self.tmp, "project"))
        self.path = os.path.join(self.tmp, "project", "preflight.md")
        raw = b"- Item merges: auto\n"
        with open(self.path, "wb") as handle:
            handle.write(raw.replace(b"\n", b"\r\n"))
        with open(os.path.join(self.tmp, "project", "approval.json"), "w", encoding="utf-8") as handle:
            json.dump({"files": {"preflight.md": hashlib.sha256(raw).hexdigest()}}, handle)
        self.git("add", "project")
        self.git("-c", "commit.gpgsign=false", "commit", "-q", "-m", "fixture")

    def git(self, *args):
        """Run git in the fixture repo and return its output."""
        return subprocess.run(["git", "-C", self.tmp, *args], capture_output=True, text=True, check=True,
                              env={**os.environ, **GIT_IDENTITY}).stdout.strip()

    def test_a_clean_crlf_checkout_is_the_approved_preflight(self):
        self.assertEqual(self.git("status", "--porcelain"), "")
        text, why = merge_policy.approved_preflight({"folder": self.tmp})
        self.assertIsNone(why)
        self.assertEqual(merge_policy.asked_for(text), "auto")

    def test_a_substantive_edit_on_the_same_checkout_is_still_uncommitted(self):
        with open(self.path, "wb") as handle:
            handle.write(b"- Item merges: pr-only\r\n")
        self.assertEqual(merge_policy.approved_preflight({"folder": self.tmp}),
                         (None, "preflight.md has uncommitted changes"))


class ItemHours(unittest.TestCase):
    """Finding 12: one parser reads the whole 'Time limit per item' value for both the approval and the driver."""

    def edited(self, value):
        """Return the shipped fixture's preflight.md with the item limit set to value."""
        with open(FIXTURE, encoding="utf-8") as handle:
            return handle.read().replace("Time limit per item: 1 hours", f"Time limit per item: {value}")

    def test_a_negative_or_zero_limit_is_refused_by_both_readers(self):
        for value in ("-2 hours", "[-2] hours", "0 hours", "1 hours or -2 hours", "about 2 hours", "2 hours max"):
            with self.assertRaises(project_run.Refused, msg=value):
                project_run.read_preflight(self.edited(value))

    def test_a_negative_or_sign_prefixed_count_in_the_budget_is_refused_not_read_as_positive(self):
        for old, bad in (("project 12 sessions", "project -5 sessions"), ("project 12 sessions", "project [-5] sessions"),
                         ("none tokens", "-9 tokens"), ("none hours", "-3 hours")):
            with open(FIXTURE, encoding="utf-8") as handle:
                text = handle.read()
            self.assertIn(old, text)
            with self.assertRaises(project_run.Refused, msg=bad):
                project_run.read_preflight(text.replace(old, bad, 1))

    def test_a_positive_limit_reads_the_same_in_both(self):
        for value, hours in (("1 hours", 1.0), ("[2.5] hours", 2.5), ("0.0005 hours", 0.0005), ("1 hour", 1.0)):
            self.assertEqual(project_run.read_preflight(self.edited(value))["hours"], hours, value)
            self.assertEqual(check_backlog.item_hours(value), hours, value)
        self.assertEqual(project_run.read_preflight(preflight_text())["hours"], 1.0)


class ShellPrefixes(unittest.TestCase):
    """Carbon 8 and 12: a Windows shell or an .exe name is as broad as its plain name, at approval and at launch."""

    BROAD = ("cmd", "cmd /c", "bash.exe", "pwsh", "powershell", "powershell.exe", "python.exe", "git.exe", "Bash.EXE",
             "git.cmd", "sh.bat", "env.com")

    def test_each_broad_prefix_is_refused_by_the_approval_and_by_the_driver(self):
        for entry in self.BROAD:
            self.assertTrue(check_backlog.prefix_problem(entry), entry)
            with self.assertRaises(project_run.Refused, msg=entry) as caught:
                project_run.tool_rules([entry])
            self.assertIn("too broad", str(caught.exception), entry)

    def test_ordinary_commands_stay_silent(self):
        for entry in ("python -m unittest", "python3 -m unittest", "git status", "python.exe -m unittest",
                      "git.exe status", "python check.py", "npm test"):
            self.assertIsNone(check_backlog.prefix_problem(entry), entry)
            self.assertEqual(project_run.tool_rules([entry]), [f"Bash({entry} *)"])

    def test_python3_rules_get_their_dash_b_twin_as_python_ones_do(self):
        entry = project_run.headless_entry("claude")
        rules = project_run.twinned(project_run.tool_rules(["python3 -m unittest", "python -m unittest"]), entry)
        self.assertIn("Bash(python3 -B -m unittest *)", rules)
        self.assertIn("Bash(python -B -m unittest *)", rules)
        self.assertEqual(len(rules), 4)


if __name__ == "__main__":
    unittest.main()
