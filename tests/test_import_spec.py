"""Tests for import_spec.py: one sample per tool becomes a draft folder that check_backlog.py accepts or refuses by name."""
import json
import os
import re
import unittest

from helpers import SCRIPTS, SYMLINKS, run_script, write
from import_spec_helpers import FIXTURES, NO_TESTS, PLUGIN, RULE_FINDINGS, SAMPLES, UNFILLED, Case, fill_in, findings, read
from test_headless_rules import allowed, session_rules

import check_backlog  # noqa: E402
import import_spec  # noqa: E402
import loop_gate  # noqa: E402


class EverySample(Case):
    """Each tool's sample gives six files, no approval, and a folder the check judges by name."""

    def test_each_sample_writes_the_six_files_and_never_an_approval(self):
        for kind in SAMPLES:
            with self.subTest(kind):
                code, text, _, out = self.importing(kind)
                self.assertEqual(code, 0, text)
                self.assertEqual(sorted(os.listdir(out)), sorted(check_backlog.FILES))
                self.assertIn("Nothing is approved", text)

    def test_no_template_token_is_left_in_any_file(self):
        for kind in SAMPLES:
            _, _, _, out = self.importing(kind)
            for name in check_backlog.FILES:
                self.assertEqual(re.findall(r"__[A-Z_]+__", read(out, name)), [], (kind, name))

    def test_the_unfilled_draft_is_refused_with_the_findings_the_markers_cause_and_no_other(self):
        expected = {"speckit": UNFILLED + [NO_TESTS], "openspec": UNFILLED + [NO_TESTS],
                    "bmad": UNFILLED + RULE_FINDINGS + [NO_TESTS]}
        for kind, wanted in expected.items():
            with self.subTest(kind):
                _, _, _, out = self.importing(kind)
                code, found = findings(out)
                self.assertEqual((code, found), (1, wanted))

    def test_the_draft_is_accepted_once_the_person_fills_in_preflight_and_each_rule(self):
        for kind in SAMPLES:
            with self.subTest(kind):
                _, _, _, out = self.importing(kind)
                fill_in(out, rules=True)
                code, found = findings(out)
                self.assertEqual((code, found), (0, []))

    def test_every_gap_is_an_open_question_in_the_brief(self):
        _, _, _, out = self.importing("speckit")
        brief = read(out, "brief.md")
        asked = brief.split("## Open questions", 1)[1]
        for gap in ("sign-in method not stated", "Performance Goals is not set", "Scale/Scope is not set",
                    "no standing rule was imported"):
            self.assertIn(gap, asked)
        self.assertIn("preflight.md, human-checks.md and the paths in rules.md hold only [to fill in] markers", asked)


