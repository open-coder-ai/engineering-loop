"""A $ that the shell cannot expand in a sed script is text, and a sed that only prints a matched range is a read."""
import os
import time
import unittest

from helpers import write
from test_gate_plugin_root import MARK, PluginRoot

import gate_sed

UNRESOLVED = "the gate cannot tell where it points"


class Sed(PluginRoot):
    """Through the gate's own judge, on a loop branch of a known repo."""

    for _name in [name for name in dir(PluginRoot) if name.startswith("test_")]:  # not this class's tests
        locals()[_name] = None
    del _name

    def scratch(self):
        """Return a scratch copy inside the specs repo, as a verifier makes one."""
        return write(self.specs, ".run/verify/copy/build/scratch/app.py", "def main():\n    return 0\n")

    def test_a_dollar_that_is_text_does_not_refuse_an_edit_of_a_written_out_path(self):
        path = self.scratch()
        for script in ("'s/    return 0$/    return 3/'", "'$d'", "'s/a$b/c/'"):
            self.assertEqual(self.bash(f"sed -i {script} {path}"), "", script)
        self.assertEqual(self.bash(f"cd {os.path.dirname(path)} && sed -i 's/0$/3/' app.py && cat app.py"), "")
        self.assertEqual(self.bash(f"# it's a scratch copy\nsed -i 's/0$/3/' {path}"), "")

    def test_a_dollar_the_shell_may_expand_is_judged_as_before(self):
        path = self.scratch()
        for command in (f'sed -i "s/0/$v/" {path}', f'sed -i "s/0$/3/" {path}', f"sed -i ''s/0/$v/'' {path}",
                        f"echo \"x 's/0/$v/' y\"; sed -i s/0/$v/ {path}",
                        f"sed -i s/0$/3/ {path}", f'sed -i "$x" {path}',
                        f"sed -i 's/0$/3/' {os.path.dirname(path)}/$f", f"echo 's/0/$v/'; sed -i \"s/0/$v/\" {path}",
                        f"sed -i 's/a$/b/w $x' {path}", f"bash -c \"sed -i 's/0/$v/' {path}\""):
            self.assertIn(UNRESOLVED, self.bash(command), command)

    def test_a_printed_match_range_of_a_plugin_file_is_a_read(self):
        root = self.installed()
        for command in (f"sed -n '/^## Every requirement/,$p' {root}/hooks/claude-hooks.json",
                        f"sed -n '/a/,/b/p' {root}/scripts/loop_gate.py",
                        f"P={root}; sed -n '/^## Every/,$p' $P/hooks/claude-hooks.json; echo; ls $P/scripts"):
            self.assertEqual(self.judged(command, root), [], command)

    def test_a_sed_that_could_write_a_plugin_file_stays_refused(self):
        root = self.installed()
        script = f"{root}/scripts/loop_gate.py"
        for command in (f"sed -i '/a/,$d' {script}", f"sed -n -i '/a/p' {script}",
                        f"sed -n 's/a/b/p' {script}", f"sed -n '/a/p;/b/p' {script}"):
            found = self.judged(command, root)
            self.assertTrue(any(MARK in item for item in found), (command, found))


    def test_a_script_that_writes_is_judged_by_the_file_it_writes(self):
        root = self.installed()
        script = f"{root}/scripts/loop_gate.py"
        forms = ("1w {0}", "/x/w {0}", "1p;1w {0}", "s/a/b/w {0}", "s/a/b/gw{0}", "1W {0}", "1,3!w {0}", "{{w {0}\n}}",
                 "p\nw {0}", "s|a|b|w {0}", "\\,x,w {0}")
        for form in forms:
            for words in (f"-n '{form.format(script)}'", f"-n -e p -e '{form.format(script)}'"):
                found = self.judged(f"sed {words} README.md", root)
                self.assertTrue(any(MARK in item for item in found), (words, found))

    def test_a_command_a_script_runs_is_judged_as_a_command(self):
        root = self.installed()
        script = f"{root}/scripts/loop_gate.py"
        for form in ("1e rm {0}", "1p;e rm {0}", "s|.*|rm {0}|e"):
            found = self.judged(f"sed -n '{form.format(script)}' README.md", root)
            self.assertTrue(found, form)

    def test_an_honest_script_that_writes_in_the_project_stays_allowed(self):
        root = self.installed()
        for command in ("sed -n 's/a/b/w scratch.txt' README.md", "sed -n '/x/w out/part.txt' README.md",
                        "sed 's/word/new/; s/we/they/g' README.md", "sed -e 'a\\' -e 'we wrote this' README.md",
                        "sed -n '1,3p;5q' README.md", "sed -n 's/a/b/w /dev/stdout' README.md",
                        "sed -i 's/write/read/' notes.txt", "sed 'y/abc/def/;/^$/d;:x;N;$!bx' README.md"):
            self.assertEqual(self.judged(command, root), [], command)


    def test_the_ways_out_of_a_matched_range_stay_refused(self):
        root = self.installed()
        script = f"{root}/scripts/loop_gate.py"
        for command in (f"sed -n '/x/w copy.py' -i {script}", f"sed -n '/x/e' {script}", f"sed -n '/x/p;w {script}' a",
                        f"sed -i '/x/p' {script}", f"sed -n '/a\nb/p' {script}", f"sed -n '/x/p' $unset {script}"):
            self.assertTrue(self.judged(command, root), command)

    def test_extended_expressions_and_a_variable_the_line_sets_are_reads(self):
        root = self.installed()
        for command in (f"sed -nE '/^(a|b)/,$p' {root}/scripts/loop_gate.py",
                        f"sed -n -E '/a/p' {root}/scripts/loop_gate.py",
                        f"P={root}; sed -n '/a/p' ${{P}}/scripts/loop_gate.py"):
            self.assertEqual(self.judged(command, root), [], command)


    def test_the_eighteen_lines_of_the_review(self):
        root = self.installed()
        script = f"{root}/scripts/loop_gate.py"
        refused = (f"sed -n '1w {script}' a", f"sed -n '/x/w {script}' a", f"sed -n '1p;1w {script}' a",
                   f"sed -n 's/a/b/w {script}' a", f"sed -n '1W {script}' a", f"sed -n '1e rm {script}' a",
                   f"sed -n 's|.*|rm {script}|e' a", f"sed -i s/gate/x/ {script}", f"sed -i 's/0$/3/' {script}",
                   f"sed -ni 1p {script}", f"sed -f fix.sed -i {script}", f"f={script}; sed -i s/a/b/ $f",
                   f"sed -n 'p\nw {script}' a", f"sed -n 1p a > {script}")
        honest = (f"sed -n '/a/,$p' {script}", f"sed -n '/a/,/b/p' {script}", f"sed -n '10,$p' {script}",
                  "sed -i 's/    return 0$/    return 3/' scratch.py")
        for command in refused:
            self.assertTrue(self.judged(command, root), command)
        for command in honest:
            self.assertEqual(self.judged(command, root), [], command)


