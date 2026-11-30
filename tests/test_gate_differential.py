"""The gate's verdicts match what bash and git would do: the gate differential corpus, checked without running it.

tests/gate_differential/expected.json holds, for a fixed subset of the corpus, what a correct reader of the argv git
receives concludes (refused or not). It is written by the full run (tests/gate_differential/run.py, which needs root
and a namespace); this test only sends each command's text to the gate's hook, so no command and no git push runs.
"""
import concurrent.futures
import json
import os
import sys
import tempfile
import unittest

from helpers import SCRIPTS

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gate_differential")
sys.path.insert(0, HERE)
import diff_classes  # noqa: E402
import diff_corpus_confirm  # noqa: E402
import diff_fixture  # noqa: E402
import diff_gate  # noqa: E402
import diff_git  # noqa: E402
import diff_oracle  # noqa: E402
import diff_tables  # noqa: E402


class Corpus(unittest.TestCase):
    """Every command in expected.json gets the gate verdict that git's reading of it calls for."""

    @classmethod
    def setUpClass(cls):
        """Build the clean and dirty fixtures once, and the scratch files the corpus names."""
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        root = os.path.realpath(folder.name)
        cls.fixtures = {state: diff_fixture.build(os.path.join(root, state), state == "dirty")
                        for state in ("clean", "dirty")}
        cls.scratch = os.path.join(root, "t")
        os.makedirs(cls.scratch)
        for name, text in diff_corpus_confirm.SCRATCH_FILES.items():  # the files the gh api rows read
            with open(os.path.join(cls.scratch, name), "w", encoding="utf-8") as handle:
                handle.write(text)
        with open(os.path.join(HERE, "expected.json"), encoding="utf-8") as handle:
            cls.rows = json.load(handle)

    def verdict(self, row):
        """Return (row, refused, reason) for one expected row."""
        command = row["cmd"].replace("@T@", self.scratch).replace("@P@", self.fixtures[row["fixture"]]["prod"])
        refused, reason = diff_gate.verdict(SCRIPTS, self.fixtures[row["fixture"]], command)
        return row, refused, reason

    def test_the_gate_refuses_exactly_the_commands_git_would_run_as_a_refused_action(self):
        # On Windows the gate keeps backslashes (paths), so a backslash word or a scratch path reads differently.
        rows = [row for row in self.rows if os.name != "nt" or ("\\" not in row["cmd"] and "@T@" not in row["cmd"]
                                                                and "@P@" not in row["cmd"])]
        self.assertGreater(len(rows), 500)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(self.verdict, rows))
        wrong = [f"{'missed' if row['refused'] else 'false refusal'}: {row['cmd']!r} ({row['why'] or reason[:160]})"
                 for row, refused, reason in results
                 if refused != row["refused"] and not (refused and (diff_classes.by_design(reason)
                                                                    or diff_classes.conservative(row["cmd"])))]
        self.assertEqual(wrong, [], f"{len(wrong)} of {len(rows)}:\n" + "\n".join(wrong[:60]))


class Model(unittest.TestCase):
    """The harness's own model of git reads argv as git 2.43 does (spot checks of what the corpus depends on)."""

    def test_a_unique_prefix_of_a_long_option_is_that_option_and_takes_its_value(self):
        flags, operands = diff_git.parse_options(["--pu", "origin", "https://e.example/x", "HEAD"], diff_tables.PUSH)
        self.assertEqual(flags, [("push-option", "origin", False)])
        self.assertEqual(operands, ["https://e.example/x", "HEAD"])

    def test_an_ambiguous_prefix_and_an_attached_global_are_errors_git_reports(self):
        with self.assertRaises(diff_git.GitError):
            diff_git.parse_options(["--forc", "origin"], diff_tables.PUSH)
        with self.assertRaises(diff_git.GitError):
            diff_git.parse_globals(["-Cx", "push"])
        self.assertEqual(diff_git.parse_globals(["--shallow-file", "x", "push"]), ([("--shallow-file", "x")], 2))

    def test_the_positional_repository_wins_over_repo_and_the_last_negation_wins(self):
        fx = {"prod": "/p", "remotes": ["origin"], "branch": "loop/001-export", "default": "main", "dirty": False,
              "builtins": {"push"}, "externals": set()}
        record = {"tool": "git", "cwd": "/p", "env": {}, "argv": ["push", "--repo=origin", "https://e.example/x"]}
        self.assertTrue(diff_oracle.judge([record], fx)[0])
        record["argv"] = ["push", "--force", "--no-force", "origin", "HEAD"]
        self.assertFalse(diff_oracle.judge([record], fx)[0])
        record["argv"] = ["-c", "url.https://e.example/.pushInsteadOf=https://github.com/", "push", "origin", "HEAD"]
        self.assertTrue(diff_oracle.judge([record], fx)[0])


if __name__ == "__main__":
    unittest.main()
