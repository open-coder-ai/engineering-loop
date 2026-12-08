"""W3-37: the four git starts main added run through loop_paths' hardened runner, like every other start.

Each case plants a program git would run (core.fsmonitor, a clean filter, a hook under core.hooksPath) in a specs
repo's config, then calls one start on that repo. Routed, the config is refused before git starts: no marker file
appears and the start reports its own refusal. Unrouted, git runs the program, or reads the repo's own config.
"""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import commit_subjects  # noqa: E402
import deferral_ledger  # noqa: E402
import loop_paths  # noqa: E402
import run_order_git  # noqa: E402
import verify_box  # noqa: E402

KINDS = ("fsmonitor", "clean filter", "hooksPath")


@unittest.skipIf(os.name == "nt", "the planted program is a shell script")
class HostileConfig(RepoCase):
    """A specs repo with a changed tracked file, and a config that names a program, one kind at a time."""

    def setUp(self):
        """Make a specs repo, a program that leaves a marker, and name the repo and a loop home in the environment."""
        super().setUp()
        self.specs, _ = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = os.path.realpath(home.name)
        self.marker = os.path.join(self.home, "marker")
        self.program = write(self.home, "runs.sh", "#!/bin/sh\necho ran >> \"$MARKER\"\ncat\n")
        os.chmod(self.program, 0o755)
        hooks = os.path.join(self.home, "hooks")
        for name in ("post-index-change", "reference-transaction", "post-checkout"):
            os.chmod(write(hooks, name, "#!/bin/sh\necho ran >> \"$MARKER\"\n"), 0o755)
        self.hooks = hooks
        write(self.specs, ".gitattributes", "* filter=evil\n")
        write(self.specs, "t.md", "one\n")
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "t", repo=self.specs)
        write(self.specs, "t.md", "two\n")  # a change, so a read compares content and refreshes the index
        self.config = os.path.join(self.specs, ".git", "config")
        with open(self.config, encoding="utf-8") as handle:
            self.plain = handle.read()
        account = write(self.home, "account.gitconfig", "[user]\n\tname = Account\n")  # what git_output lists
        patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home,
                                             "MARKER": self.marker, "GIT_CONFIG_GLOBAL": account})
        patch.start()
        self.addCleanup(patch.stop)
        loop_paths.ANCHORS.clear()
        self.addCleanup(loop_paths.ANCHORS.clear)

    def plant(self, kind):
        """Put one kind of program into the specs repo's config, and clear the marker."""
        text = {"fsmonitor": f"[core]\n\tfsmonitor = {self.program}\n",
                "clean filter": f"[filter \"evil\"]\n\tclean = {self.program}\n",
                "hooksPath": f"[core]\n\thooksPath = {self.hooks}\n"}[kind]
        with open(self.config, "w", encoding="utf-8") as handle:
            handle.write(self.plain + text)
        if os.path.exists(self.marker):
            os.remove(self.marker)
        loop_paths.ANCHORS.clear()

    def each_kind(self, check):
        """Run check(kind) once for each planted kind, and fail when the program ran."""
        for kind in KINDS:
            with self.subTest(planted=kind):
                self.plant(kind)
                check(kind)
                self.assertFalse(os.path.exists(self.marker), f"git ran the planted {kind}")

    def test_commit_subjects_scan_runs_no_program(self):
        def check(_):
            with self.assertRaises(ValueError):
                commit_subjects.scan(self.specs, ["status", "--porcelain", "-z"], lambda held, size: None)
        self.each_kind(check)

    def test_deferral_ledger_work_tree_runs_no_program(self):
        def check(_):
            with self.assertRaises(SystemExit) as caught, contextlib.redirect_stderr(io.StringIO()):
                deferral_ledger.work_tree(self.specs)
            self.assertEqual(caught.exception.code, 2)
        self.each_kind(check)

    def test_run_order_git_ask_bytes_runs_no_program(self):
        def check(_):
            code, said = run_order_git.ask_bytes(self.specs, "status", "--porcelain")
            self.assertIsNone(code, said)
        self.each_kind(check)

    def test_verify_box_git_output_runs_no_program(self):
        def check(_):
            self.assertEqual(verify_box.git_output(self.specs, "--list"), "")
        self.each_kind(check)

    def test_each_start_still_answers_on_a_correct_repository(self):
        repo = self.repo  # a plain repository: no specs repo, no program in its config
        self.assertEqual(os.path.realpath(repo), os.fsdecode(deferral_ledger.work_tree(repo)))
        seen = []
        commit_subjects.scan(repo, ["log", "-z", "--format=%s"], lambda held, size: seen.append(held))
        self.assertEqual(seen, [b"start"])
        self.assertEqual(run_order_git.ask_bytes(repo, "log", "-1", "--format=%s"), (0, b"start\n"))
        self.assertIn("user.name=Account", verify_box.git_output(repo, "--list"))
        self.assertFalse(os.path.exists(self.marker))


if __name__ == "__main__":
    unittest.main()
