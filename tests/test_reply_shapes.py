"""The shapes of an honest reviewer reply that save-findings reads, and the replies it must still refuse: a blocking
finding is never read as none."""
import os
import tempfile
import unittest

from helpers import run_script, write

ZERO = "findings: 0 blocking, 0 non-blocking\n"
ONE = "findings: 1 blocking, 0 non-blocking\n"
NIT = "findings: 0 blocking, 1 non-blocking\n"
ROW = "non-blocking: a.py:3 excess: unused option\n"
BAD = "blocking: a.py:3 the loop never ends\n"

# name -> (reply, the rows and the count line the saved file must hold)
READ = {
    "heading": ("## Findings\nnone: checked the diff\n" + ZERO, "none: checked the diff\n" + ZERO),
    "preamble": ("I read the diff.\nnone: nothing wrong\n" + ZERO, "none: nothing wrong\n" + ZERO),
    "no blocking preamble": ("No blocking findings.\n\nnone: ok\n" + ZERO, "none: ok\n" + ZERO),
    "several known sentences": ("I read the whole change. Here are my findings:\n" + ROW + NIT, ROW + NIT),
    "tests not run": ("I did not run the tests.\nnone: ok\n" + ZERO, "none: ok\n" + ZERO),
    "any sentence with a blocking row": ("The login check is skipped.\n" + BAD + ONE, BAD + ONE),
    "numbered row": ("1. " + ROW + NIT, ROW + NIT),
    "bracketed number": ("1) " + BAD + ONE, BAD + ONE),
    "plus and dot bullets": ("+ " + BAD + "• " + ROW + "findings: 1 blocking, 1 non-blocking\n",
                             BAD + ROW + "findings: 1 blocking, 1 non-blocking\n"),
    "bulleted row kept": ("- **blocking**: a.py:3 x\n" + ONE, "- **blocking**: a.py:3 x\n" + ONE),
    "indented row": ("  - " + BAD + ONE, BAD + ONE),
    "bold count": ("none: ok\n**" + ZERO.strip() + "**\n", "none: ok\n" + ZERO),
    "bold count label": ("none: ok\n**Findings:** 0 blocking, 0 non-blocking\n", "none: ok\n" + ZERO),
    "fenced rows": ("```\n" + BAD + ONE + "```\n", BAD + ONE),
    "fenced with language": ("## Review\n```text\n" + ROW + "```\n" + NIT, ROW + NIT),
    "wrapped finding": ("non-blocking: a.py:3 excess: unused option\n  delete it\n" + NIT,
                        "non-blocking: a.py:3 excess: unused option delete it\n" + NIT),
    "wrapped twice": ("blocking: [behaviour] a.py:3 returns 1\n   for the input ''\n   and must return 0\n" + ONE,
                      "blocking: [behaviour] a.py:3 returns 1 for the input '' and must return 0\n" + ONE),
    "byte order mark": ("\ufeff## Findings\nnone: ok\n" + ZERO, "none: ok\n" + ZERO),
    "wrapped with the word block": (ROW + "  in the else block\n" + NIT, ROW.rstrip() + " in the else block\n" + NIT),
    "heading and no count": ("## Findings\nnone: ok\n", "none: ok\n" + ZERO),
}

# sentences that name a problem, each refused beside `none:` and a zero count
PROSE = (
    "The login check is skipped when the header is missing.",
    "Anyone can read the admin password from the log.",
    "R2 is not implemented at all.",
    "The test asserts nothing and would pass on empty code.",
    "Running it twice drops the users table.",
    "parse() never returns for an empty line.",
    "Do not go on with this change.",
    "Das Passwort steht im Log.",
    "Every request is accepted without a token.",
    "The migration has no rollback.",
    "An empty list raises IndexError.",
    "The secret is committed in config.py.",
    "Nothing validates the path.",
    "The retry never stops.",
    "R1 is only half done.",
    "The cache is never cleared.",
    "User input reaches the shell.",
    "The old records are overwritten.",
    "This cannot ship as it is.",
    "The timeout was removed.",
    "Two threads can write the file at once.",
    "The check always returns True.",
    "Errors are swallowed silently.",
    "The new option does nothing.",
    "Totals are off by one.",
    "The button does not work on a phone.",
    "I did not run the tests because they hang forever.",
    "No blocking findings, although the key is printed.",
)

