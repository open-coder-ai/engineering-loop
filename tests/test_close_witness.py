"""SEC-1d: the note of a begun close review adds only its own entry and never touches the accepted rows."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import close_witness
import person_step

NAME = "close-review-accepted.json"
HEAD, OTHER = "a" * 40, "b" * 40


class Witness(unittest.TestCase):
    """A loop home whose accept record holds one accepted row."""

    def setUp(self):
        """Make the loop home, a spec folder and the accept record."""
        home, spec = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.addCleanup(spec.cleanup)
        self.home, self.spec = os.path.realpath(home.name), os.path.realpath(spec.name)
        self.path = os.path.join(self.home, NAME)
        self.accepted = {os.path.join(self.spec, "elsewhere"): [{"head": HEAD, "digest": "d" * 16, "reason": "read"}]}
        person_step.write_file(self.path, self.accepted, NAME)
        patcher = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home})
        patcher.start()
        self.addCleanup(patcher.stop)

    def raw(self):
        """Return the record's bytes."""
        with open(self.path, "rb") as handle:
            return handle.read()

    def test_it_adds_only_the_begun_entry_and_leaves_the_accepted_rows_as_they_were(self):
        before = self.raw()
        close_witness.note_begun(self.spec, HEAD)
        record = json.loads(self.raw())
        self.assertEqual(record.pop("begun"), {self.spec: [HEAD]})
        self.assertEqual(record, self.accepted)
        person_step.write_file(self.path, record, NAME)
        self.assertEqual(self.raw(), before)  # without the entry the file is byte-identical to what it was

    def test_a_crafted_spec_path_changes_nothing_but_its_own_begun_entry(self):
        odd = [os.path.join(self.spec, "begun"), os.path.join(self.spec, "a", "..", "b"), self.spec + "/x\n{\"k\": 1}",
               os.path.join(self.spec, '"], "begun": {"'), os.path.join(self.spec, "elsewhere")]
        for path in odd:
            close_witness.note_begun(path, HEAD)
        record = json.loads(self.raw())
        begun = record.pop("begun")
        self.assertEqual(record, self.accepted)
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
        for text in ("{not json", "[1]", '{"begun": []}', wrong):
            with open(self.path, "w", encoding="utf-8") as handle:
                handle.write(text)
            with self.assertRaises((ValueError, TypeError), msg=text):
                close_witness.note_begun(self.spec, HEAD)
            with open(self.path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), text)

    def test_no_record_yet_is_created_with_only_the_begun_entry(self):
        os.remove(self.path)
        close_witness.note_begun(self.spec, HEAD)
        self.assertEqual(json.loads(self.raw()), {"begun": {self.spec: [HEAD]}})


if __name__ == "__main__":
    unittest.main()
