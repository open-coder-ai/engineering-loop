"""An interrupted agent run is listed, not refused, and an agent run with no token count warns, not stops."""
import os
import pathlib
import tempfile
import unittest

from helpers import run_script, write

ONE_OPEN = "1 agent run has no end: interrupted or still running"


class Case(unittest.TestCase):
    """A spec folder with a settings file beside it."""

    budget_line = "- Budget per run: [3] agent runs · [1,000] tokens\n"

    def setUp(self):
        """Create the spec folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.spec_dir = os.path.join(folder.name, "001-export")
        os.makedirs(self.spec_dir)
        write(folder.name, "engineering-loop.md", self.budget_line)
        write(self.spec_dir, "spec.md", "# Spec export\n")

    def script(self, *args):
        """Run collect_run_summary.py; return (exit code, output)."""
        code, out, err = run_script("collect_run_summary.py", args[0], self.spec_dir, *args[1:])
        return code, out + err

    def record(self, kind, agent, task="T01", *more):
        """Record one event of a build agent."""
        code, out = self.script("record", kind, "--stage", "build", "--agent", agent, "--task", task, *more)
        self.assertEqual(code, 0, out)

    def summary(self, *args):
        """Write the run summary; return (printed output, file text)."""
        code, out = self.script("write", *args)
        self.assertEqual(code, 0, out)
        return out, pathlib.Path(self.spec_dir, "run-summary.md").read_text(encoding="utf-8")


class OpenRuns(Case):
    """A start with no return."""

    def test_the_summary_is_written_and_lists_the_open_start(self):
        self.record("start", "reviewer-agent")
        out, text = self.summary()
        self.assertIn(ONE_OPEN, out)
        self.assertIn(f"- Unfinished: {ONE_OPEN} (build reviewer-agent T01)", text)

    def test_an_unfinished_run_is_not_presented_as_finished(self):
        self.record("start", "verifier-agent")
        write(self.spec_dir, "verify.md", "Commit verified: " + "a" * 40 + "\n| R1 | x | y | z | pass |\n")
        _, text = self.summary()
        self.assertIn("· Finished unmeasured", text)
        self.assertIn("- Verify: unknown (a verifier run has no end)", text)

    def test_two_open_starts_and_the_line_goes_when_they_are_closed(self):
        self.record("start", "reviewer-agent")
        self.record("start", "builder-agent", "T02")
        out, _ = self.summary()
        self.assertIn("2 agent runs have no end: interrupted or still running", out)
        self.record("cancelled", "reviewer-agent")
        self.record("cancelled", "builder-agent", "T02")
        _, text = self.summary()
        self.assertNotIn("- Unfinished:", text)
        self.assertNotIn("Finished unmeasured", text)

    def test_an_open_start_counts_in_the_agent_run_limit(self):
        for task in ("T01", "T02", "T03"):
            self.record("start", "builder-agent", task)
        code, out = self.script("budget")
        self.assertEqual(code, 1, out)
        self.assertIn("3 agent runs, limit 3", out)


class UncountedRuns(Case):
    """A token limit and a run that reported no count."""

    def test_an_uncounted_run_warns_and_does_not_refuse(self):
        self.record("agent", "builder-agent")
        for command in (("budget",), ("begin", "--stage", "build", "--agent", "builder-agent", "--task", "T02")):
            code, out = self.script(*command)
            self.assertEqual(code, 0, out)
            self.assertIn("WARNING: 1 agent run(s) reported no token count", out)

    def test_the_known_tokens_still_count_against_the_limit(self):
        self.record("agent", "builder-agent")
        self.record("agent", "builder-agent", "T02", "--tokens", "1000")
        code, out = self.script("budget")
        self.assertEqual(code, 1, out)
        self.assertIn("1,000 tokens, limit 1,000", out)

    def test_the_run_limit_still_holds(self):
        for task in ("T01", "T02", "T03"):
            self.record("agent", "builder-agent", task)
        code, out = self.script("budget")
        self.assertEqual(code, 1, out)
        self.assertIn("3 agent runs, limit 3", out)
        self.assertIn("WARNING: 3 agent run(s)", out)

    def test_no_warning_without_a_token_limit(self):
        write(os.path.dirname(self.spec_dir), "engineering-loop.md", "- Budget per run: [3] agent runs · [none] tokens\n")
        self.record("agent", "builder-agent")
        self.assertNotIn("WARNING", self.script("budget")[1])


if __name__ == "__main__":
    unittest.main()
