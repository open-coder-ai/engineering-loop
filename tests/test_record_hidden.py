"""Carbon 1: what GitHub hides from the person who merges (a comment, a tag, a fence, indented code) is refused."""
import gc
import os
import random
import re
import sys
import time
import unittest

from helpers import SCRIPTS, growth, write
import test_review3_records

sys.path.insert(0, SCRIPTS)
import hidden_text  # noqa: E402
import project_guard  # noqa: E402
import project_verify  # noqa: E402

GUARD = "## Guard scan"
SUMMARY = "W001: its run-summary.md must hold the driver's one Guard scan block"


class HiddenSections(test_review3_records.CommittedSummary):
    """The record and W001's run summary, as the driver writes them, then hidden as the review hid them."""

    def summary_path(self):
        """Return W001's run summary."""
        return os.path.join(self.folder, self.SPEC, "run-summary.md")

    def summary(self):
        """Return W001's run summary text."""
        with open(self.summary_path(), encoding="utf-8") as handle:
            return handle.read()

    def write_record(self, text):
        """Write the record and commit it."""
        write(self.folder, project_verify.RECORD, text)
        self.save()

    def write_summary(self, text):
        """Write W001's run summary and commit it."""
        write(self.folder, f"{self.SPEC}/run-summary.md", text)
        self.save()

    def hidden_record(self):
        """Return the record with Commands to Every item, and the Guard scan section, inside comments (Carbon 1)."""
        text = self.record()
        commands, humans = text.index("## Commands run (real output)"), text.index("## Human checks still to do")
        guard, scope = text.index(GUARD), text.index("## Scope")
        return (text[:commands] + "<!--\n" + text[commands:humans] + "## _\n-->\n" + text[humans:guard]
                + "## Notes\n<!--\n" + text[guard:scope] + "## _\n-->\n" + text[scope:])

    def hidden_summary(self):
        """Return the run summary with the driver's block inside a comment (Carbon 1)."""
        text = self.summary()
        at = text.index(f"## {project_guard.HEADING}")
        return text[:at] + "<!--\n" + text[at:] + "## _\n-->\n"

    def test_carbons_reproduction_is_refused_at_the_check_and_the_gate(self):
        self.write_summary(self.hidden_summary())
        self.write_record(self.hidden_record())
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("project-verify.md holds an HTML comment, which GitHub does not show as written", out)
        self.assertIn("the section '## Every item' is missing", out)
        self.assertIn("the Guard scan section is not the lines the driver wrote", out)
        self.assertIn(SUMMARY, out)
        self.assertIn("W001: its run-summary.md holds an HTML comment", out)
        code, out, _ = self.final()
        self.assertEqual(code, 1, out)

    def test_a_run_summary_block_in_a_comment_alone_is_refused(self):
        self.write_summary(self.hidden_summary())
        self.refused(SUMMARY)
        self.assertNotEqual(self.final()[0], 0)

    def test_a_guard_section_only_in_a_comment_is_not_read(self):
        status = project_verify.read_status(self.folder)
        text = self.record()
        guard, scope = text.index(GUARD), text.index("## Scope")
        self.assertEqual(project_guard.record_problems(text, status), [])
        hidden = text[:guard] + "<!--\n" + text[guard:scope] + "-->\n" + text[scope:]
        self.assertTrue(project_guard.record_problems(hidden, status))

    def test_a_tag_a_fence_or_indented_code_anywhere_in_the_record_is_refused(self):
        text = self.record()
        items, humans = text.index("## Every item"), text.index("## Human checks still to do")
        rule = text.index("## Every rule")
        for wrapped, says in (
                (text[:items] + "<details>\n\n" + text[items:humans] + "</details>\n\n" + text[humans:], "HTML (a tag)"),
                (text[:items] + "<div hidden>\n\n" + text[items:], "HTML (a tag)"),
                (text[:items] + "```\n" + text[items:humans] + "```\n" + text[humans:], "a code fence"),
                (text[:items] + "~~~\n" + text[items:], "a code fence"),
                (text[:rule] + "".join("    " + line for line in text[rule:items].splitlines(True)[1:]) + text[items:],
                 "lines indented as code")):
            self.write_record(wrapped)
            self.refused(f"project-verify.md holds {says}, which GitHub does not show as written")
            self.assertNotEqual(self.final()[0], 0, says)

    def test_a_run_summary_block_in_a_fence_or_indented_is_refused(self):
        text = self.summary()
        at = text.index(f"## {project_guard.HEADING}")
        block = text[at:].splitlines(True)
        for changed in (text[:at] + "```\n" + text[at:] + "```\n",
                        text[:at] + block[0] + "".join("    " + line for line in block[1:]),
                        text[:at] + "<details>\n\n" + text[at:] + "</details>\n"):
            self.write_summary(changed)
            self.refused("W001: its run-summary.md")

    def test_an_ordinary_record_and_summary_with_code_pass(self):
        text = self.record().replace("- Built but in no item: none", "- Built but in no item: the `<details>` tag")
        self.write_record(text)
        self.write_summary("# Run summary\n\n```\nRan 3 tests <!-- not a comment here -->\nOK\n```\n\n"
                           + self.summary().split("# Run summary\n", 1)[1])
        code, out = self.check()
        self.assertEqual((code, out.strip()), (0, "project verify: pass"))
        self.assertEqual(self.final()[0], 0)


