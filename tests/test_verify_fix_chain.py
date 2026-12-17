"""VERIFY-FIX design items: approval_chain.own_spec reads a split status that is not what it expects without a crash."""
import json
import os
import sys
import tempfile
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import approval_chain  # noqa: E402


class OwnSpec(unittest.TestCase):
    """A split folder with a status.json, and a feature folder in it."""

    def own(self, status):
        """Return own_spec for feature 001-a of a split whose status.json holds status (any JSON value)."""
        with tempfile.TemporaryDirectory() as split:
            with open(os.path.join(split, approval_chain.STATUS), "w", encoding="utf-8") as handle:
                json.dump(status, handle)
            return approval_chain.own_spec(os.path.join(split, "001-a"))

    def test_an_item_that_is_not_a_table_is_not_an_own_spec_and_does_not_crash(self):
        for item in (5, "yes", None, [1], True):
            self.assertFalse(self.own({"items": {"001-a": item}}), item)

    def test_a_status_that_is_not_a_table_does_not_crash(self):
        for status in ([], "x", 3, {"items": []}, {"items": "x"}, {}):
            self.assertFalse(self.own(status), status)

    def test_an_item_that_wrote_its_own_spec_is_one(self):
        self.assertTrue(self.own({"items": {"001-a": {"own_spec": True}}}))
        self.assertFalse(self.own({"items": {"001-a": {"own_spec": False}}}))
        self.assertFalse(self.own({"items": {"002-b": {"own_spec": True}}}))
