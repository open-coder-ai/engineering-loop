"""Tests for gate_wrappers.py: each wrapper the gate names gives the command it runs, as its own getopt reads it."""
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_wrappers  # noqa: E402
import loop_gate  # noqa: E402

GIT = ["git", "push", "-f"]
RUNS = {  # wrapper words before git push -f, as the real tool reads them (getopt bundles, abbreviations, values)
    "sudo": ("-Eu root", "-Hu root", "-nEu root", "--us root", "--prompt x", "--chdir .", "-r role", "-t type",
             "--role=r", "-u root FOO=1", "-h host", "-s", "--"),
    "env": ("--un X", "--ch .", "-iC .", "-vu X", "-u X -u Y", "-C.", "--", "A=1"),
    "nice": ("--adj 5", "-n5", "-5", "--5", "-n -5"),
    "timeout": ("--kill 1 5", "-vk 1 5", "-k1 1.5", "1e2", "--signal=KILL inf", "-s KILL .5"),
    "stdbuf": ("--out L", "-oL -e0", "--output=L"),
    "flock": ("-nw 5 /x", "--wait 5 /x", "-E 3 /x", "/x"),
    "taskset": ("-ca 0", "-c 0-1", "ff", "0x3"),
    "chrt": ("-f 1", "--rr 1", "-R -f 1", "-o 0"),
    "ionice": ("-c3", "-c 2 -n 0", "--class=3", "-tc3"),
    "watch": ("-tn 1", "-xn 1", "--int 1", "-q 1", "-d", "-dpermanent", "-x"),
    "time": ("-p", "-f x", "--format=x", "-o out -a"),
    "exec": ("-a name", "-aname", "-cla x", "-c"),
    "setsid": ("-f", "-w", "--fork"),
}
UNREAD = {  # a word the wrapper does not have, or a positional it cannot read: refused unread in a known repo
    "sudo": ("--bogus", "-Z"), "env": ("--nonsuch",), "timeout": ("1.5x", "--ver"), "taskset": ("zz",),
    "chrt": ("--other x",), "watch": ("--no 1",), "nice": ("-q",),
}


class Wrappers(unittest.TestCase):
    """The command after each wrapper is the one the wrapper runs."""

    def test_each_option_form_leaves_the_git_command_the_wrapper_runs(self):
        for wrapper, forms in RUNS.items():
            for form in forms:
                words = loop_gate.words(f"{wrapper} {form} git push -f")
                found = loop_gate.unwrapped(words)
                self.assertEqual(found, GIT, f"{wrapper} {form}")

    def test_an_option_or_positional_the_wrapper_does_not_have_is_unreadable(self):
        for wrapper, forms in UNREAD.items():
            for form in forms:
                found = loop_gate.unwrapped(loop_gate.words(f"{wrapper} {form} git push -f"))
                self.assertEqual(found[:2], [loop_gate.WRAPPED, wrapper], f"{wrapper} {form}")

    def test_a_command_string_is_split_into_the_command_it_runs(self):
        for text in ("su root -c 'git push -f'", "su -c 'git push -f' root", "su --session-command 'git push -f'",
                     "script -qc 'git push -f'", "flock /x -c 'git push -f'", "flock -c 'git push -f' /x",
                     "env -S 'git push -f'", "env -S '-i git push -f'", "env -vS 'git push -f'", "watch git push -f",
                     "watch 'git push -f'"):
            self.assertEqual(loop_gate.unwrapped(loop_gate.words(text)), GIT, text)

    def test_a_wrapper_that_runs_no_command_leaves_none(self):
        for text in ("su root", "script -q /x", "taskset -p 1 123"):
            self.assertNotIn("git", loop_gate.unwrapped(loop_gate.words(text)), text)

    def test_every_wrapper_the_gate_names_has_a_reader(self):
        self.assertEqual(set(loop_gate.WRAPPERS), set(gate_wrappers.SPECS))
        self.assertTrue({"sudo", "su", "env", "timeout", "watch", "flock"} <= set(gate_wrappers.SPECS))


if __name__ == "__main__":
    unittest.main()
