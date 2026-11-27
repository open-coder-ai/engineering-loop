"""Tests that every workflow file meets the repo's supply-chain conditions (stdlib only, no YAML parser)."""
import glob
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKFLOWS = sorted(glob.glob(os.path.join(ROOT, ".github", "workflows", "*.y*ml")))
USES = re.compile(r"""\buses\s*:\s*["']?([^\s"',}#]+)""")
PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
TOP_PERMISSIONS = re.compile(r"(?m)^permissions\s*:")
TRIGGER = re.compile(r"\bpull_request_target\b")
JOB = re.compile(r"(?m)^  [\w-]+:\s*$")


def strip_comments(text):
    """Return the text with full-line and trailing YAML comments removed."""
    return "\n".join(re.sub(r"(^|\s)#.*$", "", line) for line in text.splitlines())


def unpinned(text):
    """Return each `uses:` reference that is neither a local path nor pinned to a 40-hex commit SHA."""
    refs = USES.findall(strip_comments(text))
    return [ref for ref in refs if not ref.startswith("./") and not PINNED.match(ref)]


def read(path):
    """Return a workflow file's text."""
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.read()


class WorkflowFiles(unittest.TestCase):
    """Each workflow under .github/workflows pins its actions and keeps a safe trigger and permissions."""

    def test_there_are_workflows_to_check(self):
        names = {os.path.basename(path) for path in WORKFLOWS}
        self.assertTrue({"ci.yml", "codeql.yml", "release.yml", "security.yml"} <= names, names)

    def test_every_uses_is_pinned_to_a_full_commit_sha(self):
        for path in WORKFLOWS:
            self.assertEqual(unpinned(read(path)), [], path)

    def test_no_workflow_uses_pull_request_target(self):
        for path in WORKFLOWS:
            self.assertIsNone(TRIGGER.search(strip_comments(read(path))), path)

    def test_no_workflow_runs_on_workflow_run(self):
        for path in WORKFLOWS:
            self.assertIsNone(re.search(r"\bworkflow_run\b", strip_comments(read(path))), path)

    def test_every_workflow_sets_top_level_permissions(self):
        for path in WORKFLOWS:
            self.assertRegex(strip_comments(read(path)), TOP_PERMISSIONS, path)

    def test_every_job_has_a_timeout_and_every_workflow_a_concurrency_group(self):
        for path in WORKFLOWS:
            text = strip_comments(read(path))
            jobs = text[text.index("\njobs:"):]
            self.assertEqual(len(JOB.findall(jobs)), jobs.count("timeout-minutes:"), path)
            self.assertIn("\nconcurrency:", text, path)

    def test_every_checkout_drops_credentials(self):
        for path in WORKFLOWS:
            text = strip_comments(read(path))
            self.assertEqual(text.count("actions/checkout@"), text.count("persist-credentials: false"), path)

    def test_release_acts_only_on_a_manual_trigger(self):
        text = strip_comments(read(os.path.join(ROOT, ".github", "workflows", "release.yml")))
        trigger = text[text.index("\non:"):text.index("\npermissions:")]
        self.assertIn("workflow_dispatch:", trigger)
        for other in ("push:", "pull_request:", "schedule:", "tags:", "release:", "create:"):
            self.assertNotIn(other, trigger)


class PinDetection(unittest.TestCase):
    """The pin check itself catches every shape a mutable reference can take."""

    sha = "a" * 40

    def test_block_style_tag_and_branch_refs_are_caught(self):
        self.assertEqual(unpinned("steps:\n  - uses: actions/checkout@v4\n"), ["actions/checkout@v4"])
        self.assertEqual(unpinned("  uses: a/b@main\n"), ["a/b@main"])

    def test_flow_style_and_quoted_refs_are_caught(self):
        self.assertEqual(unpinned("steps: [{uses: a/b@v1, with: {x: 1}}]"), ["a/b@v1"])
        self.assertEqual(unpinned("- uses: 'a/b@v1'\n- uses: \"c/d@v2\"\n"), ["a/b@v1", "c/d@v2"])
        self.assertEqual(unpinned("- {name: x, uses: a/b@" + "a" * 39 + "}"), ["a/b@" + "a" * 39])

    def test_a_short_or_non_hex_sha_is_caught(self):
        self.assertEqual(unpinned("- uses: a/b@" + "g" * 40), ["a/b@" + "g" * 40])

    def test_a_full_sha_a_local_action_and_a_comment_pass(self):
        text = f"- uses: a/b/c@{self.sha} # v1\n- uses: ./local\n# uses: x/y@v1\n- {{uses: a/b@{self.sha}}}\n"
        self.assertEqual(unpinned(text), [])


if __name__ == "__main__":
    unittest.main()
