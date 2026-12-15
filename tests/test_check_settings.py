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