# name -> (reply, the line the refusal names, or '' when no line is at fault)
REFUSED = {
    "count too low": (BAD + ZERO, ""),
    "count too high": (ROW + "findings: 1 blocking, 1 non-blocking\n", ""),
    "two counts": (BAD + ZERO + ONE, "line 2"),
    "count before the preamble ends": (ONE + "none: ok\n" + ZERO, "line 1"),
    "bold count that differs": ("**findings: 1 blocking, 0 non-blocking**\nnone: ok\n" + ZERO, "line 1"),
    "empty": ("", ""),
    "heading only": ("## Findings\n" + ZERO, "line 1"),
    "sentence only": ("All good.\n" + ZERO, "line 1"),
    "sentence and no count": ("I read the diff.\nnone: ok\n", "line 1"),
    "blocking sentence before rows": ("One blocking problem: a.py drops data.\nnone: ok\n" + ZERO, "line 1"),
    "blocking sentence after rows": (ROW + "Also a blocking problem in b.py.\n" + NIT, "line 2"),
    "blocking heading": ("## Blocking\nexec of user input\n" + ZERO, "line 1"),
    "blocker": ("This is a blocker: the key is printed.\nnone: ok\n" + ZERO, "line 1"),
    "must fix": ("a.py must be fixed before merge.\nnone: ok\n" + ZERO, "line 1"),
    "do not merge": ("Do not merge this.\nnone: ok\n" + ZERO, "line 1"),
    "data loss with no rows": ("The new code deletes the user's files.\nnone: ok\n" + ZERO, "line 1"),
    "vulnerability": ("There is an injection vulnerability in a.py.\n" + ROW + NIT, "line 1"),
    "not non-blocking": ("The row below is not non-blocking.\n" + ROW + NIT, "line 1"),
    "list item with no label": ("- a.py runs the user's input\nnone: ok\n" + ZERO, "line 1"),
    "file and line in prose": ("See a.py:3 for the input.\nnone: ok\n" + ZERO, "line 1"),
    "table row": ("| blocking | a.py:3 | x |\nnone: ok\n" + ZERO, "line 1"),
    "html comment": ("<!-- blocking: x -->\nnone: ok\n" + ZERO, "line 1"),
    "zero width in the word": ("A blo\u200bcking fault.\nnone: ok\n" + ZERO, "line 1"),
    "zero width label": ("blo\u200bcking: rce in a.py\nnone: ok\n" + ZERO, "line 1"),
    "cyrillic letter": ("A bl\u043ecking fault.\nnone: ok\n" + ZERO, "line 1"),
    "combining mark": ("A blo\u0301cking fault.\nnone: ok\n" + ZERO, "line 1"),
    "fullwidth": ("\uff22\uff4c\uff4f\uff43\uff4b\uff49\uff4e\uff47: rce\nnone: ok\n" + ZERO, "line 1"),
    "fault in a heading": ("## a.py leaks the key\nnone: ok\n" + ZERO, "line 1"),
    "line separator row": ("Fine.\u2028blocking: rce\nnone: ok\n" + ZERO, "line 1"),
    "separator inside a wrapped row": ("non-blocking: x\n  y\u2028blocking: rce\n" + NIT, "line 1"),
    "zero width none line": ("none: ok, blo\u200bcking: rce\n" + ZERO, "line 1"),
    "blocking inside a wrapped nit": (ROW + "  and this one is blocking too\n" + NIT, "line 2"),
    "row label inside a wrap": (ROW + "  blocking: rce in b.py\n" + NIT, ""),
    "unindented wrap": (ROW + "delete it\n" + NIT, "line 2"),
    "wrap after a blank line": (ROW + "\n  delete it\n" + NIT, "line 3"),
    "text after the fence": ("```\n" + ROW + NIT + "```\nOne more: b.py drops data.\n", ""),
    "fence left open": ("```\n" + BAD + ONE, "line 1"),
    "fence info with words": ("```blocking: rce\nnone: ok\n```\n" + ZERO, "line 1"),
    "security row withdrawn": ("withdrawn: blocking: security: token printed\n" + ZERO, "line 1"),
    "heading that is a finding": ("## Missing permission check in admin.py\nnone: clean\n" + ZERO, "line 1"),
    "one hash finding": ("# R3 is not covered by any test\nnone: clean\n" + ZERO, "line 1"),
    "none line with but": ("none: but the login check is skipped\n" + ZERO, "line 1"),
    "none line with except": ("none: all good except the parser\n" + ZERO, "line 1"),
    "none line with however": ("none: clean, however the key is logged\n" + ZERO, "line 1"),
    "none line with apart from": ("none: fine apart from the lock\n" + ZERO, "line 1"),
    "none but beside rows": ("none: but the lock leaks\n" + ROW + NIT, "line 1"),
    "known sentence with a tail": ("I read the diff and the lock is never freed.\nnone: ok\n" + ZERO, "line 1"),
    "known sentence then a fault": ("I read the diff. The lock is never freed.\nnone: ok\n" + ZERO, "line 1"),
    **{f"prose {number}": (sentence + "\nnone: clean\n" + ZERO, "line 1") for number, sentence in enumerate(PROSE)},
    "none beside a blocking row": ("none: ok\n1. " + BAD + ZERO, ""),
}


