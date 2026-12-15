"""FM-4e: start, tip and one feature's work copy in a plain folder (folder mode), and git mode's start is unchanged.

A plain project folder recorded with loop_paths.py set --folder runs its split through the folder bodies: the staging
chain is created at the folder's snapshot, the base is recorded in status.json and in the hash record's anchor, and the
feature's session starts in a copy of that snapshot. Delivery and the copy's removal after it are FM-4f's.
"""
import glob
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import MODEL_FLAGS, SCRIPTS, run_script, write
from test_project_step import WRAPPER, StepHarness

sys.path.insert(0, SCRIPTS)
import loop_paths

PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}
PREFLIGHT = ("# Preflight: Demo\n- Production repo: acme/demo · Default branch: main\n"
             "- Project branch: project/release-1 · Status checks required on it: yes\n"
             "- Install: `none` · Unit tests: `python check.py` · Integration tests: none\n"
             "- CI: ci · Runs on pull requests into: main, project/**\n"
             "- Budget: per item 80 agent runs · project 400 sessions · none tokens · none hours\n"
             "- Time limit per item: 1 hours\n- Stop after: 3 items failed or parked in a row\n"
             "- Session environment: WORLD\n"
             "- Agent tool: claude · Commands allowed without a prompt: `python3 check.py`\n")
AGENT = """import json, os
world = json.load(open(os.environ["WORLD"]))
feature = os.environ["ENGINEERING_LOOP_FEATURE"]
with open(world["log"], "a") as handle:
    handle.write(json.dumps({"feature": feature, "cwd": os.path.realpath(os.getcwd()),
                             "check_present": os.path.isfile("check.py")}) + "\\n")
json.dump({"feature": feature, "state": "parked", "commit": None, "reason": "dry run: no delivery in this test"},
          open(os.path.join(world["split"], feature, "result.json"), "w"))
print(json.dumps({"usage": {"input_tokens": 1, "output_tokens": 1}}))
"""


def run_wrapper(wrapper, *args, env):
    """Run a driver step through the test wrapper; return (exit code, stdout and stderr)."""
    done = subprocess.run([sys.executable, wrapper, *args], capture_output=True, text=True, check=False,
                          env={**os.environ, **env}, timeout=300)
    return done.returncode, done.stdout + done.stderr


def sha(path):
    """Return the sha256 of a file's bytes."""
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


