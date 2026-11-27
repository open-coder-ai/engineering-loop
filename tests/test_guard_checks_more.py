"""Tests for the fixture marker's scope, package.json edge cases, the uses: key in every YAML shape, and the skip scan's size."""
import json
import sys
import time
import unittest

from guard_fixtures import TEST_URL, added, edited, hits

sys.path.insert(0, __import__("helpers").SCRIPTS)
from guard_checks.text_checks import conditional_lines  # noqa: E402
from guard_scan import REGISTRY, baseline  # noqa: E402

SHA = "0123456789abcdef0123456789abcdef01234567"
WORKFLOW = ".github/workflows/ci.yml"


def levels(check, *files):
    """Return the (line, severity) of what a check adds."""
    from guard_scan import added_findings
    return [(item.line, item.severity) for item in added_findings(REGISTRY[check], list(files), baseline(list(files)))]


class Marker(unittest.TestCase):
    """The marker counts only in a test path, and every use is a note."""

    def test_the_marker_is_ignored_outside_test_paths_and_honoured_in_them(self):
        line = f"url = {TEST_URL}  # guard-scan: fixture\n"
        for path in ("src/app.py", "app.py", "docs/how.md", "testing/app.py"):
            self.assertEqual(len(hits("secrets/credential-pattern", added(path, line))), 1, path)
            self.assertEqual(hits("secrets/fixture-marker-used", added(path, line)), [], path)
        for path in ("tests/a.py", "pkg/tests/a.py", "test/a.py", "src/test_a.py", "src/a_test.go", "src/a.test.js",
                     "src/a.spec.ts", "web/__tests__/a.js", "app/fixtures/a.json"):
            self.assertEqual(hits("secrets/credential-pattern", added(path, line)), [], path)
            self.assertEqual(hits("secrets/fixture-marker-used", added(path, line)), [(path, 1)], path)

    def test_the_file_marker_works_only_in_a_test_path_and_a_use_is_a_note_level_finding(self):
        text = f"# guard-scan: fixture-file\nurl = {TEST_URL}\n"
        self.assertEqual(hits("secrets/credential-pattern", added("src/data.py", text)), [("src/data.py", 2)])
        self.assertEqual(hits("secrets/credential-pattern", added("tests/data.py", text)), [])
        self.assertEqual(levels("secrets/fixture-marker-used", added("tests/data.py", text)), [(1, "minor")])
        self.assertEqual(levels("secrets/fixture-marker-used", edited("tests/a.py", text, text + "x = 1\n")), [])


class Manifests(unittest.TestCase):
    """package.json: a BOM, a file that does not parse, and the scripts npm runs on install."""

    def test_a_utf_8_bom_does_not_hide_a_postinstall_script(self):
        text = "﻿" + json.dumps({"scripts": {"postinstall": "node x.js"}})
        self.assertEqual(levels("supply-chain/install-script", added("package.json", text)), [(1, "blocker")])

    def test_a_package_json_that_does_not_parse_is_a_warning_and_one_that_always_did_is_not_new(self):
        self.assertEqual(levels("supply-chain/install-script", added("package.json", "{")), [(1, "warning")])
        self.assertEqual(levels("supply-chain/install-script", edited("package.json", "{", "{ ")), [])

    def test_the_scripts_npm_runs_on_install_are_all_listed(self):
        for name in ("preinstall", "install", "postinstall", "prepublish", "preprepare", "prepare", "postprepare"):
            self.assertEqual(len(hits("supply-chain/install-script", added("package.json", json.dumps({"scripts": {name: "x"}})))),
                             1, name)
        self.assertEqual(hits("supply-chain/install-script", added("package.json", '{"scripts": {"test": "x"}}')), [])


class Uses(unittest.TestCase):
    """The uses: key in block, flow, next-line and CR-only shapes; and what is not one."""

    def lines(self, text):
        """Return the line numbers the check reports for a workflow text."""
        return [line for _, line in hits("supply-chain/unpinned-action", added(WORKFLOW, text))]

    def test_flow_style_next_line_and_cr_only_files_are_read(self):
        self.assertEqual(self.lines("steps:\n  - {uses: actions/checkout@main, with: {a: b}}\n"), [2])
        self.assertEqual(self.lines("steps: [{uses: actions/checkout@v4}, {name: x, uses: a/b@main}]\n"), [1, 1])
        self.assertEqual(self.lines("steps:\n  - uses:\n      actions/checkout@v4\n"), [3])
        self.assertEqual(self.lines("steps:\r  - uses: actions/checkout@v4\r  - run: x\r"), [2])
        self.assertEqual(self.lines('steps:\r\n  - "uses": "actions/checkout@v4"\r\n'), [2])
        self.assertEqual(self.lines("steps:\n  - uses: org/repo/.github/workflows/x.yml@main\n"), [2])

    def test_pinned_local_commented_and_unrelated_lines_stay_silent(self):
        text = (f"steps:\n  - {{uses: actions/checkout@{SHA}}}\n  - uses: ./local\n  # - uses: a/b@main\n"
                "  - run: echo uses: a/b@main\n  - name: uses a thing\n    with:\n      uses: ''\n"
                f"  - uses:\n      actions/cache@{SHA}\n  - uses: docker://alpine@sha256:{'ab' * 32}\n")
        self.assertEqual(self.lines(text), [])

    def test_a_flow_value_closed_by_a_bracket_or_brace_is_cut_there(self):
        self.assertEqual(self.lines(f"steps: [{{uses: a/b@{SHA}}}]\n"), [])


class SkipScan(unittest.TestCase):
    """conditional_lines makes one pass with a stack, so a big file is cheap."""

    BLOCKS = {"if", "elif", "else", "try", "except", "for", "while"}

    def test_the_flags_follow_blocks_and_stop_at_a_function(self):
        lines = ["class T:", "    def a(self):", "        if x:", "            for y in z:", "                skip()",
                 "        skip()", "    def b(self):", "        try:", "            pass", "        except E:",
                 "            skip()", "        with c:", "            skip()", "", "        # note", "        skip()"]
        flags = conditional_lines(lines, self.BLOCKS)
        self.assertEqual([flags[i] for i in (4, 5, 10, 12, 15)], [True, False, True, False, False])

    def test_twenty_thousand_skip_lines_are_scanned_in_well_under_the_time_the_quadratic_walk_took(self):
        text = "class T(unittest.TestCase):\n    def test_a(self):\n" + "        self.skipTest('x')\n" * 20_000
        start = time.monotonic()
        found = hits("tests/unconditional-skip", added("tests/test_big.py", text))
        self.assertEqual(len(found), 20_000)
        self.assertLess(time.monotonic() - start, 5, "the old walk took 22 s at this size")


if __name__ == "__main__":
    unittest.main()
