"""Words of a program's text that are no path: awk's ~ operator passes, a path the text really names does not."""
import os
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import loop_gate_hook  # noqa: E402

HOME_WORD = "loop settings"
PASS = (
    """awk '{ if ($10 ~ /^x?$/) { next } }' notes.txt""",
    """awk '$1 !~ "^(/v/[^/]*)?/[^/]*$" { print "a/*" }' notes.txt""",
    """awk -v l=x '{ if (l && tolower($10) !~ tolower(l)) { next } }' notes.txt""",
    """awk '{ $0 ~ "^https?://[a-z./-]+$" }' notes.txt""",
    """command awk '/"/ { next } $2 ~ x' notes.txt""",
    """awk 'BEGIN { n = 4 / 2 } n ~ /2/ # "a ~ b' notes.txt""",
    """grep '$10 ~ /x/' notes.txt""",
    """grep -e 'a !~ b' notes.txt""",
)
REFUSED = (
    """awk 'BEGIN { system("rm -r " "' ~ '") }'""",
    """awk 'BEGIN { system("cd ~ && ls") }'""",
    """awk 'BEGIN { print "a" | "tee ~ x" }'""",
    """awk '/"/ { next } BEGIN { system("cd ~ && ls") }' notes.txt""",
    """awk 'function f() { return /"/ } BEGIN { system("cd ~ && ls") }'""",
    """awk 'BEGIN { if (1) /"/; system("cd ~ && ls") }'""",
    """awk 'BEGIN { x = y++ /"/; system("cd ~ && ls") }'""",
    """sed -n 'e cd ~ && ls' notes.txt""",
    """ls ~; awk '$1 ~ /x/' notes.txt; tar -cf a.tar ~""",
)


class AwkMatch(unittest.TestCase):
    def test_an_operator_is_not_the_home_folder(self):
        for command in PASS:
            with self.subTest(command=command):
                self.assertNotIn(HOME_WORD, loop_gate_hook.judged(command, os.getcwd()))

    def test_a_tilde_the_program_may_open_is_still_judged(self):
        for command in REFUSED:
            with self.subTest(command=command):
                self.assertIn(HOME_WORD, loop_gate_hook.judged(command, os.getcwd()))


if __name__ == "__main__":
    unittest.main()
