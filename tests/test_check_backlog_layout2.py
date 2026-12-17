"""Tests for check_backlog.py in layout 2: a split's documents and its features, approved apart, hashed by content."""
import json
import os
import shutil
import sys
import tempfile
import unittest
import unittest.mock

from helpers import SCRIPTS, SYMLINKS, run_script, write
from test_check_backlog import BRIEF, DECISIONS, HUMAN, PACK, PERSON, PREFLIGHT, RULES

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import loop_paths  # noqa: E402
from helpers import person_only  # noqa: E402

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
        self.assertEqual((code, out.startswith("check_backlog: pass (2 feature(s)")), (0, True), out)
        for name in FEATURES:
            code, out = run("check", self.feature(name))
            self.assertEqual((code, f"feature {name}" in out), (0, True), out)

    def test_the_layout_1_folder_check_is_not_taken_for_a_split(self):
        write(self.root, "old/project/brief.md", BRIEF)
        code, out = run("check", os.path.join(self.root, "old", "project"))
        self.assertEqual(code, 1, out)
        self.assertIn("backlog.md: the file is missing", out)

    def test_a_split_document_missing(self):
        self.fresh(**{"human-checks.md": None})
        self.refused("human-checks.md: the file is missing")

    def test_a_single_split_has_no_documents_to_check(self):
        write(self.root, "demo/solo/split.md", "kind: single\n")
        self.refused("a single split holds no project documents and takes no approval",
                     os.path.join(self.project, "solo"))

    def test_the_shipped_feature_template_is_the_one_add_writes(self):
        import loop_features
        base = os.path.join(os.path.dirname(SCRIPTS), "skills", "rules", "templates", "feature.md")
        with open(base, encoding="utf-8") as handle:
            self.assertEqual(handle.read().replace("[feature-name]", "x"), loop_features.TEMPLATE.format(name="x"))


