"""VERIFY-FIX V13: a commit message is read as GitHub shows it, so markup does not hide an attribution."""
import sys
import time
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import pr_text_check  # noqa: E402

TRAILER = "Co-Authored" + "-By"
WHO = "Clau" + "de Son" + "net 5 <noreply@" + "anthro" + "pic.com>"
HOST = "claude" + ".ai"


class MarkedUpAttribution(unittest.TestCase):
    """An attribution that the raw text hides from the matcher but GitHub shows."""

    def test_a_trailer_dressed_in_markup_is_found(self):
        lines = (f"**{TRAILER}**: {WHO}", f"{TRAILER.replace('-', chr(92) + '-')}: {WHO}",
                 TRAILER.replace("-", "&#45;") + f": {WHO}", f"<b>{TRAILER}</b>: {WHO}", f"_{TRAILER}_: {WHO}",
                 f"{TRAILER[:3]}<!-- -->{TRAILER[3:]}: {WHO}", f"{TRAILER[:3]}\u200b{TRAILER[3:]}: {WHO}",
                 f"{TRAILER[:3]}\u034f{TRAILER[3:]}: {WHO}", f"{TRAILER[:3]}\ufe0f{TRAILER[3:]}: {WHO}",
                 f"`{TRAILER}`: {WHO}", f"~~{TRAILER}~~: {WHO}")
        for line in lines:
            self.assertTrue(pr_text_check.attribution_hit(line), repr(line))

    def test_a_vendor_name_with_a_list_is_found(self):
        for who in ("Clau" + "de, Anthro" + "pic", "Clau" + "de & Anthro" + "pic", "Clau" + "de / Gemi" + "ni",
                    "Clau" + "de; Cop" + "ilot"):
            self.assertTrue(pr_text_check.attribution_hit(f"{TRAILER}: {who}"), who)

    def test_a_session_link_in_disguise_is_found(self):
        path = "/code/" + "session" + "_" + "0" * 24  # an all-zero id, built here so no link is in the source
        links = ("https://" + HOST + path, "https://claude" + "&#46;" + "ai" + path, "https://claude" + "%2E" + "ai" + path,
                 "https://claude" + "&period;" + "ai" + path, "https://" + HOST + path.replace("ses", "ses\u200b"),
                 "https://" + HOST + path.replace("session", "session&#95;", 1).replace("&#95;_", "&#95;"),
                 "https://" + HOST + "/code/<!-- -->" + path[len("/code/"):])
        for link in links:
            self.assertTrue(pr_text_check.attribution_hit(link), link)

    def test_a_code_link_with_a_long_page_name_is_clean_and_an_id_without_its_prefix_is_found(self):
        slug = f"https://{HOST}/code/getting-started-with-claude-code"
        self.assertFalse(pr_text_check.attribution_hit(f"See {slug} for the docs"))
        self.assertTrue(pr_text_check.attribution_hit(f"https://{HOST}/code/" + "a1b2" * 6))  # a bare 24-character id

    def test_a_human_co_author_and_ordinary_links_stay_clean(self):
        for line in (f"{TRAILER}: Ada Lovelace <ada@example.org>", f"**{TRAILER}**: Ada Lovelace",
                     f"{TRAILER}: Ada Lovelace, Grace Hopper", f"{TRAILER}: Ada &amp; Grace",
                     f"see https://{HOST}/docs and https://{HOST}/chat/new", "caf\u00e9 \u2764\ufe0f <b>x</b>"):
            self.assertFalse(pr_text_check.attribution_hit(line), line)


class Slow(unittest.TestCase):
    """The markup reading stays linear on hostile lines."""

    def test_hostile_lines_are_read_quickly(self):
        hostile = ("<b" * 50000, "<!--" * 50000, "&#" * 50000, "\\" * 100000, "<!-- " * 25000 + "-->", "&amp;" * 20000,
                   ("<!--\n" * 20000))
        for text in hostile:
            start = time.monotonic()
            pr_text_check.attribution_hit(text)
            self.assertLess(time.monotonic() - start, 5, repr(text[:12]))


if __name__ == "__main__":
    unittest.main()