class Refusals(Case):
    """The importer never writes an approval, never writes over one, and never writes over a draft."""

    def test_an_out_folder_that_holds_an_approval_is_refused_and_left_as_it_was(self):
        for place in ("approval.json", os.path.join("project", "approval.json")):
            with self.subTest(place):
                out = os.path.join(self.tmp, "approved-" + place.replace(os.sep, "-"))
                write(out, place, json.dumps({"approved_by": "a person"}))
                before = sorted(os.listdir(out))
                code, _, error = run_script("import_spec.py", os.path.join(FIXTURES, SAMPLES["speckit"]), "--out", out)
                self.assertEqual(code, 2)
                self.assertIn("already holds approval.json", error)
                self.assertEqual(sorted(os.listdir(out)), before)

    def test_none_of_the_six_files_is_a_state_file_the_gate_protects(self):
        self.assertEqual(set(check_backlog.FILES) & set(loop_gate.STATE_FILES), set())
        for kind in SAMPLES:
            _, _, _, out = self.importing(kind)
            self.assertEqual(set(os.listdir(out)) & set(loop_gate.STATE_FILES), set(), kind)

    def test_an_out_folder_that_already_holds_a_project_file_is_refused_and_not_changed(self):
        out = os.path.join(self.tmp, "held")
        write(out, "brief.md", "# a person's own brief\n")
        code, _, error = run_script("import_spec.py", os.path.join(FIXTURES, SAMPLES["speckit"]), "--out", out)
        self.assertEqual(code, 2)
        self.assertIn("already holds brief.md", error)
        self.assertEqual(read(out, "brief.md"), "# a person's own brief\n")
        self.assertEqual(os.listdir(out), ["brief.md"])

    def test_a_missing_source_and_a_folder_of_the_wrong_tool_are_refused(self):
        out = os.path.join(self.tmp, "o")
        self.assertEqual(run_script("import_spec.py", os.path.join(self.tmp, "nope"), "--out", out)[0], 2)
        code, _, error = run_script("import_spec.py", os.path.join(FIXTURES, SAMPLES["bmad"]), "--out", out,
                                    "--format", "speckit")
        self.assertEqual(code, 2)
        self.assertIn("spec.md is missing", error)
        self.assertFalse(os.path.exists(out))

    @SYMLINKS
    def test_a_symbolic_link_for_a_spec_file_is_refused(self):
        source = os.path.join(self.tmp, "linked")
        os.makedirs(source)
        real = write(self.tmp, "real.md", read(os.path.join(FIXTURES, SAMPLES["speckit"]), "spec.md"))
        os.symlink(real, os.path.join(source, "spec.md"))
        code, _, error, out = self.importing("speckit", source=source)
        self.assertEqual(code, 2)
        self.assertIn("is a symbolic link", error)
        self.assertFalse(os.path.exists(out))

    def test_a_source_file_that_is_not_utf8_is_one_error_line_naming_the_file_and_exit_2(self):
        for kind, name in (("speckit", "spec.md"), ("openspec", "proposal.md"), ("bmad", "prd.md")):
            source = os.path.join(self.tmp, kind)
            os.makedirs(source)
            with open(os.path.join(source, name), "wb") as handle:
                handle.write(b"# Plant care\n\n\xff\xfe caf\xe9\n")
            code, out, error, _ = self.importing(kind, source=source if kind != "bmad" else os.path.join(source, name))
            self.assertEqual((code, out.count("EXPERIMENTAL"), error.count("\n"), "Traceback" in error), (2, 1, 1, False), kind)
            self.assertTrue(error.startswith(f"error: {name} is not valid UTF-8"), error)

    def test_help_says_experimental_once(self):
        code, out, _ = run_script("import_spec.py", "--help")
        self.assertEqual((code, out.count("EXPERIMENTAL")), (0, 1))


class Detection(unittest.TestCase):
    """The tool is told from the files unless --format says."""

    def test_each_sample_is_told_apart(self):
        found = {kind: import_spec.detect(os.path.join(FIXTURES, path)) for kind, path in SAMPLES.items()}
        self.assertEqual(found, {kind: kind for kind in SAMPLES})

    def test_the_slug_is_a_branch_the_loop_accepts(self):
        for name in ("Shared shopping list", "  Ünïcode!! & more ", "***", "A" * 5):
            self.assertRegex(f"project/{import_spec.slug(name)}", r"^project/[a-z0-9]+(-[a-z0-9]+)*$")


class Classification(unittest.TestCase):
    """The importer is run by a person, in their own terminal: no item session may run it, and the idea-to-pr skill names it."""

    def test_the_driver_adds_no_rule_for_it_whatever_path_an_item_session_writes(self):
        rules = session_rules()
        for base in (f"{PLUGIN}/skills/run/../../scripts", f"{PLUGIN}/scripts"):
            for quote in ('"', ""):
                command = f"python {quote}{base}/import_spec.py{quote} spec --out out"
                self.assertFalse(allowed(command, rules), command)

    def test_it_is_not_in_the_scripts_headless_json_lets_an_item_session_run(self):
        with open(os.path.join(SCRIPTS, "headless.json"), encoding="utf-8") as handle:
            self.assertNotIn("import_spec", json.load(handle)["claude"]["scripts"])

    def test_the_idea_to_pr_skill_names_it_as_a_way_to_start_intake_and_leaves_review_to_the_person(self):
        with open(os.path.join(PLUGIN, "skills", "idea-to-pr", "SKILL.md"), encoding="utf-8") as handle:
            text = " ".join(handle.read().split())
        self.assertIn("scripts/import_spec.py", text)
        for name in ("Spec Kit", "OpenSpec", "BMAD"):
            self.assertIn(name, text)
        self.assertIn("never writes `approval.json`", text)

    def test_no_item_skill_names_it(self):
        for stage in ("run", "rules", "spec", "plan", "build", "verify", "ship"):
            folder = os.path.join(PLUGIN, "skills", stage)
            for root, _, names in os.walk(folder):
                for name in names:
                    with open(os.path.join(root, name), encoding="utf-8") as handle:
                        self.assertNotIn("import_spec", handle.read(), os.path.join(root, name))


if __name__ == "__main__":
    unittest.main()
