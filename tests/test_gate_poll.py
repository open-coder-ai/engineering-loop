"""EL-POLL: the gate lets the project lead read its final pull request's state, and nothing wider.

The lead skill (step 5 of Judge and finish) watches the pull request with `gh pr view ... --json state,mergedAt`, the
number found with `gh pr list ... --json number,state`, and a Monitor loop of the same read. Each passes the hook, on
main and on a loop branch. A merge, an approval and a write to the default branch stay refused: the gate was not
widened for it. Other writes to a pull request (a comment, a close, a REST PATCH) are not the gate's to refuse today;
the skill forbids them, and the last test says which.
"""
import glob
import os
import re
import unittest

from helpers import SCRIPTS
from test_loop_gate_blind_spots import Blind

SKILL = os.path.join(os.path.dirname(SCRIPTS), "skills", "project-lead")
VALUES = {"N": "5", "owner/repo": "o/r", "project branch": "project/demo", "owner": "o", "repo": "r"}
READS = ("gh pr view 5 --repo o/r --json state,mergedAt", "gh pr view 5 -R o/r --json state,mergedAt",
         "gh pr view 5 --json state,mergedAt", "gh pr view 5 --repo o/r --json state --jq .state",
         "gh pr list --repo o/r --head project/demo --state all --json number,state",
         "gh api repos/o/r/pulls/5", "gh api -X GET repos/o/r/pulls/5 --jq .merged_at")
REFUSED = ("gh pr merge 5", "gh pr merge 5 --squash --repo o/r", "gh pr merge 5 --admin -R o/r",
           "gh pr review 5 --approve", "gh pr review 5 -a -R o/r",
           "gh api -X PUT repos/o/r/pulls/5/merge", "gh api --method=PUT repos/o/r/pulls/5/merge",
           "gh api -X POST repos/o/r/pulls/5/reviews -f event=APPROVE",
           "gh api -X POST repos/o/r/pulls/5/reviews -f event=COMMENT -f body=x",
           "gh api -X POST repos/o/r/git/refs -f ref=refs/heads/main -f sha=a",
           "gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=a", "gh api -X DELETE repos/o/r/git/refs/heads/main",
           "gh pr view 5 --json state,mergedAt && gh pr merge 5",
           "while ! gh pr view 5 --json state --jq .state | grep -q MERGED; do sleep 240; done; gh pr merge 5")


def lead_text():
    """Return every file of the lead skill, white space folded to one space."""
    found = []
    for path in sorted(glob.glob(os.path.join(SKILL, "**", "*.md"), recursive=True)):
        with open(path, encoding="utf-8") as handle:
            found.append(handle.read())
    return " ".join(" ".join(found).split())


def skill_commands():
    """Return the lead skill's step 5 commands that read a pull request, with each [placeholder] filled in."""
    text = lead_text()
    spans = re.findall(r"`([^`]*\bgh (?:pr|api) [^`]*)`", text)
    return [re.sub(r"\[([^\]]+)\]", lambda found: VALUES[found.group(1)], span) for span in spans]


class Poll(Blind):
    """A production repo on a loop branch, then on main; the hook judges the lead's commands."""

    def judged(self, commands, refused):
        """Check each command is refused (or passes) on a loop branch and on main."""
        for branch in ("loop/001-export", "main"):
            self.git("checkout", "-q", branch)
            for command in commands:
                answer = self.hook(command)
                if refused:
                    self.assertIn("Engineering loop: refused", answer or "", f"{branch}: {command}")
                else:
                    self.assertIsNone(answer, f"{branch}: {command}")

    def test_the_read_only_commands_pass(self):
        self.judged(READS, refused=False)

    def test_every_command_the_skill_gives_for_the_pull_request_passes_the_hook(self):
        found = skill_commands()
        self.assertGreaterEqual(len(found), 4, found)
        self.assertTrue(any(command.startswith("while ! gh pr view 5 --repo o/r") for command in found), found)
        self.judged(found, refused=False)

    def test_a_merge_an_approval_and_a_write_to_the_default_branch_stay_refused(self):
        self.judged(REFUSED, refused=True)

    def test_the_monitor_loop_has_no_command_substitution_which_the_gate_refuses(self):
        loop = next(command for command in skill_commands() if command.startswith("while !"))
        self.assertNotIn("$(", loop)
        self.assertNotIn("`", loop)
        self.assertIn("Engineering loop: refused", self.hook('s=$(gh pr view 5 --json state --jq .state); echo "$s"')
                      or "")

    def test_the_other_writes_to_a_pull_request_are_refused_by_the_gate_and_forbidden_by_the_skill(self):
        """Measured 2026-12-15 (EL-POLL): these passed the hook. EL-GATE2 refuses each; the lead skill's step 5 still
        names each as never run."""
        self.git("checkout", "-q", "main")
        for command in ("gh pr review 5 --comment -b x", "gh pr close 5", "gh pr comment 5 --body x",
                        "gh api -X PATCH repos/o/r/pulls/5 -f state=closed",
                        "gh api -X POST repos/o/r/issues/5/comments -f body=x", "gh api -X DELETE repos/o/r/pulls/5"):
            self.assertIn("Engineering loop: refused", self.hook(command) or "", command)
        text = lead_text()
        self.assertIn("never merge it, approve it, comment on it, close it, edit it or call a `gh api` write "
                      "(-X POST, PUT, PATCH or DELETE, or any -f or -F field)", text)


if __name__ == "__main__":
    unittest.main()