class Approve(Layout2):
    """approve and verify-approval: two levels, hashed by content, nothing approved unseen."""

    def verify(self, path):
        """Run verify-approval on a path and return (exit code, output)."""
        return run("verify-approval", path)

    @person_only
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

    @person_only
    def test_its_settings_go_to_the_split_and_not_to_the_project(self):
        self.approved()
        with open(os.path.join(self.split, "engineering-loop.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("- Project branch: project/release-1", text)
        self.assertFalse(os.path.exists(os.path.join(self.project, "engineering-loop.md")))
        self.assertEqual(self.verify(self.split)[0], 0)  # the settings file is not part of what is approved

    @person_only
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

    @person_only
    def test_a_named_feature_that_does_not_exist_refuses_everything(self):
        code, out = self.approve("--features", "lock-key,no-such-one")
        self.assertEqual(code, 1, out)
        self.assertIn("--features names no-such-one, which is not a feature of release-1; nothing was approved", out)
        self.assertEqual([name for name in os.listdir(self.split) if name in ("approval.json", "engineering-loop.md")],
                         [])
        self.assertFalse(os.path.exists(os.path.join(self.feature("lock-key"), "approval.json")))

    @person_only
    def test_a_named_feature_that_fails_its_check_refuses_everything(self):
        with open(os.path.join(self.split, "preflight.md"), encoding="utf-8") as handle:
            write(self.split, "preflight.md", handle.read() + "Guard scan: enforce\n")
        code, out = self.approve("--features", "project-skeleton,lock-key")
        self.assertEqual(code, 1, out)
        self.assertIn("looks like a Guard scan line", out)
        self.assertFalse(os.path.exists(os.path.join(self.split, "approval.json")))
        self.assertFalse(os.path.exists(os.path.join(self.feature("project-skeleton"), "approval.json")))

    def test_a_malformed_feature_list_is_refused(self):
        for value in ("", "a,,b", " "):
            code, out = self.approve("--features", value)
            self.assertEqual(code, 1, (value, out))
            self.assertIn("an empty name is not one", out)
        self.assertFalse(os.path.exists(os.path.join(self.split, "approval.json")))

    @person_only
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

    @person_only
    def test_re_approving_the_unchanged_split_changes_no_hash_and_voids_no_feature(self):
        self.only("lock-key")
        first = loop_paths.approved_content(os.path.join(self.split, "approval.json"))
        code, out = run("approve", self.split, "--by", "Somebody Else")
        self.assertEqual(code, 0, out)
        self.assertEqual(record(self.split)["approved_by"], "Somebody Else")
        self.assertEqual(loop_paths.approved_content(os.path.join(self.split, "approval.json")), first)
        self.assertEqual(self.verify(self.feature("lock-key"))[0], 0)

    @person_only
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

    @person_only
    def test_a_feature_approved_later_takes_the_splits_current_content(self):
        self.only("lock-key")
        code, out = run("approve", self.feature("project-skeleton"), "--by", "Pat")
        self.assertEqual(code, 0, out)
        self.assertEqual(record(self.feature("project-skeleton"))["split_content"],
                         record(self.feature("lock-key"))["split_content"])

    @person_only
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

    @person_only
    def test_a_file_added_to_the_split_after_approval_is_found(self):
        self.approved()
        write(self.split, "design/notes.md", "x\n")
        code, out = self.verify(self.split)
        self.assertEqual((code, "design/notes.md was added after approval" in out), (1, True), out)

    @person_only
    def test_the_run_files_of_a_split_are_not_hashed(self):
        self.approved()
        for name in ("status.json", "status.md", "tests-lock.json", "project-verify.md", "engineering-loop.md"):
            write(self.split, name, "{}\n")
        self.assertEqual(self.verify(self.split)[0], 0)

    @person_only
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

    @person_only
    def test_a_feature_changed_after_approval_is_found(self):
        self.only("lock-key")
        write(self.split, "lock-key/feature.md", LOCK.replace("about 4 tasks", "about 5 tasks"))
        code, out = self.verify(self.feature("lock-key"))
        self.assertEqual((code, "feature.md was changed after approval" in out), (1, True), out)

    @person_only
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

    @person_only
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

    @person_only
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

    @person_only
    def test_an_approval_of_a_single_split_is_refused(self):
        write(self.root, "demo/solo/split.md", "kind: single\n")
        code, out = self.approve(path=os.path.join(self.project, "solo"))
        self.assertEqual(code, 1, out)
        self.assertIn("takes no approval", out)

    @person_only
    def test_a_feature_record_that_is_not_one_cannot_be_checked(self):
        self.only("lock-key")
        write(self.split, "lock-key/approval.json", '{"files": {}}')
        code, out = self.verify(self.feature("lock-key"))
        self.assertEqual(code, 2, out)
        self.assertIn("is not a feature approval record", out)

    @person_only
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

    @person_only
    def test_every_approve_path_refuses_what_the_limits_and_the_commands_forbid(self):
        for fault in ("project 400 sessions", "project -5 sessions", "project 0 sessions"):
            self.fresh(**{"preflight.md": PREFLIGHT.replace("project/demo", "project/release-1").replace(
                "project 400 sessions", fault)})
            for args in ((), ("--features", "project-skeleton,lock-key")):
                code, out = self.approve(*args)
                if fault == "project 400 sessions":
                    self.assertEqual(code, 0, out)
                    break
                self.assertEqual((code, "Budget has no positive" in out), (1, True), (fault, out))
                self.assertFalse(os.path.exists(os.path.join(self.split, "approval.json")))
        for which, args in (("split", ()), ("split", ("--features", "project-skeleton,lock-key")), ("lock-key", ())):
            self.fresh(**{"preflight.md": PREFLIGHT.replace("project/demo", "project/release-1")
                          + "- Item merges: always\n"})
            if which != "split":
                self.assertEqual(self.approve(path=self.split)[0], 0)
            code, out = self.approve(*args, path=self.split if which == "split" else self.feature(which))
            self.assertEqual((code, "Item merges" in out), (0, False), (which, args, out))
        self.fresh(**{"preflight.md": PREFLIGHT.replace("project/demo", "project/release-1") + (
            "- Commands allowed without a prompt: `git`\n")})
        code, out = self.approve()
        self.assertEqual((code, "too broad" in out), (1, True), out)
        self.fresh(**{"preflight.md": PREFLIGHT.replace("project/demo", "project/release-1")})
        self.assertEqual(self.approve(path=self.split)[0], 0)
        write(self.split, "preflight.md", PREFLIGHT.replace("project/demo", "project/release-1").replace(
            "project 400 sessions", "project 0 sessions"))
        code, out = self.approve(path=self.feature("lock-key"))
        self.assertEqual((code, "Budget has no positive" in out), (1, True), out)

    @person_only
    def test_a_malformed_feature_name_stops_every_approve(self):
        write(self.split, "Bad_Name/feature.md", LOCK)
        for args in ((), ("--features", "project-skeleton")):
            code, out = self.approve(*args)
            self.assertEqual((code, "Bad_Name: the name is not one the layout accepts" in out), (1, True), out)

    @person_only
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

    @person_only
    def test_an_empty_document_or_feature_file_is_never_approved(self):
        for name in ("brief.md", "rules.md", "decisions.md", "human-checks.md"):
            write(self.split, name, "\n")
            code, out = self.approve()
            self.assertEqual((code, f"{name}: the file is empty" in out), (1, True), (name, out))
            self.assertFalse(os.path.exists(os.path.join(self.split, "approval.json")))
            self.fresh()
        write(self.split, "lock-key/feature.md", "  \n")
        code, out = self.approve("--features", "project-skeleton,lock-key")
        self.assertEqual((code, "lock-key: feature.md is empty" in out), (1, True), out)
        self.assertEqual(run("approve", self.feature("lock-key"), "--by", "Pat")[0], 1)

    @person_only
    def test_a_brief_with_no_goal_rows_is_never_approved(self):
        brief = DOCUMENTS["brief.md"]
        rows = [line for line in brief.splitlines(True) if line.startswith(("| G1 |", "| G2 |"))]
        self.assertEqual(len(rows), 2)
        self.fresh(**{"brief.md": "".join(line for line in brief.splitlines(True) if line not in rows)})
        for args in ((), ("--features", "project-skeleton,lock-key")):
            code, out = self.approve(*args)
            self.assertEqual((code, "brief.md: no goal rows" in out), (1, True), (args, out))
            self.assertFalse(os.path.exists(os.path.join(self.split, "approval.json")))

    @person_only
    def test_no_time_limit_or_budget_line_is_approved(self):
        for label in ("Budget", "Time limit per item"):
            kept = [line for line in PREFLIGHT.replace("project/demo", "project/release-1").splitlines(True)
                    if f"- {label}:" not in line]
            self.fresh(**{"preflight.md": "".join(kept)})
            code, out = self.approve()
            self.assertEqual((code, f"the line '{label}:' is missing" in out), (1, True), (label, out))

    @person_only
    def test_a_copied_feature_folder_is_not_approved(self):
        self.only("lock-key")
        shutil.copytree(self.feature("lock-key"), self.feature("lock-copy"))
        code, out = run("verify-approval", self.feature("lock-copy"))
        self.assertEqual((code, "a copied folder is not approved" in out), (1, True), out)

    @person_only
    def test_a_goal_no_feature_names_stops_every_approve(self):
        self.approved()  # the documents alone: no feature yet is asked for nothing
        write(self.split, "lock-key/feature.md", LOCK.replace("Goals: G2", "Goals: G1"))
        for args in ((self.split,), (self.split, "--features", "project-skeleton"),
                     (self.feature("project-skeleton"),), (self.feature("lock-key"),)):
            code, out = run("approve", *args[:1], "--by", "Pat", *args[1:])
            self.assertEqual((code, "goal G2 is named by no feature" in out), (1, True), (args, out))
        self.assertFalse(os.path.exists(os.path.join(self.feature("project-skeleton"), "approval.json")))
        self.assertEqual(run("verify-approval", self.feature("project-skeleton"))[0], 1)

    @person_only
    def test_a_goal_covered_only_by_a_draft_is_refused_when_features_are_being_approved(self):
        write(self.split, "extra-one/feature.md", LOCK.replace("lock-key", "extra-one"))  # a draft that names G2
        write(self.split, "lock-key/feature.md", LOCK.replace("Goals: G2", "Goals: G1"))
        code, out = self.approve("--features", "project-skeleton")
        self.assertEqual((code, "goal G2 is named by no feature" in out), (1, True), out)
        code, out = self.approve("--features", "project-skeleton,extra-one")
        self.assertEqual(code, 0, out)
        code, out = self.approve()
        self.assertEqual(code, 0, out)

    @person_only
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

    @person_only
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
