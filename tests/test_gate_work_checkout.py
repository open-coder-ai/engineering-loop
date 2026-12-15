"""P5b, risk R1: the gate's corpora give the same answers with the session's cwd in a work checkout as in the main clone.

A feature session of layout 2 runs in `<loop home>/work/<project>/<feature>/`, a clone of the production origin, with that
folder as its project dir; the gate's rules were written for the main clone, which is a saved root. The rows of the
differential corpus (tests/gate_differential/expected.json) and the ordinary commands of fixtures/gate_plain_corpus.json
are each sent to the hook from both places, in a layout-2 specs repo, and the verdict must be the same. Nothing runs:
only the text of each command goes to the hook.
"""
import concurrent.futures
import json
import os
import sys
import tempfile
import unittest

from helpers import SCRIPTS

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gate_differential")
sys.path.insert(0, HERE)
import diff_corpus_confirm  # noqa: E402
import diff_fixture  # noqa: E402
import diff_gate  # noqa: E402
from test_gate_plain_corpus import commands  # noqa: E402

sys.path.insert(0, SCRIPTS)
import gate_unread  # noqa: E402

WORKERS = 8
PARTS = 4  # the differential rows are sent in four tests (every fourth row each) so no shard waits on one long test
# A command the work checkout refuses on purpose and the main clone does not (the reason it gives is the key): a path
# beside the checkout is a path in the loop's home, which git is refused in; a feature's checkout stays on its branch.
STRICTER = ("git worktree in the loop's home", "feature checkout:")


class Fixtures(unittest.TestCase):
    """The same layout-2 repo twice: the main clone, and the work checkout the driver would make of it."""

    @classmethod
    def setUpClass(cls):
        """Build clean and dirty fixtures, each with the session in the main clone and in a work checkout."""
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        root = os.path.realpath(folder.name)
        cls.fixtures = {(state, work): diff_fixture.build_layout2(os.path.join(root, f"{state}-{work}"),
                                                                  state == "dirty", work)
                        for state in ("clean", "dirty") for work in (False, True)}
        cls.scratch = os.path.join(root, "t")
        os.makedirs(cls.scratch)
        for name, text in diff_corpus_confirm.SCRATCH_FILES.items():
            with open(os.path.join(cls.scratch, name), "w", encoding="utf-8") as handle:
                handle.write(text)

    def ask(self, state, work, command, extra=None):
        """Return (refused, reason) for a command sent to the hook from the main clone or the work checkout."""
        fixture = self.fixtures[(state, work)]
        text = command.replace("@T@", self.scratch).replace("@P@", fixture["prod"])
        fixture = {**fixture, "env": {**fixture["env"], **(extra or {})}}
        return diff_gate.verdict(SCRIPTS, fixture, text)

    def test_the_fixtures_are_what_the_driver_makes(self):
        main, work = self.fixtures[("clean", False)], self.fixtures[("clean", True)]
        self.assertIn(os.path.join("home", "work", "prod", "001-export"), work["prod"])
        self.assertEqual(os.path.realpath(work["env"]["CLAUDE_PROJECT_DIR"]), work["prod"])
        self.assertTrue(os.path.isfile(os.path.join(main["specs"], "prod", ".layout")))


class DifferentialCorpus(Fixtures):
    """The rows of the gate's differential corpus."""

    def rows(self):
        """Return the rows of the differential corpus this platform can send."""
        with open(os.path.join(HERE, "expected.json"), encoding="utf-8") as handle:
            rows = [row for row in json.load(handle) if os.name != "nt" or "\\" not in row["cmd"]
                    and "@T@" not in row["cmd"] and "@P@" not in row["cmd"]]
        self.assertGreater(len(rows), 500)
        return rows

    def same_verdicts(self, part):
        """Send every PARTS-th row, from PART, from both places: the verdicts must be the same."""
        rows = self.rows()
        mine = rows[part::PARTS]
        self.assertTrue(mine)

        def both(row):
            """Return (row, the main clone's refusal, the work checkout's)."""
            return (row, self.ask(row["fixture"], False, row["cmd"]), self.ask(row["fixture"], True, row["cmd"]))
        with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
            results = list(pool.map(both, mine))
        wrong = [f"{row['cmd']!r}: main clone {main[0]} ({main[1][:100]!r}), work checkout {work[0]} "
                 f"({work[1][:100]!r})" for row, main, work in results
                 if main[0] != work[0] and not (work[0] and not main[0] and any(mark in work[1] for mark in STRICTER))]
        self.assertEqual(wrong, [], f"{len(wrong)} of {len(mine)}:\n" + "\n".join(wrong[:40]))

    def test_each_row_gets_the_same_verdict_in_a_work_checkout_as_in_the_main_clone_part_1(self):
        self.same_verdicts(0)

    def test_each_row_gets_the_same_verdict_in_a_work_checkout_as_in_the_main_clone_part_2(self):
        self.same_verdicts(1)

    def test_each_row_gets_the_same_verdict_in_a_work_checkout_as_in_the_main_clone_part_3(self):
        self.same_verdicts(2)

    def test_each_row_gets_the_same_verdict_in_a_work_checkout_as_in_the_main_clone_part_4(self):
        self.same_verdicts(3)

    def test_the_four_parts_are_every_row_once(self):
        rows = self.rows()
        self.assertEqual(sum(len(rows[part::PARTS]) for part in range(PARTS)), len(rows))


class PlainCorpus(Fixtures):
    """The ordinary commands of the plain corpus, as a loop-branch session and as a marked item session."""

    def places(self, work):
        """Return the place words of the corpus for one cell."""
        fixture = self.fixtures[("clean", work)]
        specs, home = fixture["specs"], fixture["env"]["ENGINEERING_LOOP_HOME"]
        folder = os.path.join(specs, "prod")
        return {"__SPECS__": specs, "__SPECFILE__": os.path.join(folder, "release-1", "001-export", "spec.md"),
                "__FOLDER__": folder, "__HOME__": home, "__STATUS__": os.path.join(folder, "release-1", "status.json"),
                "__SCRIPTS__": SCRIPTS}

    def test_each_ordinary_command_gets_the_same_verdict_in_a_work_checkout(self):
        every = commands()
        self.assertGreaterEqual(len(every), 200)
        for kind, extra in (("loop-branch session", {}), ("item session", {gate_unread.ITEM_SESSION: "1"})):
            def both(command):
                """Return (command, the main clone's refusal, the work checkout's)."""
                answers = []
                for work in (False, True):
                    text = command
                    for word, path in self.places(work).items():
                        text = text.replace(word, path)
                    answers.append(self.ask("clean", work, text, extra))
                return command, answers[0], answers[1]
            with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
                results = list(pool.map(both, every))
            wrong = [f"{command!r}: main clone {main[0]} ({main[1][:100]!r}), work checkout {work[0]} "
                     f"({work[1][:100]!r})" for command, main, work in results
                     if main[0] != work[0] and not (work[0] and not main[0] and any(mark in work[1] for mark in STRICTER))]
            self.assertEqual(wrong, [], f"{kind}: {len(wrong)} of {len(every)}:\n" + "\n".join(wrong[:40]))


if __name__ == "__main__":
    unittest.main()
