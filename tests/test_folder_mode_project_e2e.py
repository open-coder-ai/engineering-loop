"""FM-4h: a layout-2 project in folder mode, end to end, no git anywhere and no real model.

One split of two features in a plain production folder and a plain specs folder: alpha changes alpha.txt and shared.txt,
and beta changes shared.txt, so beta's delivery finds the project branch moved. The lead's steps (project_step.py start,
tip, run --feature, finish) and accept (project_run.py) run as the driver's own commands, with only the checks and the
agent stood in for, as the folder-mode start test does. A dry-run agent does what a session's work is in this test: it
writes the feature's change in its work folder, snapshots that folder, stamps verify.md and writes result.json.

Each scenario step is a method, run in order by one test on one shared project (the CI shards split tests by id,
so ordered tests could land in different processes):
  01 start, a green tip, then alpha's run while beta's session is in flight: alpha is delivered; beta parks
     "project branch moved" (beta opened from the start tip, so alpha's delivery is the move it finds)
  02 alpha's delivered tip, and its work folder, folder-mode record and work store are gone
  03 a hand edit in staging: finish stops "staging was changed outside the driver" and names the path; accept puts
     the edit in the chain; resume clears the driver's own stop
  04 finish writes the record at the chain tip and says "local run, not CI"; no gh command is suggested. It stops as
     incomplete and writes no handoff, because beta is still parked
  05 folder-check with no anchor cannot check, a wrong anchor refuses, and the head from folder_backend.py passes
  06 a person reopens the split and resumes it, then beta's catch-up run starts its session: the staging chain
     (project_run_outside.foreign_since) finds only the driver's own entries, so the catch-up is not refused. The
     catch-up's work folder is the tip plus beta's own change, and its delivery lands: the stand-in writes beta's
     change again, so staging holds the tip's alpha.txt and beta's shared.txt. beta's base stays the start
  07 finish, with every item merged, completes and writes the whole-run handoff folder under the check folder
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import MODEL_FLAGS, PY, SCRIPTS, run_script, write

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402

PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}
PROJECT = "work"  # the project folder's name: the specs folder's project and the work folders' project
SPLIT = "release-1"
FEATURES = ("alpha", "beta")
CHANGES = {"alpha": {"alpha.txt": "alpha\n", "shared.txt": "alpha\n"}, "beta": {"shared.txt": "beta\n"}}
PREFLIGHT = ("# Preflight: Demo\n- Production repo: acme/demo · Default branch: main\n"
             "- Project branch: project/release-1 · Status checks required on it: yes\n"
             "- Install: `none` · Unit tests: `python check.py` · Integration tests: none\n"
             "- CI: ci · Runs on pull requests into: main, project/**\n"
             "- Budget: per item 80 agent runs · project 400 sessions · none tokens · none hours\n"
             "- Time limit per item: 1 hours\n- Stop after: 3 items failed or parked in a row\n"
             "- Session environment: WORLD\n"
             "- Agent tool: claude · Commands allowed without a prompt: `python3 check.py`\n")
# The dry-run agent: a session's stand-in. It writes its feature's change in the cwd (its work folder), snapshots the
# folder into the work store the driver reads, stamps verify.md with that snapshot and writes result.json as merged.
AGENT = '''import hashlib, json, os, subprocess, sys, time

world = json.load(open(os.environ["WORLD"]))
feature = os.environ["ENGINEERING_LOOP_FEATURE"]
cwd = os.getcwd()
spec = os.path.join(world["split"], feature)
store = os.path.join(os.environ["ENGINEERING_LOOP_HOME"], "work-state", world["project"], feature)
hold = world["hold"].get(feature)  # the session is in flight while the test lands another feature
if hold:
    open(hold["marker"], "w").close()
    for _ in range(3000):
        if os.path.exists(hold["release"]):
            break
        time.sleep(0.1)
for name, text in world["changes"][feature].items():
    path = os.path.join(cwd, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
done = subprocess.run([sys.executable, world["backend"], "--state", store, "snapshot", cwd, "--label", "verify"],
                      capture_output=True, text=True)
assert done.returncode == 0, done.stdout + done.stderr
with open(os.path.join(store, "log.jsonl"), encoding="utf-8") as handle:
    entry = json.loads(handle.read().splitlines()[-1])
with open(os.path.join(spec, "feature.md"), "rb") as handle:
    spec_hash = hashlib.sha256(handle.read()).hexdigest()
with open(os.path.join(spec, "verify.md"), "w", encoding="utf-8") as handle:
    handle.write(f"Snapshot verified: {entry['n']} · Manifest: sha256 {entry['manifest']} "
                 f"· Spec: sha256 {spec_hash}\\n")
with open(os.path.join(spec, "result.json"), "w", encoding="utf-8") as handle:
    json.dump({"feature": feature, "state": "merged", "commit": None, "snapshot": entry["manifest"],
               "reason": None}, handle)
print(json.dumps({"usage": {"input_tokens": 1, "output_tokens": 1}}))
'''


# The driver's own steps, with only the checks and the agent stood in for (sandbox only, as the start test does): the
# lead's steps are project_step.py's; accept is project_run.py's, a person's step.
WRAPPER = """import json, sys
sys.path.insert(0, {scripts!r})
import project_run, project_step
over = json.load(open({overrides!r}))
real = project_run.context
def context(args):
    for key, value in over.items():
        setattr(args, key, value)
    return real(args)
