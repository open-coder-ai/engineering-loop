"""Tests for commit_subjects.py: it lists subjects that are not Conventional Commits headers and refuses nothing."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import GIT_IDENTITY, SCRIPTS, run_script, stand_in

sys.path.insert(0, SCRIPTS)
import commit_subjects  # noqa: E402
import loop_md  # noqa: E402

POSIX_SHELL = unittest.skipIf(os.name == "nt", "needs a POSIX shell and a stand-in git found by its bare name")

CONVENTIONAL = [
    "feat: add tag management",
    "fix(parser): read a table with no rows",
    "feat!: drop the old settings file",
    "feat(api)!: rename the run command",
    "build: pin the test runner",
    "chore: tidy the notes",
    "ci: run the suite in shards",
    "docs: say how to install",
    "style: wrap long lines",
    "refactor(gate): split the reader",
    "perf: read the log once",
    "test: 006 T05 README mentions tag management",
    "revert: feat: add tag management",
    "Feat: capital type",
    "FIX(Parser)!: any letter case",
    "Refactor: types are not case sensitive",
]
LOOP_FORMS = [  # every subject form in section 1 of the S6 design note, as written by skills and scripts
    "[006] T05 tests: README mentions tag management",
    "006 T05 tests: README mentions tag management",
    "[006] T05: README documents tag management",
    "006 T05: README documents tag management",
    "006 README documents tag management",
    "notes 006: spec",
    "notes 006: T01 tests lock",
    "notes 006: reserved (was 005)",
    "project status: 006 in build",
    "project tests lock: notes",
    "Add Chock guardrails",
    "readme-tag: the project before the dry run",
    "readme-tag: settings for the dry run",
    "notes: settings",
]
NEAR_MISSES = ["feat:no space", "feat(): empty scope", "feat(a(b)): nested scope",
               "feature: not a listed type", "Merge pull request #12 from someone/branch", "fix : space before colon"]


class Repo(unittest.TestCase):
    """A git repository with a root commit and the subjects each test commits after it."""

    def setUp(self):
        """Make an empty repository with one root commit."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = os.path.realpath(folder.name)
        self.git("init", "-q", "-b", "main")
        self.commit("root")
        self.base = self.rev()

    def git(self, *args):
        """Run git in the repository and return its stdout."""
        return subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True, text=True,
                              env={**os.environ, **GIT_IDENTITY}).stdout

    def commit(self, message):
        """Make an empty commit with the message."""
        self.git("-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "--cleanup=verbatim", "-m", message)

    def rev(self):
        """Return the sha of HEAD."""
        return self.git("rev-parse", "HEAD").strip()

    def report(self, *messages):
        """Commit the messages and return (exit code, stdout, stderr) of the script over them."""
        for message in messages:
            self.commit(message)
        return run_script("commit_subjects.py", self.repo, "--range", f"{self.base}..HEAD")

    def listed(self, out):
        """Return the subjects the report lists, oldest first, without the count line."""
        return [line.split(" ", 1)[1] for line in out.splitlines()[:-1]][::-1]


class Subjects(Repo):
    """What is listed and what is not."""

    def test_each_conventional_header_shape_is_not_listed(self):
        code, out, err = self.report(*CONVENTIONAL)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"0 of {len(CONVENTIONAL)} subjects in {self.base}..HEAD are not Conventional Commits"
                              " headers\n")

    def test_a_breaking_change_footer_under_a_conventional_header_is_not_listed(self):
        code, out, _ = self.report("feat: read settings from one file\n\nBody.\n\nBREAKING CHANGE: the old file "
                                   "is ignored\nSigned-off-by: T <t@example.com>\n")
        self.assertEqual((code, self.listed(out)), (0, []))

    def test_each_loop_form_is_listed(self):
        code, out, _ = self.report(*LOOP_FORMS)
        self.assertEqual(code, 0)
        self.assertEqual(self.listed(out), LOOP_FORMS)
        self.assertTrue(out.endswith(f"{len(LOOP_FORMS)} of {len(LOOP_FORMS)} subjects in {self.base}..HEAD are "
                                     "not Conventional Commits headers\n"), out)

    def test_near_misses_are_listed_with_their_short_sha(self):
        code, out, _ = self.report(*NEAR_MISSES)
        self.assertEqual((code, self.listed(out)), (0, NEAR_MISSES))
        self.assertEqual(out.splitlines()[0].split(" ")[0], self.rev()[:12])

    def test_a_mixed_range_lists_only_the_non_conforming_and_counts_both(self):
        code, out, _ = self.report("feat: one", "006 T05: two", "fix: three")
        self.assertEqual((code, self.listed(out)), (0, ["006 T05: two"]))
        self.assertIn("1 of 3 subjects", out)

    def test_an_empty_range_counts_zero(self):
        code, out, _ = run_script("commit_subjects.py", self.repo, "--range", f"{self.base}..{self.base}")
        self.assertEqual((code, out), (0, f"0 of 0 subjects in {self.base}..{self.base} are not Conventional "
                                          "Commits headers\n"))

    def test_a_ten_megabyte_control_character_subject_prints_one_short_line_fast(self):
        path = os.path.join(self.repo, ".git", "long-message")
        with open(path, "wb") as handle:
            handle.write(b"\x1b" * (10 * 1024 * 1024))
        self.git("-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty", "--cleanup=verbatim", "-F", path)
        started = time.monotonic()
        code, out, _ = run_script("commit_subjects.py", self.repo, "--range", f"{self.base}..HEAD")
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(code, 0)
        self.assertLess(len(out), 1024)
        line = out.splitlines()[0]
        escape = "\\u001b"
        shown = 200 // len(escape)
        self.assertEqual(line, f"{self.rev()[:12]} {escape * shown}...(+{10 * 1024 * 1024 - shown} bytes)"
                               f" [too long to classify: over {commit_subjects.HELD_BYTES} bytes]")

    def test_line_and_paragraph_separators_and_bad_bytes_print_escaped(self):
        code, out, _ = self.report("a\u2028b\u2029c")
        self.assertEqual((code, self.listed(out)), (0, ["a\\u2028b\\u2029c"]))

    def test_a_repository_whose_log_encoding_is_utf16_still_reads_as_utf8(self):
        self.commit("feat: one")
        self.commit("006 T05: two")
        self.git("config", "i18n.logOutputEncoding", "UTF-16")
        code, out, _ = run_script("commit_subjects.py", self.repo, "--range", f"{self.base}..HEAD")
        self.assertEqual((code, self.listed(out)), (0, ["006 T05: two"]))
        self.assertIn("1 of 2 subjects", out)

    def test_a_subject_over_the_held_bytes_is_listed_as_too_long_to_classify(self):
        held = commit_subjects.HELD_BYTES
        long_scope = "feat(" + "s" * (held - 41 - 8) + "): x"
        wide_space = "feat(" + "s" * (held - 41 - 9) + "): \u3000"
        code, out, _ = self.report(long_scope, wide_space, "feat(" + "s" * (held - 41 - 11) + "): x")
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual(len(lines), 3, out)
        for line in lines[:2]:
            self.assertTrue(line.endswith(f" [too long to classify: over {held} bytes]"), line)
        self.assertIn("2 of 3 subjects", lines[-1])

    def test_a_cut_never_ends_inside_a_multibyte_character(self):
        for data, kept in ((b"ab\xe2\x82", b"ab"), (b"ab\xe2\x82\xac", b"ab\xe2\x82\xac"), (b"a\xc3", b"a"),
                           (b"a\xf0\x9f\x98", b"a"), (b"a\xf0\x9f\x98\x80", b"a\xf0\x9f\x98\x80"), (b"abc", b"abc")):
            with self.subTest(data=data):
                self.assertEqual(commit_subjects.whole_characters(data), kept)

    def test_a_literal_backslash_prints_doubled_so_it_is_not_read_as_an_escape(self):
        code, out, _ = self.report("a\\u001b b")
        self.assertEqual((code, self.listed(out)), (0, ["a\\\\u001b b"]))

    def test_a_control_character_in_a_subject_prints_escaped(self):
        code, out, _ = self.report("bad\x1b[31m red")
        self.assertEqual(code, 0)
        self.assertIn("bad\\u001b[31m red", out)
        self.assertNotIn("\x1b", out)


