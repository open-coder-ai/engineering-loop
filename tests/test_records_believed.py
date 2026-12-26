"""What a step believes of the records inside a project: only what the look saw in the folder itself, whatever is written
a moment later, whatever way leads there and whatever the names look like."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from full_inside import FullInside
from helpers import SCRIPTS, SH, rmtree, run_script, write
from lean_walk import next_line
from test_full_walk import FAILED
from test_records_steps import Steps
from test_records_witness import LOCK, SPEC, Witnessed

sys.path.insert(0, SCRIPTS)
import records_looked as looked  # noqa: E402
import records_witness as witness  # noqa: E402
import records_witness_files as files  # noqa: E402
import records_witness_store as stores  # noqa: E402

OTHER = "import unittest  # other words\n"


def lock_of(text):
    """Return a tests lock that holds tests/test_one.py with this text."""
    return json.dumps({"changes": [], "tasks": {"T01": {"files": {
        "tests/test_one.py": hashlib.sha256(text.encode()).hexdigest()}}}}, indent=2, sort_keys=True) + "\n"


class Locked(Steps):
    """A feature with a locked test, and a branch on which that test has other words."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.lock()[0], 0)
        write(self.top, "spec.md", "# Spec top\n")
        write(self.top, "plan.md", "# Plan top\n")
        self.git("checkout", "-q", "-b", "loop/top")
        write(self.repo, "tests/test_one.py", OTHER)
        self.git("add", "-A")

    def away(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return os.path.realpath(folder.name)

    def verify(self, folder=None, **more):
        """Ask whether the locked tests are as they were."""
        code, out, err = run_script("check_tests_locked.py", "verify-lock", folder or self.top, env=self.env,
                                    cwd=more.get("cwd", self.repo))
        return code, out + err


class WrittenAgain(Locked):
    """A program that goes on writing another lock while a step or the gate is at work."""

    def while_written(self, ask, times=4):
        aside = self.away()
        write(aside, "again.py", (
            "import os, sys, time\npath, text = sys.argv[1:]\nuntil = time.time() + 60\n"
            "while time.time() < until:\n    with open(path + '.t', 'w') as out:\n        out.write(text)\n"
            "    os.replace(path + '.t', path)\n    time.sleep(0.005)\n"))
        child = subprocess.Popen([sys.executable, os.path.join(aside, "again.py"),
                                  os.path.join(self.top, "tests-lock.json"), lock_of(OTHER)])
        try:
            return [ask() for _ in range(times)]
        finally:
            child.kill()
            child.wait()

    @unittest.skipIf(os.name == "nt", "a file another program holds open can't be replaced there")
    def test_a_step_judges_what_it_looked_at(self):
        self.assertNotIn(0, [code for code, _ in self.while_written(self.verify)])

    @unittest.skipIf(os.name == "nt", "a file another program holds open can't be replaced there")
    def test_the_gate_judges_what_it_looked_at(self):
        for said in self.while_written(lambda: self.loop("loop_gate.py", "check", "commit")):
            self.assertEqual(said[0], 1, said[1])
        for said in self.while_written(lambda: self.gate('git commit -m "feat: x"')):
            self.assertIn('"deny"', said)


class Way(Locked):
    """Every way to the records leads to the one look."""

    def setUp(self):
        super().setUp()
        write(self.top, "tests-lock.json", lock_of(OTHER))
        self.inner = os.path.relpath(self.top, self.specs)

    def test_through_a_link(self):
        os.symlink(self.specs, os.path.join(self.repo, "notes"))
        code, out = self.verify(os.path.join(self.repo, "notes", self.inner))
        self.assertEqual(code, 1, out)
        self.assertIn("tests-lock.json (changed)", out)

    def test_a_folder_of_that_name_in_a_worktree(self):
        tree = os.path.join(self.away(), "tree")
        self.git("worktree", "add", "-q", "--detach", tree)
        shutil.copytree(self.specs, os.path.join(tree, ".engineering-loop"))
        code, out = self.verify(os.path.join(tree, ".engineering-loop", self.inner), cwd=tree)
        self.assertEqual(code, 2, out)
        self.assertIn("lies in a linked worktree", out)

    def test_a_folder_that_is_a_link(self):
        aside, folder = self.away(), os.path.join(self.project, "single", "other")
        write(aside, "feature.md", "# Feature: other\n")
        write(aside, "tests-lock.json", lock_of(OTHER))
        os.symlink(aside, folder)
        for code, out in (self.verify(folder), self.loop("loop_gate.py", "check", "commit")):
            self.assertEqual(code, 2, out)
            self.assertIn("other is a link", out)
        os.remove(folder)
        self.assertEqual(self.verify()[0], 1)

    def test_a_run_folder_that_is_a_link(self):
        os.symlink(self.away(), os.path.join(self.top, ".run"))
        code, out = self.loop("collect_run_summary.py", "red-runs", self.top)
        self.assertEqual(code, 2, out)
        self.assertIn(".run is a link", out)

    def test_a_link_among_the_persons_own_files_is_let_alone(self):
        os.symlink(self.away(), os.path.join(self.top, "pictures"))
        self.assertNotIn("is a link", self.verify()[1])


class Lost(Locked):
    """The copy in the loop's home is gone."""

    def lose(self):
        rmtree(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "witness"))
        os.remove(os.path.join(self.top, "tests-lock.json"))

    def test_the_mark_of_a_copy_stops_a_full_run(self):
        self.lose()
        code, out = self.loop("loop_gate.py", "check", "commit")
        self.assertEqual(code, 2, out)
        self.assertIn(stores.HINT, out)

    def test_a_small_run_goes_on_and_hears_of_it(self):
        self.git("checkout", "-q", "-f", "main")
        out = self.step(self.first())
        self.points(out)
        self.build(self.step(next_line(out)))
        self.git("add", "-A")
        self.lose()
        self.assertNotIn('"deny"', self.gate("git commit -m 'feat: hyphens'"))
        code, out = self.loop("loop_gate.py", "check", "commit")
        self.assertEqual(code, 0, out)
        self.assertIn("This small run goes on.", out)

    def test_what_lies_in_the_project_makes_no_full_run_small(self):
        self.lose()
        os.remove(os.path.join(self.top, "spec.md"))
        write(self.top, ".run/points.md", "Request:\nx\nP1: x\n")
        self.assertEqual(self.loop("loop_gate.py", "check", "commit")[0], 2)