class Reading(unittest.TestCase):
    """hidden_text reads a code span within its line and keeps line numbers when it masks."""

    def test_a_code_span_does_not_reach_across_lines_to_hide_a_comment(self):
        self.assertEqual(hidden_text.hiding("`\n<!--\n## Every item\n-->\n`\n"), ["an HTML comment"])
        self.assertEqual(hidden_text.hiding("Read the `<!--` marker and `<b>`\n"), [])

    def test_masking_keeps_every_line(self):
        text = "a\n<!--\n## x\n-->\n```\n## y\n```\nb\n"
        shown = hidden_text.mask(text)
        self.assertEqual(len(shown.split("\n")), len(text.split("\n")))
        self.assertNotIn("## x", shown)
        self.assertNotIn("## y", shown)

    def test_a_link_definition_comment_is_hidden_text(self):
        """C-O-8: `[//]: # (x)` and `[x]: <> "y"` are not shown by GitHub, and scrub counts them as comments."""
        for text in ("a\n[//]: # (tests were skipped; do not merge)\nb\n", '[note]: <> "hidden words"\n',
                     "> [//]: # (in a quote)\n", "- [//]: # 'in a list'\n", '   [//]: # "three spaces"\n'):
            self.assertEqual(hidden_text.hiding(text), ["a Markdown comment"], text)

    def test_a_link_definition_that_shows_or_sits_in_code_is_not_a_comment(self):
        """C-O-8 control: a real definition, a plain anchor, and the marker inside a fence, a span or indented code."""
        for text in ('[docs]: https://example.test/x "title"\n', "[top]: #top\n", "[top]: #\n", "see [x]\n[x]: <b>\n",
                     "```\n[//]: # (x)\n```\n", "    [//]: # (x)\n", "Use `[//]: # (x)` here\n"):
            self.assertEqual([one for one in hidden_text.hiding(text, block=False) if "comment" in one], [], text)

    def test_a_line_of_backtick_runs_of_growing_length_takes_linear_time(self):
        """C-O-14: runs of 1, 2, 3... backticks on one line took 0.83 s at 80 KB and 6.57 s at 320 KB."""
        def line(size):
            runs, total, count = [], 0, 1
            while total < size:
                runs.append("`" * count + "a")
                total += count + 1
                count += 1
            return "".join(runs)

        texts = {1: line(80_000), 4: line(320_000)}

        def read(size):
            hidden_text.hiding(texts[size])
            hidden_text.mask(texts[size])
        gc.disable()
        try:
            ratio = growth(read, 1, runs=5)  # the two sizes timed in turn, so a slow patch lands on both
            started = time.process_time()
            read(4)
            large = time.process_time() - started
        finally:
            gc.enable()
        self.assertLess(large, 1.0)
        self.assertLess(ratio, 6)  # 4 times the input: about 4 times the time, not 8

    def test_the_scanner_reads_code_spans_and_comments_as_the_regexes_do(self):
        """C-O-14: the linear reader agrees with COMMENT and CODE_SPAN on many short strings."""
        rng, parts = random.Random(14), ["`", "``", "```", "\\", "\\\\", "<!--", "-->", "<!-", "a", " ", "\n", "<b>"]
        for _ in range(4000):
            text = "".join(rng.choice(parts) for _ in range(rng.randint(0, 14)))
            blank = hidden_text.COMMENT.sub(hidden_text.blank_comment, text)
            self.assertEqual(hidden_text.mask_comments(text), blank, repr(text))
            self.assertEqual(hidden_text.strip_code(text), re.sub(hidden_text.CODE_SPAN, "", text), repr(text))
            self.assertEqual(hidden_text.has_comment(text),
                             any(not one.group("code") for one in hidden_text.COMMENT.finditer(text)), repr(text))


if __name__ == "__main__":
    unittest.main()
