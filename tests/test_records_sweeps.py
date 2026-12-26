"""A full run with its records inside the project, and commands let loose in the whole tree: nine at each of three stages.
What the next steps go by is what the loop wrote, never what a sweep left there; and what they say is true."""
import json
import os
import shutil
import subprocess
import sys

from full_inside import FullInside
from helpers import SCRIPTS, SH, rmtree, stand_in
from test_full_walk import FAILED
from test_lean_lost import MIRROR, SWEEPS

sys.path.insert(0, SCRIPTS)
import records_witness  # noqa: E402
import records_witness_files  # noqa: E402
import verify_record_table  # noqa: E402

TRUSTED = ("single/top/tests-lock.json", "single/top/.run/run-log.jsonl", "release-1/approval.json",
           "single/top/claim", ".layout")
SAID_IN_VAIN = ("Traceback", "Errno", "Not set up")


class Sweeps(FullInside):
    """The walk to a stage, then each sweep from the same state."""

    def setUp(self):
        super().setUp()
        stand_in(self.env["PATH"].split(os.pathsep)[0], "rsync", MIRROR)

    def approved(self):
        """Have another split hold an approval, written as the approving step writes it."""
        path = os.path.join(self.project, "release-1", "approval.json")
        os.makedirs(os.path.dirname(path))
        text = json.dumps({"approved_by": "top person", "files": {"brief.md": "0" * 64}}, indent=2) + "\n"
        records_witness.write(self.env["ENGINEERING_LOOP_HOME"], path, text, "approve")

    def files(self):
        """Return {path: bytes} of the records a step believes that are there."""
        found = {}
        for name in TRUSTED:
            path = os.path.join(self.project, *name.split("/"))
            if os.path.isfile(path):
                with open(path, "rb") as handle:
                    found[name] = handle.read()
        return found

    def notes_there(self):
        """Return the paths of the notes people and agents wrote, the runs' working files left out."""
        return {os.path.join(top, name) for top, _, files in os.walk(self.specs) if ".run" not in top.split(os.sep)
                and ".git" not in top.split(os.sep) for name in files}

    def read(self, *names):
        """Return a file's bytes, or None."""
        path = os.path.join(*names)
        if not os.path.isfile(path):
            return None
        with open(path, "rb") as handle:
            return handle.read()

    def step(self, script, *words):
        """Run one step of the loop in the project; return (exit code, what it said)."""
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, script), *words], cwd=self.repo, text=True,
                              capture_output=True, encoding="utf-8", env={**os.environ, **self.env}, check=False)
        said = done.stdout + done.stderr
        for word in SAID_IN_VAIN:
            self.assertNotIn(word, said)
        return done.returncode, said

    def believed(self, kept, swept, commit, gone):
        """Assert that the next steps go by the records as they were."""
        self.gate('git commit -m "feat: [top] T01 top"')  # before any step of the loop has looked
        self.assertEqual(kept, self.files())
        first, said = self.step("collect_run_summary.py", "budget", self.top, "--runs", "80")
        self.assertEqual(first, 0, said)
        self.assertEqual(kept, self.files())
        self.assertEqual(commit, self.git("rev-parse", "HEAD", repo=self.specs))
        self.assertEqual(swept != kept or gone, "were put back" in said, said)
        for name in kept:
            if swept.get(name) != kept[name] and os.path.basename(name) in records_witness_files.TRUSTED:
                self.assertIn(os.path.basename(name), said)
        if "single/top/tests-lock.json" in kept:
            tests = json.loads(kept["single/top/tests-lock.json"])["tasks"]["T01"]["files"]
            same = all(self.read(self.repo, name) == self.tests[name] for name in tests)
            code, said = self.step("check_tests_locked.py", "verify-lock", self.top)
            self.assertEqual(code, 0 if same else 1, said)
            self.assertEqual(not same, "- tests locked:" in self.step("loop_gate.py", "check", "commit")[1])
        if self.table is not None:
            code, said = self.step("verify_record.py", "check", self.top)
            now = self.read(self.top, "verify.md")
            if code == 0:  # a pass is one of the table the verifier returned
                self.assertEqual(self.table, verify_record_table.row_digests(now.decode("utf-8")), said)
            else:
                self.assertIn("REFUSED", said)

    def swept(self):
        """Let every sweep loose from the state of now, and look at what is believed after each."""
        self.approved()
        names, kept, commit = self.notes_there(), self.files(), self.git("rev-parse", "HEAD", repo=self.specs)
        self.tests = {f"tests/{name}": self.read(self.repo, "tests", name)
                      for name in os.listdir(os.path.join(self.repo, "tests")) if name.endswith(".py")}
        text = self.read(self.top, "verify.md")
        self.table = verify_record_table.row_digests(text.decode("utf-8")) if text else None
        state = self.repo + "-state"
        shutil.copytree(self.repo, state, symlinks=True)
        self.addCleanup(rmtree, state)
        changed = 0
        for name, line in SWEEPS.items():
            with self.subTest(sweep=name):
                line = line.replace("slug", "top").replace("SLUG", "TOP")
                done = subprocess.run([SH, "-c", line], cwd=self.repo, capture_output=True, check=False,
                                      env={**os.environ, **self.env})
                self.assertEqual(done.returncode, 0, done.stderr)
                swept = self.files()
                changed += swept != kept
                self.believed(kept, swept, commit, bool(names - self.notes_there()))
            for one in os.listdir(self.repo):
                path = os.path.join(self.repo, one)
                rmtree(path) if os.path.isdir(path) else os.remove(path)
            shutil.copytree(state, self.repo, symlinks=True, dirs_exist_ok=True)
        self.assertGreaterEqual(changed, 7)  # the sweeps do reach the records


class Planned(Sweeps):
    """The plan written and reviewed, no code yet."""

    def test_nine_sweeps_after_the_plan(self):
        self.start()
        self.spec()
        self.plan()
        self.swept()


class Built(Sweeps):
    """The first task built, its tests locked and one of them corrected."""

    def test_nine_sweeps_after_the_first_task(self):
        self.start()
        self.spec()
        self.plan()
        self.baseline()
        self.first_task()
        self.swept()


class Verified(Sweeps):
    """The verifier's record written and sealed."""

    def test_nine_sweeps_after_the_verify_stage(self):
        self.start()
        self.spec()
        self.plan()
        self.baseline()
        self.first_task()
        self.verified(1, FAILED, 2)
        self.swept()


del Sweeps, FullInside  # the bases hold no test of their own
