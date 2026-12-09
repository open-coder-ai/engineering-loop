"""W3-37: the four git starts main added run through loop_paths' hardened runner, like every other start.

Each case plants a program git would run (core.fsmonitor, a clean filter, a hook under core.hooksPath) in a specs
repo's config, then calls one start on that repo. Routed, the config is refused before git starts: no marker file
appears and the start reports its own refusal. Unrouted, git runs the program, or reads the repo's own config.
"""
import contextlib
import io
import os
import sys
import subprocess
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import commit_subjects  # noqa: E402
import loop_paths  # noqa: E402
import loop_md  # noqa: E402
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

    def test_loop_md_read_is_refused_and_runs_no_program(self):
        setting = {"fsmonitor": "core.fsmonitor", "clean filter": "filter.evil.clean", "hooksPath": "core.hookspath"}

        def check(kind):
            with self.assertRaises(SystemExit) as caught, contextlib.redirect_stderr(io.StringIO()) as said:
                loop_md.read(self.specs, "status", "--porcelain")
            self.assertEqual(caught.exception.code, 2)
            self.assertIn(f"sets {setting[kind]}, which the loop does not write", said.getvalue())
        self.each_kind(check)

    def test_verify_box_git_output_runs_no_program(self):
        def check(_):
            self.assertEqual(verify_box.git_output(self.specs, "--list"), "")
        self.each_kind(check)

    def test_each_start_still_answers_on_a_correct_repository(self):
        repo = self.repo  # a plain repository: no specs repo, no program in its config
        seen = []
        commit_subjects.scan(repo, ["log", "-z", "--format=%s"], lambda held, size: seen.append(held))
        self.assertEqual(seen, [b"start"])
        self.assertEqual(loop_md.read(repo, "log", "-1", "--format=%s").stdout, b"start\n")
        self.assertIn("user.name=Account", verify_box.git_output(repo, "--list"))
        self.assertFalse(os.path.exists(self.marker))


@unittest.skipIf(os.name == "nt", "the planted program is a shell script")
class PlainRepositoryPrograms(RepoCase):
    """A plain (no specs repo) repository whose config names a smudge, clean or textconv program: none runs.

    The smudge and textconv commands are ones no_programs' --no-textconv cannot stop (cat-file --filters and
    --textconv), the clean command runs on a work tree compare (status): they are switched off only by the `-c` pairs
    of loop_paths.harden's `programs=`.
    """

    def setUp(self):
        """Commit a file that goes through a filter and a textconv, then plant their programs and edit the file."""
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.marker = os.path.join(os.path.realpath(home.name), "marker").replace("\\", "/")
        write(self.repo, ".gitattributes", "*.txt filter=evil diff=evil\n")
        write(self.repo, "f.txt", "one\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "second")
        for key in ("filter.evil.smudge", "filter.evil.clean", "diff.evil.textconv"):
            self.git("config", key, f"touch '{self.marker}'; cat")
        write(self.repo, "f.txt", "two\n")  # a change, so a work tree compare runs the clean command

    def reads(self):
        """Return (label, call) for each read that would run one of the programs."""
        repo = self.repo
        return [("smudge", lambda: loop_md.read(repo, "cat-file", "--filters", "HEAD:f.txt")),
                ("textconv", lambda: loop_md.read(repo, "cat-file", "--textconv", "HEAD:f.txt")),
                ("clean", lambda: loop_md.read(repo, "status", "--porcelain")),
                ("smudge", lambda: commit_subjects.scan(repo, ["cat-file", "--filters", "HEAD:f.txt"], lambda *_: None)),
                ("textconv", lambda: commit_subjects.scan(repo, ["cat-file", "--textconv", "HEAD:f.txt"],
                                                          lambda *_: None)),
                ("clean", lambda: commit_subjects.scan(repo, ["status", "--porcelain"], lambda *_: None))]

    def test_a_plain_git_read_runs_each_program(self):
        """The control: without the switches each read runs its program, so the fixture can fail."""
        for label, args in (("smudge", ["cat-file", "--filters", "HEAD:f.txt"]),
                            ("textconv", ["cat-file", "--textconv", "HEAD:f.txt"]), ("clean", ["status", "--porcelain"])):
            with self.subTest(program=label):
                if os.path.exists(self.marker):
                    os.remove(self.marker)
                self.git(*args)
                self.assertTrue(os.path.exists(self.marker), f"the planted {label} does not fire here")

    def test_no_read_of_the_two_starts_runs_a_program_of_a_plain_repository(self):
        for number, (label, call) in enumerate(self.reads()):
            with self.subTest(program=label, read=number):
                if os.path.exists(self.marker):
                    os.remove(self.marker)
                try:
                    call()
                except ValueError:
                    pass  # git may refuse the read once the program is switched off: it is the program that must not run
                self.assertFalse(os.path.exists(self.marker), f"git ran the planted {label}")


class ReadRefusals(unittest.TestCase):
    """loop_md.read keeps its contract when loop_md's filters_off stops: the read stops (cannot check), never runs."""

    def test_a_filter_name_with_an_equals_sign_stops_the_read_with_a_reason(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        repo = os.path.realpath(folder.name)
        subprocess.run(["git", "init", "-q", repo], check=True, capture_output=True)
        with open(os.path.join(repo, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write('[filter "a=b"]\n\tclean = cat\n')
        with self.assertRaises(SystemExit) as caught, contextlib.redirect_stderr(io.StringIO()) as said:
            loop_md.read(repo, "status", "--porcelain")
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("the repository names a filter with `=` in its name (a=b)", said.getvalue())

    def test_an_unreadable_config_stops_the_read(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        with self.assertRaises(SystemExit) as caught, contextlib.redirect_stderr(io.StringIO()) as said:
            loop_md.read(os.path.join(os.path.realpath(folder.name), "missing"), "status")
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("error: git config --list: fatal: cannot change to", said.getvalue())


if __name__ == "__main__":
    unittest.main()
