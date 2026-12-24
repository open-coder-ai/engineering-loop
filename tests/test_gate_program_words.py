"""Words of a program's text that are no path: awk's ~ operator passes, a path the text really names does not."""
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_programtext  # noqa: E402
import gate_wrappers  # noqa: E402
import loop_gate_hook  # noqa: E402
from gate_shell import program_name  # noqa: E402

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
    """awk 'BEGIN { system("rm -r ~/.engineering-loop") }'""",
    """awk 'BEGIN { print "x" > "~/.engineering-loop" }'""",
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

    def test_an_unfinished_regular_expression_fails_at_once(self):
        for piece in ("[:0:][", "[^a]", "[]a]"):
            with self.subTest(piece=piece):
                program = "/" + piece * 5000
                self.assertEqual(gate_programtext.awk_operators_blanked(program), program)

    def test_a_class_with_a_bracket_or_a_slash_in_it_is_still_read(self):
        for regex in ("/[]/]/", "/[^]/]/", "/[[:alpha:]/]/", "/a[[]b/"):
            with self.subTest(regex=regex):
                self.assertEqual(gate_programtext.awk_operators_blanked(f"$0 ~ {regex}"), f"$0   {regex}")


class SentenceIsNoShell(unittest.TestCase):
    def test_a_message_that_ends_in_a_shells_name_is_no_shell(self):
        for word in ("found for /bin/bash", "$SHELL: /bin/bash", "see /bin/sh"):
            with self.subTest(word=word):
                self.assertIsNone(gate_wrappers.hidden(["log", "say " + word], program_name))

    def test_a_shell_is_still_a_shell(self):
        for word in ("/bin/sh", "bash", "a; /bin/sh", "cat p | /bin/sh", "/my dir/bash", "./a dir/sh"):
            with self.subTest(word=word):
                self.assertEqual(gate_wrappers.hidden(["x", word], program_name), ("shell", 1))


class EmptyNameInFind(unittest.TestCase):
    def test_a_find_with_no_action_reads_an_empty_name_as_unset(self):
        for command in ("""d=''; find "$d"/* -name x""",
                        """d=''; if t; then d="$o"; fi; if ! t; then d=''; fi; v="$(command find "$d"/* -type d)" """):
            with self.subTest(command=command):
                self.assertNotIn(HOME_WORD, loop_gate_hook.judged(command, os.getcwd()))

    def test_every_other_use_of_it_is_judged_as_before(self):
        for command in ("""d=''; find "$d"/ -delete""", """d=''; find "$d"/ -exec rm {} +""", """d=''; rm -rf "$d"/""",
                        """d=''; tar -cf a.tar "$d"/""", """find ~ -name x | xargs rm""", """rm $(find ~ -name x)""",
                        """find ~ -name x | while read f; do rm "$f"; done""", """x=$(find ~ -name x); rm $x""",
                        """d=~; find "$d" -name x"""):
            with self.subTest(command=command):  # from the home's own drive: on Windows / is the root of the cwd's
                self.assertIn(HOME_WORD, loop_gate_hook.judged(command, os.path.expanduser("~")))

    def test_a_value_that_named_the_plugin_is_kept_when_set_to_something_unknown(self):
        command = f'D={os.path.dirname(SCRIPTS)}; D="${{unknown}}"; rm $D/scripts/loop_gate.py'
        self.assertIn("is in the engineering-loop plugin", loop_gate_hook.judged(command, tempfile.gettempdir()))


class LoadedFileWayOut(unittest.TestCase):
    def test_what_cannot_be_read_of_a_loaded_file_says_how_to_go_on(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "env.sh"), "w", encoding="utf-8") as handle:
                handle.write('eval "$later"\n')
            environment = {"ENGINEERING_LOOP_ITEM_SESSION": "1"}
            with mock.patch.dict(os.environ, environment):
                loaded = loop_gate_hook.judged("source ./env.sh", folder)
                run = loop_gate_hook.judged("bash ./env.sh", folder)
        self.assertIn("load it in your own shell", loaded)
        self.assertIn("cannot read", run)
        self.assertNotIn("load it in your own shell", run)


if __name__ == "__main__":
    unittest.main()
