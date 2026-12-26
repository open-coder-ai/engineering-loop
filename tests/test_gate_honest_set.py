"""A set of everyday commands that the guard passes: the measure a change of the guard is held against.

The lines of gate_honest_lines.txt are text given to the gate's hook: none is run. A change that refuses one of them
says why, here."""
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor

from helpers import write
from test_gate_no_leak_wired import Wired

LINES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gate_honest_lines.txt")
TOOLS = ("prettier", "eslint", "jsonlint", "ajv")


class HonestSet(Wired):
    def test_every_line_of_the_set_passes(self):
        write(self.repo, "package.json", json.dumps({"devDependencies": {name: "^1.0.0" for name in TOOLS}}))
        for name in ("scripts/build.sh", "scripts/tool.py", "env/pyvenv.cfg"):
            write(self.repo, name, "\n")
        with open(LINES, encoding="utf-8") as handle:
            lines = [line for line in handle.read().split("\n") if line]
        with ThreadPoolExecutor(4) as pool:
            said = list(pool.map(lambda line: self.event("Bash", {"command": line}), lines))
        self.assertGreater(len(lines), 140)
        self.assertEqual([(line, words) for line, words in zip(lines, said) if words], [])


for inherited in [name for name in vars(Wired) if name.startswith("test_")]:
    setattr(HonestSet, inherited, None)  # they run where they stand
del Wired

if __name__ == "__main__":
    unittest.main()
