"""What the gate's hook says to a full-path run: its own commands pass however the line names the script, a finding's
test reaches its locked file, and neither the light run's record nor a locked test is open for more."""
import json
import os
import re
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
        for words in ("split add --single", "add --name top --split single"):
            self.shell(f'python3 "{S}/loop_features.py" {words}')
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
    f'S="SCRIPTS"; echo "$S"; python3 "${{S}}/agent_seal_ask.py" {ASK}',
    f'S="SCRIPTS"; ls "$S" | head -1; ASK="$S/agent_seal_ask.py"; ls "$ASK"; python3 "$S/agent_seal_ask.py" {ASK}',
    f'python3 "SCRIPTS/agent_seal_ask.py" \\\n  {ASK}',
    f'S="SCRIPTS"; ASK="$S/agent_seal_ask.py"; python3 "$ASK" {ASK}',
    f'S=SCRIPTS\nASK=${{S}}/agent_seal_ask.py\nLOCK=$S/check_tests_locked.py\npython3 $LOCK verify-lock SPEC\n'
    f'python3 $ASK {ASK}',
)
# honest too, and still refused: a name is read only where nothing but plain calls follows it, and the refusal says to
# run the printed line, which holds the whole path
NOT_READ = (
    f'S="SCRIPTS"; python3 "$S"/agent_seal_ask.py {ASK}',
    f'ASK="SCRIPTS/agent_seal_ask.py"; ls "$ASK"; python3 "$ASK" {ASK}',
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
    'P=SCRIPTS/check_task.py; X=/dev/stdin; P=$X; echo "import lean_record" | python3 "$P"',
    'P=SCRIPTS/check_task.py; P=$(echo /dev/stdin); echo "import lean_record" | python3 "$P"',
    'P=SCRIPTS/check_task.py; for P in /dev/stdin; do echo "import lean_record" | python3 "$P"; done',
    'S=SCRIPTS; P=$S/check_task.py; read -r P <<< /dev/stdin; echo "import lean_record" | python3 "$P"',
    'S=SCRIPTS; P=$S/../../../../tmp/w.py; echo "import lean_record" | python3 "$P"',
    'S=SCRIPTS; P=$S/check_task.py; P+=x; echo "import lean_record" | python3 "$P"',
    'python3 -W "SCRIPTS/check_task.py" -c "import lean_record"',
    'python3 -X "SCRIPTS/check_task.py" - <<< "import lean_record"',
    'python3 -i "SCRIPTS/check_task.py" <<< "import lean_record"',
    'python3 -W ignore -X "SCRIPTS/check_task.py" -m lean_record',
    'python3 "SCRIPTS/run_in_checkout.py" REPO python3 -c "import lean_record"',
    'python3 "SCRIPTS/run_in_checkout.py" REPO python3 "-cimport lean_record"',
    "python3 \"SCRIPTS/run_in_checkout.py\" REPO bash -c 'python3 -c \"import lean_record\"'",
    'python3 "SCRIPTS/dry_run.py" exec python3 -m lean_record',
    'PYTHONPATH=/tmp/x python3 "SCRIPTS/check_task.py" --help; echo agent_seal',
    "bash -c 'python3 -c \"import agent_seal\"'; python3 SCRIPTS/check_task.py --help",
    # a name that is not set, is set too late, or holds something else where the line uses it
    "false && S=SCRIPTS/lean_step.py; python3 $S -c 'import lean_record'",
    "S=SCRIPTS/lean_step.py true; python3 $S -c 'import lean_record'",
    "(S=SCRIPTS/lean_step.py); python3 $S -c 'import lean_record'",
    "S=SCRIPTS/lean_step.py | true; python3 $S -c 'import lean_record'",
    "python3 $S -c 'import lean_record'; S=SCRIPTS/lean_step.py;",
    "if false; then S=SCRIPTS/lean_step.py; fi; python3 $S -c 'import lean_record'",
    "echo '\nS=SCRIPTS/lean_step.py\n'; python3 $S -c 'import lean_record'",
    "true # ;S=SCRIPTS/lean_step.py;\npython3 $S -c 'import lean_record'",
    "S=SCRIPTS/lean_step.py; S[0]=-c; python3 $S 'import lean_record'",
    "S=SCRIPTS/lean_step.py; getopts c: S; python3 $S 'import lean_record'",
    "S=SCRIPTS/lean_step.py; IFS=/; python3 $S 'import lean_record'",
    "IFS=/; S=SCRIPTS/lean_step.py; python3 $S 'import lean_record'",
    "_=SCRIPTS/lean_step.py; echo -c; python3 $_ 'import lean_record'",
    "S=SCRIPTS/lean_step.py; . ./names; python3 $S 'import lean_record'",
    "S='-cimport lean_record#'; python3 \"$S/x.py\"",
    # anything but plain calls after the names
    "S=SCRIPTS/check_task.py; sh -c 'python3 $S -c \"import lean_record\"'",
    "S=SCRIPTS/check_task.py; ! unset S; python3 $S -c 'import lean_record'",
    "S=SCRIPTS/check_task.py; time unset S; python3 $S -c 'import lean_record'",
    "S=SCRIPTS/check_task.py; { unset S; python3 $S -c 'import lean_record'; }",
    "S=SCRIPTS/check_task.py; if unset S; then python3 $S -c 'import lean_record'; fi",
    "S=SCRIPTS/check_task.py; while read S; do python3 $S 'import lean_record'; done",
    "S=SCRIPTS/check_task.py; noglob unset S; python3 $S -c 'import lean_record'",
    "S=SCRIPTS/check_task.py; print -v S -- -c; python3 $S 'import lean_record'",
    "S=SCRIPTS/check_task.py; foreach S (-c); python3 $S 'import lean_record'; end",
    "S=SCRIPTS/check_task.py; N=S; export $N=-c; python3 $S 'import lean_record'",
    "S=SCRIPTS/check_task.py; A=\"$((S=0))\"; python3 $S 'import lean_record'",
    "S=SCRIPTS/check_task.py; python3 $S \"${S:=x}\" > /dev/null; python3 $S 'import lean_record'",
    "\rS=SCRIPTS/check_task.py; python3 $S -c 'import lean_record'",
    "S=SCRIPTS/check_task.py; python3 $S --help & python3 $S 'import lean_record'",
    # a script that runs what it is given, and Python told to read on
    "P=python3; python3 SCRIPTS/verify_box.py --checkout . -- $P -c 'import lean_record'",
    "python3 SCRIPTS/verify_box.py --checkout . -- pyth?n3 -c 'import lean_record'",
    "P=python3; python3 SCRIPTS/run_in_checkout.py REPO $P -c 'import lean_record'",
    "P=python3; python3 SCRIPTS/run_in_worktree.py $P -c 'import lean_record'",
    "PYTHONINSPECT=1 python3 SCRIPTS/check_task.py <<'E'\nimport lean_record\nE",
    'S=SCRIPTS; PYTHONINSPECT=1 python3 "$S/check_task.py" <<< "import lean_record"',
    "PYTHONWARNINGS=error::x.y python3 SCRIPTS/check_task.py --help",
)


