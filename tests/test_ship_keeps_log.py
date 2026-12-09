"""W3-30: ship keeps a finished run's log beside verify.md, and the kept log holds no secret and no local path."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from guard_fixtures import AWS, GITHUB, GitCase
from helpers import run_script

PLUGIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins", "engineering-loop")


def read(*parts):
    """Return a skill file's text with line breaks and indentation folded to single spaces."""
    with open(os.path.join(PLUGIN, "skills", *parts), encoding="utf-8") as handle:
        return re.sub(r"\s+", " ", handle.read())


def kept_log_rule():
    """Return the run-log.md bullet that says how a finished run's log is kept."""
    return read("rules", "run-log.md").split("**Kept log.**")[1].split(" - **")[0]


def path_pattern():
    """Return the rule's path check as a Python regex (the grep -E pattern, its POSIX space class translated)."""
    found = re.search(r"grep -En -e '([^']+)'", kept_log_rule())
    assert found, "the Kept log rule gives no grep -En -e '...' path check"
    return re.compile(found.group(1).replace("[[:space:]]", r"\s"))


class ShipText(unittest.TestCase):
    """The ship skill keeps the log, and deletes .run/ only after the log is committed."""

    def setUp(self):
        """Read the ship skill and cut out its step 7."""
        self.ship = read("ship", "SKILL.md")
        self.step7 = self.ship.split("7. **End of the run**")[1].split("8. Report")[0]

    def test_step_one_no_longer_says_the_log_is_never_committed(self):
        self.assertNotIn("it is never committed", self.ship)
        self.assertIn("step 7 commits a copy of its log", self.ship.split("2. **Push**")[0])

    def test_the_log_is_kept_and_committed_before_run_is_deleted(self):
        keep = self.step7.index("keep the log as `run-log.md` says")
        commit = self.step7.index("commit the specs repo with it")
        delete = self.step7.index("delete `.run/` from disk")
        self.assertLess(keep, commit)
        self.assertLess(commit, delete)

    def test_run_is_not_deleted_before_the_commit_in_any_wording(self):
        before_commit = self.step7.split("commit the specs repo with it")[0]
        self.assertNotIn("delete `.run/`", before_commit)
        self.assertNotIn("rm -rf", self.step7)

    def test_a_run_that_stopped_early_keeps_run_for_resume(self):
        self.assertIn("If the run stopped for any other reason, keep `.run/` on this machine so the run can resume here",
                      self.step7)

    def test_the_path_is_named_once_in_run_log_md_and_not_restated_in_ship(self):
        self.assertNotIn("run-log.jsonl", self.step7)
        rule = kept_log_rule()
        self.assertIn("[spec-folder]/run-log.jsonl", rule)
        self.assertIn("beside `verify.md`", rule)
        self.assertEqual(read("rules", "run-log.md").count("**Kept log.**"), 1)

    def test_a_stopped_run_and_folder_mode_write_no_copy(self):
        rule = kept_log_rule()
        self.assertIn("A run that stopped for any other reason keeps `.run/` and writes no copy", rule)
        self.assertIn("Folder mode has no ship step and keeps no copy", rule)


class SampleLog(GitCase):
    """A log written by collect_run_summary.py: the rule's path check and the guard scan on the specs commit."""

    def setUp(self):
        """Write a real log with a few records into a spec folder and read it."""
        super().setUp()
        spec = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(spec, ignore_errors=True))
        for args in (("stage", "--stage", "ship"), ("refusal", "--stage", "build", "--policy", "loop-gate",
                                                    "--agent", "implementer", "--where", "commit"),
                     ("fix-round", "--stage", "ship")):
            code, _, err = run_script("collect_run_summary.py", "record", spec, *args)
            self.assertEqual(code, 0, err)
        with open(os.path.join(spec, ".run", "run-log.jsonl"), encoding="utf-8") as handle:
            self.log = handle.read()
        self.assertEqual(len(self.log.splitlines()), 3)

    def test_a_real_log_has_no_local_path(self):
        self.assertIsNone(path_pattern().search(self.log))

    def test_the_path_check_finds_each_local_path_form(self):
        for path in ("/home/user/work", "/Users/me/work", "/tmp/x/y", "/root/.cache/z", "C:\\\\Users\\\\me", "D:/work/x"):
            self.assertIsNotNone(path_pattern().search(f'{{"kind": "refusal", "where": "{path}/f.py"}}\n'), path)

    def test_the_path_check_leaves_relative_paths_and_urls_alone(self):
        for text in ('"path": "tests/tmp/x.py"', '"path": "src/home/a.py"', '"why": "see https://example.com/a/b"',
                     '"path": "plugins/engineering-loop/scripts/x.py"'):
            self.assertIsNone(path_pattern().search(text), text)

    def committed(self, text):
        """Commit the log text beside verify.md in a spec folder and return the guard scan's (code, stdout)."""
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"specs/001-x/verify.md": "v\n", "specs/001-x/run-log.jsonl": text}, "keep the log")
        code, out, _ = self.scan(base, head, packs="loop-basics")
        return code, out

    def test_a_persons_guard_scan_passes_a_real_log_and_reports_a_secret_in_a_kept_one(self):
        code, out = self.committed(self.log)
        self.assertEqual(code, 0, out)
        self.assertNotIn("credential-pattern", out)
        for secret in (AWS, GITHUB):
            code, out = self.committed(self.log + f'{{"kind": "refusal", "why": "key {secret}"}}\n')
            self.assertIn("secrets/credential-pattern", out, secret)
            self.assertIn("run-log.jsonl", out)

    def test_no_run_scans_for_secrets_because_the_scanner_is_for_a_person(self):
        rule = kept_log_rule()
        self.assertIn("No run scans for secrets", rule)
        self.assertNotIn("guard_scan.py\" scan", rule)

    def test_the_log_is_not_in_a_gitignore_of_the_spec_folder(self):
        self.commit({".gitignore": ".run/\n"}, "ignore .run")
        self.git("add", "-f", "--", ".gitignore")
        self.commit({"specs/001-x/run-log.jsonl": self.log}, "keep")
        self.assertEqual(self.git("ls-files", "specs/001-x/run-log.jsonl"), "specs/001-x/run-log.jsonl")
        self.assertEqual(subprocess.run(["git", "-C", self.repo, "check-ignore", "specs/001-x/run-log.jsonl"],
                                        capture_output=True, check=False).returncode, 1)


if __name__ == "__main__":
    unittest.main()
