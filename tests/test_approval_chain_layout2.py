"""Tests for the approval chain on a layout-2 split: merged features are judged against every approval of the run."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, write
from test_project_verify_layout2 import BRIEF, FEATURE, SplitRecord

sys.path.insert(0, SCRIPTS)
import approval_chain  # noqa: E402
import check_backlog  # noqa: E402
import loop_paths  # noqa: E402
import project_run  # noqa: E402
import project_trust  # noqa: E402
import project_verify  # noqa: E402

GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden_project_verify_unamended.md")
BRIEF2 = BRIEF + "| G2 | It imports | M1 |\n"
GAMMA = "# Feature: gamma\n- After: none\n- Kind: feature\n- Goals: G2\n- Goal: gamma works.\n"


def content_of(folder):
    """Return the approved content of a split folder."""
    return loop_paths.approved_content(os.path.join(folder, "approval.json"))


class Amended(SplitRecord):
    """Alpha and beta merged under approval 1; the brief then gains a goal, is approved again, gamma merges under 2."""

    def setUp(self):
        """Approve the split again with a second goal, add and merge gamma, and write a two-entry chain."""
        super().setUp()
        self.first = content_of(self.folder)
        write(self.folder, "brief.md", BRIEF2)
        files = {key: check_backlog.sha256(os.path.join(self.folder, key)) for key in ("brief.md", "preflight.md",
                                                                                      "split.md")}
        write(self.folder, "approval.json", json.dumps({"approved_by": "person:bob", "approved_at": "later",
                                                        "files": files}))
        self.second = content_of(self.folder)
        path = write(self.folder, "gamma/feature.md", GAMMA)
        self.approve(self.folder, "gamma", self.second, {"feature.md": check_backlog.sha256(path)})
        self.item("alpha", self.first)
        self.item("beta", self.first)
        self.item("gamma", self.second)
        write(self.repo, "src/gamma.py", "z = 1\n")
        self.gamma = self.commit("gamma")
        self.git("push", "-q", "origin", self.branch)
        self.amend()

    def item(self, name, split_content):
        """Write the item.json the driver commits for a feature."""
        write(self.folder, f"{name}/item.json", json.dumps({"feature": name, "base": self.branch, "feature_content": "f",
                                                            "split_content": split_content}))

    def amend(self, approvals=None):
        """Write the status of the amended run, with the chain given or the two approvals."""
        chain = approvals or [{"n": 1, "hash": self.first, "by": "person:alice", "at": "then", "amendment": None},
                              {"n": 2, "hash": self.second, "by": "person:bob", "at": "later",
                               "amendment": "A1: a second goal"}]
        gamma = {**project_run.new_item(), "state": "merged", "commit": self.gamma, "spec": "gamma"}
        self.set_status(gamma=gamma)
        status = project_verify.read_status(self.folder)
        status.update(approval=self.second, approvals=chain, delivered_tip=self.gamma)
        write(self.folder, "status.json", json.dumps(status))
        self.draft()


class TheMeasuredCase(Amended):
    """The case measured in the design record, 3.3: merged work under an earlier approval is not refused."""

    def test_an_amended_run_with_alpha_merged_under_the_first_approval_stands(self):
        code, out = self.check()
        self.assertEqual((code, out.strip()), (0, "project verify: pass"))

    def test_the_record_lists_every_approval_in_order(self):
        text = self.record()
        line = next(one for one in text.splitlines() if one.startswith("- Approvals in order:"))
        self.assertIn(f"1 {self.first[:12]} by person:alice at then; 2 {self.second[:12]} by person:bob at later "
                      "(amendment A1: a second goal)", line)
        rows = {cells[0]: cells[3] for cells in project_verify.rows_of(text, "Every item")}
        self.assertEqual((rows["alpha"], rows["gamma"]), ("merged under approval 1", "merged under approval 2"))

    def test_a_record_that_drops_an_approval_is_refused(self):
        text = self.record()
        write(self.folder, project_verify.RECORD, re.sub(r"^- Approvals in order:.*\n", "", text, flags=re.M))
        self.save()
        self.refused("Approvals in order")

    def test_a_record_that_lists_one_approval_too_few_is_refused(self):
        text = self.record()
        write(self.folder, project_verify.RECORD, re.sub(r"; 2 [^\n]*", "", text))
        self.save()
        self.refused("Approvals in order")


class Negative(Amended):
    """What still refuses with a chain."""

    def test_a_feature_merged_under_a_hash_outside_the_chain_is_refused(self):
        path = os.path.join(self.folder, "alpha", "approval.json")
        with open(path, encoding="utf-8") as handle:
            record = json.load(handle)
        write(self.folder, "alpha/approval.json", json.dumps({**record, "split_content": "0" * 64}))
        self.save()
        self.refused("feature alpha: its approval no longer stands")

    def test_an_item_whose_reservation_names_a_hash_outside_the_chain_is_refused(self):
        self.item("alpha", "1" * 64)
        self.save()
        self.refused("its item.json was reserved under")

    def test_a_merged_feature_edited_after_merge_is_refused(self):
        write(self.folder, "alpha/feature.md", FEATURE.format(name="alpha") + "- Size: S\n")
        self.save()
        self.refused("feature alpha: its approval no longer stands: feature.md was changed after approval")

    def test_an_unmerged_feature_under_an_old_hash_is_refused(self):
        self.set_status(gamma={**project_run.new_item(), "state": "parked", "spec": "gamma"})
        status = project_verify.read_status(self.folder)
        status.update(approval=self.second, approvals=self.chain_of_two())
        write(self.folder, "status.json", json.dumps(status))
        path = os.path.join(self.folder, "gamma", "approval.json")
        with open(path, encoding="utf-8") as handle:
            record = json.load(handle)
        write(self.folder, "gamma/approval.json", json.dumps({**record, "split_content": self.first}))
        self.draft()
        self.refused("feature gamma: its approval no longer stands")

    def test_a_chain_whose_last_entry_is_not_the_pin_cannot_be_checked(self):
        status = project_verify.read_status(self.folder)
        status["approvals"] = self.chain_of_two()[::-1]
        write(self.folder, "status.json", json.dumps(status))
        self.save()
        code, out = self.check()
        self.assertEqual(code, 2, out)
        self.assertIn("approvals", out)

    def chain_of_two(self):
        """Return the two-entry chain of this scenario."""
        return [{"n": 1, "hash": self.first, "by": "a", "at": "b", "amendment": None},
                {"n": 2, "hash": self.second, "by": "a", "at": "b", "amendment": "A1: x"}]


class OnlyHeadRefuses(Amended):
    """What the base and an earlier head let through: a chain nobody approved, and a feature merged under a mix."""

    def test_a_hand_written_chain_naming_a_hash_nobody_approved_is_refused(self):
        fake = "ab" * 32
        path = os.path.join(self.folder, "alpha", "approval.json")
        with open(path, encoding="utf-8") as handle:
            record = json.load(handle)
        write(self.folder, "alpha/approval.json", json.dumps({**record, "split_content": fake}))
        self.item("alpha", fake)
        self.amend([{"n": 1, "hash": fake, "by": "x", "at": "y", "amendment": None},
                    {"n": 2, "hash": self.second, "by": "x", "at": "y", "amendment": "A1: x"}])
        self.refused(f"entry 1 ({fake[:12]}) is no approval the split's history holds")

    def test_an_item_reserved_under_one_approval_while_its_approval_names_another_is_refused(self):
        self.item("gamma", self.first)
        self.save()
        self.refused("feature gamma: its approval no longer stands: its item.json was reserved under approval 1 "
                     "but its approval is under approval 2")

    def test_a_name_that_runs_over_two_lines_is_one_line_in_the_record(self):
        status = project_verify.read_status(self.folder)
        status["approvals"][1]["by"] = "person:bob\n- Items: 9"
        write(self.folder, "status.json", json.dumps(status))
        self.draft()
        self.assertIn("by person:bob - Items: 9 at later", self.record())
        self.assertEqual(self.check()[0], 0)


class StampAndShallow(Amended):
    """A stamped record passes on an amended run; a shallow clone cannot be told, never a false refusal."""

    def test_the_stamp_prints_the_approvals_line_an_amended_run_requires(self):
        stamp = project_verify.stamp_lines(self.folder, self.repo)
        self.assertEqual(stamp.splitlines()[2], approval_chain.approvals_line(project_verify.read_status(self.folder)))
        lines = self.record().split("\n")
        write(self.folder, project_verify.RECORD, "\n".join(lines[:2] + stamp.split("\n") + lines[5:]))
        self.save()
        self.assertEqual(self.check()[0], 0)

    def test_a_shallow_clone_cannot_be_told_and_is_not_a_finding(self):
        clone = tempfile.TemporaryDirectory()
        self.addCleanup(clone.cleanup)
        target = os.path.join(clone.name, "specs")
        subprocess.run(["git", "clone", "-q", "--depth", "1", "file://" + self.specs, target], check=True,
                       capture_output=True)
        code, out = self.check(os.path.join(target, os.path.relpath(self.folder, self.specs)))
        self.assertEqual(code, 2, out)
        self.assertIn("shallow", out)
        self.assertNotIn("no approval the split's history holds", out)


class Readers(unittest.TestCase):
    """The chain readers refuse a chain nothing can vouch for, and the anchor holds the chain."""

    PIN = "c" * 64

    def status(self, approvals):
        """Return a status whose pin is the last hash."""
        return {"approval": self.PIN, "approvals": approvals, "items": {}}

    def test_a_number_that_is_a_bool_is_refused(self):
        with self.assertRaises(approval_chain.ChainError):
            approval_chain.chain(self.status([{"n": True, "hash": self.PIN}]))

    def test_the_same_approval_twice_is_refused(self):
        with self.assertRaises(approval_chain.ChainError):
            approval_chain.chain(self.status([{"n": 1, "hash": self.PIN}, {"n": 2, "hash": self.PIN}]))

    def test_a_hash_with_a_trailing_newline_is_refused(self):
        with self.assertRaises(approval_chain.ChainError):
            approval_chain.chain({"approval": self.PIN + "\n", "approvals": [{"n": 1, "hash": self.PIN + "\n"}]})

    def test_a_status_with_no_approvals_is_one_entry(self):
        self.assertEqual([one["n"] for one in approval_chain.chain({"approval": self.PIN})], [1])

    def test_the_anchor_holds_the_chain(self):
        status = {"approval": self.PIN, "items": {}}
        anchor = project_trust.anchor_of(status)
        self.assertIsNone(project_trust.anchor_problem(status, anchor))
        status["approvals"] = [{"n": 1, "hash": self.PIN}]
        self.assertIn("approvals", project_trust.anchor_problem(status, anchor))


class Unamended(SplitRecord):
    """A status with no approvals is a one-entry chain; its record is what it was."""

    def test_the_record_of_an_unamended_run_is_the_golden(self):
        text = self.record()
        text = re.sub(r"\b[0-9a-f]{64}\b", "<sha256>", re.sub(r"\b[0-9a-f]{40}\b", "<sha1>", text))
        with open(GOLDEN, encoding="utf-8", newline="") as handle:
            self.assertEqual(text, handle.read())

    def test_a_one_entry_chain_writes_the_same_record(self):
        before = self.record()
        status = project_verify.read_status(self.folder)
        status["approvals"] = [{"n": 1, "hash": status["approval"], "by": "person:alice", "at": "then",
                                "amendment": None}]
        write(self.folder, "status.json", json.dumps(status))
        self.draft()
        self.assertEqual(self.record(), before)
        self.assertEqual(self.check()[0], 0)

    def test_a_one_entry_chain_with_an_approvals_line_in_the_record_is_refused(self):
        write(self.folder, project_verify.RECORD, self.record().replace(
            "\n- Permissions:", "\n- Approvals in order: 1 aaaaaaaaaaaa by x at y\n- Permissions:", 1))
        self.save()
        self.refused("Approvals in order")


class Coverage(SplitRecord):
    """A goal only merged work covers does not stop the approval of the features still to run."""

    def setUp(self):
        """Merge alpha under the first approval, then change the brief and approve the split and gamma again."""
        super().setUp()
        self.first = content_of(self.folder)
        write(self.folder, "brief.md", BRIEF + "| G2 | It imports | M1 |\n")
        files = {key: check_backlog.sha256(os.path.join(self.folder, key)) for key in ("brief.md", "preflight.md",
                                                                                      "split.md")}
        write(self.folder, "approval.json", json.dumps({"approved_by": "person:bob", "approved_at": "later",
                                                        "files": files}))
        self.second = content_of(self.folder)
        write(self.folder, "alpha/feature.md", FEATURE.format(name="alpha").replace("Goals: G1", "Goals: G1, G2"))
        write(self.folder, "beta/feature.md", FEATURE.format(name="beta").replace("Goals: G1", "Goals: G1"))
        self.approve_features(("alpha", "beta"), self.first)
        write(self.folder, "gamma/feature.md", GAMMA.replace("Goals: G2", "Goals: G1"))

    def approve_features(self, names, content):
        """Write each named feature's approval for its files as they are and the given split content."""
        for name in names:
            path = os.path.join(self.folder, name, "feature.md")
            self.approve(self.folder, name, content, {"feature.md": check_backlog.sha256(path)})

    def refusals(self):
        """Return what approve --features gamma refuses on the split."""
        return check_backlog.coverage_findings(self.folder, {"gamma"})

    def chain(self, merged=True):
        """Write the split's status: alpha merged (or not), with the two-entry chain."""
        item = {**project_run.new_item(), "state": "merged" if merged else "parked", "commit": self.alpha}
        status = self.driver_status(self.ctx_, items={"alpha": item})
        status.update(approval=self.second, approvals=[{"n": 1, "hash": self.first}, {"n": 2, "hash": self.second}])
        write(self.folder, "status.json", json.dumps(status))

    def test_a_goal_only_a_merged_feature_names_is_covered_under_the_chain(self):
        self.chain()
        self.assertEqual(self.refusals(), [])

    def test_the_same_goal_is_refused_when_that_feature_is_not_merged(self):
        self.chain(merged=False)
        self.assertEqual(self.refusals(), ["brief.md: goal G2 is named by no feature"])

    def test_the_same_goal_is_refused_when_no_status_exists(self):
        os.remove(os.path.join(self.folder, "status.json"))
        self.assertEqual(self.refusals(), ["brief.md: goal G2 is named by no feature"])

    def test_a_merged_feature_under_a_hash_outside_the_chain_covers_nothing(self):
        self.chain()
        self.approve_features(("alpha",), "0" * 64)
        self.assertEqual(self.refusals(), ["brief.md: goal G2 is named by no feature"])


if __name__ == "__main__":
    unittest.main()
