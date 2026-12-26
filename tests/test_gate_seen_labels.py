"""gate_seen.LABELS names every refusal label the gate modules write, so a deny count never files one under `other`."""
import ast
import glob
import os
import re
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_seen  # noqa: E402

LEAD = re.compile(r"^([a-z][a-z0-9'-]*(?: [a-z0-9'.,-]+){0,5}?): ")
# Text that opens like a label but is not a refusal line: a command name, a report heading or a usage note.
NOT_REFUSALS = {"a person's step", "accept-config", "engineering loop", "git-hooks remove", "error", "loop rules", "pass", "refused",
                "run from a git hook", "with commit", "with commit and no tests lock", "with snapshot"}


def leads():
    """Return {text before the first colon: file} of each string in the gate modules that opens with a label."""
    found = {}
    for path in sorted(glob.glob(os.path.join(SCRIPTS, "gate_*.py")) + [os.path.join(SCRIPTS, "loop_gate.py")]):
        with open(path, encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                text = node.value
            elif isinstance(node, ast.JoinedStr) and node.values and isinstance(node.values[0], ast.Constant):
                text = node.values[0].value
            else:
                continue
            match = LEAD.match(text)
            if match:
                found.setdefault(match.group(1), os.path.basename(path))
    return found


class Labels(unittest.TestCase):
    """LABELS and the labels the gate modules write agree."""

    def test_each_label_the_gate_writes_is_counted_under_its_own_name(self):
        missing = {label: where for label, where in leads().items()
                   if label not in gate_seen.LABELS and label not in NOT_REFUSALS and "{" not in label
                   and not label.startswith("git push") and not label.startswith("git {")}
        self.assertEqual(missing, {}, "add each to gate_seen.LABELS, or to NOT_REFUSALS if it is no refusal line")

    def test_the_labels_that_once_fell_under_other_are_counted_under_their_own_name(self):
        for label in ("feature checkout", "verify checkout", "git config",
                      "git config could not be read", "git config --global or --system", "git config --global, --system or an include path",
                      "gh api write",
                      "cannot check", "loop state", "not on a loop branch", "the gate cannot read this command",
                      "the gate could not check this commit", "the gate could not check this push"):
            with self.subTest(label=label):
                self.assertEqual(gate_seen.rule_ids(f"Engineering loop: refused.\n- {label}: x"), [label])


if __name__ == "__main__":
    unittest.main()
