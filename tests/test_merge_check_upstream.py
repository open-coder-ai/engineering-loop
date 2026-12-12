"""The driver's merge check: the item branch in its fresh checkout has its upstream, and a refusal keeps its reason.

R3c: `checkout -B loop/<name> <sha>` sets no upstream, so gate_rules.rule_pushed refused every delivered item and the
driver kept only "refuses the item tip". The gate here is a stand-in that runs the real, unchanged rule_pushed in the
driver's own merge-check checkout; no claude runs.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, write
from step_layout2 import StepLayout2
from test_project_run import ProjectHarness

sys.path.insert(0, SCRIPTS)
import gate_rules  # noqa: E402

RULE = f"""import sys
sys.path.insert(0, {SCRIPTS!r})
import gate_rules
found = gate_rules.rule_pushed(sys.argv[1], True)
print(*found, sep="\\n")
sys.exit(1 if found else 0)
"""
SAYS = """import sys
print("loop rules: REFUSED before merge")
print("- remote: stand-in finding that must reach the reason")
sys.exit(1)
"""
NO_UPSTREAM = "remote: the branch has no upstream"


class Layout2(StepLayout2):
    """A delivered layout-2 item, judged by the real rule_pushed in the driver's merge-check checkout."""

    def gate_with(self, script):
        """Run the driver's gate check as this script, with the checkout's folder as its argument."""
        path = write(self.tmp, "gate.py", script)
        over = os.path.join(self.tmp, "overrides.json")
        with open(over, encoding="utf-8") as handle:
            data = json.load(handle)
        data["gate_check"] = f"{sys.executable} {path} __FOLDER__"
        with open(over, "w", encoding="utf-8") as handle:
            json.dump(data, handle)

    def test_a_delivered_item_passes_rule_pushed(self):
        """What was checked is what was pushed: the checkout's branch has origin/loop/<name> at HEAD."""
        self.gate_with(RULE)
        self.started()
        out = self.ok("run", "--feature", "alpha", split=False)
        item = self.status()["items"]["alpha"]
        self.assertEqual(item["state"], "merged", out + str(item))

    def test_a_gate_refusal_reaches_the_reason_with_its_finding_lines(self):
        self.gate_with(SAYS)
        self.started()
        self.ok("run", "--feature", "alpha", split=False, code=1)
        reason = self.status()["items"]["alpha"]["reason"]
        self.assertIn("loop_gate.py check merge refuses the item tip: ", reason)
        self.assertIn("remote: stand-in finding that must reach the reason", reason)
        self.assertNotIn("\n", reason)


class Layout1(ProjectHarness):
    """The layout-1 path takes the same checkout; this measures whether it had the same fault."""

    def checks(self):
        """Use the real rule_pushed as the gate stand-in."""
        path = write(self.tmp, "gate.py", RULE)
        return [*super().checks()[:4], "--gate-check", f"{sys.executable} {path} __FOLDER__"]

    def test_a_delivered_item_passes_rule_pushed(self):
        self.driver("start")
        item = self.status()["items"]["W001"]
        self.assertEqual(item["state"], "merged", item)


class Rule(unittest.TestCase):
    """rule_pushed is as it was: a branch that is not pushed, or whose upstream differs, is refused."""

    def setUp(self):
        """A clone of a bare origin, on a branch."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.origin, self.repo = os.path.join(folder.name, "o.git"), os.path.join(folder.name, "r")
        self.git(folder.name, "init", "-q", "--bare", "-b", "main", self.origin)
        self.git(folder.name, "clone", "-q", self.origin, self.repo)
        self.commit("one")
        self.git(self.repo, "push", "-q", "origin", "main")
        self.git(self.repo, "checkout", "-q", "-b", "loop/x")

    def git(self, repo, *args):
        """Run git as a test author; return its output."""
        done = subprocess.run(["git", "-C", repo, "-c", "user.name=T", "-c", "user.email=t@example.com",
                               "-c", "commit.gpgsign=false", *args], capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def commit(self, name):
        """Commit one file."""
        write(self.repo, name, name)
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-q", "-m", name)

    def test_a_branch_with_no_upstream_is_refused(self):
        self.assertIn(NO_UPSTREAM, gate_rules.rule_pushed(self.repo, True)[0])

    def test_a_branch_whose_upstream_differs_is_refused(self):
        self.git(self.repo, "push", "-q", "-u", "origin", "loop/x")
        self.commit("two")
        self.assertIn("local and remote differ", gate_rules.rule_pushed(self.repo, True)[0])

    def test_a_branch_at_its_upstream_passes(self):
        self.git(self.repo, "push", "-q", "-u", "origin", "loop/x")
        self.assertEqual(gate_rules.rule_pushed(self.repo, True), [])


if __name__ == "__main__":
    unittest.main()
