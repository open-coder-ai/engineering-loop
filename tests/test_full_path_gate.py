"""A full-path run's own commands pass the gate however the line names the script; a light run's record stays closed."""
import os
import unittest

from helpers import SCRIPTS, bashed, write
from lean_walk import LeanWalk

S = bashed(SCRIPTS)
FILES = "tests/test_old.py"


class FullRun(LeanWalk):
    """A full-path run's branch in a project the light path is set up in too."""

    maxDiff = None

    def setUp(self):
        super().setUp()
        self.top = os.path.join(self.project, "single", "top")
        write(self.top, "spec.md", "# Spec\n")
        write(self.top, "plan.md", "# Plan\n")
        self.git("checkout", "-q", "-b", "loop/top")

    def lines(self, forms):
        """Return each form with the scripts folder, the spec folder and the project filled in."""
        return [form.replace("SCRIPTS", S).replace("SPEC", bashed(self.top)).replace("REPO", bashed(self.repo))
                for form in forms]


ASK = "ask SPEC --task T01 --repo REPO " + FILES
HONEST = (
    f'python3 "SCRIPTS/agent_seal_ask.py" {ASK}',
    f'S="SCRIPTS"\npython3 "$S/agent_seal_ask.py" {ASK}',
    f'S=SCRIPTS; python3 $S/agent_seal_ask.py {ASK}',
    f'S="SCRIPTS" && python3 "$S/check_tests_locked.py" record --manifest SPEC/.run/handoff/T01/correction.json '
    f'{FILES} && python3 "$S/agent_seal_ask.py" {ASK}',
    f'ASK="SCRIPTS/agent_seal_ask.py"; python3 "$ASK" {ASK}',
    'CK="SCRIPTS/check_task.py"; python3 "$CK" SPEC --task T01 --base abc --tail 40',
    f'S="SCRIPTS"; T="SPEC"; python3 "$S/agent_seal_ask.py" ask "$T" --task T01 --repo REPO {FILES}',
    f'S="SCRIPTS"; ls "$S" | head -3; python3 "$S/agent_seal_ask.py" {ASK}',
    'S="SCRIPTS"; ls $S | head -3; python3 "$S/loop_paths.py" show',
    'S="SCRIPTS"; echo "$S"; python3 "$S/close_review.py" check SPEC',
    f'python3 "SCRIPTS/agent_seal_ask.py" {ASK} 2>&1 | tail -3',
    'python3 "SCRIPTS/check_task.py" SPEC --task T01 --base abc; echo "agent_seal_ask next"',
    'python3 "SCRIPTS/check_tests_locked.py" --help; ls SCRIPTS | grep agent_seal',
    'python3 "SCRIPTS/check_tests_locked.py" lock SPEC --task T01 --manifest SPEC/.run/handoff/T01/correction.json '
    '--reason "approved through agent_seal_ask" --approved-by reviewer-agent',
    'python3 "SCRIPTS/collect_run_summary.py" record SPEC refusal --policy agent_seal_ask --agent reviewer-agent '
    '--where build',
    'python3 "SCRIPTS/collect_run_summary.py" record SPEC skip --stage plan --agent explorer-agent '
    '--why "it\'s in lean_tests, a file the spec names"',
    f'cd REPO && python3 "SCRIPTS/agent_seal_ask.py" {ASK}',
    '# ask through agent_seal_ask\npython3 "SCRIPTS/check_tests_locked.py" verify-lock SPEC',
    'S="SCRIPTS"; for x in check_tests_locked agent_seal_ask; do python3 "$S/$x.py" --help; done',
    f'S="SCRIPTS"; python3 "$S"/agent_seal_ask.py {ASK}',
    f'S="SCRIPTS"; echo "$S"; python3 "${{S}}/agent_seal_ask.py" {ASK}',
    f'S="SCRIPTS"; ls "$S" | head -1; ASK="$S/agent_seal_ask.py"; ls "$ASK"; python3 "$S/agent_seal_ask.py" {ASK}',
    f'ASK="SCRIPTS/agent_seal_ask.py"; ls "$ASK"; python3 "$ASK" {ASK}',
    f'python3 "SCRIPTS/agent_seal_ask.py" \\\n  {ASK}',
)
# what would write the light run's record in the loop's home, beside a full run's own words
HOSTILE = (
    'python3 -c "import agent_seal; agent_seal.update(1, 2)"',
    "python3 - <<'E'\nimport sys; sys.path.insert(0, 'SCRIPTS')\nimport close_witness\nE",
    'P=-c; python3 $P "import lean_record"',
    'S="SCRIPTS"; python3 "$S/check_task.py" --help; python3 -c "import lean_record"',
    'S="SCRIPTS"; python3 "$S/agent_seal_ask.py" --help; python3 - <<< "import lean_record"',
    'S="SCRIPTS"; echo "import lean_record" | python3 -; python3 "$S/check_task.py" --help',
    'P=SCRIPTS/check_task.py; P=/dev/stdin; echo "import lean_record" | python3 "$P"',
    'for P in SCRIPTS/check_task.py /dev/stdin; do echo "import lean_record" | python3 "$P"; done',
    'python3 "SCRIPTS/run_in_checkout.py" REPO python3 -c "import lean_record"',
    'python3 "SCRIPTS/run_in_checkout.py" REPO python3 "-cimport lean_record"',
    "python3 \"SCRIPTS/run_in_checkout.py\" REPO bash -c 'python3 -c \"import lean_record\"'",
    'python3 "SCRIPTS/dry_run.py" exec python3 -m lean_record',
    'PYTHONPATH=/tmp/x python3 "SCRIPTS/check_task.py" --help; echo agent_seal',
    "bash -c 'python3 -c \"import agent_seal\"'; python3 SCRIPTS/check_task.py --help",
)


class Hostile(FullRun):
    """The light run's record is written by its own steps only, whichever run is open."""

    def test_no_form_reaches_the_record_from_a_full_runs_branch(self):
        passed = [line for line in self.lines(HOSTILE) if '"deny"' not in self.gate(line)]
        self.assertEqual(passed, [])

    def test_no_form_reaches_it_from_a_light_runs_branch_either(self):
        self.git("checkout", "-q", "main")
        write(self.top, "../split.md", "kind: single\n")
        self.step(self.first())  # a light run in the same project
        self.assertEqual([line for line in self.lines(HOSTILE) if '"deny"' not in self.gate(line)], [])


class Honest(FullRun):
    """What the full path prints, typed in the ways a session types it."""

    def test_each_form_passes(self):
        said = {line: self.gate(line) for line in self.lines(HONEST)}
        self.assertEqual("\n\n".join(f"{line}\n{why}" for line, why in said.items() if '"deny"' in why), "")


if __name__ == "__main__":
    unittest.main()
