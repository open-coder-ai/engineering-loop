"""Tests for the one strict reader of the tests-lock hand-over manifest, in every command that reads it."""
import json
import os

from helpers import RepoCase, run_script, write

TEST = "tests/test_new.py"
SHA = "a" * 64
BAD = {
    "pair form": json.dumps({"files": [[TEST, SHA]]}),
    "list of names": json.dumps({"files": [TEST]}),
    "duplicate path": '{"files": {"%s": "%s", "%s": "%s"}}' % (TEST, SHA, TEST, SHA),
    "duplicate files key": '{"files": {"%s": "%s"}, "files": {}}' % (TEST, SHA),
    "absolute path": json.dumps({"files": {"/etc/passwd": SHA}}),
    "parent part": json.dumps({"files": {"../x.py": SHA}}),
    "backslash path": json.dumps({"files": {"tests\\x.py": SHA}}),
    "empty path": json.dumps({"files": {"": SHA}}),
    "dot part": json.dumps({"files": {"./x.py": SHA}}),
    "hash not a string": json.dumps({"files": {TEST: 5}}),
    "hash too short": json.dumps({"files": {TEST: "abc"}}),
    "hash not hex": json.dumps({"files": {TEST: "g" * 64}}),
    "hash in capitals": json.dumps({"files": {TEST: "A" * 64}}),
    "files is a string": json.dumps({"files": "x"}),
    "files missing": json.dumps({"other": {}}),
    "top level a list": "[]",
    "top level a string": '"x"',
    "extra top-level key": json.dumps({"files": {TEST: SHA}, "extra": 1}),
    "not JSON": "{",
}


class ManifestReaders(RepoCase):
    """Both readers of the manifest, 'check --manifest' and 'lock --manifest', refuse the same inputs."""

    def setUp(self):
        """Hand over one new test and record its manifest."""
        super().setUp()
        write(self.repo, TEST, "assert new() == 1\n")
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-x")
        self.manifest = os.path.join(self.spec, ".run", "handoff", "T01", "tests-lock.json")
        code, out, err = run_script("check_tests_locked.py", "record", "--manifest", self.manifest, "--repo", self.repo)
        self.assertEqual(code, 0, out + err)

    def readers(self, manifest):
        """Run each command that reads a manifest on it; return {command: (code, stdout, stderr)}."""
        return {
            "check": run_script("check_tests_locked.py", "check", "--manifest", manifest, "--repo", self.repo),
            "lock": run_script("check_tests_locked.py", "lock", self.spec, "--task", "T01", "--manifest", manifest,
                               "--repo", self.repo),
        }

    def test_the_manifest_record_writes_is_accepted_by_every_reader(self):
        for name, (code, out, err) in self.readers(self.manifest).items():
            self.assertEqual(code, 0, (name, out, err))

    def test_a_manifest_outside_the_schema_is_refused_by_every_reader_with_one_line_and_no_traceback(self):
        path = os.path.join(self.spec, "bad.json")
        for label, text in BAD.items():
            write(self.spec, "bad.json", text)
            for name, (code, out, err) in self.readers(path).items():
                self.assertEqual(code, 2, (label, name, out, err))
                self.assertNotIn("Traceback", err, (label, name))
                self.assertEqual(len(err.strip().splitlines()), 1, (label, name, err))
                self.assertIn("not a manifest written by 'record'", err, (label, name))

    def test_a_refused_manifest_locks_nothing(self):
        write(self.spec, "bad.json", BAD["pair form"])
        self.readers(os.path.join(self.spec, "bad.json"))
        self.assertFalse(os.path.exists(os.path.join(self.spec, "tests-lock.json")))
