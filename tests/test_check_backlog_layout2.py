"""Tests for check_backlog.py in layout 2: a split's documents and its features, approved apart, hashed by content."""
import json
import os
import shutil
import sys
import tempfile
import unittest
import unittest.mock

from helpers import SCRIPTS, SYMLINKS, run_script, write
from test_check_backlog import BRIEF, DECISIONS, HUMAN, PACK, PERSON, PREFLIGHT, RULES, edit

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import loop_paths  # noqa: E402

SKELETON = """# Feature: project-skeleton
- After: none
- Kind: skeleton
- Goal: A package and one passing test.
- Must:
  - The unit test command runs one test and passes.
- Not doing: the key lock (lock-key).
- Goals: G1 · Rules: P2 · Decisions: D1
- Areas: none
- Human checks: none
- Size: about 2 tasks
"""
LOCK = """# Feature: lock-key
- After: project-skeleton
- Kind: feature
- Goal: A private key is stored locked.
- Must:
  - With the right phrase one value decrypts.
  - With a wrong phrase none does.
- Not doing: the screen.
- Goals: G2 · Rules: P1, P2 · Decisions: D1
- Areas: security, model-gate
- Human checks: H1
- Size: about 4 tasks
"""
DOCUMENTS = {
    "split.md": "kind: project\n", "brief.md": BRIEF.replace("project/demo", "project/release-1"),
    "rules.md": RULES.replace("| W002 |", "| lock-key |"), "decisions.md": DECISIONS,
    "preflight.md": PREFLIGHT.replace("project/demo", "project/release-1"),
    "human-checks.md": HUMAN.replace("W002", "lock-key"), "checks/model-gate.md": PACK,
}
FEATURES = {"project-skeleton": SKELETON, "lock-key": LOCK}


def build_project(root, split="release-1", features=None, project="demo", **documents):
    """Write a layout-2 project 'demo' with one split of valid documents and features; return the split folder.

    A document named in `documents` (by its file name, a / for a folder) replaces the valid one; None removes it.
    """
    write(root, f"{project}/.layout", "specs-layout: 2\n")
    for name, text in {**DOCUMENTS, **documents}.items():
        if text is not None:
            write(root, f"{project}/{split}/{name}", text)
    for name, text in (FEATURES if features is None else features).items():
        write(root, f"{project}/{split}/{name}/feature.md", text)
    return os.path.join(root, project, split)


def run(*args):
    """Run check_backlog.py as a person would and return (exit code, output)."""
    code, out, err = run_script("check_backlog.py", *args, env=PERSON)
    return code, out + err


def record(folder, name="approval.json"):
    """Return the parsed approval record in a folder."""
    with open(os.path.join(folder, name), encoding="utf-8") as handle:
        return json.load(handle)


class Layout2(unittest.TestCase):
    """A temporary layout-2 project with a valid split."""

    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = os.path.realpath(root.name)
        self.split = build_project(self.root)
        self.project = os.path.dirname(self.split)

    def fresh(self, features=None, **documents):
        """Replace the split with a new one built with these features and documents."""
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = os.path.realpath(root.name)
        self.split = build_project(self.root, features=features, **documents)
        self.project = os.path.dirname(self.split)

    def feature(self, name):
        """Return a feature's folder in the split."""
        return os.path.join(self.split, name)

    def approve(self, *extra, path=None):
        """Approve the split (or the path) as a person, returning (exit code, output)."""
        return run("approve", path or self.split, "--by", "Pat", *extra)

    def only(self, name):
        """Approve the split's documents, then this one feature: no other feature counts toward goal coverage."""
        code, out = self.approve()
        self.assertEqual(code, 0, out)
        code, out = run("approve", self.feature(name), "--by", "Pat")
        self.assertEqual(code, 0, out)

    def approved(self, *names):
        """Approve the split and these features, and assert it worked."""
        code, out = self.approve("--features", ",".join(names)) if names else self.approve()
        self.assertEqual(code, 0, out)


