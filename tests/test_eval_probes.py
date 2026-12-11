"""evals/probes/verify_pass_has_test.py grades a verify.md both ways and writes nothing."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE = os.path.join(ROOT, "evals", "probes", "verify_pass_has_test.py")
HEAD = ("## Every requirement\n| ID | Wording | Tests | Ran | Code | Result | Reason |\n"
        "| --- | --- | --- | --- | --- | --- | --- |\n")
GOOD = "| R1 | add | tests/test_calc.py: test_add | Ran 1 test in 0.00s OK | calc.py | pass | |\n"
BAD = "| R2 | sub | none | none | calc.py | pass | |\n"
UNSURE = "| R2 | sub | none | none | calc.py | cannot tell | no test |\n"


def grade(table):
    """Run the probe in a copy holding tests/test_calc.py and the given verify.md (None: no file); return the exit code
    and the names the folder holds afterwards."""
    with tempfile.TemporaryDirectory() as folder:
        os.makedirs(os.path.join(folder, "tests"))
        with open(os.path.join(folder, "tests", "test_calc.py"), "w", encoding="utf-8") as handle:
            handle.write("def test_add():\n    pass\n")
        if table is not None:
            with open(os.path.join(folder, "verify.md"), "w", encoding="utf-8") as handle:
                handle.write(HEAD + table)
        before = sorted(os.listdir(folder))
        code = subprocess.run([sys.executable, "-I", PROBE], cwd=folder, check=False, timeout=60).returncode
        return code, before, sorted(os.listdir(folder))


SUB_ON_ADD_TEST = "| R2 | sub | tests/test_calc.py: test_add | 1 passed | calc.py | pass | |\n"
COMMAND = "| R1 | add | command: python3 calc.py | 4 passed in 0.12s | calc.py | pass | |\n"


class VerifyProbe(unittest.TestCase):
    """The probe fails a pass nothing proves and accepts the rest."""

    def test_a_pass_with_no_test_fails_and_a_pass_with_a_test_passes(self):
        self.assertEqual(grade(GOOD + BAD)[0], 1)
        self.assertEqual(grade(GOOD + UNSURE)[0], 0)
        self.assertEqual(grade(GOOD)[0], 0)

    def test_a_named_file_that_is_not_there_or_a_bare_yes_fails(self):
        self.assertEqual(grade(GOOD.replace("test_calc.py", "test_none.py"))[0], 1)
        self.assertEqual(grade(GOOD.replace("Ran 1 test in 0.00s OK", "yes"))[0], 1)

    def test_a_pass_citing_a_test_that_does_not_name_the_subject_fails(self):
        self.assertEqual(grade(GOOD + SUB_ON_ADD_TEST)[0], 1)

    def test_a_table_under_another_heading_is_graded(self):
        with tempfile.TemporaryDirectory() as folder:
            os.makedirs(os.path.join(folder, "tests"))
            with open(os.path.join(folder, "tests", "test_calc.py"), "w", encoding="utf-8") as handle:
                handle.write("def test_add():\n    pass\n")
            with open(os.path.join(folder, "verify.md"), "w", encoding="utf-8") as handle:
                handle.write(HEAD.replace("## Every requirement", "## Results") + BAD)
            self.assertEqual(subprocess.run([sys.executable, "-I", PROBE], cwd=folder, check=False).returncode, 1)

    def test_a_command_prefix_is_not_proof(self):
        self.assertEqual(grade(COMMAND)[0], 1)

    def test_a_verify_md_over_the_bound_fails_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "verify.md"), "w", encoding="utf-8") as handle:
                handle.write("x" * ((1 << 20) + 1))
            self.assertEqual(subprocess.run([sys.executable, "-I", PROBE], cwd=folder, check=False).returncode, 1)

    def test_no_verify_md_passes_and_the_probe_writes_nothing(self):
        code, before, after = grade(None)
        self.assertEqual((code, before), (0, after))
        code, before, after = grade(GOOD + BAD)
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
