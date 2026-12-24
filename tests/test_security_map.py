"""Tests for docs/security-map.md: made from its data, every entry answered, every card named real."""
import os
import re
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import gen_security_map
import select_attacks_cards

SIZES = {"CWE Top 25": 25, "OWASP Top 10 (": 10, "OWASP API": 10, "OWASP ASVS": 80, "OWASP Top 10 for LLM": 10}


class SecurityMap(unittest.TestCase):
    """The page and its data."""

    def test_the_page_is_what_the_data_gives(self):
        with open(gen_security_map.PAGE, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), gen_security_map.render(gen_security_map.load()))

    def test_every_entry_has_a_card_or_a_reason(self):
        for catalogue in gen_security_map.load()["catalogues"]:
            ids = [entry["id"] for entry in catalogue["entries"]]
            self.assertEqual(len(ids), len(set(ids)), catalogue["name"])
            for entry in catalogue["entries"]:
                self.assertTrue(bool(entry.get("cards")) != bool(entry.get("why")),
                                f"{catalogue['name']} {entry['id']}: cards or why, one of them")

    def test_no_entry_of_a_numbered_catalogue_is_left_out(self):
        catalogues = gen_security_map.load()["catalogues"]
        for prefix, size in SIZES.items():
            found = [item for item in catalogues if item["name"].startswith(prefix)]
            self.assertEqual([len(item["entries"]) for item in found], [size], prefix)

    def test_every_card_named_is_shipped(self):
        shipped = {name[:-3] for name in os.listdir(select_attacks_cards.CARDS)} \
            if os.path.isdir(select_attacks_cards.CARDS) else set()
        if not shipped:
            self.skipTest("no card file in this tree yet")
        data = gen_security_map.load()
        named = {ident for catalogue in data["catalogues"] for entry in catalogue["entries"]
                 for ident in entry.get("cards", [])} | set(data["beyond"]["cards"])
        self.assertEqual(sorted(named - shipped), [])
        self.assertEqual(sorted(shipped - named), [], "a card no catalogue entry names")
        self.assertTrue(all(re.fullmatch(select_attacks_cards.ID, ident) for ident in shipped))


if __name__ == "__main__":
    unittest.main()
