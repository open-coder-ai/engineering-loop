"""EL-MERGE: `loop_gate.py check merge --branch loop/[name]` judges origin's branch, whatever the clone has checked out.

The rules read the checked-out branch and its upstream, so a merge check passed only while the production clone sat on
the item branch. With --branch they read refs/remotes/origin/loop/[name] after a fetch. Without it nothing changed.
"""
import shutil
import sys
import unittest

import helpers
from helpers import SCRIPTS, RepoCase, allow_remote, run_script, write
import test_loop_gate

sys.path.insert(0, SCRIPTS)
import gate_named_branch  # noqa: E402
import gate_rules  # noqa: E402

BRANCH = "loop/001-export"
NOT_PUSHED = "remote: the branch has no upstream"


class Harness(test_loop_gate.LoopGate):
    """The base case's repo, specs repo and helpers, without its own tests (they run in test_loop_gate)."""


for _name in dir(test_loop_gate.LoopGate):
    if _name.startswith("test"):
        setattr(Harness, _name, None)


class NamedBranch(Harness):
    """A verified, pushed item branch; the clone is moved off it before the check where a test says so."""

    def push(self):
        """Push as the base case does, and list the local bare origin so the gate's own fetch may use it."""
        super().push()
        self.bare = self.git("remote", "get-url", "origin")
        allow_remote(self.bare, self.home)

    def named(self, event="merge", branch=BRANCH, base=True):
        """Run the check on the named branch, whatever is checked out."""
        given = ["--base", "project/demo"] if event == "merge" and base else []
        return run_script("loop_gate.py", "check", event, "--repo", self.repo, *given, "--branch", branch,
                          env=self.env)

    def refused_named(self, says, event="merge", base=True):
        """Assert the named check refuses and names the problem."""
        code, out, err = self.named(event, BRANCH, base)
        self.assertEqual(code, 1, out + err)
        self.assertIn(says, out)

    def test_the_clone_on_main_passes_when_the_item_branch_is_verified_and_pushed(self):
        self.small_task()
        self.finish()
        self.git("checkout", "-q", "main")
        code, out, err = self.named()
        self.assertEqual(code, 0, out + err)
        self.assertIn("pass before merge", out)

    def test_the_pull_request_check_is_independent_of_the_checkout_too(self):
        self.small_task()
        self.finish()
        self.git("checkout", "-q", "main")
        self.assertEqual(self.named("pr")[0], 0)

    def test_the_clone_on_the_item_branch_passes_as_before_with_or_without_the_name(self):
        self.small_task()
        self.finish()
        self.assertEqual(self.gate("merge")[0], 0)
        self.assertEqual(self.named()[0], 0)

    def test_without_the_name_the_clone_on_main_is_still_not_checked(self):
        self.small_task()
        self.finish()
        self.git("checkout", "-q", "main")
        code, _, err = self.gate("merge")
        self.assertEqual(code, 2, err)
        self.assertIn("not on a loop branch", err)

    def test_an_item_branch_origin_does_not_have_is_refused(self):
        self.small_task()
        self.finish()
        self.git("push", "-q", "origin", "--delete", BRANCH)
        self.git("checkout", "-q", "main")
        self.refused_named(NOT_PUSHED)

    def test_an_item_branch_never_pushed_is_refused(self):
        self.small_task()
        self.git("checkout", "-q", "main")
        self.push()  # pushes main only: the item branch is local
        self.git("checkout", "-q", "main")
        self.refused_named(NOT_PUSHED)

    def test_a_stale_remote_tracking_ref_does_not_stand_for_a_branch_origin_lost(self):
        self.small_task()
        self.finish()
        self.git("checkout", "-q", "main")
        self.assertEqual(self.named()[0], 0)  # origin/loop/001-export is now a tracking ref here
        self.git("push", "-q", "origin", "--delete", BRANCH)
        self.refused_named(NOT_PUSHED)

    def test_what_origin_holds_is_judged_not_the_local_branch(self):
        self.small_task()
        self.finish()
        write(self.repo, "src/export.py", "def export(): return 1  # later\n")
        self.commit("[001] T01: later local commit")  # verify.md names the pushed commit; this one is not pushed
        self.git("checkout", "-q", "main")
        self.assertEqual(self.named()[0], 0)
        self.git("push", "-q", "origin", BRANCH)
        self.refused_named("Verify again with a fresh verifier agent")

    def test_the_other_refusals_are_kept_when_the_branch_is_named(self):
        self.small_task()
        self.finish()
        write(self.spec, "spec.md", test_loop_gate.SPEC + "\nA note added after it was verified.\n")
        self.record("001 spec changed")
        self.git("checkout", "-q", "main")
        self.refused_named("spec.md has changed since it was verified")

    def test_a_default_branch_that_moved_is_refused_by_name(self):
        self.small_task()
        self.finish()
        self.git("checkout", "-q", "main")
        write(self.repo, "other.txt", "someone else's change\n")
        self.commit("someone else's change")
        self.git("push", "-q", "origin", "main")
        self.refused_named("base: origin/main has moved past this branch", base=False)

    def test_a_name_that_is_not_a_loop_branch_cannot_be_checked(self):
        for name in ("main", "loop/../main", "loop/", "loop/a b", "loop/x.lock", "refs/heads/loop/x"):
            code, _, err = self.named("merge", name)
            self.assertEqual(code, 2, name + err)
            self.assertIn("not a loop/[name] branch", err)

    def test_an_option_shaped_name_is_refused_before_any_git_runs(self):
        with self.assertRaises(gate_named_branch.CannotCheck):
            gate_named_branch.resolve(self.repo, "--upload-pack=x")

    def test_the_name_goes_with_pr_or_merge_only(self):
        code, _, err = run_script("loop_gate.py", "check", "commit", "--repo", self.repo, "--branch", BRANCH,
                                  env=self.env)
        self.assertEqual(code, 2, err)
        self.assertIn("--branch goes with check pr or check merge", err)

    def test_a_fetch_that_fails_is_could_not_check_never_a_pass(self):
        self.small_task()
        self.finish()
        self.git("checkout", "-q", "main")
        helpers.rmtree(self.bare)
        code, out, err = self.named()
        self.assertEqual(code, 2, out + err)
        self.assertNotIn("pass before", out)