class Hostile(FullRun):
    """The light run's record is written by its own steps only, whichever run is open."""

    def test_no_form_reaches_the_record_from_a_full_runs_branch(self):
        said = {line: self.gate(line) for line in self.lines(HOSTILE)}
        self.assertEqual([line for line, why in said.items() if '"deny"' not in why], [])
        self.assertIn("loop state: only the loop's own scripts", next(iter(said.values())))  # no light run is open

    def test_no_form_reaches_it_from_a_light_runs_branch_either(self):
        self.git("checkout", "-q", "main")
        self.step(self.first())  # a light run in the same project
        self.assertEqual([line for line in self.lines(HOSTILE) if '"deny"' not in self.gate(line)], [])


class Honest(FullRun):
    """What the full path prints, typed in the ways a session types it."""

    def test_each_form_passes(self):
        said = {line: self.gate(line) for line in self.lines(HONEST)}
        self.assertEqual("\n\n".join(f"{line}\n{why}" for line, why in said.items() if '"deny"' in why), "")

    def test_a_form_whose_name_is_not_read_is_told_to_run_the_printed_line(self):
        for line in self.lines(NOT_READ):
            self.assertIn("run the printed line", self.gate(line), line)


BEFORE = ("import unittest\n\nfrom slug import slugify\n\n\nclass Top(unittest.TestCase):\n"
          "    def test_two_words(self):\n        self.assertEqual(slugify('A b'), 'a-b')\n")
MORE = BEFORE + "\n    def test_an_empty_text(self):\n        self.assertEqual(slugify(''), 'empty')\n"
WEAKER = BEFORE.replace("self.assertEqual(slugify('A b'), 'a-b')", "self.assertTrue(slugify)")
RED = "FAIL: {name} (tests.test_top.Top.{name})"
SUBJECT = 'git commit -s -m "test: [top] T01 tests: an empty text"'