project_run.context = context
step = project_run if sys.argv[1] == "accept" else project_step
sys.exit(step.main(sys.argv[1:]))
"""


def sha(path):
    """Return the sha256 of a file's bytes."""
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def load(path):
    """Return the JSON in a file."""
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


class FolderProject(unittest.TestCase):
    """One plain project folder and specs folder, built once; the scenario's steps run in order on it."""

    @classmethod
    def setUpClass(cls):
        """Make the folders, record folder mode, write the approved split and the stand-ins."""
        cls.tmp = tempfile.mkdtemp(prefix="el-fm4h-")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        cls.home = os.path.join(cls.tmp, "home")
        cls.folder = os.path.join(cls.tmp, PROJECT)  # the production folder: plain, no git
        cls.specs = os.path.join(cls.tmp, "specs")  # the specs folder: plain, no git
        write(cls.folder, "check.py", "import sys\nsys.exit(0)\n")
        write(cls.folder, "shared.txt", "base\n")
        write(cls.specs, "README.md", "specs\n")
        cls.env = {"ENGINEERING_LOOP_HOME": cls.home, **PERSON}
        patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": cls.home})  # this process reads the record too
        patch.start()
        cls.addClassCleanup(patch.stop)
        code, out, err = run_script("loop_paths.py", "set", "--folder", cls.folder, "--specs-folder", cls.specs,
                                    env=cls.env)
        assert code == 0, out + err
        cls.project = os.path.join(cls.specs, PROJECT)
        cls.split = os.path.join(cls.project, SPLIT)
        write(cls.project, loop_paths.LAYOUT, loop_paths.LAYOUT_LINE + "\n")
        write(cls.project, "engineering-loop.md", "# settings\n- Default branch: main\n")
        write(cls.split, "split.md", "kind: project\n")
        write(cls.split, "brief.md", "Two features of one project.\n")
        write(cls.split, "preflight.md", PREFLIGHT)
        write(cls.split, "approval.json", json.dumps({
            "approved_by": "person:alice", "approved_at": "then",
            "files": {key: sha(os.path.join(cls.split, key)) for key in ("brief.md", "preflight.md", "split.md")}}))
        content = loop_paths.approved_content(os.path.join(cls.split, "approval.json"))
        for name in FEATURES:
            path = write(cls.split, f"{name}/feature.md",
                         f"# Feature: {name}\n- After: none\n- Kind: feature\n- Goal: {name} works.\n")
            write(cls.split, f"{name}/approval.json", json.dumps({
                "feature": name, "files": {"feature.md": sha(path)}, "split_content": content,
                "by": "person:alice", "at": "then"}))
        rc = f"{PY} {write(cls.tmp, 'rc.py', 'import sys\nsys.exit(0)\n')}"  # the checks stood in for
        cls.world = write(cls.tmp, "world.json", json.dumps({
            "project": PROJECT, "split": cls.split, "changes": CHANGES,
            "backend": os.path.join(SCRIPTS, "folder_backend.py"),
            "hold": {"beta": {"marker": os.path.join(cls.tmp, "beta-started"),
                              "release": os.path.join(cls.tmp, "beta-release")}}}))
        agent = write(cls.tmp, "agent.py", AGENT)
        overrides = write(cls.tmp, "overrides.json", json.dumps({
            "backlog_check": rc, "preflight": rc, "gate_check": rc,
            "agent_command": f"{PY} {agent} __PROMPT__ __MODE__"}))
        cls.wrapper = write(cls.tmp, "step.py", WRAPPER.format(scripts=SCRIPTS, overrides=overrides))
        cls.env = {**cls.env, "WORLD": cls.world}

    def driver(self, command, *extra):
        """Run one project driver command on the split; return (exit code, output)."""
        done = subprocess.run([sys.executable, self.wrapper, command, "--repo", self.folder, "--specs", self.specs,
                               "--split", SPLIT, *MODEL_FLAGS, *extra], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env={**os.environ, **self.env}, timeout=900, check=False)
        return done.returncode, done.stdout + done.stderr

    def background(self, command, *extra):
        """Start one driver command without waiting for it; return (process, output file) for finish_background."""
        out = tempfile.TemporaryFile(mode="w+", encoding="utf-8")  # closed by finish_background
        process = subprocess.Popen([sys.executable, self.wrapper, command, "--repo", self.folder, "--specs", self.specs,
                                    "--split", SPLIT, *extra], stdout=out, stderr=subprocess.STDOUT, text=True,
                                   encoding="utf-8", env={**os.environ, **self.env})
        return process, out

    def finish_background(self, started):
        """Wait for a background command; return (exit code, output)."""
        process, out = started
        code = process.wait(timeout=900)
        out.seek(0)
        try:
            return code, out.read()
        finally:
            out.close()

    def held(self, feature, started):
        """Wait until the feature's session has started and is held by the test; a run that ends before that fails."""
        marker = os.path.join(self.tmp, f"{feature}-started")
        for _ in range(3000):
            if os.path.exists(marker):
                return
            if started[0].poll() is not None:
                self.fail(f"the {feature} run ended before its session started: {self.finish_background(started)[1]}")
            time.sleep(0.1)
        self.fail(f"the {feature} session never started")

    def status(self):
        """Return the split's status.json."""
        return load(os.path.join(self.split, "status.json"))

    def staging(self):
        """Return the text of each file in the production folder (the staging folder), by relative path."""
        found = {}
        for base, _, names in os.walk(self.folder):
            for name in names:
                with open(os.path.join(base, name), encoding="utf-8") as handle:
                    found[os.path.relpath(os.path.join(base, name), self.folder).replace(os.sep, "/")] = handle.read()
        return found

    def head(self):
        """Return the newest entry's hash of the staging chain, as folder_backend.py head prints it."""
        code, out, err = run_script("folder_backend.py", "--state", loop_paths.folder_state(self.folder)[1], "head",
                                    env=self.env)
        self.assertEqual((code, err), (0, ""), out)
        return out.strip()


