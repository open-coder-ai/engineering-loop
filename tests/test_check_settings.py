"""F-EL-SKILLS (e2e 1): the settings file is checked for every line a run needs, before the run writes anything."""
import os
import re
import shutil
import tempfile
import unittest

from helpers import SCRIPTS, run_script, write

PLUGIN = os.path.dirname(SCRIPTS)
TEMPLATE = os.path.join(PLUGIN, "skills", "rules", "templates", "config.md")


def filled():
    """Return the settings template with its three choices made, as setup writes a file."""
    with open(TEMPLATE, encoding="utf-8") as handle:
        text = handle.read()
    text = text.replace('[the "production key" loop_paths.py show prints]', "github.com/acme/tool")
    return text.replace("[pr-only | auto]", "pr-only").replace("[conventional | own]", "conventional")


class Check(unittest.TestCase):
    """check_settings.py check on a settings file."""

    def setUp(self):
        """Make a folder for settings files."""
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)

    def check(self, text):
        """Write the text as a settings file and check it; return (exit code, output, error)."""
        write(self.folder, "engineering-loop.md", text)
        return run_script("check_settings.py", "check", "--file", os.path.join(self.folder, "engineering-loop.md"))

    def test_a_complete_file_written_from_the_template_passes(self):
        code, out, err = self.check(filled())
        self.assertEqual(code, 0, out + err)
        self.assertIn("settings: pass", out)

    def test_a_file_with_no_budget_line_is_refused_with_the_templates_line(self):
        code, out, _ = self.check(re.sub(r"(?m)^- Budget per run:.*\n?", "", filled()))
        self.assertEqual(code, 1)
        self.assertIn("Budget per run: the line is missing", out)
        self.assertIn("- Budget per run: [80] agent runs · [none] tokens", out)

    def test_every_required_line_is_named_when_several_are_missing(self):
        code, out, _ = self.check("- Production repo: github.com/acme/tool\n- Default branch: main\n")
        self.assertEqual(code, 1)
        for label in ("Merge policy", "Models", "Commit subjects", "Budget per run"):
            self.assertIn(f"  {label}:", out)

    def test_a_models_line_that_leaves_out_a_group_is_refused_and_one_with_unset_groups_passes(self):
        code, out, _ = self.check(re.sub(r"(?m)^- Models:.*$", "- Models: explore [unset] · write [unset] · review "
                                         "[unset]", filled()))
        self.assertEqual(code, 1)
        self.assertIn("Models: name all four groups", out)
        code, out, err = self.check(re.sub(r"(?m)^- Models:.*$", "- Models: explore small · write mid · review mid "
                                           "· lead mid", filled()))
        self.assertEqual(code, 0, out + err)

    def test_every_spelling_of_the_models_line_a_person_writes_passes(self):
        """C-1: a colon or an equals sign after the group, or a capital letter, is the same four groups."""
        spellings = (
            "explore model-a, write model-a, review model-b, lead model-b",
            "explore [model-a] \u00b7 write [model-a] \u00b7 review [model-b] \u00b7 lead [model-b]",
            "explore: model-a, write: model-a, review: model-b, lead: model-b",
            "explore=model-a write=model-a review=model-b lead=model-b",
            "explore = model-a, write = model-a, review = model-b, lead = model-b",
            "Explore model-a, Write model-a, Review model-b, Lead model-b",
            "EXPLORE: [model-a] \u00b7 Write: [model-a] \u00b7 review: [model-b] \u00b7 Lead: [model-b]",
        )
        for line in spellings:
            with self.subTest(line=line):
                code, out, err = self.check(re.sub(r"(?m)^- Models:.*$", lambda _: "- Models: " + line, filled()))
                self.assertEqual(code, 0, out + err)

    def test_a_models_line_with_a_group_missing_or_unnamed_is_still_refused_in_every_spelling(self):
        """C-1: the wider spellings do not let a missing group, or a group with no model, through."""
        wrong = (
            "explore: model-a, write: model-a, review: model-b",
            "explore=model-a write=model-a review=model-b",
            "Explore model-a, Write model-a, Review model-b",
            "explore: model-a, write: model-a, review: model-b, lead:",
            "explore=model-a write=model-a review=model-b lead=",
            "explore: model-a, write: , review: model-b, lead: model-b",
            "explore: model-a, write: model-a, review: model-b, leader: model-b",
        )
        for line in wrong:
            with self.subTest(line=line):
                code, out, _ = self.check(re.sub(r"(?m)^- Models:.*$", lambda _: "- Models: " + line, filled()))
                self.assertEqual(code, 1, out)
                self.assertIn("Models: name all four groups", out)

    def test_a_budget_that_is_not_a_number_or_none_is_refused_with_why(self):
        code, out, _ = self.check(re.sub(r"(?m)^- Budget per run:.*$", "- Budget per run: lots agent runs · none tokens",
                                         filled()))
        self.assertEqual(code, 1)
        self.assertIn("Budget per run:", out)
        self.assertIn("whole number or none", out)

    def test_a_hand_edited_file_with_valid_lines_passes(self):
        text = re.sub(r"(?m)^- Budget per run:.*$", "- Budget per run: 12 agent runs · none tokens", filled())
        code, out, err = self.check(re.sub(r"(?m)^- Merge policy:.*$", "- Merge policy: auto", text))
        self.assertEqual(code, 0, out + err)

    def test_a_remark_behind_a_setting_is_not_read_as_part_of_it(self):
        for label, line in (("Merge policy", "pr-only, a person merges"), ("Merge policy", "[pr-only] - for now"),
                            ("Commit subjects", "conventional (feat:, fix:)")):
            code, out, err = self.check(re.sub(rf"(?m)^- {label}:.*$", f"- {label}: {line}", filled()))
            self.assertEqual(code, 0, f"{line}: {out}{err}")

    def test_an_unfilled_or_wrong_word_is_still_refused(self):
        for label, line in (("Merge policy", "[pr-only | auto]"), ("Merge policy", "never, pr-only"),
                            ("Commit subjects", "conventional/own")):
            code, out, _ = self.check(re.sub(rf"(?m)^- {label}:.*$", f"- {label}: {line}", filled()))
            self.assertEqual(code, 1, f"{line}: {out}")

    def test_quick_checks_only_the_lines_a_quick_run_reads(self):
        lean = "- Production repo: github.com/acme/tool\n- Default branch: main\n- Budget per run: 8 agent runs"
        path = write(self.folder, "engineering-loop.md", lean + " · none tokens\n")
        self.assertEqual(run_script("check_settings.py", "check", "--file", path)[0], 1)
        code, out, err = run_script("check_settings.py", "check", "--quick", "--file", path)
        self.assertEqual(code, 0, out + err)
        path = write(self.folder, "engineering-loop.md", "- Production repo: github.com/acme/tool\n")
        code, out, _ = run_script("check_settings.py", "check", "--quick", "--file", path)
        self.assertEqual(code, 1)
        self.assertIn("Budget per run: the line is missing", out)

    def test_a_missing_file_is_cannot_check_not_a_pass(self):
        code, _, err = run_script("check_settings.py", "check", "--file", os.path.join(self.folder, "none.md"))
        self.assertEqual(code, 2)
        self.assertIn("run the setup skill", err)

    def test_template_prints_the_template_and_every_required_line_is_in_it(self):
        code, out, _ = run_script("check_settings.py", "template")
        self.assertEqual(code, 0)
        with open(TEMPLATE, encoding="utf-8") as handle:
            self.assertEqual(out, handle.read())
        for label in ("Production repo", "Default branch", "Merge policy", "Models", "Commit subjects",
                      "Budget per run"):
            self.assertIn(f"- {label}:", out)


if __name__ == "__main__":
    unittest.main()
