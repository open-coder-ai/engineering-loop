"""project_verify.py refuses a human-check table that HTML hides, and reads no row from inside a comment."""
from helpers import write
from test_project_final import HUMAN, FinalRepo

import project_verify  # noqa: E402

TABLE = "| ID | Check | Items |\n| --- | --- | --- |\n"
ROW = "| H1 | Open the export | W001 |\n"
SAYS = "human checks still to do: the section holds HTML (a comment or a tag); write the table as a table"


class HiddenByHtml(FinalRepo):
    """Each way the review found to hide the table renders it invisible on GitHub, so each is refused."""

    def approve_humans(self, text):
        """Approve the project with this human-checks.md and draft the record again."""
        write(self.project_dir, "human-checks.md", text)
        self.approval_hash = self.approve_all()
        self.set_status()
        self.draft()

    def assert_ok(self):
        """Assert the check passes and says nothing else."""
        code, out = self.check()
        self.assertEqual((code, out.strip()), (0, "project verify: pass"))

    def wrapped(self, text):
        """Write the record with the table replaced by the text, and commit it."""
        write(self.folder, project_verify.RECORD, self.record().replace(TABLE + ROW, text))
        self.save()

    def test_a_table_in_a_comment_a_hidden_div_or_an_inline_details_is_refused(self):
        original = self.record()
        for opener, closer in (("<!--", "-->"), ("<div hidden>", "</div>"), ("<span><details>", "</details></span>"),
                               ("<!--", "")):
            write(self.folder, project_verify.RECORD, original)
            self.wrapped(f"{opener}\n\n{TABLE}{ROW}\n{closer}\n")
            self.refused(SAYS)

    def test_rows_in_a_comment_are_not_read(self):
        self.wrapped(f"{TABLE}{ROW}<!--\n{ROW}-->\n")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn(SAYS, out)
        self.assertNotIn("H1 has more than one row", out)
        self.assertNotIn("H1 is an approved human check but has no row", out)

    def test_a_table_only_inside_a_comment_has_no_row(self):
        self.wrapped(f"<!--\n{TABLE}{ROW}-->\n")
        self.refused("human checks still to do: H1 is an approved human check but has no row.")

    def test_a_check_that_names_a_tag_in_code_passes_silently(self):
        self.approve_humans(HUMAN.replace("Open the export", "Open the export and read its `<title>` tag"))
        self.assertIn("| H1 | Open the export and read its `<title>` tag | W001 |", self.record())
        self.assert_ok()

    def test_a_comparison_in_words_passes_silently(self):
        self.approve_humans(HUMAN.replace("Open the export", "Open the export; it loads in < 2 s"))
        self.assert_ok()

    def test_text_that_is_no_tag_passes_silently(self):
        for words in ("Check a<b holds", "Read \\<b> as text", "Check 2 <3 and 4> 1", "Read the `<!--` marker"):
            self.approve_humans(HUMAN.replace("Open the export", words))
            self.assertIn(f"| H1 | {words} | W001 |", self.record())
            self.assert_ok()

    def test_an_escaped_backtick_opens_no_code_span_so_the_comment_is_refused(self):
        self.wrapped(f"{TABLE}{ROW}Read \\`<!--\\` here\n")
        self.refused(SAYS)

    def test_an_inline_comment_after_the_table_is_refused(self):
        self.wrapped(f"{TABLE}{ROW}x <!-- y -->\n")
        self.refused(SAYS)
