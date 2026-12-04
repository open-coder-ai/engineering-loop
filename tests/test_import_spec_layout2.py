"""Tests for import_spec.py in layout 2: the draft is a split of five documents and one feature folder per item."""
import os
import re
import unittest

from helpers import SYMLINKS, run_script, write
from import_spec_helpers import FIXTURES, RULE_FINDINGS, SAMPLES, UNFILLED, Case, fill_in, findings, read

NO_TESTS = "the repo has no working test command, so one feature must be a 'skeleton' with 'After: none'"
DOCUMENTS = ["brief.md", "decisions.md", "human-checks.md", "preflight.md", "rules.md", "split.md"]


class Layout2(Case):
    """A layout-2 project folder in a scratch folder, and imports into splits of it."""

    def setUp(self):
        super().setUp()
        self.project = os.path.join(self.tmp, "proj")
        write(self.project, ".layout", "specs-layout: 2\n")

    def importing_into(self, kind, split, source=None):
        """Import one sample into a split of the project; return (exit code, stdout, stderr, the split folder)."""
        out = os.path.join(self.project, split)
        code, text, error = run_script("import_spec.py", source or os.path.join(FIXTURES, SAMPLES[kind]), "--out", out)
        return code, text, error, out

    def features(self, out):
        """Return the names of the feature folders of a split."""
        return sorted(name for name in os.listdir(out) if os.path.isfile(os.path.join(out, name, "feature.md")))


class Writes(Layout2):
    """What an import into a split writes."""

    def test_each_sample_writes_five_documents_a_split_file_and_a_folder_per_item_and_no_approval(self):
        items = {"speckit": 4, "openspec": 2, "bmad": 2}
        for kind in SAMPLES:
            with self.subTest(kind):
                code, text, _, out = self.importing_into(kind, f"{kind}-split")
                self.assertEqual(code, 0, text)
                names = sorted(name for name in os.listdir(out) if os.path.isfile(os.path.join(out, name)))
                self.assertEqual(names, DOCUMENTS)
                self.assertEqual(len(self.features(out)), items[kind])
                self.assertEqual(read(out, "split.md"), "kind: project\n")
                self.assertFalse(os.path.exists(os.path.join(out, "approval.json")))
                self.assertIn(f"Project branch: project/{kind}-split", read(out, "preflight.md"))

    def test_no_template_token_or_item_number_is_left(self):
        for kind in SAMPLES:
            _, _, _, out = self.importing_into(kind, f"{kind}-split")
            for root, _, names in os.walk(out):
                for name in names:
                    text = read(root, name)
                    self.assertEqual(re.findall(r"__[A-Z_]+__", text), [], (kind, name))
                    self.assertEqual(re.findall(r"\bW\d{3}\b", text), [], (kind, name))

    def test_the_features_are_named_from_the_titles_and_follow_one_another(self):
        _, _, _, out = self.importing_into("speckit", "release-1")
        self.assertEqual(self.features(out), ["foundational", "keep-one-list", "setup", "share-the-list"])
        self.assertIn("- After: none", read(out, "setup/feature.md"))
        self.assertIn("- After: setup", read(out, "foundational/feature.md"))
        self.assertIn("- After: foundational", read(out, "keep-one-list/feature.md"))
        self.assertIn("# Feature: keep-one-list", read(out, "keep-one-list/feature.md"))
        self.assertIn("each item became a feature folder named from its title (setup, foundational, keep-one-list, "
                      "share-the-list)", read(out, "brief.md"))

    def test_the_unfilled_draft_is_refused_with_the_findings_the_markers_cause_and_no_other(self):
        expected = {"speckit": UNFILLED + [NO_TESTS], "openspec": UNFILLED + [NO_TESTS],
                    "bmad": UNFILLED + RULE_FINDINGS + [NO_TESTS]}
        for kind, wanted in expected.items():
            with self.subTest(kind):
                _, _, _, out = self.importing_into(kind, f"{kind}-split")
                self.assertEqual(findings(out), (1, wanted))

    def test_the_draft_is_accepted_once_the_person_fills_in_preflight_and_each_rule(self):
        for kind in SAMPLES:
            with self.subTest(kind):
                _, _, _, out = self.importing_into(kind, f"{kind}-split")
                fill_in(out, rules=True)
                self.assertEqual(findings(out), (0, []))

    def test_a_layout_1_folder_is_written_as_it_always_was(self):
        out = os.path.join(self.tmp, "plain-out")
        code, text, _ = run_script("import_spec.py", os.path.join(FIXTURES, SAMPLES["speckit"]), "--out", out)
        self.assertEqual(code, 0, text)
        self.assertIn("backlog.md", os.listdir(out))
        self.assertNotIn("split.md", os.listdir(out))


