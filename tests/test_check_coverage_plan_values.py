"""check_coverage.py --stage plan refuses a repeated task ID, an unknown check pack and a size not small or full."""
import tempfile
import unittest

from helpers import write
from test_check_coverage import PLAN, SPEC, TASKS, cover

SECOND = TASKS[TASKS.index("### T01"):].replace("export the report", "produce a preview")


class PlanValues(unittest.TestCase):
    """Each value the build stage acts on is one the plan stage has checked."""

    def folder(self, tasks):
        """Return a spec folder whose plan.md carries the given Tasks section."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "spec.md", SPEC)
        write(folder.name, "plan.md", PLAN + tasks)
        return folder.name

    def test_the_valid_plan_passes_silently(self):
        code, out, err = cover(self.folder(TASKS), "--stage", "plan")
        self.assertEqual((code, err), (0, ""), out)
        self.assertNotIn("- ", out)

    def test_a_repeated_task_id_is_a_finding(self):
        code, out, _ = cover(self.folder(TASKS + SECOND), "--stage", "plan")
        self.assertEqual(code, 1, out)
        self.assertIn("T01: more than one task is headed ### T01", out)

    def test_a_repeated_task_id_is_refused_by_the_build_handoff(self):
        code, out, err = cover(self.folder(TASKS + SECOND), "--task", "T01")
        self.assertEqual(code, 2, out + err)
        self.assertIn("2 tasks headed ### T01", err)
        self.assertNotIn("produce a preview", out)

    def test_a_repeated_task_id_in_another_case_or_spacing_is_a_finding_and_refused_at_build(self):
        for heading in ("### t01: export", "###  T01: export", "###\tT01: export", " ### t01"):
            again = SECOND.replace("### T01: export", heading).replace("Checks: none", "Checks: security")
            folder = self.folder(TASKS + again)
            code, out, _ = cover(folder, "--stage", "plan")
            self.assertEqual(code, 1, (heading, out))
            self.assertIn("T01: more than one task is headed ### T01", out, heading)
            code, out, err = cover(folder, "--task", "T01")
            self.assertEqual(code, 2, (heading, out + err))
            self.assertNotIn("produce a preview", out, heading)

    def test_a_lone_task_heading_in_lower_case_is_read_as_its_id(self):
        folder = self.folder(TASKS.replace("### T01: export", "### t01: export"))
        self.assertEqual(cover(folder, "--stage", "plan")[0], 0)
        code, out, err = cover(folder, "--task", "T01")
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("export the report", out)

    def test_an_unknown_check_pack_is_refused_by_the_build_handoff_too(self):
        for name in ("../x", "spellcheck"):
            code, out, _ = cover(self.folder(TASKS.replace("Checks: none", f"Checks: {name}")), "--task", "T01")
            self.assertEqual(code, 1, (name, out))
            self.assertIn(f"- missing: Checks names {name}, which is not a check pack", out)
            self.assertNotIn(f"{name}.md", out)

    def test_an_unknown_check_pack_is_a_finding_and_names_no_file(self):
        code, out, _ = cover(self.folder(TASKS.replace("Checks: none", "Checks: spellcheck")), "--stage", "plan")
        self.assertEqual(code, 1, out)
        self.assertIn("T01: Checks names spellcheck, which is not a check pack", out)
        self.assertNotIn("spellcheck.md", out)

    def test_a_known_check_pack_still_passes(self):
        code, out, _ = cover(self.folder(TASKS.replace("Checks: none", "Checks: docs")), "--stage", "plan")
        self.assertEqual(code, 0, out)
        self.assertIn("docs.md", out)

    def test_a_size_that_is_not_exactly_small_or_full_is_a_finding(self):
        for size in ("[smal]", "[]", "[small-ish]", "[full path]", "[[small]]", "sm[a]ll", "[small]]"):
            code, out, _ = cover(self.folder(TASKS.replace("[small]", size)), "--stage", "plan")
            self.assertEqual(code, 1, (size, out))
            self.assertIn("not exactly small or full", out, size)

    def test_small_and_full_in_any_bracket_form_pass(self):
        for size in ("small", "[small]", "[full]", "full", "[Small]", "[ FULL ]"):
            code, out, _ = cover(self.folder(TASKS.replace("[small]", size)), "--stage", "plan")
            self.assertEqual(code, 0, (size, out))


if __name__ == "__main__":
    unittest.main()