class Check(Layout2):
    """check on a split and on a feature: the layout-1 rules, read per feature."""

    def refused(self, line, path=None):
        """Assert a check of the path (the split) is refused with a line holding the text."""
        code, out = run("check", path or self.split)
        self.assertEqual(code, 1, out)
        self.assertTrue(any(line in each for each in out.splitlines()), out)

    def test_a_valid_split_and_each_valid_feature_pass(self):
        code, out = run("check", self.split)
        self.assertEqual((code, out.startswith("check_backlog: ok (2 feature(s)")), (0, True), out)
        for name in FEATURES:
            code, out = run("check", self.feature(name))
            self.assertEqual((code, f"feature {name}" in out), (0, True), out)

    def test_the_layout_1_folder_check_is_not_taken_for_a_split(self):
        write(self.root, "old/project/brief.md", BRIEF)
        code, out = run("check", os.path.join(self.root, "old", "project"))
        self.assertEqual(code, 1, out)
        self.assertIn("backlog.md: the file is missing", out)

    def test_a_feature_lacking_a_field_is_named_by_its_feature(self):
        write(self.split, "lock-key/feature.md", edit(LOCK, "- Not doing: the screen.\n", ""))
        self.refused("feature lock-key lacks the field 'Not doing'")
        code, out = run("check", self.feature("lock-key"))
        self.assertEqual(code, 1, out)
        self.assertIn("feature lock-key lacks the field 'Not doing'", out)
        self.assertEqual(run("check", self.feature("project-skeleton"))[0], 0)

    def test_a_feature_with_no_must_line_or_too_many(self):
        write(self.split, "lock-key/feature.md", edit(LOCK, "  - With the right phrase one value decrypts.\n"
                                                      "  - With a wrong phrase none does.\n", ""))
        self.refused("feature lock-key has no 'Must' line")
        write(self.split, "lock-key/feature.md", edit(LOCK, "  - With a wrong phrase none does.\n",
                                                      "".join(f"  - Line {n}.\n" for n in range(7))))
        self.refused("feature lock-key has 8 'Must' lines, over the limit of 6")

    def test_the_limit_is_the_splits_settings_line_then_the_projects(self):
        write(self.split, "lock-key/feature.md", edit(LOCK, "about 4 tasks", "about 9 tasks"))
        self.refused("feature lock-key is about 9 tasks, over the limit of 6")
        write(self.project, "engineering-loop.md", "- Item size limit: [6] Must lines · [10] tasks\n")
        self.assertEqual(run("check", self.split)[0], 0)
        write(self.split, "engineering-loop.md", "- Item size limit: [6] Must lines · [8] tasks\n")
        self.refused("feature lock-key is about 9 tasks, over the limit of 8")

    def test_a_feature_naming_a_goal_rule_decision_or_check_that_does_not_exist(self):
        write(self.split, "lock-key/feature.md", edit(LOCK, "Goals: G2 · Rules: P1, P2", "Goals: G7 · Rules: P1, P9"))
        self.refused("feature lock-key names goal G7, which does not exist")
        self.refused("feature lock-key names rule P9, which does not exist")

    def test_after_must_name_a_feature_of_the_same_split(self):
        write(self.split, "lock-key/feature.md", edit(LOCK, "After: project-skeleton", "After: nothing-here"))
        self.refused("feature lock-key comes after nothing-here, which does not exist")

    def test_a_cross_split_after_is_refused_and_names_the_other_split(self):
        build_project(self.root, "bugs", {"fix-crash": edit(LOCK, "After: project-skeleton", "After: none")},
                      **{"preflight.md": DOCUMENTS["preflight.md"].replace("release-1", "bugs"),
                         "checks/model-gate.md": PACK})
        write(self.split, "lock-key/feature.md", edit(LOCK, "After: project-skeleton", "After: fix-crash"))
        self.refused("feature lock-key comes after fix-crash, which is in split bugs; After names only features of "
                     "the same split")

    def test_a_dependency_cycle_between_features(self):
        write(self.split, "project-skeleton/feature.md", edit(SKELETON, "After: none", "After: lock-key"))
        self.refused("the features' After lines form a cycle")

    def test_a_feature_name_the_layout_does_not_allow(self):
        write(self.split, "Bad_Name/feature.md", LOCK)
        self.refused("feature Bad_Name: the name is not a feature name")
        build_project(self.root, "other", {"checks": LOCK})
        self.refused("feature checks: the name is one the layout keeps for itself", os.path.join(self.project, "other"))

    def test_one_name_in_two_splits_is_refused_in_both_with_both_paths(self):
        build_project(self.root, "bugs", {"lock-key": LOCK}, **{"preflight.md": DOCUMENTS["preflight.md"].replace(
            "release-1", "bugs")})
        for path in (self.split, self.feature("lock-key")):
            code, out = run("check", path)
            self.assertEqual(code, 1, out)
            self.assertIn("feature lock-key: duplicate feature name", out)
            self.assertIn(os.path.join(self.project, "bugs", "lock-key"), out)

    def test_the_project_branch_is_the_splits_own(self):
        preflight = DOCUMENTS["preflight.md"].replace("project/release-1", "project/demo")
        self.fresh(**{"preflight.md": preflight})
        self.refused("Project branch 'project/demo' is not project/release-1")

    def test_a_split_with_no_feature_passes_and_one_with_a_goal_uncovered_does_not(self):
        self.fresh(features={})
        code, out = run("check", self.split)
        self.assertEqual((code, "0 feature(s)" in out), (0, True), out)
        self.fresh(features={"project-skeleton": SKELETON})
        self.refused("brief.md: goal G2 is named by no feature")

    def test_with_no_test_command_one_feature_must_be_a_skeleton_with_nothing_before_it(self):
        preflight = edit(DOCUMENTS["preflight.md"], "Unit tests: `python -m unittest`", "Unit tests: none")
        self.fresh(**{"preflight.md": preflight})
        self.assertEqual(run("check", self.split)[0], 0)
        self.fresh(features={"project-skeleton": edit(SKELETON, "Kind: skeleton", "Kind: feature"),
                             "lock-key": LOCK}, **{"preflight.md": preflight})
        self.refused("the repo has no working test command, so one feature must be a 'skeleton'")

    def test_a_rule_test_names_a_feature_as_its_source(self):
        self.fresh(**{"rules.md": DOCUMENTS["rules.md"].replace("| lock-key |", "| W002 |")})
        self.refused("rules.md: P1 names test but its 'From item' (W002) is not an item")

    def test_a_split_document_missing_or_a_section_missing(self):
        self.fresh(**{"human-checks.md": None})
        self.refused("human-checks.md: the file is missing")
        self.fresh(**{"decisions.md": edit(DECISIONS, "## Stack", "## Other")})
        self.refused("decisions.md: section '## Stack' is missing")

    def test_a_single_split_has_no_documents_to_check(self):
        write(self.root, "demo/solo/split.md", "kind: single\n")
        self.refused("a single split holds no project documents and takes no approval",
                     os.path.join(self.project, "solo"))

    def test_an_empty_spec_is_refused_and_a_written_one_is_not(self):
        write(self.split, "lock-key/spec.md", "\n")
        code, out = run("check", self.feature("lock-key"))
        self.assertEqual(code, 1, out)
        self.assertIn("feature lock-key: spec.md is empty", out)
        write(self.split, "lock-key/spec.md", "# Spec\nIt locks.\n")
        self.assertEqual(run("check", self.feature("lock-key"))[0], 0)

    def test_screens_are_read_against_the_splits_design(self):
        write(self.split, "lock-key/feature.md", edit(LOCK, "- Size:", "- Screens: S1\n- Size:"))
        code, out = run("check", self.feature("lock-key"))
        self.assertEqual(code, 1, out)
        self.assertIn("feature lock-key names Screens 'S1' but the folder has no design.md", out)

    def test_the_templates_hold_what_the_check_requires(self):
        base = os.path.join(os.path.dirname(SCRIPTS), "skills", "rules", "templates")
        with open(os.path.join(base, "feature.md"), encoding="utf-8") as handle:
            template = handle.read()
        with open(os.path.join(base, "split.md"), encoding="utf-8") as handle:
            self.assertEqual(loop_paths.SPLIT_KIND.search(handle.read()).group(1), "project")
        write(self.split, "fresh-one/feature.md", template)
        code, out = run("check", self.feature("fresh-one"))
        self.assertEqual(code, 1, out)  # its placeholders are for the person; only the size has no number yet
        self.assertEqual([line for line in out.splitlines() if line.startswith("- ")],
                         ["- feature fresh-one 'Size' has no number of tasks ('about 4 tasks')"])

    def test_the_shipped_feature_template_is_the_one_add_writes(self):
        import loop_features
        base = os.path.join(os.path.dirname(SCRIPTS), "skills", "rules", "templates", "feature.md")
        with open(base, encoding="utf-8") as handle:
            self.assertEqual(handle.read().replace("[feature-name]", "x"), loop_features.TEMPLATE.format(name="x"))

    def test_a_draft_feature_is_reported_by_the_split_check_but_does_not_stop_approving_the_documents(self):
        write(self.split, "half-done/feature.md", "# Feature: half-done\n- After: none\n")
        self.refused("feature half-done lacks the field 'Goal'")
        self.approved("project-skeleton", "lock-key")