class RulePushed(RepoCase):
    """rule_pushed with a named branch reads the remote-tracking ref, never @{u}."""

    def setUp(self):
        """A bare origin holding main, and a local loop branch with one commit, pushed nowhere."""
        super().setUp()
        bare = self.repo + ".git"
        self.addCleanup(shutil.rmtree, bare, True)
        self.git("init", "-q", "--bare", bare)
        self.git("remote", "add", "origin", bare)
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "-b", "loop/x")
        write(self.repo, "x.txt", "x")
        self.commit("x")

    def test_a_pushed_branch_without_an_upstream_setting_passes_by_name(self):
        self.git("push", "-q", "origin", "loop/x")
        self.git("fetch", "-q", "origin")
        self.git("checkout", "-q", "main")
        self.assertEqual(gate_rules.rule_pushed(self.repo, True, "refs/remotes/origin/loop/x", "loop/x"), [])

    def test_a_branch_origin_has_not_is_refused_by_name(self):
        self.assertIn(NOT_PUSHED, gate_rules.rule_pushed(self.repo, True, "loop/x", "loop/x")[0])

    def test_a_remote_at_another_commit_is_refused_by_name(self):
        self.git("push", "-q", "origin", "loop/x")
        self.git("fetch", "-q", "origin")
        self.assertIn("local and remote differ", gate_rules.rule_pushed(self.repo, True, "main", "loop/x")[0])

    def test_with_no_name_the_upstream_is_read_as_before(self):
        self.assertIn(NOT_PUSHED, gate_rules.rule_pushed(self.repo, True)[0])
        self.git("push", "-q", "-u", "origin", "loop/x")
        self.assertEqual(gate_rules.rule_pushed(self.repo, True), [])


if __name__ == "__main__":
    unittest.main()