class Scenario(FolderProject):
    """The scenario: each step is a method, run in order by one test."""

    def step_01_start_delivers_alpha_and_parks_beta_on_the_overlap(self):
        """start, then each feature's run in order and tip: alpha is delivered into staging, beta parks because the
        branch moved."""
        code, out = self.driver("start")
        self.assertEqual(code, 0, out)
        code, out = self.driver("tip")
        self.assertEqual(code, 0, out)
        beta = self.background("run", "--feature", "beta")  # beta opens from the start tip and its session waits
        self.held("beta", beta)
        code, out = self.driver("run", "--feature", "alpha")  # alpha is delivered while beta is still in flight
        self.assertEqual(code, 0, out)
        code, out = self.driver("tip")
        self.assertEqual(code, 0, out)
        open(os.path.join(self.tmp, "beta-release"), "w").close()  # beta's session ends; its delivery finds the move
        code, out = self.finish_background(beta)
        self.assertNotIn("Traceback", out)
        self.assertIn("project branch moved", out)
        status = self.status()
        self.assertEqual(status["items"]["alpha"]["state"], "merged", out)
        self.assertEqual(status["items"]["beta"]["state"], "parked", out)
        self.assertEqual(status["items"]["beta"]["reason"], "project branch moved", out)
        self.assertEqual(self.staging()["shared.txt"], "alpha\n")
        self.assertEqual(self.staging()["alpha.txt"], "alpha\n")
        self.assertEqual(status["delivered_tip"], self.head(), out)

    def step_02_alpha_is_delivered_and_its_work_copy_and_records_are_gone(self):
        """The delivered tip is the chain tip, and alpha's work folder, its folder-mode record and its work store are
        gone."""
        self.assertEqual(self.status()["delivered_tip"], self.head())
        work = os.path.join(self.home, "work", PROJECT, "alpha")
        self.assertFalse(os.path.exists(work))
        self.assertNotIn(os.path.realpath(work), loop_paths.folder_records())
        self.assertFalse(os.path.exists(os.path.join(self.home, "work-state", PROJECT, "alpha")))
        self.assertEqual(self.status()["items"]["alpha"]["state"], "merged")

    def step_03_a_hand_edit_in_staging_stops_finish_and_accept_puts_it_in_the_chain(self):
        """A file edited in staging by hand is named by finish, which stops; accept snapshots it into the chain."""
        before = self.head()
        with open(os.path.join(self.folder, "alpha.txt"), "w", encoding="utf-8") as handle:
            handle.write("edited by hand\n")
        code, out = self.driver("finish")
        self.assertEqual(code, 1, out)
        status = self.status()
        self.assertEqual(status["stopped"]["reason"], "staging was changed outside the driver", out)
        self.assertEqual(status["outside"], [{"from": status["delivered_tip"], "to": "live", "paths": ["alpha.txt"]}])
        self.assertEqual(self.head(), before)
        code, out = self.driver("accept")
        self.assertEqual(code, 0, out)
        self.assertNotEqual(self.head(), before)
        self.assertEqual(self.head(), self.status()["delivered_tip"], out)
        self.assertEqual(self.status().get("outside") or [], [])
        with tempfile.TemporaryDirectory() as holder:  # the chain's newest entry holds the edit
            dest = os.path.join(holder, "tip")
            code, out, err = run_script("folder_backend.py", "--state", loop_paths.folder_state(self.folder)[1],
                                        "checkout", "latest", dest, env=self.env)
            self.assertEqual((code, err), (0, ""), out)
            with open(os.path.join(dest, "alpha.txt"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "edited by hand\n")
        code, out = self.driver("resume")  # the stop is the driver's own: resume clears it and the run goes on
        self.assertNotIn("Traceback", out)
        self.assertIsNone(self.status()["stopped"], out)

    def step_04_finish_writes_the_record_at_the_chain_tip_and_says_local_run(self):
        """finish writes the record at the chain tip and says it is a local run. beta is still parked, so the project
        is stopped as incomplete and no handoff is written; step 06 is beta's catch-up."""
        code, out = self.driver("finish")
        self.assertEqual(code, 1, out)
        status = self.status()
        self.assertTrue(status["stopped"]["reason"].startswith("the project is incomplete"), out)
        record = os.path.join(self.split, "project-verify.md")
        with open(record, encoding="utf-8") as handle:
            stamp = [row for row in handle.read().splitlines() if "Snapshot verified:" in row]
        self.assertEqual(len(stamp), 1, out)
        self.assertIn(f"Snapshot verified: {self.head()} ", stamp[0])  # the chain tip: folder_backend.py head
        self.assertIn("local run, not CI", [line for line in out.splitlines() if not line.startswith("verify box:")][-1])
        self.assertNotIn("gh pr create", out)

    def step_05_folder_check_needs_the_anchor_the_person_kept(self):
        """folder-check with no anchor cannot check; a wrong anchor refuses; the head from folder_backend.py passes."""
        check = ["loop_paths.py", "folder-check", "--folder", self.folder]
        code, out, err = run_script(*check, env=self.env)
        self.assertEqual(code, 2, (out, err))
        self.assertIn("no anchor given", err)
        self.assertNotIn("Traceback", err)
        code, out, err = run_script(*check, "--anchor", "1" * 64, env=self.env)
        self.assertEqual(code, 2, (out, err))
        self.assertNotIn("Traceback", err)
        code, out, err = run_script(*check, "--anchor", self.head(), env=self.env)
        self.assertEqual((code, err), (0, ""), out)

    def step_06_beta_catch_up_delivers_its_change_over_the_tip(self):
        """A person reopens and resumes the split. beta's catch-up starts its session (not refused for a commit no driver
        delivered), and its delivery lands on the tip: staging keeps alpha's file and holds beta's shared.txt. beta's base
        stays the start, and its work_base is the tip the catch-up was built on."""
        code, out = self.driver("reopen")
        self.assertEqual(code, 0, out)
        code, out = self.driver("resume")
        self.assertEqual(code, 0, out)
        code, out = self.driver("tip")
        self.assertEqual(code, 0, out)
        tip = self.head()
        start = self.status()["items"]["beta"]["base"]
        code, out = self.driver("run", "--feature", "beta")
        self.assertNotIn("Traceback", out)
        self.assertNotIn("no driver delivered", out)
        self.assertIn("beta: starting a catch-up session", out)
        self.assertEqual(code, 0, out)
        status = self.status()
        self.assertEqual(status["items"]["beta"]["state"], "merged", out)
        self.assertEqual(status["items"]["beta"]["base"], start)
        self.assertNotEqual(start, tip)
        self.assertEqual(status["items"]["beta"]["work_base"], tip, out)
        self.assertEqual(self.staging()["shared.txt"], "beta\n")
        self.assertEqual(self.staging()["alpha.txt"], "edited by hand\n")
        self.assertEqual(status["delivered_tip"], self.head(), out)

    def step_07_finish_with_every_item_merged_writes_the_handoff_folder(self):
        """finish completes the run and writes the whole-run handoff folder under the check folder."""
        code, out = self.driver("finish")
        self.assertEqual(code, 0, out)
        self.assertNotIn("Traceback", out)
        found = [row.split(": ", 1)[1] for row in out.splitlines() if row.startswith("handoff: ")]
        self.assertEqual(len(found), 1, out)
        self.assertTrue(os.path.isdir(found[0]), out)
        specs = os.path.normcase(os.path.realpath(self.specs))  # Windows: the temp path may be the short 8.3 name
        self.assertTrue(os.path.normcase(os.path.realpath(found[0])).startswith(specs + os.sep), out)
        self.assertIsNone(self.status()["stopped"], out)

    def test_the_scenario_runs_from_start_to_the_handoff_in_order(self):
        """The steps share one project and must run in order in one process; the CI shards split tests by id, so
        the steps are methods of this one test and not tests of their own."""
        for step in (self.step_01_start_delivers_alpha_and_parks_beta_on_the_overlap,
                     self.step_02_alpha_is_delivered_and_its_work_copy_and_records_are_gone,
                     self.step_03_a_hand_edit_in_staging_stops_finish_and_accept_puts_it_in_the_chain,
                     self.step_04_finish_writes_the_record_at_the_chain_tip_and_says_local_run,
                     self.step_05_folder_check_needs_the_anchor_the_person_kept,
                     self.step_06_beta_catch_up_delivers_its_change_over_the_tip,
                     self.step_07_finish_with_every_item_merged_writes_the_handoff_folder):
            with self.subTest(step=step.__name__):
                step()

if __name__ == "__main__":
    unittest.main()