class Approve(Layout2):
    """approve and verify-approval: two levels, hashed by content, nothing approved unseen."""

    def verify(self, path):
        """Run verify-approval on a path and return (exit code, output)."""
        return run("verify-approval", path)

    def test_the_split_alone_approves_its_documents_and_no_feature(self):
        self.approved()
        approval = record(self.split)
        self.assertEqual(sorted(approval["files"]), ["brief.md", "checks/model-gate.md", "decisions.md",
                                                     "human-checks.md", "preflight.md", "rules.md", "split.md"])
        self.assertEqual(approval["approved_by"], "Pat")
        for name in FEATURES:
            self.assertFalse(os.path.exists(os.path.join(self.feature(name), "approval.json")))
        self.assertEqual(self.verify(self.split)[0], 0)
        self.assertEqual(self.verify(self.feature("lock-key"))[0], 1)

    def test_its_settings_go_to_the_split_and_not_to_the_project(self):
        self.approved()
        with open(os.path.join(self.split, "engineering-loop.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("- Project branch: project/release-1", text)
        self.assertFalse(os.path.exists(os.path.join(self.project, "engineering-loop.md")))
        self.assertEqual(self.verify(self.split)[0], 0)  # the settings file is not part of what is approved

    def test_features_named_in_the_command_are_approved_and_no_other(self):
        write(self.split, "extra-one/feature.md", LOCK.replace("lock-key", "extra-one").replace("G2", "G1"))
        self.approved("project-skeleton", "lock-key")
        approval = record(self.feature("lock-key"))
        self.assertEqual(sorted(approval["files"]), ["feature.md"])
        self.assertEqual(approval["feature"], "lock-key")
        self.assertEqual(approval["split_content"], loop_paths.approved_content(os.path.join(self.split, "approval.json")))
        self.assertFalse(os.path.exists(os.path.join(self.feature("extra-one"), "approval.json")))
        self.assertEqual(self.verify(self.feature("lock-key"))[0], 0)
        self.assertEqual(self.verify(self.feature("project-skeleton"))[0], 0)
        self.assertEqual(self.verify(self.feature("extra-one"))[0], 1)

    def test_a_named_feature_that_does_not_exist_refuses_everything(self):
        code, out = self.approve("--features", "lock-key,no-such-one")
        self.assertEqual(code, 1, out)
        self.assertIn("--features names no-such-one, which is not a feature of release-1; nothing was approved", out)
        self.assertEqual([name for name in os.listdir(self.split) if name in ("approval.json", "engineering-loop.md")],
                         [])
        self.assertFalse(os.path.exists(os.path.join(self.feature("lock-key"), "approval.json")))

    def test_a_named_feature_that_fails_its_check_refuses_everything(self):
        write(self.split, "lock-key/feature.md", edit(LOCK, "- Not doing: the screen.\n", ""))
        code, out = self.approve("--features", "project-skeleton,lock-key")
        self.assertEqual(code, 1, out)
        self.assertIn("feature lock-key lacks the field 'Not doing'", out)
        self.assertFalse(os.path.exists(os.path.join(self.split, "approval.json")))
        self.assertFalse(os.path.exists(os.path.join(self.feature("project-skeleton"), "approval.json")))

    def test_a_malformed_feature_list_is_refused(self):
        for value in ("", "a,,b", " "):
            code, out = self.approve("--features", value)
            self.assertEqual(code, 1, (value, out))
            self.assertIn("an empty name is not one", out)
        self.assertFalse(os.path.exists(os.path.join(self.split, "approval.json")))

    def test_a_layout_1_folder_takes_no_feature_list(self):
        write(self.root, "old/project/brief.md", BRIEF)
        code, out = run("approve", os.path.join(self.root, "old", "project"), "--by", "Pat", "--features", "a")
        self.assertEqual(code, 1, out)
        self.assertIn("--features goes with a split", out)

    def test_a_person_names_the_features_and_the_agents_shell_without_a_grant_approves_nothing(self):
        env = {"CLAUDECODE": "1", "ENGINEERING_LOOP_HOME": os.path.join(self.root, "home")}
        code, out, err = run_script("check_backlog.py", "approve", self.split, "--by", "Pat", "--features",
                                    "lock-key", env=env)
        self.assertEqual(code, 1, out + err)
        self.assertIn("REFUSED", out)
        self.assertFalse(os.path.exists(os.path.join(self.split, "approval.json")))
        self.assertFalse(os.path.exists(os.path.join(self.feature("lock-key"), "approval.json")))

    def test_re_approving_the_unchanged_split_changes_no_hash_and_voids_no_feature(self):
        self.only("lock-key")
        first = loop_paths.approved_content(os.path.join(self.split, "approval.json"))
        code, out = run("approve", self.split, "--by", "Somebody Else")
        self.assertEqual(code, 0, out)
        self.assertEqual(record(self.split)["approved_by"], "Somebody Else")
        self.assertEqual(loop_paths.approved_content(os.path.join(self.split, "approval.json")), first)
        self.assertEqual(self.verify(self.feature("lock-key"))[0], 0)

    def test_adding_or_editing_or_approving_a_feature_changes_nothing_else(self):
        self.only("lock-key")
        with open(os.path.join(self.split, "approval.json"), "rb") as handle:
            before = handle.read()
        write(self.split, "added-later/feature.md", LOCK.replace("lock-key", "added-later"))
        write(self.split, "project-skeleton/feature.md", SKELETON + "\n")  # a feature nobody approved changes
        self.assertEqual(self.verify(self.split)[0], 0)
        self.assertEqual(self.verify(self.feature("lock-key"))[0], 0)
        code, out = run("approve", self.feature("project-skeleton"), "--by", "Pat")
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.split, "approval.json"), "rb") as handle:
            self.assertEqual(handle.read(), before)
        self.assertEqual(self.verify(self.feature("lock-key"))[0], 0)
        self.assertEqual(self.verify(self.feature("project-skeleton"))[0], 0)

    def test_a_feature_approved_later_takes_the_splits_current_content(self):
        self.only("lock-key")
        code, out = run("approve", self.feature("project-skeleton"), "--by", "Pat")
        self.assertEqual(code, 0, out)
        self.assertEqual(record(self.feature("project-skeleton"))["split_content"],
                         record(self.feature("lock-key"))["split_content"])

    def test_a_change_to_a_split_document_voids_every_feature_and_names_the_split(self):
        self.approved("project-skeleton", "lock-key")
        write(self.split, "rules.md", DOCUMENTS["rules.md"] + "\nA new line.\n")
        code, out = self.verify(self.split)
        self.assertEqual((code, "rules.md was changed after approval" in out), (1, True), out)
        code, out = run("approve", self.split, "--by", "Pat")  # re-approving the split names no feature
        self.assertEqual(code, 0, out)
        for name in FEATURES:
            code, out = self.verify(self.feature(name))
            self.assertEqual(code, 1, out)
            self.assertIn("documents are not the ones this feature was approved with", out)
        self.only("lock-key")
        self.assertEqual(self.verify(self.feature("lock-key"))[0], 0)
        self.assertEqual(self.verify(self.feature("project-skeleton"))[0], 1)

    def test_a_file_added_to_the_split_after_approval_is_found(self):
        self.approved()
        write(self.split, "design/notes.md", "x\n")
        code, out = self.verify(self.split)
        self.assertEqual((code, "design/notes.md was added after approval" in out), (1, True), out)

    def test_the_run_files_of_a_split_are_not_hashed(self):
        self.approved()
        for name in ("status.json", "status.md", "tests-lock.json", "project-verify.md", "engineering-loop.md"):
            write(self.split, name, "{}\n")
        self.assertEqual(self.verify(self.split)[0], 0)

    def test_a_feature_needs_the_split_approved_and_unchanged_first(self):
        code, out = run("approve", self.feature("lock-key"), "--by", "Pat")
        self.assertEqual(code, 1, out)
        self.assertIn("approve the split first", out)
        self.assertFalse(os.path.exists(os.path.join(self.feature("lock-key"), "approval.json")))
        self.approved()
        write(self.split, "decisions.md", DECISIONS + "\nMore.\n")
        code, out = run("approve", self.feature("lock-key"), "--by", "Pat")
        self.assertEqual(code, 1, out)
        self.assertIn("decisions.md was changed after approval", out)

    def test_a_feature_changed_after_approval_is_found(self):
        self.only("lock-key")
        write(self.split, "lock-key/feature.md", LOCK.replace("about 4 tasks", "about 5 tasks"))
        code, out = self.verify(self.feature("lock-key"))
        self.assertEqual((code, "feature.md was changed after approval" in out), (1, True), out)

    def test_a_spec_added_after_approval_is_refused_and_an_approved_one_is_held(self):
        self.only("lock-key")
        write(self.split, "lock-key/spec.md", "# Spec\nIt locks.\n")  # the approval held none
        code, out = self.verify(self.feature("lock-key"))
        self.assertEqual((code, "spec.md was added after approval" in out), (1, True), out)
        code, out = run("approve", self.feature("lock-key"), "--by", "Pat")  # approved with the spec this time
        self.assertEqual((code, sorted(record(self.feature("lock-key"))["files"])), (0, ["feature.md", "spec.md"]), out)
        write(self.split, "lock-key/spec.md", "# Spec\nIt locks, differently.\n")
        code, out = self.verify(self.feature("lock-key"))
        self.assertEqual((code, "spec.md was changed after approval" in out), (1, True), out)
        os.remove(os.path.join(self.feature("lock-key"), "spec.md"))
        code, out = self.verify(self.feature("lock-key"))
        self.assertEqual((code, "spec.md was approved and is now missing" in out), (1, True), out)

    def test_the_references_of_a_feature_are_approved_with_it_and_nothing_else_is(self):
        write(self.split, "lock-key/ref/screen.txt", "a\n")
        self.only("lock-key")
        self.assertEqual(sorted(record(self.feature("lock-key"))["files"]), ["feature.md", "ref/screen.txt"])
        for name in ("plan.md", "verify.md", "item.json", "claim", "result.json", ".run/run-log.jsonl"):
            write(self.split, f"lock-key/{name}", "{}\n")
        self.assertEqual(self.verify(self.feature("lock-key"))[0], 0)
        write(self.split, "lock-key/ref/other.txt", "b\n")
        code, out = self.verify(self.feature("lock-key"))
        self.assertEqual((code, "ref/other.txt was added after approval" in out), (1, True), out)

    @SYMLINKS
    def test_a_link_in_a_features_references_or_in_the_split_is_refused(self):
        os.symlink(os.path.join(self.split, "brief.md"), os.path.join(self.split, "lock-key", "ref"))
        code, out = self.approve("--features", "project-skeleton,lock-key")
        self.assertEqual(code, 1, out)
        self.assertIn("lock-key/ref: symbolic links are not allowed", out)
        self.assertFalse(os.path.exists(os.path.join(self.split, "approval.json")))
        os.remove(os.path.join(self.split, "lock-key", "ref"))
        os.symlink(os.path.join(self.split, "brief.md"), os.path.join(self.split, "notes.md"))
        code, out = self.approve()
        self.assertEqual((code, "notes.md: symbolic links are not allowed" in out), (1, True), out)

    def test_an_approval_of_a_single_split_is_refused(self):
        write(self.root, "demo/solo/split.md", "kind: single\n")
        code, out = self.approve(path=os.path.join(self.project, "solo"))
        self.assertEqual(code, 1, out)
        self.assertIn("takes no approval", out)

    def test_a_feature_record_that_is_not_one_cannot_be_checked(self):
        self.only("lock-key")
        write(self.split, "lock-key/approval.json", '{"files": {}}')
        code, out = self.verify(self.feature("lock-key"))
        self.assertEqual(code, 2, out)
        self.assertIn("is not a feature approval record", out)

    def test_the_content_hash_ignores_who_and_when(self):
        self.approved()
        path = os.path.join(self.split, "approval.json")
        first = loop_paths.approved_content(path)
        approval = record(self.split)
        approval.update(approved_by="x", approved_at="2000-01-01T00:00:00+00:00", phase="other")
        write(self.split, "approval.json", json.dumps(approval))
        self.assertEqual(loop_paths.approved_content(path), first)
        self.assertEqual(check_backlog.approval_findings(self.split), [])


