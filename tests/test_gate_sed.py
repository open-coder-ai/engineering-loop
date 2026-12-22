"""A $ that the shell cannot expand in a sed script is text, and a sed that only prints a matched range is a read."""
import os
import unittest

from helpers import write
from test_gate_plugin_root import MARK, PluginRoot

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
        for script in ("'s/    return 0$/    return 3/'", '"s/0$/3/"', "'$d'", "'s/a$b/c/'"):
            self.assertEqual(self.bash(f"sed -i {script} {path}"), "", script)
        self.assertEqual(self.bash(f"cd {os.path.dirname(path)} && sed -i 's/0$/3/' app.py && cat app.py"), "")

    def test_a_dollar_the_shell_may_expand_is_judged_as_before(self):
        path = self.scratch()
        for command in (f'sed -i "s/0/$v/" {path}', f"sed -i s/0$/3/ {path}", f'sed -i "$x" {path}',
                        f"sed -i 's/0$/3/' {os.path.dirname(path)}/$f", f"echo 's/0/$v/'; sed -i \"s/0/$v/\" {path}",
                        f"sed -i 's/a$/b/w $x' {path}", f"# it's\nsed -i 's/0$/3/' {path}"):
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


del PluginRoot

if __name__ == "__main__":
    unittest.main()
