"""A script is read in full only where every binding of a name is counted and its text is what Python will read."""
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_judge_specs_code  # noqa: E402

NOT_READ = [
    'p = "a.txt"\nmatch "b":\n    case p:\n        pass\nopen(p, "w")',
    'p = "a.txt"\nmatch ["b"]:\n    case [*p]:\n        pass',
    'p = "a.txt"\nmatch {}:\n    case {**p}:\n        pass',
    'p = "a.txt"\ntry:\n    pass\nexcept len as p:\n    pass\nopen(p, "w")',
    '# coding: utf-7\nopen("a.txt", "w")', '#!/usr/bin/env python\n# -*- coding: latin-1 -*-\nopen("a.txt", "w")',
    'import os as open\nopen("a.txt", "w")', 'from pathlib import Path as open', 'p = "a.txt"\np += "b"\nopen(p, "w")',
    'p = "a.txt"\nfor p in ["b"]:\n    pass\nopen(p, "w")', 'p = "a.txt"\nprint(p := "b")\nopen(p, "w")',
    'p = "a.txt"\nwith open("c") as p:\n    pass\nopen(p, "w")', 'p = "a.txt"\n[0 for p in "b"]\nopen(p, "w")',
    'p = "a.txt"\ndel p', 'global p\np = "a.txt"', 'p = "a.txt"\np, q = "b", "c"\nopen(p, "w")',
]


class Bindings(unittest.TestCase):
    def test_none_of_these_is_read(self):
        for code in NOT_READ:
            with self.subTest(code):
                self.assertIsNone(gate_judge_specs_code.written_paths(f"python3 - <<'EOF'\n{code}\nEOF"))

    def test_a_plain_script_and_a_utf8_line_are_read(self):
        for code in ('open("a.txt", "w")', '# coding: utf-8\np = "a.txt"\nopen(p, "w")'):
            with self.subTest(code):
                self.assertEqual(gate_judge_specs_code.written_paths(f"python3 - <<'EOF'\n{code}\nEOF"), ["a.txt"])


if __name__ == "__main__":
    unittest.main()
