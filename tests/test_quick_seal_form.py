"""The form check the verifier runs on its own table before it returns and the hook seals it."""
import re
import unittest

from helpers import write
from quick_seal_walk import Sealing


class Form(Sealing):
    """A slip of form is named to the verifier; one that comes through anyway is still refused."""

    def test_the_verifier_is_told_of_a_slip_of_form_before_the_table_is_sealed(self):
        def slipped():
            return self.table(self.spec).replace("| pass |", "| pass (see R1) |", 1)

        def corrected(given):
            (line,) = re.findall(r"(?m)^Before you return, run `(.+?)`; it checks the form", given)
            write(self.spec, "verify.md", slipped())
            code, said = self.shell(line)
            self.assertEqual(code, 1, said)
            self.assertIn("R1 result is 'pass (see R1)'", said)
            write(self.spec, "verify.md", self.table(self.spec, fail=("R2",)))
            code, said = self.shell(line)
            self.assertEqual(code, 0, said)  # a fail is not a fault of form

        self.agent(self.q("verify"), "verifier-agent", "written", corrected)
        self.q("sealed", code=1)
        self.agent(self.q("verify"), "verifier-agent", "written",
                   lambda _: write(self.spec, "verify.md", slipped()))
        self.assertIn("result is 'pass (see R1)'", self.q("sealed", code=2))


if __name__ == "__main__":
    unittest.main()
