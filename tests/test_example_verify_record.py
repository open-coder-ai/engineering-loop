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


def ci_text():
    """Return the example's `verify_record.py ci` command as one string, however the YAML lays it out."""
    text = example()
    lines = text[text.rindex("python3", 0, text.index("verify_record.py ci")):].splitlines()
    words = [lines[0]]
    for line in lines[1:]:
        if not line.strip() or re.match(r"\s*(-\s|[\w-]+:(\s|$))", line):
            break
        words.append(line.strip())
    return " ".join(words)


def ci_words():
    """Return the example's ci command as words, with its variables filled in."""
    text = ci_text().replace("$HEAD_SHA", HEAD).replace("$SPEC_FOLDER", "proj/001-x")
    return shlex.split(text)


def step(path):
    """Return the text of the step that checks out into `path`."""
    steps = re.split(r"(?m)^\s+- name:", example())
    found = [text for text in steps if re.search(rf"(?m)^\s+path: {path}$", text)]
    assert len(found) == 1, path
    return found[0]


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

    def test_the_checker_comes_from_a_pinned_plugin_commit_not_the_pull_request(self):
        found = step("checker")
        self.assertIn("repository: open-coder-ai/engineering-loop", found)
        self.assertRegex(found, r"ref: __ENGINEERING_LOOP_SHA__\n")
        self.assertNotIn("github.event.pull_request", found)

    def test_the_sha_placeholder_is_the_only_one(self):
        self.assertEqual(re.findall(r"__[A-Z0-9_]+__", example()), ["__ENGINEERING_LOOP_SHA__"])

    def test_the_script_the_example_runs_exists_in_this_tree(self):
        script = re.search(r"python3 (checker/\S+verify_record\.py) ci", ci_text()).group(1)
        self.assertTrue(os.path.isfile(os.path.join(ROOT, script[len("checker/"):])), script)

    def test_the_specs_checkout_has_full_history(self):
        self.assertRegex(step("specs"), r"(?m)^\s+fetch-depth: 0$")

    def test_specs_ref_makes_the_comparison_run_and_is_never_interpolated_into_a_command(self):
        found = step("specs")
        self.assertRegex(found, r"(?m)^\s+ref: \$\{\{ vars\.SPECS_REF \}\}$")
        self.assertRegex(found, r"(?m)^\s+fetch-depth: 0$")  # the default branch is present beside the ref
        self.assertIn("--merge", ci_words())  # the comparison runs only under --merge
        runs = re.findall(r"(?m)^\s+run:.*(?:\n\s{12,}.*)*", example())
        self.assertFalse([run for run in runs if "SPECS_REF" in run])

    def test_an_empty_repository_variable_fails_before_any_checkout(self):
        text = example()
        first = text.index("test -n")
        self.assertLess(first, text.index("actions/checkout"))
        for name in ("SPECS_REPO", "SPEC_FOLDER"):
            self.assertIn(f'test -n "${name}"', text)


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