class Review(Layout2):
    """What the orchestrator's review of the first version found: each case fails on that version."""

    def test_every_approve_path_refuses_the_input_check_refuses(self):
        write(self.split, "lock-key/spec.md", "  \n")
        code, out = run("check", self.feature("lock-key"))
        self.assertEqual((code, "spec.md is empty" in out), (1, True), out)
        for args in (("--features", "project-skeleton,lock-key"), ()):
            code, out = self.approve(*args)
            if args:
                self.assertEqual((code, "spec.md is empty" in out), (1, True), out)
                self.assertFalse(os.path.exists(os.path.join(self.split, "approval.json")))
            else:
                self.assertEqual(code, 0, out)
        code, out = run("approve", self.feature("lock-key"), "--by", "Pat")
        self.assertEqual((code, "spec.md is empty" in out), (1, True), out)

    def test_a_copied_feature_folder_is_not_approved(self):
        self.only("lock-key")
        shutil.copytree(self.feature("lock-key"), self.feature("lock-copy"))
        code, out = run("verify-approval", self.feature("lock-copy"))
        self.assertEqual((code, "a copied folder is not approved" in out), (1, True), out)

    def test_a_goal_no_feature_names_stops_the_check_and_every_approve(self):
        self.approved()  # the documents alone: no feature yet is asked for nothing
        write(self.split, "lock-key/feature.md", LOCK.replace("Goals: G2", "Goals: G1"))
        code, out = run("check", self.split)
        self.assertEqual((code, "goal G2 is named by no feature" in out), (1, True), out)
        for args in ((self.split,), (self.split, "--features", "project-skeleton"),
                     (self.feature("project-skeleton"),), (self.feature("lock-key"),)):
            code, out = run("approve", *args[:1], "--by", "Pat", *args[1:])
            self.assertEqual((code, "goal G2 is named by no feature" in out), (1, True), (args, out))
        self.assertFalse(os.path.exists(os.path.join(self.feature("project-skeleton"), "approval.json")))
        self.assertEqual(run("verify-approval", self.feature("project-skeleton"))[0], 1)

    def test_a_goal_covered_only_by_a_draft_is_refused_when_features_are_being_approved(self):
        write(self.split, "extra-one/feature.md", LOCK.replace("lock-key", "extra-one"))  # a draft that names G2
        write(self.split, "lock-key/feature.md", LOCK.replace("Goals: G2", "Goals: G1"))
        code, out = self.approve("--features", "project-skeleton")
        self.assertEqual((code, "goal G2 is named by no feature" in out), (1, True), out)
        code, out = self.approve("--features", "project-skeleton,extra-one")
        self.assertEqual(code, 0, out)
        code, out = self.approve()
        self.assertEqual(code, 0, out)

    def test_an_approved_feature_counts_toward_coverage_of_a_later_approval(self):
        self.only("project-skeleton")
        code, out = self.approve("--features", "lock-key")
        self.assertEqual(code, 0, out)

    def test_a_failure_writing_a_feature_leaves_no_split_approval_over_unwritten_features(self):
        real, calls = check_backlog.write_record, []

        def failing(target, data):
            calls.append(target)
            if len(calls) == 3:  # the staged split record, then two features: the second feature fails
                raise OSError("disk full")
            return real(target, data)
        with unittest.mock.patch.object(check_backlog, "write_record", failing), \
                self.assertRaises(OSError):
            check_backlog.approve_split(self.split, "Pat", ["project-skeleton", "lock-key"])
        self.assertEqual(len(calls), 3)
        self.assertFalse(os.path.exists(os.path.join(self.split, "approval.json")))
        self.assertEqual([name for name in os.listdir(self.split) if name.startswith(".approval")], [])
        self.assertEqual(run("verify-approval", self.feature("project-skeleton"))[0], 1)

    def test_a_failed_re_approval_leaves_the_earlier_split_approval_as_it_was(self):
        self.approved()
        with open(os.path.join(self.split, "approval.json"), "rb") as handle:
            before = handle.read()
        with unittest.mock.patch.object(check_backlog, "write_record", side_effect=OSError("disk full")), \
                self.assertRaises(OSError):
            check_backlog.approve_split(self.split, "Other", ["project-skeleton", "lock-key"])
        with open(os.path.join(self.split, "approval.json"), "rb") as handle:
            self.assertEqual(handle.read(), before)


if __name__ == "__main__":
    unittest.main()