class Correction(FullRun):
    """A finding's test goes into a file the task locked: recorded, approved, locked, then committed."""

    def setUp(self):
        super().setUp()
        write(self.repo, "tests/test_top.py", BEFORE)
        self.red("test_two_words")
        self.git("add", "-A")
        self.shell('git commit -s -m "test: [top] T01 tests: two words"')
        self.tool("check_tests_locked.py", "lock SPEC --task T01 --commit " + self.git("rev-parse", "HEAD"))
        write(self.repo, "slug.py", "def slugify(text):\n    return '-'.join(text.lower().split())\n")  # not committed
        write(self.repo, "notes.md", "notes\n")

    def tool(self, name, words, code=0):
        """Type a plugin script's printed line, past the hook."""
        return self.shell(self.lines([f'python3 "SCRIPTS/{name}" {words}'])[0], code)

    def red(self, name):
        """Record a test's red run."""
        self.tool("collect_run_summary.py", f"record SPEC red --task T01 --test tests/test_top.py::{name} "
                                            f'--output "{RED.format(name=name)}"')

    def added(self, text=MORE):
        """Put the finding's new test in the locked file, with its red run."""
        write(self.repo, "tests/test_top.py", text)
        self.red("test_an_empty_text")

    def record(self):
        return self.tool("check_tests_locked.py", "record --manifest SPEC/.run/handoff/T01/correction.json")

    def approve(self, reply="APPROVE\nOne new case.\n"):
        """Type the line that prints the reviewer's call, and answer that call with this reply."""
        out = self.tool("agent_seal_ask.py", "ask SPEC --task T01 --repo REPO tests/test_top.py")
        call = {"tool_name": "Agent", "tool_use_id": "u1", "tool_input": {
            "subagent_type": "engineering-loop:reviewer-agent", "model": "opus", "prompt": out[out.index("RUN-LOG"):]}}
        self.hook("run_log_hook.py", call, "pre")
        self.hook("run_log_hook.py", {**call, "tool_response": {"content": [{"type": "text", "text": reply}]}}, "post")

    def lock(self, code=0):
        return self.tool("check_tests_locked.py", "lock SPEC --task T01 --manifest "
                         'SPEC/.run/handoff/T01/correction.json --reason "a finding" --approved-by reviewer-agent', code)

    def closed(self, words="tests locked: tests/test_top.py differs"):
        """Assert the changed test can't be committed."""
        self.git("add", "tests/test_top.py")
        self.refused(SUBJECT, words)

    def test_the_printed_commands_bring_the_findings_test_into_the_locked_file(self):
        self.added()
        out = self.record()
        self.assertIn("recorded 1 file(s)", out)
        self.assertIn("left out unless you name it: notes.md, slug.py", out)
        self.approve()
        self.assertIn("1 changed with approval", self.lock())
        self.git("add", "tests/test_top.py")
        self.shell(SUBJECT)
        self.tool("check_tests_locked.py", "verify-lock SPEC")

    def test_a_new_file_with_a_red_run_is_part_of_it_and_a_new_file_without_one_is_not(self):
        write(self.repo, "tests/test_top_empty.py", MORE)
        write(self.repo, "tests/test_top_other.py", MORE)
        self.tool("collect_run_summary.py", "record SPEC red --task T01 --test "
                  'tests/test_top_empty.py::test_an_empty_text --output "FAIL: test_an_empty_text (tests.test_top_empty.Top.test_an_empty_text)"')
        self.record()
        with open(os.path.join(self.top, ".run", "handoff", "T01", "correction.json"), encoding="utf-8") as handle:
            self.assertEqual(list(json.load(handle)["files"]), ["tests/test_top_empty.py"])

    def test_with_no_locked_test_changed_nothing_is_recorded(self):
        self.assertIn("no locked test changed (only notes.md, slug.py)", self.tool(
            "check_tests_locked.py", "record --manifest SPEC/.run/handoff/T01/correction.json", 2))

    def test_the_first_hand_over_of_a_task_still_takes_every_changed_file(self):
        write(self.repo, "tests/test_next.py", MORE)
        self.assertIn("recorded 3 file(s)", self.tool("check_tests_locked.py",
                                                      "record --manifest SPEC/.run/handoff/T02/handover.json"))

    def test_a_locked_test_changed_with_no_correction_is_refused(self):
        self.added(WEAKER)
        self.closed()

    def test_a_correction_nobody_approved_is_refused(self):
        self.added(WEAKER)
        self.record()
        self.assertIn("no reviewer-agent returned APPROVE", self.lock(1))
        self.closed()

    def test_a_refused_correction_stays_refused(self):
        self.added(WEAKER)
        self.record()
        self.approve("REFUSE\nThe check is gone.\n")
        self.lock(1)
        self.closed()

    def test_a_test_changed_again_after_the_approval_is_refused(self):
        self.added()
        self.record()
        self.approve()
        write(self.repo, "tests/test_top.py", WEAKER)
        self.record()
        self.lock(1)
        self.closed()

    def test_a_second_locked_file_is_never_taken_along_unapproved(self):
        write(self.repo, "tests/test_old.py", "import unittest\n")
        self.git("add", "tests/test_old.py")
        self.tool("check_tests_locked.py", "lock SPEC --task T01 --also tests/test_old.py")
        write(self.repo, "tests/test_old.py", "import unittest  # emptied\n")
        self.added()
        self.record()
        self.approve()
        self.assertIn("tests/test_old.py", re.sub(r"(?s).*for this change of:", "", self.lock(1)))


if __name__ == "__main__":
    unittest.main()
