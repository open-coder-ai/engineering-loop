"""EL-AUTO2: the gate lets the project lead update the person's clone with `git pull --ff-only`, and nothing wider.

The pull the lead skill runs after the person merged (`git -C [production repo] pull --ff-only`) passes the hook on
main, clean or not, with and without -C and a plain remote. Every form that would move main or a loop branch by
another route stays refused: the gate was not widened for it.
"""
import unittest

from helpers import write
from test_loop_gate_blind_spots import Blind

ALLOWED = ("git pull --ff-only", "git pull --ff-only origin main", "git pull --ff-only origin main:main")
REFUSED = ("git pull --ff-only . loop/001-export:main", "git pull --ff-only origin loop/001-export:main",
           "git pull --ff-only origin +loop/001-export:main", "git pull --ff-only origin main:loop/001-export",
           "git pull --ff-only https://example.com/o/r.git main", "git pull --ff-only --upload-pack=x",
           "git pull --ff-only && git push origin main", "git push origin main")


class FastForwardPull(Blind):
    """The person's clone is on main after the final pull request merged; the hook judges the lead's commands."""

    def test_the_lead_pull_passes_on_a_clean_main(self):
        self.git("checkout", "-q", "main")
        for command in ALLOWED + (f"git -C {self.repo} pull --ff-only",):
            self.assertIsNone(self.hook(command), command)

    def test_the_lead_pull_passes_on_a_main_that_is_not_clean_and_leaves_the_decision_to_the_skill(self):
        self.git("checkout", "-q", "main")
        write(self.repo, "notes.txt", "uncommitted\n")
        self.assertIsNone(self.hook("git pull --ff-only"))
        self.assertIsNone(self.hook("git status --porcelain"))
        self.assertIsNone(self.hook("git branch --show-current"))

    def test_nothing_wider_was_allowed_every_route_to_move_main_or_a_loop_branch_is_still_refused(self):
        self.git("checkout", "-q", "main")
        for command in REFUSED:
            self.assertIn("Engineering loop: refused", self.hook(command) or "", command)


if __name__ == "__main__":
    unittest.main()