class FolderStart(unittest.TestCase):
    """A plain folder with a layout-2 split of two features, run by the real driver steps with a dry-run agent."""

    def setUp(self):
        """Make the folder, the specs folder, the record of folder mode, the split and the stand-ins."""
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = os.path.realpath(holder.name)
        self.home = os.path.join(self.tmp, "home")
        self.folder = os.path.join(self.tmp, "work")
        self.specs = os.path.join(self.tmp, "specs")
        write(self.folder, "check.py", "import sys\nsys.exit(0)\n")
        write(self.specs, "README.md", "specs\n")
        patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home})  # this process reads the record too
        patch.start()
        self.addCleanup(patch.stop)
        self.env = {"ENGINEERING_LOOP_HOME": self.home, **PERSON}
        code, out, err = run_script("loop_paths.py", "set", "--folder", self.folder, "--specs-folder", self.specs,
                                    env=self.env)
        self.assertEqual(code, 0, out + err)
        self.project = os.path.join(self.specs, "work")
        self.split = os.path.join(self.project, "release-1")
        write(self.project, loop_paths.LAYOUT, loop_paths.LAYOUT_LINE + "\n")
        write(self.project, "engineering-loop.md", "# settings\n- Default branch: main\n")
        write(self.split, "split.md", "kind: project\n")
        write(self.split, "brief.md", "A brief.\n")
        write(self.split, "preflight.md", PREFLIGHT)
        write(self.split, "approval.json", json.dumps({
            "approved_by": "person:alice", "approved_at": "then",
            "files": {key: sha(os.path.join(self.split, key)) for key in ("brief.md", "preflight.md")}}))
        content = loop_paths.approved_content(os.path.join(self.split, "approval.json"))
        for name in ("alpha", "beta"):
            path = write(self.split, f"{name}/feature.md",
                            f"# Feature: {name}\n- After: none\n- Kind: feature\n- Goal: {name} works.\n")
            write(self.split, f"{name}/approval.json", json.dumps({
                "feature": name, "files": {"feature.md": sha(path)}, "split_content": content,
                "by": "person:alice", "at": "then"}))
        self.log = os.path.join(self.tmp, "sessions.jsonl")
        self.world = write(self.tmp, "world.json", json.dumps({"log": self.log, "split": self.split}))
        agent = write(self.tmp, "agent.py", AGENT)
        rc = f"{sys.executable} {write(self.tmp, 'rc.py', 'import sys\nsys.exit(0)\n')}"
        overrides = write(self.tmp, "overrides.json", json.dumps({
            "backlog_check": rc, "preflight": rc, "gate_check": rc,
            "agent_command": f"{sys.executable} {agent} __PROMPT__ __MODE__"}))
        self.wrapper = write(self.tmp, "step.py", WRAPPER.format(scripts=SCRIPTS, overrides=overrides))
        self.env = {**self.env, "WORLD": self.world}

    def step(self, name, *extra):
        """Run one driver step on the split; return (exit code, output)."""
        return run_wrapper(self.wrapper, name, "--repo", self.folder, "--specs", self.specs, "--split", "release-1",
                           *MODEL_FLAGS, *extra, env=self.env)

    def state_folder(self):
        """Return the folder that holds the snapshot chain of the project folder."""
        return loop_paths.folder_state(self.folder)[1]

    def head(self):
        """Return the chain's newest entry hash, as folder_backend.py head prints it."""
        code, out, err = run_script("folder_backend.py", "--state", self.state_folder(), "head", env=self.env)
        self.assertEqual(code, 0, out + err)
        return out.strip()

    def status(self):
        """Return the split's status.json."""
        with open(os.path.join(self.split, "status.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_start_tip_and_a_feature_session_in_its_work_copy(self):
        """start and tip succeed; the first feature's session starts in its copy of the base snapshot."""
        code, out = self.step("start")
        self.assertEqual(code, 0, out)
        code, out = self.step("tip")
        self.assertEqual(code, 0, out)
        code, out = self.step("run", "--feature", "alpha")
        self.assertNotIn("Traceback", out)
        with open(self.log, encoding="utf-8") as handle:
            session = json.loads(handle.readline())
        work = os.path.realpath(os.path.join(self.home, "work", "work", "alpha"))
        self.assertEqual(session, {"feature": "alpha", "cwd": work, "check_present": True}, out)
        base = self.head()
        status = self.status()
        self.assertEqual(status["items"]["alpha"]["base"], base)
        self.assertEqual(status["delivered_tip"], base)
        records = glob.glob(os.path.join(self.home, "project-run", "*.state.json"))
        self.assertEqual(len(records), 1)
        with open(records[0], encoding="utf-8") as handle:
            anchor = json.load(handle)["anchor"]
        self.assertEqual(anchor["items"]["alpha"][2], base)  # ITEM_FACTS: base sits beside the state
        self.assertEqual(anchor["delivered_tip"], base)

    def test_a_snapshot_chain_left_by_an_earlier_start_refuses_a_new_start(self):
        """A chain already in the state folder refuses a start before anything is written (FM-4f)."""
        self.assertEqual(self.step("start")[0], 0)
        os.remove(os.path.join(self.split, "status.json"))
        code, out = self.step("start")
        self.assertEqual(code, 2, out)
        self.assertIn("a snapshot chain exists for", out)

    def test_a_plain_folder_start_refuses_a_second_start(self):
        """start is once: a second start refuses (a status file exists), as it does in git mode."""
        self.assertEqual(self.step("start")[0], 0)
        code, out = self.step("start")
        self.assertEqual(code, 2, out)
        self.assertIn("status file exists", out)


class GitStartUnchanged(StepHarness):
    """A git-mode start writes the status keys and values git mode wrote before FM-4e (captured on the base commit)."""

    KEYS = ("approval", "branch", "delivered_tip", "final_pr", "incomplete", "items", "models", "plugin_sha256",
            "probes_counted", "project", "repair", "session", "stopped", "streak", "totals")
    APPROVAL = "aff47b3af42eb92311b038b3c0d3ec1459c3ac6836ca3d9d5aaa080fd07340e0"
    ITEM_KEYS = ("agent_runs", "attempts", "base", "commit", "elapsed", "floor", "reason", "spec", "state")
    TOTALS = (("agent_runs", 0), ("cache_read_tokens", 0), ("sessions", 0), ("sessions_costed", 0),
              ("sessions_measured", 0), ("tokens", None), ("tokens_lower_bound", False), ("usd", 0.0),
              ("usd_lower_bound", False))

    def test_a_git_start_writes_the_status_git_mode_always_wrote(self):
        """The same keys and values as before FM-4e: the start pins the plugin, and the items wait."""
        self.ok("start")
        status = self.status()
        self.assertEqual(sorted(status), sorted(self.KEYS))
        self.assertEqual(status["approval"], self.APPROVAL)
        self.assertEqual(status["branch"], "project/demo")
        self.assertEqual({name: entry["state"] for name, entry in status["items"].items()},
                         {"W001": "waiting", "W002": "waiting", "W003": "waiting"})
        self.assertEqual(sorted(next(iter(status["items"].values()))), sorted(self.ITEM_KEYS))
        self.assertEqual({key: status["totals"][key] for key, _ in self.TOTALS}, dict(self.TOTALS))
        self.assertEqual((status["stopped"], status["streak"], status["incomplete"], status["final_pr"],
                          status["repair"], status["session"]), (None, 0, False, None, None, None))
        self.assertRegex(status["delivered_tip"], r"^[0-9a-f]{40}$")
        self.assertEqual(len(status["plugin_sha256"]), 64)