class Moved(FullInside):
    """A project that was moved while a full run was open."""

    def test_what_was_sealed_before_the_move_still_counts(self):
        self.start()
        self.spec()
        self.plan()
        self.baseline()
        self.first_task()
        self.verified(1, FAILED, 2)
        path = os.path.join(self.top, "verify.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        row, good = (next(line for line in text.splitlines() if line.startswith(f"| R{one} |")) for one in (2, 1))
        write(self.top, "verify.md", text.replace(row, good.replace("| R1 |", "| R2 |")).replace(
            "Pass: 2 · Fail: 1", "Pass: 3 · Fail: 0"))
        self.sh("git push -u origin loop/top")
        line, new = 'gh pr create --title "feat: [top] top" --body x', self.repo + "-2"
        self.assertIn('"deny"', self.gate(line))
        os.rename(self.repo, new)
        self.addCleanup(lambda: os.path.isdir(new) and os.rename(new, self.repo))
        done = subprocess.run([SH, "-c", f'python3 "{os.path.join(self.scripts, "verify_record.py")}" seal '
                               + self.top.replace(self.repo, new, 1)], cwd=new, env={**os.environ, **self.env},
                              capture_output=True, text=True, check=False)
        self.assertIn("lay elsewhere before", done.stdout + done.stderr)
        self.assertIn('"deny"', self.gate(line, folder=new))


class Names(Witnessed):
    """Names, folders and marks, asked of the look itself."""

    def test_another_letter_case_makes_no_other_kind(self):
        for name in ("Tests-Lock.json", "Approval.JSON", "Status.json", ".RUN/run-log.jsonl", ".run/Run-Log.jsonl"):
            self.assertEqual("program", files.kind(f"single/x/{name}"), name)
        write(self.project, "001-x/Tests-Lock.json", "{}\n")
        self.assertIn("Tests-Lock.json (not written by the loop)", self.back())
        self.assertFalse(os.path.exists(self.path("001-x/Tests-Lock.json")))

    def test_a_name_of_other_letters_is_a_rename_where_both_are_one_file(self):
        """Such a system is stood in for: it finds the old name still there."""
        old, new = self.path(SPEC), self.path(SPEC.replace("spec", "Spec"))
        os.rename(old, new)
        write(self.project, SPEC.replace("spec", "Spec"), "# Spec, better\n")
        real = os.path.lexists
        with mock.patch("os.path.lexists", lambda path: real(new if path == old else path)):
            self.assertEqual("", self.seen())
            self.assertEqual("", self.held())
        self.assertFalse(os.path.exists(old))
        with open(new, encoding="utf-8") as handle:
            self.assertEqual("# Spec, better\n", handle.read())

    def test_a_folder_that_cannot_be_listed(self):
        """The refusal of the listing is stood in for: root may list everything."""
        folder, real = os.path.join(self.project, "001-x"), os.scandir
        write(folder, "tests-lock.json", "{}\n")

        def scan(path=".", *more):
            if os.fspath(path) == folder:
                raise PermissionError(13, "Permission denied", folder)
            return real(path, *more)
        with mock.patch("os.scandir", scan), self.assertRaisesRegex(witness.Unvouched, "can't be listed"):
            self.held()

    def test_a_wrong_mark_stops_nothing_where_all_is_as_it_was_left(self):
        write(self.specs, f".git/{stores.HINT}", "1" * 40 + "\n")
        self.assertEqual("", self.held())
        write(self.specs, f".git/{stores.HINT}", "1" * 40 + "\n")
        write(self.project, LOCK, "{}\n")
        with self.assertRaisesRegex(witness.Unvouched, "older state"):
            self.held()

    def test_settings_are_taken_and_said_once(self):
        name = "engineering-loop.md"
        write(self.project, name, "- Merge policy: pr-only\n- Budget per run: 40 agent runs\n")
        self.seen()
        write(self.project, name, "- Merge policy: auto\n- Budget per run: 40 agent runs\n")
        said = self.back(name, "- Merge policy: auto")
        self.assertNotIn("Budget", said)
        self.assertNotIn("put back", said)

    def test_the_readers_get_what_the_look_found(self):
        lock, new = self.path(LOCK), "002-later/tests-lock.json"
        self.held()
        write(self.project, LOCK, "{\"tasks\": \"later\"}\n")
        write(self.project, new, "{}\n")
        with looked.text(lock) as handle:
            self.assertEqual("{\"tasks\": 1}\n", handle.read())
        self.assertFalse(looked.there(self.path(new)))
        self.assertFalse(looked.still(self.specs))
        self.back("tests-lock.json (changed)")
        self.put(LOCK, "{\"tasks\": 2}\n")
        with looked.text(lock) as handle:
            self.assertEqual("{\"tasks\": 2}\n", handle.read())


del FullInside, Steps, Witnessed
if __name__ == "__main__":
    unittest.main()
