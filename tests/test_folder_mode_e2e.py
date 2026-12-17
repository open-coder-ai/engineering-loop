"""FM-3: folder mode end to end, scripts only, no agent, in a plain folder with no git.

One small item goes through set, spec, plan, build, lock, verify, ship and the gate's stage-end check, each step by the
script's own folder form. Best-effort, as folder mode is: a change is found when a snapshot is compared, never refused
when it is written, and a missing or wrong anchor is a cannot-check (exit 2). Where a script misbehaves, the test that
shows it fails with a message naming the script; nothing here works around one.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import person_only, run_script

SPEC = ("# Spec 001: Export\n\n## Requirements\n| ID | Requirement | How it is tested |\n| --- | --- | --- |\n"
        "| R1 | When a user clicks Export, the system returns a CSV within 2 s | unit |\n")
PLAN = """# Plan 001: Export

## How it works today
- `src/export.py` holds the rows

## Decisions
| # | Decision | Options rejected | Why | Confidence | Architectural impact |
| --- | --- | --- | --- | --- | --- |
| D1 | stream rows | buffer | memory | high | no |

## Requirement coverage
| ID | Where | Tests to write |
| --- | --- | --- |
| R1 | src/export.py | unit: normal |

## Tasks
### T01: export
- Requirements: R1 · Approach sections: none · After: none
- Do: export the report
- Done when: python -m unittest tests.test_export
- Test files: tests/test_export.py · Interfaces: none
- Sizing: files [3: src/__init__.py, src/export.py, tests/test_export.py] · module [src] · public interface [no] \
· data or migration [no] · config or CI [no] → [small]
- Risk: normal · Checks: none
"""
TEST = ("import unittest\n\nfrom src import export\n\n\nclass Export(unittest.TestCase):\n"
        "    def test_csv(self):\n        self.assertEqual(export.export(), 'a,b')\n\n\nif __name__ == '__main__':\n"
        "    unittest.main()\n")
CODE = "def export():\n    return 'a,b'\n"
TABLE = ("## Every requirement\n\n| ID | Requirement | Tests that prove it | Ran and passed | Evidence | Result | Reason |\n"
         "|---|---|---|---|---|---|---|\n")
ROW = ("| R1 | - | tests/test_export.py | 1 passed | "
       "src/export.py | pass | |\n")
NOT_AN_ANCHOR = "1" * 64
HANDOFF = ["change.diff", "plan.md", "run-log.jsonl", "run-summary.md", "spec.md", "verify.md"]


def put(path, text):
    """Write a text file, making its folder."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as out:  # a hashed log keeps its bytes: no CRLF on Windows
        out.write(text)


def slurp(path):
    """Return a text file's content."""
    with open(path, encoding="utf-8") as source:
        return source.read()


