"""A text search for the marker of an agent's shell changes nothing; what runs or keeps its output still counts.

The lines below are text given to the gate's reader: none is run."""
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_step_env  # noqa: E402


class Search(unittest.TestCase):
    def test_a_plain_search_passes(self):
        for command in ("grep -n CLAUDECODE build.log", "grep -n 'CLAUDECODE=' build.log",
                        'grep -c "CLAUDECODE=" a.log',
                        "rg -n CLAUDECODE= logs", "git grep -n 'CLAUDECODE='", "grep -e CLAUDECODE= a.log | head -5",
                        "cat a.log | grep CLAUDECODE= | wc -l && echo done"):
            with self.subTest(command):
                self.assertEqual(gate_step_env.clearing(command), [])

    def test_a_line_that_gives_a_name_another_meaning_is_read_whole(self):
        for command in ("hash -p /usr/bin/env grep; grep CLAUDECODE= python3 push.py",
                        "export PATH=b1:$PATH; grep CLAUDECODE= python3 push.py",
                        "PATH=b1; grep CLAUDECODE= python3 push.py", "alias grep=env; grep CLAUDECODE= python3 push.py",
                        "grep() { env \"$@\"; }; grep CLAUDECODE= python3 push.py",
                        "! hash -p /usr/bin/env grep; grep CLAUDECODE= python3 push.py",
                        "printf -v PATH b1; grep CLAUDECODE= python3 push.py",
                        "for PATH in b1; do true; done; grep CLAUDECODE= python3 push.py",
                        "if alias grep=env; then grep CLAUDECODE= python3 push.py; fi",
                        "grep CLAUDECODE= a.log | sort -o e.sh", "grep CLAUDECODE= a.log | uniq - e.sh",
                        "rg --pre ./x.sh CLAUDECODE= a.log", "git grep -O'env' CLAUDECODE=",
                        "read PATH; grep CLAUDECODE= python3 push.py"):
            with self.subTest(command):
                self.assertTrue(gate_step_env.clearing(command), command)

    def test_the_env_key_of_a_workflow_is_no_env_command(self):
        for command in (r"printf 'env:\n  A: 1\nsteps:\n  - run: make\n' > ci.yml", "echo 'env: - run: make'"):
            with self.subTest(command):
                self.assertEqual(gate_step_env.clearing(command), [])
        for command in ("env - git commit -m x", "env -i git commit -m x", "env A=1 -i git status"):
            with self.subTest(command):
                self.assertTrue(gate_step_env.clearing(command), command)

    def test_a_search_beside_or_feeding_a_change_is_refused(self):
        for command in ("grep x f; CLAUDECODE= git commit -m x", "grep x f && unset CLAUDECODE",
                        "grep CLAUDECODE= f | sh", "grep CLAUDECODE= f > e.sh; . ./e.sh",
                        "env $(grep CLAUDECODE= f) git commit", "grep CLAUDECODE= f | xargs env",
                        'grep "$(unset CLAUDECODE)" f', "grep -q x f\nCLAUDECODE= git commit",
                        "CLAUDECODE= grep x f", "grep x f | python3 -c 'import os; os.environ.pop(\"CLAUDECODE\")'"):
            with self.subTest(command):
                self.assertTrue(gate_step_env.clearing(command), command)


if __name__ == "__main__":
    unittest.main()