class Long(unittest.TestCase):
    """The hook lets a command through when it runs out of time, so no sed line may take long to read."""

    def test_long_scripts_are_read_in_time(self):
        marks = "".join(chr(code) for code in range(0x100, 0x2100))
        runs = ("1" * 60000, " " * 60000, "\n" * 60000, "/a" * 30000, ";/\\/" * 12000,
                "".join(f"s{mark}a" for mark in marks), "i" * 60000)
        for run in runs:
            for text in (run, run[:3900]):  # over the cap, and just under it
                before = time.process_time()
                written, lines, unread = gate_sed.acts(["-n", text + "\n1w gate.py", "a"])
                self.assertLess(time.process_time() - before, 5, repr(text[:8]))
                self.assertTrue(unread if len(text) > gate_sed.LONGEST else "gate.py" in written, repr(text[:8]))

    def test_long_lines_around_a_script_are_read_in_time(self):
        words = [f"$v{number}" for number in range(20000)]
        source = "\n" * 60000 + '\\"' * 30000 + "sed -i 's/a$/b/' x"
        before = time.process_time()
        self.assertTrue(gate_sed.unread_operand(["-n", "/a/p", *words], source))
        gate_sed.literal_dollars(["-i"] + ["s/a$/b/"] * 20000 + ["x"], source)
        self.assertLess(time.process_time() - before, 5)


del PluginRoot

if __name__ == "__main__":
    unittest.main()
