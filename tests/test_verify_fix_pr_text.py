"""VERIFY-FIX V13: a pull-request body is read as GitHub shows it, so markup does not hide a secret or an attribution."""
import sys
import time
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import pr_text_check  # noqa: E402

HALF = "gh" + "p_" + "FAKE" * 4
REST = "FAKE" * 5  # HALF + REST is a token-shaped value, plainly fake
WHOLE = HALF + REST
TRAILER = "Co-Authored" + "-By"
WHO = "Clau" + "de Son" + "net 5 <noreply@" + "anthro" + "pic.com>"
HOST = "claude" + ".ai"


def found(text):
    """Return the (line, rule) pairs for a body."""
    return pr_text_check.hits(text, time.monotonic() + 10)


class SplitSecrets(unittest.TestCase):
    """A secret that GitHub shows whole but that the raw text splits."""

    def test_a_token_split_by_something_that_is_not_shown_is_found(self):
        splits = ("<!-- -->", "<!---->", "&#8203;", "&#x200b;", "&ZeroWidthSpace;", "\u200b", "\u2060", "\u034f", "\ufe0f",
                  "<b></b>")
        for split in splits:
            self.assertIn((1, pr_text_check.SECRET_RULE), found(HALF + split + REST), repr(split))

    def test_a_token_split_by_a_comment_over_lines_is_found_on_its_first_line(self):
        self.assertIn((2, pr_text_check.SECRET_RULE), found("intro\n" + HALF + "<!--\nhidden\n-->" + REST + "\nend"))

    def test_the_whole_token_is_still_found(self):
        self.assertEqual(found("a " + WHOLE + " b"), [(1, pr_text_check.SECRET_RULE)])

    def test_an_honest_body_with_comments_entities_and_marks_is_clean(self):
        body = ("## Summary\n\n<!-- reviewers: please check the table -->\nThe export returns a CSV &amp; a header.\n"
                "Rows: caf\u00e9 \u2713 \u2764\ufe0f done, see `ghp_` in the docs, <b>bold</b> and \\* a star.\n"
                "<details><summary>More</summary>\n\ntext\n\n</details>\n")
        self.assertEqual(found(body), [])


class MarkedUpAttribution(unittest.TestCase):
    """An attribution that the raw text hides from the matcher but GitHub shows."""

    def test_a_trailer_dressed_in_markup_is_found(self):
        lines = (f"**{TRAILER}**: {WHO}", f"{TRAILER.replace('-', chr(92) + '-')}: {WHO}",
                 TRAILER.replace("-", "&#45;") + f": {WHO}", f"<b>{TRAILER}</b>: {WHO}", f"_{TRAILER}_: {WHO}",
                 f"{TRAILER[:3]}<!-- -->{TRAILER[3:]}: {WHO}", f"{TRAILER[:3]}\u200b{TRAILER[3:]}: {WHO}",
                 f"{TRAILER[:3]}\u034f{TRAILER[3:]}: {WHO}", f"{TRAILER[:3]}\ufe0f{TRAILER[3:]}: {WHO}",
                 f"`{TRAILER}`: {WHO}", f"~~{TRAILER}~~: {WHO}")
        for line in lines:
            self.assertIn((1, pr_text_check.ATTRIBUTION_RULE), found(line), repr(line))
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

    def test_a_folded_trailer_is_found_after_a_lone_carriage_return(self):
        self.assertIn((2, pr_text_check.ATTRIBUTION_RULE), found(f"text\r{TRAILER}: {WHO}"))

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
            found(text)
            self.assertLess(time.monotonic() - start, 5, repr(text[:12]))


if __name__ == "__main__":
    unittest.main()