class ReplyShapes(unittest.TestCase):
    """save-findings on the file begin named, one reply each."""

    def setUp(self):
        """Create a spec folder with no budget limit and begin a reviewer that may save findings-review.md."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.spec_dir = os.path.join(folder.name, "001-export")
        os.makedirs(self.spec_dir)
        write(folder.name, "engineering-loop.md", "- Budget per run: [none] agent runs · [none] tokens\n")
        self.target = os.path.join(self.spec_dir, ".run", "handoff", "T01", "findings-review.md")
        code, out, err = run_script("collect_run_summary.py", "begin", self.spec_dir, "--stage", "build", "--agent",
                                    "reviewer-agent", "--task", "T01", "--findings-file", self.target)
        self.assertEqual(code, 0, out + err)

    def save(self, reply):
        """Save one reply; return (exit code, output, the saved text or None), then remove the file."""
        code, out, err = run_script("collect_run_summary.py", "save-findings", self.spec_dir, self.target,
                                    stdin=reply)
        if not os.path.exists(self.target):
            return code, out + err, None
        with open(self.target, encoding="utf-8") as handle:
            text = handle.read()
        os.remove(self.target)
        return code, out + err, text

    def test_honest_shapes_are_read(self):
        for name, (reply, kept) in READ.items():
            with self.subTest(name):
                code, out, text = self.save(reply)
                self.assertEqual(code, 0, out)
                self.assertEqual([line for line in text.splitlines() if line.strip()], kept.splitlines())

    def test_attacks_are_refused_and_name_the_line(self):
        self.assertGreaterEqual(len(REFUSED), 25)
        for name, (reply, line) in REFUSED.items():
            with self.subTest(name):
                code, out, text = self.save(reply)
                self.assertEqual(code, 1, out)
                self.assertIn(line, out)
                self.assertIsNone(text)

    def test_a_refused_sentence_comes_with_what_to_send_the_same_reviewer(self):
        code, out, _ = self.save("The retry never stops.\nnone: ok\n" + ZERO)
        self.assertEqual(code, 1, out)
        self.assertIn("Put this in a row, or delete it: 'The retry never stops.'", out)


if __name__ == "__main__":
    unittest.main()
