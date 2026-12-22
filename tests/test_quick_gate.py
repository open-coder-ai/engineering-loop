"""The gate's quick rules: the brief and the scope say what the loop-file and spec-first rules say."""
import unittest

from helpers import write
from quick_walk import Walk, read


class Gate(Walk):
    """The gate's quick rules: the brief and the scope say what the loop-file and spec-first rules say."""

    declared = "slug.py"

    def brief_files(self, spec):
        super().brief_files(spec)
        plan = read(spec, "plan.md")
        write(spec, "plan.md", plan.replace("slug.py", self.declared))

    def check(self, event="commit"):
        """Run the gate's check as the lead does; return (exit code, output)."""
        return self.shell(f"{self.gate_script()} check {event}")

    def test_a_declared_file_in_a_spec_kit_folder_is_accepted(self):
        self.declared = "slug.py, specs/001-login/spec.md"
        spec = self.approved()
        self.build(spec)
        write(self.repo, "specs/001-login/spec.md", "# Login\n")
        code, out = self.check()
        self.assertNotIn("loop files", out)
        self.assertEqual(code, 0, out)

    def test_an_undeclared_loop_file_is_still_refused_by_the_scope_rule(self):
        spec = self.approved()
        self.build(spec)
        write(self.repo, "specs/001-login/spec.md", "# Login\n")
        code, out = self.check()
        self.assertNotIn("specs/001-login/spec.md", out)  # untracked: the person's own
        self.assertEqual(code, 0, out)
        self.git("add", "specs/001-login/spec.md")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("specs/001-login/spec.md", out)
        self.assertNotIn("loop files", out)
        self.commit("[001] T01: beyond the brief")
        code, out = self.check("push")
        self.assertEqual(code, 1, out)
        self.assertIn("specs/001-login/spec.md", out)

    def test_a_commit_before_the_approved_brief_is_still_refused(self):
        self.q("open", "slug", "--model-explore", "sonnet", "--model-write", "sonnet", "--model-review", "sonnet",
               "--model-lead", "sonnet")
        write(self.repo, "slug.py", "def slugify(text):\n    return '-'.join(text.split())\n")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("has not approved this brief", out)


if __name__ == "__main__":
    unittest.main()