class NeverRefuses(Repo):
    """Every outcome that is not a report is a `cannot check` line and exit 0."""

    def assert_cannot_check(self, result, *words):
        """Assert exit 0, one `cannot check` line on stdout naming the words, and nothing on stderr."""
        code, out, err = result
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("cannot check: "), out)
        self.assertEqual(len(out.splitlines()), 1, out)
        for word in words:
            self.assertIn(word, out)

    def test_a_missing_repository(self):
        missing = os.path.join(self.repo, "missing")
        self.assert_cannot_check(run_script("commit_subjects.py", missing, "--range", "a..b"), "missing")

    def test_a_folder_that_is_no_repository(self):
        with tempfile.TemporaryDirectory() as plain:
            self.assert_cannot_check(run_script("commit_subjects.py", plain, "--range", "a..b", cwd=plain), "git log")

    def test_a_range_that_names_no_commit(self):
        self.assert_cannot_check(run_script("commit_subjects.py", self.repo, "--range", "nothere..HEAD"), "nothere")

    def test_a_range_that_is_not_plain_is_not_passed_to_git(self):
        out = os.path.join(self.repo, "written")
        for span in (f"--output={out}..HEAD", "HEAD", "a...b", "a..b..c", "-p..HEAD", "a..", "..b", "a b..c",
                     "HEAD\n..HEAD", "HEAD..HEAD\n"):
            with self.subTest(span=span):
                self.assert_cannot_check(run_script("commit_subjects.py", self.repo, f"--range={span}"), "range")
        self.assertFalse(os.path.exists(out))

    def test_a_missing_commit_in_a_partial_clone_does_not_run_the_promisor_remotes_command(self):
        marker = os.path.join(self.repo, ".git", "lazy-fetch-ran").replace(os.sep, "/")
        self.git("config", "core.repositoryformatversion", "1")
        self.git("config", "extensions.partialClone", "origin")
        self.git("config", "remote.origin.url", os.path.join(self.repo, "nowhere"))
        self.git("config", "remote.origin.promisor", "true")
        self.git("config", "remote.origin.uploadpack", f"touch '{marker}'; false")
        self.assert_cannot_check(run_script("commit_subjects.py", self.repo, "--range", f"{self.base}..{'1' * 40}"),
                                 "1" * 40)
        self.assertFalse(os.path.exists(marker))

    def test_a_missing_range_option_is_a_usage_line_not_an_error_exit(self):
        self.assert_cannot_check(run_script("commit_subjects.py", self.repo), "--range")

    def test_an_abbreviated_option_is_not_taken_for_range(self):
        self.assert_cannot_check(run_script("commit_subjects.py", self.repo, "--ran", f"{self.base}..HEAD"), "--range")

    @POSIX_SHELL
    def test_a_closed_stdout_is_a_silent_exit_0(self):
        script = os.path.join(SCRIPTS, "commit_subjects.py")
        for args in ([self.repo, "--range", f"{self.base}..HEAD"], []):
            with self.subTest(args=args):
                result = subprocess.run(["sh", "-c", '"$@" >&-', "sh", sys.executable, script, *args],
                                        capture_output=False, stderr=subprocess.PIPE, check=False)
                self.assertEqual((result.returncode, result.stderr), (0, b""))

    @POSIX_SHELL
    @unittest.skipUnless(os.path.exists("/dev/full"), "no /dev/full on this system")
    def test_a_full_device_with_stderr_closed_is_exit_0(self):
        self.commit("006 T05: two")
        script = os.path.join(SCRIPTS, "commit_subjects.py")
        result = subprocess.run(["sh", "-c", '"$@" >/dev/full 2>&-', "sh", sys.executable, script, self.repo,
                                 "--range", f"{self.base}..HEAD"], check=False)
        self.assertEqual(result.returncode, 0)

    def test_a_usage_error_echoes_an_argument_escaped(self):
        self.assert_cannot_check(run_script("commit_subjects.py", self.repo, "--range", "a..b", "--x\x1b\ny"),
                                 "--x\\u001b\\u000ay")

    def test_an_empty_repository_argument_does_not_read_the_current_folder(self):
        self.commit("006 T05: two")
        self.assert_cannot_check(run_script("commit_subjects.py", "", "--range", f"{self.base}..HEAD", cwd=self.repo),
                                 "empty")

    def test_a_reader_that_closes_early_is_a_quiet_exit_0(self):
        for number in range(300):
            self.commit(f"{number:03d} T01: loop form")
        process = subprocess.Popen([sys.executable, os.path.join(SCRIPTS, "commit_subjects.py"), self.repo,
                                    "--range", f"{self.base}..HEAD"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        process.stdout.close()
        _, err = process.communicate()
        self.assertEqual((process.returncode, err), (0, b""))

    @unittest.skipUnless(os.path.exists("/dev/full"), "no /dev/full on this system")
    def test_a_full_output_device_is_a_cannot_check_line_on_stderr_and_exit_0(self):
        self.commit("006 T05: two")
        with open("/dev/full", "wb") as full:
            result = subprocess.run([sys.executable, os.path.join(SCRIPTS, "commit_subjects.py"), self.repo,
                                     "--range", f"{self.base}..HEAD"], stdout=full, stderr=subprocess.PIPE,
                                    check=False)
        self.assertEqual(result.returncode, 0)
        self.assertRegex(result.stderr.decode(), r"^cannot check: cannot write the report: .+\n$")

    def test_an_over_cap_log_stops_at_the_cap_and_names_it(self):
        self.commit("feat: one")
        out = io.StringIO()
        with mock.patch.object(loop_md, "MAX_GIT_BYTES", 10), contextlib.redirect_stdout(out):
            code = commit_subjects.main([self.repo, "--range", f"{self.base}..HEAD"])
        self.assertEqual(code, 0)
        self.assertRegex(out.getvalue(), r"^cannot check: .*over 0 MB\n$")

    def test_the_cap_and_deadline_are_the_shared_ones(self):
        self.assertIs(commit_subjects.loop_md, loop_md)
        self.assertEqual((loop_md.MAX_GIT_BYTES, loop_md.GIT_SECONDS), (256 * 1024 * 1024, 120))


FAKE_GIT = """#!{python}
import os, sys, time
mode = os.environ["FAKE_GIT_MODE"]
if "config" in sys.argv:
    sys.exit(0)  # the config read that switches the repository's programs off: this git names none
if mode == "stdin":
    sys.stdout.write("1" * 40 + "\\t" + sys.stdin.read() + "\\0")
elif mode == "flood":
    sys.stdout.write("1" * 40 + "\\tx" * 50 + "\\0")
    sys.stdout.flush()
    time.sleep(60)
else:
    time.sleep(60)
"""
LIMITED = """import os, sys
sys.path.insert(0, sys.argv[1])
import loop_md
loop_md.MAX_GIT_BYTES, loop_md.GIT_SECONDS = int(os.environ["CAP"]), float(os.environ["SECONDS"])
import commit_subjects
sys.exit(commit_subjects.main(sys.argv[2:]))
"""


@POSIX_SHELL
class Child(Repo):
    """How git is run: its environment, its stdin, its deadline, and an end when the output passes the cap."""

    def setUp(self):
        """Put a stand-in git in a folder that can go first on PATH."""
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        stand_in(folder.name, "git", FAKE_GIT)
        self.path = folder.name + os.pathsep + os.environ["PATH"]

    def limited(self, mode, cap, seconds):
        """Run main with the stand-in git, a cap and a deadline; return (exit code, stdout, seconds taken)."""
        env = {**os.environ, "PATH": self.path, "FAKE_GIT_MODE": mode, "CAP": str(cap), "SECONDS": str(seconds)}
        started = time.monotonic()
        result = subprocess.run([sys.executable, "-c", LIMITED, SCRIPTS, self.repo, "--range", "a..b"], env=env,
                                capture_output=True, text=True, timeout=60, check=False)
        return result.returncode, result.stdout, time.monotonic() - started

    def test_git_variables_of_the_caller_do_not_redirect_the_read(self):
        self.commit("006 T05: mine")
        with tempfile.TemporaryDirectory() as other:
            subprocess.run(["git", "init", "-q", other], check=True, capture_output=True)
            code, out, _ = run_script("commit_subjects.py", self.repo, "--range", f"{self.base}..HEAD",
                                      env={"GIT_DIR": os.path.join(other, ".git")})
        self.assertEqual((code, self.listed(out)), (0, ["006 T05: mine"]))

    def test_git_gets_no_stdin_of_the_caller(self):
        code, out, _ = run_script("commit_subjects.py", self.repo, "--range", "a..b", stdin="feat: from stdin",
                                  env={"PATH": self.path, "FAKE_GIT_MODE": "stdin"})
        self.assertEqual((code, out), (0, "1" * 12 + " \n1 of 1 subjects in a..b are not Conventional Commits headers\n"))

    def test_output_over_the_cap_ends_git_at_once(self):
        code, out, took = self.limited("flood", 10, 30)
        self.assertEqual(code, 0)
        self.assertRegex(out, r"^cannot check: .*over 0 MB\n$")
        self.assertLess(took, 10)

    def test_a_git_that_never_ends_is_ended_at_the_deadline(self):
        code, out, took = self.limited("silent", 1024, 1)
        self.assertEqual(code, 0)
        self.assertRegex(out, r"^cannot check: .*took over 1.0 s\n$")
        self.assertLess(took, 10)


class Types(Repo):
    """The type list is data, read from the JSON file beside the script."""

    def test_the_data_file_lists_the_eleven_types(self):
        with open(commit_subjects.TYPES_FILE, encoding="utf-8") as handle:
            types = json.load(handle)["types"]
        self.assertEqual(types, ["feat", "fix", "build", "chore", "ci", "docs", "style", "refactor", "perf", "test",
                                 "revert"])

    def run_with_types(self, text):
        """Run main in process with a types file holding the text; return (exit code, stdout)."""
        path = os.path.join(self.repo, "types.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        out = io.StringIO()
        with mock.patch.object(commit_subjects, "TYPES_FILE", path), contextlib.redirect_stdout(out):
            code = commit_subjects.main([self.repo, "--range", f"{self.base}..HEAD"])
        return code, out.getvalue()

    def test_the_script_reads_its_types_from_the_file(self):
        self.commit("feat: one")
        self.commit("fix: two")
        code, out = self.run_with_types(json.dumps({"types": ["fix"]}))
        self.assertEqual(code, 0)
        self.assertEqual([line.split(" ", 1)[1] for line in out.splitlines()[:-1]], ["feat: one"])

    def test_a_broken_types_file_is_cannot_check_and_exit_0(self):
        for text in ("{", "[]", json.dumps({"types": []}), json.dumps({"types": ["Feat"]}),
                     json.dumps({"types": ["a|b"]}), json.dumps({"types": ["feat\n"]}), "[" * 100000 + "]" * 100000):
            with self.subTest(text=text):
                code, out = self.run_with_types(text)
                self.assertEqual(code, 0)
                self.assertTrue(out.startswith("cannot check: "), out)


if __name__ == "__main__":
    unittest.main()
