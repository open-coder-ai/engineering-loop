"""SEC-1d: the note of a begun close review adds only its own entry and never touches the accepted rows."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)
import close_witness
import person_step

ACCEPTED = "close-review-accepted.json"
HEAD, OTHER = "a" * 40, "b" * 40


class Witness(unittest.TestCase):
    """A loop home whose one record holds an accepted row and the begin note of another folder."""

    def setUp(self):
        """Make the loop home, a spec folder, the accept record and a witness with an entry for another folder."""
        home, spec = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.addCleanup(spec.cleanup)
        self.home, self.spec = os.path.realpath(home.name), os.path.realpath(spec.name)
        self.path = self.accepted_path = os.path.join(self.home, ACCEPTED)
        self.accepted = {os.path.join(self.spec, "elsewhere"): [{"head": HEAD, "digest": "d" * 16, "reason": "read"}]}
        self.other = {os.path.join(self.home, "other-run"): [OTHER]}
        person_step.write_file(self.path, {**self.accepted, "begun": self.other}, ACCEPTED)
        patcher = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home})
        patcher.start()
        self.addCleanup(patcher.stop)

    def raw(self, path=None):
        """Return a record's bytes (the witness by default)."""
        with open(path or self.path, "rb") as handle:
            return handle.read()

    def rows(self):
        """Return the record without its begin notes: the accepted rows."""
        return {key: value for key, value in json.loads(self.raw()).items() if key != "begun"}

    def test_it_adds_only_its_own_folders_entry_and_leaves_the_accepted_rows_as_they_were(self):
        before = self.raw()
        close_witness.note_begun(self.spec, HEAD)
        record = json.loads(self.raw())
        self.assertEqual(record["begun"], {**self.other, self.spec: [HEAD]})
        self.assertEqual(self.rows(), self.accepted)
        person_step.write_file(self.path, {**self.accepted, "begun": self.other}, ACCEPTED)
        self.assertEqual(self.raw(), before)  # the writer round-trips the file: without the new entry, byte-identical

    def test_a_crafted_spec_path_changes_nothing_but_its_own_entry(self):
        odd = [os.path.join(self.spec, "begun"), os.path.join(self.spec, "a", "..", "b"), self.spec + "/x\n{\"k\": 1}",
               os.path.join(self.spec, '"], "begun": {"'), os.path.join(self.spec, "elsewhere")]
        for path in odd:
            close_witness.note_begun(path, HEAD)
        self.assertEqual(self.rows(), self.accepted)
        begun = json.loads(self.raw())["begun"]
        for key, heads in self.other.items():
            self.assertEqual(begun.pop(key), heads)
        self.assertEqual(set(begun), {os.path.realpath(path) for path in odd})
        self.assertTrue(all(heads == [HEAD] for heads in begun.values()))

    def test_noting_a_head_twice_adds_it_once_and_a_second_head_is_added(self):
        close_witness.note_begun(self.spec, HEAD)
        once = self.raw()
        close_witness.note_begun(self.spec, HEAD)
        self.assertEqual(self.raw(), once)
        close_witness.note_begun(self.spec, OTHER)
        self.assertEqual(close_witness.begun(self.spec), [HEAD, OTHER])

    def test_a_corrupt_or_wrongly_shaped_record_raises_and_is_not_overwritten(self):
        wrong = json.dumps({"begun": {os.path.realpath(self.spec): 5}})
        for text in ("{not json", "[1]", '{"begun": []}', '{"begun": 3}', wrong):
            with open(self.path, "w", encoding="utf-8") as handle:
                handle.write(text)
            with self.assertRaises((ValueError, TypeError), msg=text):
                close_witness.note_begun(self.spec, HEAD)
            with open(self.path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), text)

    def test_no_record_yet_is_created_with_only_this_entry(self):
        os.remove(self.path)
        close_witness.note_begun(self.spec, HEAD)
        self.assertEqual(json.loads(self.raw()), {"begun": {self.spec: [HEAD]}})


class Begin(Witness):
    """The close agent's begin notes the begin in the loop's home; it touches nothing else there."""

    def setUp(self):
        """Add a settings file for the budget check and the env the script reads."""
        super().setUp()
        self.settings = os.path.join(self.home, "engineering-loop.md")
        with open(self.settings, "w", encoding="utf-8") as handle:
            handle.write("Budget per run: 50 agent runs \u00b7 none tokens\n")
        self.env = {"ENGINEERING_LOOP_HOME": self.home, "CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}

    def begin(self, spec=None, agent="close-security-reviewer-agent", task="close", head=HEAD):
        """Run collect_run_summary.py begin; return (exit code, output)."""
        code, out, err = run_script("collect_run_summary.py", "begin", spec or self.spec, "--stage", "ship", "--agent",
                                    agent, "--task", task, "--head", head, "--settings", self.settings, env=self.env)
        return code, out + err

    def test_the_close_agents_begin_notes_the_begin_and_records_the_start(self):
        code, out = self.begin()
        self.assertEqual(code, 0, out)
        self.assertEqual(close_witness.begun(self.spec), [HEAD])
        self.assertTrue(os.path.exists(os.path.join(self.spec, ".run", "run-log.jsonl")))

    def test_another_agents_begin_or_task_notes_nothing(self):
        before = self.raw()
        for agent, task in (("verifier-agent", "close"), ("close-security-reviewer-agent", "T01")):
            code, out = self.begin(agent=agent, task=task)
            self.assertEqual(code, 0, out)
        self.assertEqual(self.raw(), before)

    def test_a_crafted_begin_leaves_the_accepted_rows_byte_identical(self):
        inner = os.path.join(self.spec, "inner")  # so the ".." case is the test's own folder, not the system's
        for name in ("begun", "x\n{\"begun\": 1}", "a b", "..", ACCEPTED):
            if os.name == "nt" and "\n" in name:
                continue  # Windows cannot name a folder with a line feed: there is nothing to craft
            folder = os.path.join(inner, name)
            os.makedirs(folder, exist_ok=True)
            code, out = self.begin(spec=folder, head=OTHER)
            self.assertEqual(code, 0, out)
        self.assertEqual(self.rows(), self.accepted)
        person_step.write_file(self.path, {**self.accepted, "begun": {}}, ACCEPTED)
        self.assertEqual(self.rows(), self.accepted)
        begun = json.loads(self.raw())["begun"]
        self.assertTrue(all(heads == [OTHER] for key, heads in begun.items() if key.startswith(self.spec)))
        outside = os.path.join(os.path.dirname(self.spec), ".run")
        self.assertFalse(os.path.exists(outside), "a begin wrote into the folder above the test's own")

    def test_a_corrupt_record_stops_begin_with_exit_2_and_is_not_overwritten_and_records_no_start(self):
        for text in ("{not json", "[1]", '{"begun": []}', '{"begun": 3}'):
            with open(self.path, "w", encoding="utf-8") as handle:
                handle.write(text)
            code, out = self.begin()
            self.assertEqual(code, 2, out)
            with open(self.path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), text)
            self.assertFalse(os.path.exists(os.path.join(self.spec, ".run", "run-log.jsonl")), text)


if __name__ == "__main__":
    unittest.main()