class Pipeline(unittest.TestCase):
    """A plain folder with no git, and one method per stage that drives the real scripts and asserts they worked."""

    def setUp(self):
        """Make the folder with one source file, a loop home and a state folder outside it."""
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="el-fm3-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = os.path.join(self.tmp, "work")
        self.state = os.path.join(self.tmp, "state")
        self.specs_folder = os.path.join(self.tmp, "loop-specs")
        os.makedirs(self.specs_folder)
        self.parent = os.path.join(self.tmp, "checkouts")
        self.env = {"ENGINEERING_LOOP_HOME": os.path.join(self.tmp, "home")}
        self.spec = os.path.join(self.folder, "specs", "001-export")
        self.anchors = []  # (stage, snapshot number, head hash): what a person keeps after each stage end
        put(os.path.join(self.folder, "src", "export.py"), "rows = []\n")
        os.makedirs(self.parent)

    def run_in(self, name, *args):
        """Run a script from inside the project folder with the temporary loop home."""
        return run_script(name, *args, cwd=self.folder, env=self.env)

    def ok(self, name, *args, words=()):
        """Run a script, assert exit 0 with nothing on stderr and the words in stdout, and return stdout."""
        code, out, err = self.run_in(name, *args)
        self.assertEqual((code, err), (0, ""), f"{name} {' '.join(args[:2])}: {out}")
        for word in words:
            self.assertIn(word, out, f"{name} {' '.join(args[:2])}")
        return out

    def backend(self, *args):
        """Run folder_backend.py on the state folder; return (code, out, err)."""
        return run_script("folder_backend.py", "--state", self.state, *args, env=self.env)

    def head(self):
        """Return the head hash of the snapshot log, as the person would keep it."""
        code, out, err = self.backend("head")
        self.assertEqual((code, err), (0, ""), out)
        return out.strip()

    def stage_end(self, stage):
        """Take a snapshot at the end of a stage and keep its anchor; return the snapshot number."""
        code, out, err = self.backend("snapshot", self.folder)
        self.assertEqual((code, err), (0, ""), out)
        number = int(re.match(r"snapshot (\d+)", out).group(1))
        self.anchors.append((stage, number, self.head()))
        return number

    def anchor(self):
        """Return the newest anchor kept."""
        return self.anchors[-1][2]

    def entries(self):
        """Return the snapshot log's entries."""
        return [json.loads(line) for line in slurp(os.path.join(self.state, "log.jsonl")).splitlines()]

    def refused(self, result, *words):
        """Assert exit 2, one `error:` line on stderr holding the words, no traceback."""
        code, out, err = result
        self.assertEqual(code, 2, (out, err))
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertTrue(err.startswith("error: "), err)
        self.assertNotIn("Traceback", err)
        for word in words:
            self.assertIn(word, err)

    # ---- the stages

    def set_mode(self):
        """Step 1: loop_paths.py set --folder records folder mode and prints the best-effort notice."""
        out = self.ok("loop_paths.py", "set", "--folder", self.folder, "--state", self.state,
                      "--specs-folder", self.specs_folder,
                      words=("folder mode (best-effort)", "Keep the anchor"))
        self.assertIn("Limit:", out)
        self.assertFalse(os.path.exists(os.path.join(self.folder, ".git")))
        self.stage_end("set")

    def spec_stage(self):
        """Step 2, spec: spec.md is written in the spec folder; the next stage end snapshots it."""
        put(os.path.join(self.spec, "spec.md"), SPEC)

    def plan_stage(self):
        """Step 2, plan: coverage is checked in the folder, the plan review sealed, a stage-end snapshot kept."""
        put(os.path.join(self.spec, "plan.md"), PLAN)
        put(os.path.join(self.spec, ".run", "plan-review.json"),
            json.dumps({"tasks": [{"id": "T01"}], "findings": [], "verdict": "ok"}))
        self.ok("check_coverage.py", self.spec, "--seal")
        self.ok("check_coverage.py", self.spec, "--stage", "plan", "--repo", self.folder,
                words=("coverage: pass", "plan tasks: pass"))
        return self.stage_end("plan")

    def build_stage(self, base):
        """Step 2, build: the task's files are written; check_sizing, select_checks and check_task read the change."""
        put(os.path.join(self.folder, "tests", "test_export.py"), TEST)
        put(os.path.join(self.folder, "src", "__init__.py"), "")
        put(os.path.join(self.folder, "src", "export.py"), CODE)
        head = self.stage_end("build")
        plan = os.path.join(self.spec, "plan.md")
        out = self.ok("check_sizing.py", plan, "T01", "--base", str(base), "--head", str(head), "--repo", self.folder,
                      words=("declared 3, actual 3",))
        self.assertNotIn("not in the declared list", out)
        code, out, err = self.run_in("select_checks.py", "diff", "--repo", self.folder, "--base", str(base),
                                     "--head", str(head), "--plan", plan, "--task", "T01")
        # the dependency check needs git, so a folder-mode diff with a plan says so (exit 2) and never claims a pass
        self.assertEqual((code, err), (2, ""), out)
        self.assertIn("dependency check CANNOT CHECK", out)
        self.assertIn("folder mode", out)
        code, out, err = self.run_in("check_task.py", self.spec, "--task", "T01", "--base", str(base), "--head",
                                     str(head), "--repo", self.folder)
        self.assertEqual(code, 2, out + err)
        self.assertIn("tool-configs: error", out)
        self.assertIn("task T01: not passed", out)
        self.assertNotIn("Traceback", out + err)
        return head

    def lock_stage(self):
        """Step 3: the tests are locked by sha256 in the folder; the lock takes the stage-end snapshot itself."""
        out = self.ok("check_tests_locked.py", "lock", self.spec, "--task", "T01", "--folder", self.folder,
                      "--also", "tests/test_export.py", words=("tests locked: T01 holds 1 file(s)",))
        self.assertIn("keep the head above as your anchor", out)
        self.assertTrue(os.path.isfile(os.path.join(self.spec, "tests-lock.json")))
        self.anchors.append(("lock", len(self.entries()), self.head()))

    def verify_lock(self, anchor=None):
        """Run verify-lock in folder mode with the anchor kept (or none, when `anchor` is the empty string)."""
        extra = ["--anchor", anchor or self.anchor()] if anchor != "" else []
        return self.run_in("check_tests_locked.py", "verify-lock", self.spec, "--folder", self.folder, *extra)

    def verify_stage(self):
        """Step 4: verify in a copied snapshot with the kept anchor, then stamp and check the record; returns the
        snapshot number the record is about."""
        number = self.stage_end("verify")
        out = self.ok("verify_checkout.py", "prepare", "--folder", self.folder, "--into", self.parent,
                      "--anchor", self.anchor(), words=(f"snapshot: {number}",))
        checkout = re.search(r"^checkout: (.+)$", out, re.MULTILINE).group(1)
        self.assertNotEqual(os.path.realpath(checkout), self.folder)
        self.assertTrue(os.path.isfile(os.path.join(checkout, "src", "export.py")))
        code, out, err = run_script("verify_checkout.py", "status", checkout, env=self.env)
        self.assertEqual((code, err), (0, ""), out)
        code, out, err = run_script("folder_backend.py", "--state", self.state, "verify", "--anchor", self.anchor(),
                                    env=self.env)
        self.assertEqual((code, err), (0, ""), out)
        # the tests run in the copy, never in the live folder
        done = subprocess.run([sys.executable, "-m", "unittest", "tests.test_export"], cwd=checkout,
                              capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        stamp = self.ok("verify_record.py", "stamp-folder", self.spec, "--folder", self.folder,
                        "--anchor", self.anchor(), words=(f"Snapshot verified: {number}", "local run"))
        self.assertNotRegex(stamp, r"\bCI\b")
        put(os.path.join(self.spec, "verify.md"), f"# Verify\n\n{stamp.strip()}\n\n{TABLE}{ROW}")
        self.ok("verify_record.py", "seal", self.spec)
        self.ok("verify_record.py", "check-folder", self.spec, "--folder", self.folder, "--anchor", self.anchor(),
                "--merge", words=("local run",))
        self.ok("verify_checkout.py", "clean", checkout)
        self.assertFalse(os.path.exists(checkout))
        return number

    def ship_stage(self, base):
        """Step 5: the run summary and kept run log are written, then ship writes the handoff folder."""
        self.ok("collect_run_summary.py", "record", self.spec, "stage", "--stage", "ship", "--repo", self.folder)
        self.ok("collect_run_summary.py", "write", self.spec)
        return self.run_in("keep_run_log.py", self.spec, "--folder", self.folder, "--base", str(base),
                           "--anchor", self.anchor())

    def gate_stage(self, anchor=None):
        """Step 6: the gate's stage-end check on the snapshot store."""
        return self.run_in("loop_gate.py", "check", "snapshot", "--folder", self.folder,
                           *(["--anchor", anchor or self.anchor()] if anchor != "" else []))

    def through_build(self):
        """Run set, spec, plan and build; return (plan snapshot, build snapshot)."""
        self.set_mode()
        self.spec_stage()
        base = self.plan_stage()
        return base, self.build_stage(base)

    def through_verify(self):
        """Run every stage up to and including verify; return (plan snapshot, verify snapshot)."""
        base, _ = self.through_build()
        self.lock_stage()
        return base, self.verify_stage()


class HappyPath(Pipeline):
    """One item goes through every stage and ships."""

    @person_only
    def test_every_stage_runs_and_the_handoff_folder_holds_the_change(self):
        base, number = self.through_verify()
        code, out, err = self.ship_stage(base)
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("handoff:", out)
        target = os.path.join(self.spec, "handoff")
        self.assertEqual(sorted(os.listdir(target)), HANDOFF)
        for name in ("spec.md", "plan.md", "verify.md", "run-summary.md"):
            self.assertEqual(slurp(os.path.join(target, name)), slurp(os.path.join(self.spec, name)), name)
        diff = slurp(os.path.join(target, "change.diff"))
        self.assertIn("diff --git a/src/export.py b/src/export.py", diff)
        self.assertIn("diff --git a/tests/test_export.py b/tests/test_export.py", diff)
        self.assertIn("+    return 'a,b'", diff)
        self.assertNotIn("specs/001-export/handoff", diff)  # the handoff does not carry itself
        self.assertEqual(code, 0)
        self.assertGreater(number, base)

    @person_only
    def test_the_gate_stage_end_check_is_clean_after_ship(self):
        base, _ = self.through_verify()
        self.assertEqual(self.ship_stage(base)[0], 0)
        code, out, err = self.gate_stage()
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("pass: the store reaches the anchor", out)

    @person_only
    def test_the_anchor_chain_links_every_stage_end_in_order(self):
        self.through_verify()
        entries, kept = self.entries(), self.anchors
        self.assertEqual([stage for stage, _, _ in kept], ["set", "plan", "build", "lock", "verify"])
        self.assertEqual([entry["n"] for entry in entries], list(range(1, len(entries) + 1)))
        self.assertEqual(entries[0]["prev"], "0" * 64)
        heads = [head for _, _, head in kept]
        self.assertEqual(len(set(heads)), len(heads), "every stage end moves the head")
        numbers = [number for _, number, _ in kept]
        self.assertEqual(numbers, sorted(numbers))
        for stage, number, head in kept:
            code, out, err = self.backend("verify", "--anchor", head)
            self.assertEqual((code, err), (0, ""), f"{stage}: {out}")
            self.assertIn(f"anchor reached at snapshot {number}", out, stage)
        self.assertEqual(entries[kept[3][1] - 1].get("label"), "tests lock")

    @person_only
    def test_each_anchor_kept_earlier_still_verifies_after_later_stages(self):
        self.through_verify()
        for stage, _, head in self.anchors:
            self.assertEqual(self.run_in("loop_paths.py", "folder-check", "--folder", self.folder, "--anchor",
                                         head)[0], 0, stage)

    @person_only
    def test_no_git_is_made_anywhere_in_the_run(self):
        base, _ = self.through_verify()
        self.assertEqual(self.ship_stage(base)[0], 0)
        for top, folders, names in os.walk(self.tmp):
            self.assertNotIn(".git", folders + names, top)


class Detection(Pipeline):
    """A change between two stages is reported at the next stage end; nothing is refused when it is written."""

    @person_only
    def test_a_file_changed_after_build_is_reported_at_the_next_stage_end(self):
        _, build = self.through_build()
        put(os.path.join(self.folder, "src", "export.py"), CODE + "# changed between stages\n")  # not refused
        put(os.path.join(self.folder, "src", "extra.py"), "x = 1\n")
        put(os.path.join(self.folder, "auth", "login.py"), "x = 1\n")
        later = self.stage_end("lock")
        code, out, err = self.backend("changed", str(build), str(later))
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("src/export.py", out)
        self.assertIn("src/extra.py", out)
        sizing = self.ok("check_sizing.py", os.path.join(self.spec, "plan.md"), "T01", "--base", str(build),
                         "--head", str(later), "--repo", self.folder)
        self.assertIn("src/extra.py", sizing)
        code, out, err = self.run_in("select_checks.py", "diff", "--repo", self.folder, "--base", str(build),
                                     "--head", str(later))
        self.assertEqual(code, 0, out + err)  # a detection that is reported, not a refusal: no plan, so exit 0
        self.assertIn("changed file auth/login.py", out)

    @person_only
    def test_a_file_changed_after_the_last_snapshot_is_found_when_the_live_folder_is_compared(self):
        _, build = self.through_build()
        put(os.path.join(self.folder, "src", "export.py"), CODE + "api_key = 'x'\n")
        out = self.ok("select_checks.py", "diff", "--repo", self.folder, "--base", str(build),
                      words=("src/export.py adds: api_key = 'x'",))
        self.assertIn("security", out)

    @person_only
    def test_a_change_made_and_put_back_between_snapshots_is_not_seen(self):
        _, build = self.through_build()
        put(os.path.join(self.folder, "src", "export.py"), CODE + "# gone again\n")
        put(os.path.join(self.folder, "src", "export.py"), CODE)
        later = self.stage_end("lock")
        code, out, err = self.backend("changed", str(build), str(later))
        self.assertEqual((code, err), (0, ""), out)
        self.assertNotIn("export.py", out)

    @person_only
    def test_a_file_written_between_stages_is_listed_in_the_gate_chain_without_a_refusal(self):
        self.through_build()
        self.lock_stage()
        put(os.path.join(self.folder, "src", "export.py"), CODE + "# edited after the lock\n")
        self.verify_stage()
        code, out, err = self.gate_stage()
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("pass:", out)


class LockedTests(Pipeline):
    """A test file edited after the lock is caught at verify."""

    @person_only
    def test_unchanged_tests_verify_clean(self):
        self.through_build()
        self.lock_stage()
        self.stage_end("verify")
        code, out, err = self.verify_lock()
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("1 locked file(s) unchanged", out)

    @person_only
    def test_a_test_file_edited_after_the_lock_is_caught_at_verify(self):
        self.through_build()
        self.lock_stage()
        put(os.path.join(self.folder, "tests", "test_export.py"), TEST.replace("'a,b'", "export.export()"))
        self.stage_end("verify")
        code, out, err = self.verify_lock()
        self.assertEqual(code, 1, out + err)
        self.assertIn("CHANGED", out)
        self.assertIn("tests/test_export.py", out)

    @person_only
    def test_a_test_file_edited_after_the_lock_is_caught_even_before_the_next_snapshot(self):
        self.through_build()
        self.lock_stage()
        put(os.path.join(self.folder, "tests", "test_export.py"), TEST + "# weakened\n")
        code, out, err = self.verify_lock()
        self.assertEqual(code, 1, out + err)
        self.assertIn("tests/test_export.py", out)

    @person_only
    def test_a_verify_record_written_before_the_edit_is_stale_for_the_new_snapshot(self):
        self.through_verify()
        put(os.path.join(self.folder, "tests", "test_export.py"), TEST + "# weakened\n")
        self.stage_end("later")
        code, out, err = self.run_in("verify_record.py", "check-folder", self.spec, "--folder", self.folder,
                                     "--anchor", self.anchor())
        self.assertEqual(code, 1, out + err)
        self.assertIn("now at snapshot", out)


class MissingAnchor(Pipeline):
    """A missing or wrong anchor is a cannot-check (exit 2, one `error:` line), never a pass."""

    def setUp(self):
        """Run every stage up to verify, so each command has a store to refuse."""
        super().setUp()
        self.through_verify()

    @person_only
    def test_verify_lock_without_an_anchor_cannot_check(self):
        self.refused(self.verify_lock(""), "anchor")

    @person_only
    def test_verify_lock_with_a_wrong_anchor_cannot_check(self):
        self.refused(self.verify_lock(NOT_AN_ANCHOR), "anchor")

    @person_only
    def test_prepare_without_an_anchor_cannot_check_and_makes_no_checkout(self):
        before = os.listdir(self.parent)
        self.refused(self.run_in("verify_checkout.py", "prepare", "--folder", self.folder, "--into", self.parent),
                     "anchor")
        self.assertEqual(os.listdir(self.parent), before)

    @person_only
    def test_prepare_with_a_wrong_anchor_cannot_check(self):
        self.refused(self.run_in("verify_checkout.py", "prepare", "--folder", self.folder, "--into", self.parent,
                                 "--anchor", NOT_AN_ANCHOR), "anchor")

    @person_only
    def test_stamp_and_check_without_an_anchor_cannot_check(self):
        for command in ("stamp-folder", "check-folder"):
            self.refused(self.run_in("verify_record.py", command, self.spec, "--folder", self.folder), "anchor")

    @person_only
    def test_check_with_a_wrong_anchor_cannot_check(self):
        self.refused(self.run_in("verify_record.py", "check-folder", self.spec, "--folder", self.folder,
                                 "--anchor", NOT_AN_ANCHOR), "anchor")

    @person_only
    def test_folder_check_without_or_with_a_wrong_anchor_cannot_check(self):
        self.refused(self.run_in("loop_paths.py", "folder-check", "--folder", self.folder), "anchor")
        self.refused(self.run_in("loop_paths.py", "folder-check", "--folder", self.folder, "--anchor",
                                 NOT_AN_ANCHOR), "anchor")

    @person_only
    def test_ship_without_an_anchor_cannot_check_and_writes_no_handoff(self):
        code, _, err = self.run_in("keep_run_log.py", self.spec, "--folder", self.folder, "--base", "1")
        self.assertEqual(code, 2, err)
        self.assertIn("--anchor", err)
        self.assertFalse(os.path.exists(os.path.join(self.spec, "handoff")))

    @person_only
    def test_ship_with_a_wrong_anchor_cannot_check_and_writes_no_handoff(self):
        code, _, err = self.run_in("keep_run_log.py", self.spec, "--folder", self.folder, "--base", "1",
                                   "--anchor", NOT_AN_ANCHOR)
        self.assertEqual(code, 2, err)
        self.assertNotIn("Traceback", err)
        self.assertFalse(os.path.exists(os.path.join(self.spec, "handoff")))

    @person_only
    def test_the_gate_stage_end_check_without_an_anchor_cannot_check(self):
        self.refused(self.gate_stage(""), "anchor")

    @person_only
    def test_the_gate_stage_end_check_with_a_wrong_anchor_cannot_check(self):
        self.refused(self.gate_stage(NOT_AN_ANCHOR), "anchor")

    @person_only
    def test_a_dropped_newest_entry_is_a_cannot_check_against_the_kept_anchor(self):
        path = os.path.join(self.state, "log.jsonl")
        lines = slurp(path).splitlines(True)
        put(path, "".join(lines[:-1]))
        self.refused(self.gate_stage(), "anchor")
        self.refused(self.verify_lock(), "anchor")


if __name__ == "__main__":
    unittest.main()
