"""GATE-CLOCK: the hook's answer on a long made script does not depend on the order of a set."""
import json
import sys
import unittest

from helpers import SCRIPTS, run_script, write
from test_state_integrity import StateGateBase

sys.path.insert(0, SCRIPTS)
import gate_last_net  # noqa: E402

# a few lines of each kind the gate reads, repeated through the script between comment lines
LINES = (
    "A{n}=/srv/x{n}", "B{n}=\"$A{n}/y\"", "f{n}() {{ rm -f \"$1/c\"; git -C \"$1\" status; }}", "f{n} \"$B{n}\"",
    "rm out/*/x{n} */*/y{n}", "git push origin main master loop/00{k}-x", "gh pr merge {n}",
    "git fetch origin main:main", "git reset --hard origin/main", "cp -r */* {folder}/project",
    "printf '%s\\n' x > {folder}/project/status.json", "cd {specs} && git push", "git config user.name x{n}",
    "rm {folder}/*/item.json", "awk -v f={folder}/engineering-loop.md '{{print > f}}' a; sed -n 1p b",
)
# where no reading can be stopped (Windows), a command over 16 KB is refused unread, so the script is kept under that
LENGTH, EVERY = (4000, 40) if gate_last_net.CUTS else (400, 8)
SEEDS = 10


class SameAnswer(StateGateBase):
    """One made script, one answer, whatever PYTHONHASHSEED orders."""

    def test_ten_hash_seeds_give_one_answer(self):
        body = [f"# line {number}" for number in range(LENGTH)]
        for place, number in enumerate(range(0, LENGTH, EVERY)):
            body[number] = LINES[place % len(LINES)].format(n=place, k=place % 7, specs=self.specs, folder=self.folder)
        write(self.repo, "made.sh", "\n".join(body) + "\n")
        payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.repo,
                              "tool_input": {"command": "\n".join(body)}})
        answers = {}
        for seed in range(SEEDS):
            code, out, err = run_script("loop_gate.py", "hook", env={**self.env, "PYTHONHASHSEED": str(seed)},
                                        stdin=payload)
            self.assertEqual(code, 0, err)
            said = json.loads(out)["permissionDecisionReason"]
            self.assertNotIn("could not finish", said, "the script must be judged whole, not cut by the clock")
            answers.setdefault(said, []).append(seed)
        self.assertGreater(len(next(iter(answers)).splitlines()), 20, "the script reaches many of the gate's rules")
        self.assertEqual(len(answers), 1, {tuple(seeds): said[:2000] for said, seeds in answers.items()})


if __name__ == "__main__":
    unittest.main()
