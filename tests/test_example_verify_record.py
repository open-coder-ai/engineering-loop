"""Tests for docs/examples/verify-record.yml: pinned actions, safe trigger and permissions, a real ci command line."""
import os
import re
import shlex
import sys
import unittest
from unittest import mock

from test_workflows import PINNED, TRIGGER, USES, strip_comments

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(ROOT, "docs", "examples", "verify-record.yml")
sys.path.insert(0, os.path.join(ROOT, "plugins", "engineering-loop", "scripts"))
import verify_record  # noqa: E402

HEAD = "a" * 40


def example():
    """Return the example's text without comments."""
    with open(EXAMPLE, encoding="utf-8", newline="") as handle:
        return strip_comments(handle.read())


def ci_words():
    """Return the example's `verify_record.py ci` command as words, with its variables filled in."""
    run = re.search(r"run: >-\n((?:[ \t]+\S.*\n)+)", example()).group(1)
    text = " ".join(run.split()).replace("$HEAD_SHA", HEAD).replace("$SPEC_FOLDER", "proj/001-x")
    return shlex.split(text.replace('"', "'"))


class ExampleWorkflow(unittest.TestCase):
    """The example keeps the repo's supply-chain conditions."""

    def test_every_action_is_pinned_to_a_full_commit_sha(self):
        refs = USES.findall(example())
        self.assertTrue(refs)
        self.assertEqual([ref for ref in refs if not PINNED.match(ref)], [])

    def test_no_pull_request_target(self):
        self.assertIsNone(TRIGGER.search(example()))

    def test_only_read_permissions_and_no_secrets(self):
        text = example()
        blocks = re.findall(r"(?m)^\s*permissions\s*:\s*\n((?:[ \t]+\S.*\n)+)", text)
        self.assertEqual(blocks, ["  contents: read\n"])
        self.assertIsNone(re.search(r"\bsecrets\b", text))

    def test_the_gate_job_needs_the_check_and_runs_always(self):
        text = example()
        self.assertRegex(text, r"needs: verify-record\n\s+if: always\(\)")
        self.assertIn('test "$RESULT" = "success"', text)

    def test_the_checker_comes_from_the_base_commit_not_the_pull_request(self):
        text = example()
        self.assertRegex(text, r"ref: \$\{\{ github\.event\.pull_request\.base\.sha \}\}\n\s+path: checker")
        self.assertIn("python3 checker/plugins/engineering-loop/scripts/verify_record.py ci", text)


class ExampleCommand(unittest.TestCase):
    """The example's ci command line is one verify_record.py accepts."""

    def test_the_argument_parser_accepts_it(self):
        words = ci_words()
        argv = words[words.index("ci"):]
        with mock.patch.object(verify_record, "ci", return_value=0) as run:
            self.assertEqual(verify_record.main(argv), 0)
        args = run.call_args[0][0]
        self.assertEqual((args.specs, args.production, args.head), ("specs", "production", HEAD))
        self.assertEqual((args.spec_folder, args.merge), ("proj/001-x", True))


if __name__ == "__main__":
    unittest.main()