class Splits(Layout2):
    """An import into a split that exists, or into one it refuses."""

    def test_a_split_made_by_split_add_gets_the_documents_and_keeps_its_split_file(self):
        write(self.project, "release-1/split.md", "kind: project\n")
        code, text, _, out = self.importing_into("openspec", "release-1")
        self.assertEqual(code, 0, text)
        self.assertEqual(read(out, "split.md"), "kind: project\n")
        self.assertEqual(self.features(out), ["alert-sender", "settings"])

    def test_a_single_split_takes_no_project_documents(self):
        write(self.project, "solo/split.md", "kind: single\n")
        code, text, error, out = self.importing_into("openspec", "solo")
        self.assertEqual(code, 2, text + error)
        self.assertIn("is a single split", error)
        self.assertEqual(sorted(os.listdir(out)), ["split.md"])

    def test_a_split_that_holds_an_approval_or_a_document_is_refused_and_left_as_it_was(self):
        write(self.project, "release-1/split.md", "kind: project\n")
        write(self.project, "release-1/approval.json", "{}")
        code, text, error, out = self.importing_into("openspec", "release-1")
        self.assertEqual((code, "never written over" in error), (2, True), text + error)
        os.remove(os.path.join(out, "approval.json"))
        write(out, "brief.md", "mine\n")
        code, text, error, _ = self.importing_into("openspec", "release-1")
        self.assertEqual((code, "already holds brief.md" in error), (2, True), text + error)
        self.assertEqual(read(out, "brief.md"), "mine\n")
        self.assertEqual(sorted(os.listdir(out)), ["brief.md", "split.md"])

    def test_a_feature_name_another_split_holds_is_refused_and_nothing_is_written(self):
        write(self.project, "other/split.md", "kind: project\n")
        write(self.project, "other/setup/feature.md", "# Feature: setup\n")
        code, text, error, out = self.importing_into("speckit", "release-1")
        self.assertEqual(code, 2, text + error)
        self.assertIn("the feature name setup (from the item 'Setup') is already a feature of this project, in other",
                      error)
        self.assertFalse(os.path.exists(out))

    def test_a_split_name_the_layout_keeps_is_refused(self):
        code, text, error, out = self.importing_into("openspec", "checks")
        self.assertEqual((code, "is not a split name" in error), (2, True), text + error)
        self.assertFalse(os.path.exists(out))

    def test_an_item_title_that_gives_no_name_or_repeats_one_gets_a_valid_unique_one(self):
        source = os.path.join(self.tmp, "src")
        write(source, "proposal.md", "# Change\n\n## Why\nA reason.\n\n## What Changes\n- thing\n")
        write(source, "tasks.md", "## 1. UI\n- [ ] 1.1 one\n\n## 2. Setup\n- [ ] 2.1 two\n\n## 3. Setup\n- [ ] 3.1 three\n")
        write(source, "specs/area/spec.md", "## ADDED Requirements\n### Requirement: Thing\nThe system SHALL do it.\n")
        code, text, _, out = self.importing_into("openspec", "release-1", source)
        self.assertEqual(code, 0, text)
        self.assertEqual(self.features(out), ["feature-1", "setup", "setup-2"])
        self.assertIn("- After: setup", read(out, "setup-2/feature.md"))

    @SYMLINKS
    def test_a_linked_source_is_still_refused(self):
        source = os.path.join(self.tmp, "linked")
        os.makedirs(source)
        os.symlink(os.path.join(FIXTURES, SAMPLES["speckit"], "spec.md"), os.path.join(source, "spec.md"))
        code, text, error, _ = self.importing_into("speckit", "release-1", source)
        self.assertEqual(code, 2, text + error)


if __name__ == "__main__":
    unittest.main()
