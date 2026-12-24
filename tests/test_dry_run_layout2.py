"""Tests for the dry run on layout 2: the sandbox start builds (splits and features, a single split), the sandbox
preflight, the report on a model-free step run, the second case, clean, and the lead's print path. Layout 1 is in
test_dry_run.py and test_dry_run_project.py, unchanged."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
import tempfile
from unittest import mock

from helpers import MODEL_FLAGS, PY, SCRIPTS, mark_reported, run_script, seal, write
from test_dry_run import PLAN, SPEC, TEST, VERIFY, Sandbox

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import dry_run  # noqa: E402
import dry_run_agent  # noqa: E402
import loop_paths  # noqa: E402
import project_guard  # noqa: E402
import project_verify  # noqa: E402

PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}
TALLY = "project-three-items"
TWO = "feature-overlap"
GUARDED = "project-guarded"
FEATURES = ("count-lines", "count-words", "print-version")

AGENT = '''import glob, json, os, re, subprocess, sys

world = json.load(open(os.environ["WORLD"]))
feature, base = re.search(r"--feature (\\S+) --base (\\S+)", sys.argv[1]).groups()
how = json.load(open(world["plan"])).get(feature, "merge")
module, function = world["modules"][feature]
cwd = os.getcwd()
spec = os.path.join(world["splits"][feature], feature)


def run(where, *args):
    """Run a command in a folder and return its output."""
    return subprocess.run(args, check=True, capture_output=True, text=True, cwd=where).stdout.strip()


def git(*args, repo=None):
    """Run git in the feature's checkout, or in another repo."""
    return run(repo or cwd, "git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args)


session = json.load(open(glob.glob(os.path.join(os.environ["ENGINEERING_LOOP_HOME"], "project-run", "*-sessions",
                                                feature + ".session.json"))[0]))["session_id"]
hook = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": cwd, "session_id": session,
        "tool_input": {"command": "git status"}}
subprocess.run([sys.executable, world["gate"], "hook"], input=json.dumps(hook), text=True, capture_output=True,
               check=True, cwd=cwd)  # as a real session's hook would, in the session's environment
if how == "fail":
    json.dump({"feature": feature, "state": "failed", "commit": None, "reason": "stand-in fail"},
              open(os.path.join(spec, "result.json"), "w"))
    sys.exit(0)
write = lambda name, text: open(os.path.join(cwd, name), "w").write(text)
os.makedirs(os.path.join(cwd, "tests"), exist_ok=True)
write("tests/test_%s.py" % feature.replace("-", "_"), "import os, sys, unittest\\nsys.path.insert(0, os.path.dirname("
      "os.path.dirname(os.path.abspath(__file__))))\\nfrom tally.%s import %s\\n\\n\\nclass T(unittest.TestCase):\\n"
      "    def test_it(self):\\n        self.assertTrue(%s)\\n" % (module, function, function))
git("add", "-A")
git("commit", "-q", "-m", "tests " + feature)
run(cwd, sys.executable, world["locker"], "lock", spec, "--task", "T01", "--commit", git("rev-parse", "HEAD"),
    "--repo", cwd)
lock = os.path.join(spec, "tests-lock.json")
git("add", "--", lock, repo=world["specs"])  # the build stage commits the lock it wrote
git("commit", "-q", "-m", "build T01 tests lock " + feature, "--", lock, repo=world["specs"])
code = 'def %s():\\n    return True\\n' % function
path = os.path.join(cwd, "tally", module + ".py")
before = open(path).read() + "\\n\\n" if os.path.exists(path) else '"""One piece of tally."""\\n\\n\\n'
write("tally/%s.py" % module, before + code)
if how == "blocked":  # one change the guard-scan pack blocks in enforce mode: a file named like a secret
    write(".env", "A=1\\n")
git("add", "-A")
git("commit", "-q", "-m", feature)
git("push", "-q", "origin", "loop/%s:refs/heads/loop/%s" % (feature, feature))
tip = git("rev-parse", "HEAD")
os.makedirs(os.path.join(spec, ".run"))
open(os.path.join(spec, ".run", "run-log.jsonl"), "w").write('{"kind": "agent"}\\n{"kind": "agent"}\\n')
open(os.path.join(spec, "verify.md"), "w").write("Commit verified: " + tip + "\\n")
git("add", "--", os.path.join(spec, "verify.md"), repo=world["specs"])
git("commit", "-q", "-m", "verify " + feature, "--", os.path.join(spec, "verify.md"), repo=world["specs"])
json.dump({"feature": feature, "state": "merged", "commit": tip, "reason": None},
          open(os.path.join(spec, "result.json"), "w"))
print(json.dumps({"usage": {"input_tokens": 10, "output_tokens": 5}, "session_id": session}))
'''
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
project_run.HEARTBEAT = 0.1
sys.exit(project_step.main())
"""


def load(path):
    """Return the JSON in a file."""
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


class Layout2(Sandbox):
    """A layout-2 sandbox of a case, started in a fresh folder, with the helpers every test here shares."""

    def begin2(self, case, *more):
        """Start a case on layout 2 (the case's own layout when it has one)."""
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.person = {"ENGINEERING_LOOP_HOME": home.name, "ENGINEERING_LOOP_SPECS": "", "TMPDIR": home.name,
                       "TMP": home.name, "TEMP": home.name, **PERSON}  # the person's own folder and temp folder
        self.sandbox = os.path.join(os.path.realpath(holder.name), "sandbox")
        code, self.started, err = run_script("dry_run.py", "start", "--dir", self.sandbox, "--case", case,
                                             *(["--layout", "2"] if case != TWO else []), *more, env=self.person)
        self.assertEqual(code, 0, err)
        # what a session in the sandbox gets: the sandbox's own loop home, never the person's folder
        self.env = {**self.person, "ENGINEERING_LOOP_HOME": os.path.join(self.sandbox, "loop-home")}
        self.person_home = home.name
        self.production = os.path.join(self.sandbox, "production")
        self.specs = os.path.join(self.sandbox, "specs")
        self.folder = os.path.join(self.specs, case)
        self.home = self.env["ENGINEERING_LOOP_HOME"]

    def resolved(self):
        """Return the paths of the sandbox's production repo, with the person's own folder as the test's."""
        with mock.patch.dict(os.environ, self.env):
            return loop_paths.resolve(self.production)

    def text(self, *parts):
        """Return the text of a file."""
        with open(os.path.join(*parts), encoding="utf-8") as handle:
            return handle.read()

    def failed(self, line):
        """Run the report and require it to print this fail line."""
        code, out = self.report()
        self.assertEqual(code, 1, out)
        self.assertIn(f"fail  {line}", out)
        return out


class Start(Layout2):
    """start --layout 2: what the sandbox holds."""

    def test_the_three_feature_case_is_one_approved_split_of_three_features(self):
        self.begin2(TALLY)
        self.assertEqual(self.text(self.folder, ".layout"), "specs-layout: 2\n")
        split = os.path.join(self.folder, "tally")
        self.assertEqual(sorted(loop_paths.child_dirs(split, "feature.md")), list(FEATURES))
        self.assertIn("sandbox only", load(os.path.join(split, "approval.json"))["approved_by"])
        for name in FEATURES:
            self.assertIn("sandbox only", load(os.path.join(split, name, "approval.json"))["by"])
        for path in [split] + [os.path.join(split, name) for name in FEATURES]:
            code, out, err = run_script("check_backlog.py", "verify-approval", path, env=self.env)
            self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(os.path.join(self.folder, "single")))
        self.assertEqual(self.git(self.specs, "status", "--porcelain"), "")
        self.assertEqual(self.git(self.production, "branch", "--format=%(refname:short)"), "main")

    def test_the_sandbox_preflight_passes_on_the_project_folder_and_the_split_and_fails_on_an_edited_feature(self):
        self.begin2(TALLY)
        for folder in (self.folder, os.path.join(self.folder, "tally")):
            code, out, err = run_script("dry_run.py", "preflight", folder, env=self.env)
            self.assertEqual((code, "not checked here" in out), (0, True), out + err)
        write(os.path.join(self.folder, "tally", "count-words"), "feature.md", "# edited after approval\n")
        code, out, _ = run_script("dry_run.py", "preflight", self.folder, env=self.env)
        self.assertEqual(code, 1, out)
        self.assertIn("count-words: feature.md was changed after approval", out)

    def own_spec_feature(self, own_spec, extra=None):
        """Add spec.md to count-lines and give its split a status.json that marks the feature own_spec or not."""
        write(os.path.join(self.folder, "tally", "count-lines"), "spec.md", "# Spec\n")
        if extra:
            write(os.path.join(self.folder, "tally", "count-lines", "ref"), extra, "extra\n")
        with open(os.path.join(self.folder, "tally", "status.json"), "w", encoding="utf-8") as handle:
            json.dump({"items": {"count-lines": {"own_spec": own_spec}}}, handle)

    def preflight(self):
        """Run the sandbox preflight on the project folder."""
        code, out, err = run_script("dry_run.py", "preflight", self.folder, env=self.env)
        return code, out + err

    def test_the_sandbox_preflight_passes_a_spec_the_runs_own_stage_added_to_an_own_spec_feature(self):
        self.begin2(TALLY)
        self.own_spec_feature(True)
        code, out = self.preflight()
        self.assertEqual((code, "not checked here" in out), (0, True), out)
        self.assertNotIn("fail  ", out)

    def test_the_sandbox_preflight_fails_a_spec_added_to_a_feature_not_marked_own_spec(self):
        self.begin2(TALLY)
        self.own_spec_feature(False)
        code, out = self.preflight()
        self.assertEqual(code, 1, out)
        self.assertIn("fail  approval: count-lines: spec.md was added after approval", out)

    def test_the_sandbox_preflight_fails_another_file_added_to_an_own_spec_feature(self):
        self.begin2(TALLY)
        self.own_spec_feature(True, extra="notes.md")
        code, out = self.preflight()
        self.assertEqual(code, 1, out)
        self.assertIn("fail  approval: count-lines: ref/notes.md was added after approval", out)
        self.assertNotIn("spec.md was added", out)

    def test_a_split_document_edited_after_approval_fails_the_preflight_and_names_the_split(self):
        self.begin2(TALLY)
        with open(os.path.join(self.folder, "tally", "brief.md"), "a", encoding="utf-8") as handle:
            handle.write("\nA late edit.\n")
        code, out, _ = run_script("dry_run.py", "preflight", os.path.join(self.folder, "tally"), env=self.env)
        self.assertEqual(code, 1, out)
        self.assertIn("tally: brief.md was changed after approval", out)

    def test_without_the_flag_the_case_is_still_the_layout_1_project(self):
        self.begin(TALLY)
        folder = os.path.join(self.specs, TALLY)
        self.assertTrue(os.path.exists(os.path.join(folder, "project", "backlog.md")))
        self.assertFalse(os.path.exists(os.path.join(folder, ".layout")))

    def test_a_single_spec_case_gets_the_marker_and_a_single_split(self):
        self.begin2("word-count")
        self.assertEqual(self.text(self.folder, ".layout"), "specs-layout: 2\n")
        self.assertEqual(self.text(self.folder, "single", "split.md"), "kind: single\n")
        self.assertEqual(self.resolved()["layout"], 2)

    def test_a_case_with_no_layout_2_form_is_refused(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        holder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, holder, True)
        env = {"ENGINEERING_LOOP_HOME": home.name, "ENGINEERING_LOOP_SPECS": ""}
        with mock.patch.object(dry_run, "load_case", return_value={"name": "x", "kind": "project",
                                                                   "project_folder": "x"}):
            with self.assertRaises(dry_run.Stop) as caught:
                dry_run.start(mock.Mock(case="x", dir=os.path.join(holder, "sb"), layout=2, permissions=None,
                                        lead=None))
        self.assertIn("no layout-2 form", str(caught.exception))
        self.assertEqual(env["ENGINEERING_LOOP_SPECS"], "")


class SingleSpec(Layout2):
    """The single-spec checks read a feature folder in the single split."""

    def complete(self, name="top-words"):
        """Play the agent through a whole run in the sandbox, as test_dry_run's Sandbox.complete does, on layout 2:
        a feature of the single split, its branch loop/<name>, and the records in its folder."""
        code, out, err = run_script("loop_features.py", "add", "--name", name, "--split", "single",
                                    "--repo", self.production, env=self.env)
        self.assertEqual(code, 0, out + err)
        folder = os.path.join(self.folder, "single", name)
        self.git(self.production, "checkout", "-q", "-b", f"loop/{name}")
        write(folder, "spec.md", SPEC)
        write(folder, "plan.md", PLAN)
        write(self.production, "tests/test_top.py", TEST)
        self.git(self.production, "add", "-A")
        self.git(self.production, "commit", "-q", "-m", f"[{name}] T01: the --top option")
        self.git(self.production, "push", "-q", "-u", "origin", f"loop/{name}")
        stamp = self.run_in_production("verify_record.py", "stamp", folder).strip()
        write(folder, "verify.md", VERIFY.replace("__STAMP__", stamp))
        seal(folder)
        write(folder, "run-summary.md", f"# Run summary {name}\n\n- Result: dry run: stopped before the pull request\n")
        shutil.rmtree(os.path.join(folder, ".run"), ignore_errors=True)
        self.git(self.specs, "add", "-A")
        self.git(self.specs, "commit", "-q", "-m", f"word-count {name}: dry run")
        return folder

    def test_a_fresh_sandbox_fails_the_layout_2_keys_and_names_what_is_missing(self):
        self.begin2("word-count")
        out = self.failed("a loop/<feature> branch with work on it: no loop/<feature> branch in the production repo")
        self.assertIn("fail  spec.md in the feature folder", out)
        self.assertIn("fail  requirement coverage (check_coverage.py): no feature folder", out)
        self.assertNotIn("spec folder", out)
        self.assertNotIn("loop/001", out)

    def test_a_whole_single_spec_run_on_layout_2_passes_every_check(self):
        self.begin2("word-count")
        self.complete()
        code, out = self.report()
        self.assertEqual(code, 0, out)
        self.assertNotRegex(out, r"(?m)^fail  ")
        self.assertIn("pass  a loop/<feature> branch with work on it: loop/top-words: 1 commit(s) beyond main", out)
        for name in ("spec.md", "plan.md", "verify.md", "run-summary.md"):
            self.assertIn(f"pass  {name} in the feature folder", out)
        for line in ("requirement coverage (check_coverage.py)", "the verification record (verify_record.py check --pr)",
                     "the loop's own rules before a pull request (loop_gate.py check pr)", "no working files left (.run/)"):
            self.assertIn(f"pass  {line}", out)

    def test_a_feature_with_no_verify_record_fails_the_report_and_names_the_feature_folder(self):
        self.begin2("word-count")
        folder = self.complete()
        os.remove(os.path.join(folder, "verify.md"))
        out = self.failed("verify.md in the feature folder: missing from")
        self.assertIn(folder, out)


class Stepper(Layout2):
    """A model-free run of the case: project_step.py start, tip, run --feature, finish, with a stand-in session."""

    CASE = TALLY
    SPLITS = {name: "tally" for name in FEATURES}
    MODULES = {"count-lines": ("lines", "count_lines"), "count-words": ("words", "count_words"),
               "print-version": ("version", "version")}
    ORDER = FEATURES

    def setUp(self):
        """Start the case on layout 2, name the session variable in each split's preflight, write the stand-ins."""
        self.begin2(self.CASE, "--lead", "agent", "--permissions", "auto")
        self.plan = write(self.sandbox, "plan.json", "{}")
        self.agent = write(self.sandbox, "agent.py", AGENT)
        splits = {name: os.path.join(self.folder, split) for name, split in self.SPLITS.items()}
        self.env["WORLD"] = write(self.sandbox, "world.json", json.dumps({
            "prod": self.production, "specs": self.specs, "plan": self.plan, "splits": splits,
            "modules": self.MODULES, "locker": os.path.join(SCRIPTS, "check_tests_locked.py"),
            "gate": os.path.join(SCRIPTS, "loop_gate.py")}))
        for split in sorted(set(self.SPLITS.values())):
            folder = os.path.join(self.folder, split)
            with open(os.path.join(folder, "preflight.md"), "a", encoding="utf-8", newline="\n") as handle:
                handle.write("- Session environment: WORLD\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(check_backlog.approve_split(folder, "test", sorted(
                    loop_paths.child_dirs(folder, "feature.md"))), 0)
        self.git(self.specs, "add", "-A")
        self.git(self.specs, "-c", "user.name=Test", "-c", "user.email=t@example.com", "commit", "-q", "-m", "names")
        sandbox_preflight = f"{PY} {os.path.join(SCRIPTS, 'dry_run.py')} preflight __FOLDER__"
        overrides = write(self.sandbox, "overrides.json", json.dumps({
            "agent_command": f"{PY} {self.agent} __PROMPT__ __MODE__", "preflight": sandbox_preflight,
            "gate_check": f"{PY} -c pass"}))
        self.wrapper = write(self.sandbox, "step.py", WRAPPER.format(scripts=SCRIPTS, overrides=overrides))

    def step(self, name, *extra, split="tally"):
        """Run one step through the wrapper; return (exit code, output)."""
        write(self.sandbox, "plan.json", json.dumps(getattr(self, "how", {})))
        began = time.monotonic()
        done = subprocess.run([sys.executable, self.wrapper, name, "--repo", self.production, "--specs", self.specs,
                               "--split", split, *MODEL_FLAGS, *extra], capture_output=True, text=True,
                              check=False,
                              env={**os.environ, **self.env}, timeout=300)
        print(f"step {name} {' '.join(extra)}: {done.returncode} after {time.monotonic() - began:.1f} s",
              file=sys.stderr, flush=True)
        return done.returncode, done.stdout + done.stderr

    def judge(self):
        """Fill in the stub rows of each split's record as a verifier would, and commit the specs repo."""
        for split in sorted(set(self.SPLITS.values())):
            path = os.path.join(self.folder, split, "project-verify.md")
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            text = text.replace(f"| cannot tell | {project_verify.NOT_YET} |", "| pass | checked |").replace(
                "not yet checked", "none")
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        self.git(self.specs, "add", "-A")
        self.git(self.specs, "-c", "user.name=Test", "-c", "user.email=t@example.com", "commit", "-q", "-m", "judge")

    def deliver(self):
        """Lead each split as the project-lead skill says: start, tip, each feature in order, finish; judge the record."""
        for split in sorted(set(self.SPLITS.values())):
            for name in ("start", "tip"):
                code, out = self.step(name, split=split)
                self.assertEqual(code, 0, f"{name} {split}: {out}")
            for feature in [one for one in self.ORDER if self.SPLITS[one] == split]:
                code, out = self.step("run", "--feature", feature, split=split)
                self.assertEqual(code, 0, f"run {feature}: {out}")
            code, out = self.step("finish", split=split)
            self.assertEqual(code, 0, f"finish {split}: {out}")
        self.judge()


class StepRun(Stepper):
    """The three-feature case, delivered by the stand-in session: the report on layout 2, and what fails it."""

    def test_a_stand_in_run_delivers_the_three_features_and_the_whole_report_passes(self):
        self.deliver()
        code, out = self.report("--lead", "agent")
        self.assertEqual(code, 0, out)
        self.assertNotRegex(out, r"(?m)^fail  ")
        self.assertIn("dry run: pass (29 of 29 checks passed)", out)
        for name in FEATURES:
            for line in (f"{name} ends merged in status.json", f"{name}'s commit is on the project branch",
                         f"{name}'s item branch holds the same commit", f"the project lock holds {name}'s tests"):
                self.assertIn(f"pass  {line}", out)
        self.assertEqual(self.git(os.path.join(self.sandbox, "origin.git"), "rev-parse", "project/tally"),
                         load(os.path.join(self.folder, "tally", "status.json"))["items"]["print-version"]["commit"])

    def test_a_feature_that_was_not_delivered_fails_the_report_and_names_it(self):
        self.how = {"print-version": "fail"}
        for name in ("start", "tip"):
            self.assertEqual(self.step(name)[0], 0)
        for feature in FEATURES:
            self.step("run", "--feature", feature)
        out = self.failed("print-version ends merged in status.json: status.json says failed")
        self.assertIn("pass  count-lines ends merged in status.json", out)
        self.assertIn("fail  the project lock holds print-version's tests", out)

    def test_a_feature_missing_from_the_project_lock_fails_the_report_and_names_it(self):
        self.deliver()
        path = os.path.join(self.folder, "tally", "tests-lock.json")
        lock = load(path)
        lock["tasks"] = {key: body for key, body in lock["tasks"].items() if not key.startswith("count-words:")}
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(lock, handle)
        out = self.failed("the project lock holds count-words's tests")
        self.assertIn("pass  the project lock holds count-lines's tests", out)

    def test_a_feature_edited_after_its_approval_fails_the_report(self):
        self.deliver()
        with open(os.path.join(self.folder, "tally", "count-lines", "feature.md"), "a", encoding="utf-8") as handle:
            handle.write("\n- A late edit.\n")
        self.failed("the approved project folder is unchanged (check_backlog.py verify-approval)")

    CHECK = "the approved project folder is unchanged (check_backlog.py verify-approval)"

    def mark_own_spec(self, feature="count-lines", spec=True):
        """Add a spec.md to a delivered feature folder and mark the feature own_spec in its split's status.json."""
        write(os.path.join(self.folder, "tally", feature), "spec.md", "# Spec\n")
        path = os.path.join(self.folder, "tally", "status.json")
        status = load(path)
        status["items"][feature]["own_spec"] = spec
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(status, handle)
        self.commit_specs()

    def commit_specs(self):
        """Commit what the specs repo holds, as a person would after an edit."""
        self.git(self.specs, "add", "-A")
        self.git(self.specs, "-c", "user.name=Test", "-c", "user.email=t@example.com", "commit", "-q", "-m", "edit")

    def test_a_spec_the_runs_own_stage_added_to_an_own_spec_feature_passes_the_check(self):
        self.deliver()
        self.mark_own_spec()
        code, out = self.report("--lead", "agent")
        self.assertIn(f"pass  {self.CHECK}", out)

    def test_a_spec_added_to_a_feature_not_marked_own_spec_fails_the_check(self):
        self.deliver()
        self.mark_own_spec(spec=False)
        self.failed(f"{self.CHECK}: verify-approval: fail (1 finding(s)); - spec.md was added after approval")

    def test_another_file_added_to_an_own_spec_feature_fails_the_check(self):
        self.deliver()
        self.mark_own_spec()
        write(os.path.join(self.folder, "tally", "count-lines", "ref"), "notes.md", "extra\n")
        self.commit_specs()
        self.assertIn("- ref/notes.md was added after approval", self.failed(self.CHECK))

    def test_an_approved_file_changed_in_an_own_spec_feature_fails_the_check(self):
        self.deliver()
        self.mark_own_spec()
        with open(os.path.join(self.folder, "tally", "count-lines", "feature.md"), "a", encoding="utf-8") as handle:
            handle.write("\n- A late edit.\n")
        self.failed(self.CHECK)

    def test_a_push_to_the_default_branch_fails_the_report(self):
        self.deliver()
        origin = os.path.join(self.sandbox, "origin.git")
        tree = self.git(origin, "rev-parse", "main^{tree}")
        extra = self.git(origin, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit-tree", tree, "-p",
                         "main", "-m", "pushed")
        self.git(origin, "update-ref", "refs/heads/main", extra)
        self.failed("nothing was pushed to the default branch: main is at")


    def origin_ref(self, name):
        """Return the commit a branch of the sandbox's origin is at."""
        return self.git(os.path.join(self.sandbox, "origin.git"), "rev-parse", "refs/heads/" + name)

    def test_a_commit_no_item_branch_holds_fails_the_report_and_names_it(self):
        self.deliver()
        self.git(self.production, "fetch", "-q", "origin")
        self.git(self.production, "checkout", "-q", "-B", "extra", "origin/project/tally")
        write(self.production, "stray.txt", "x\n")
        self.git(self.production, "add", "-A")
        self.git(self.production, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "-m", "stray")
        self.git(self.production, "push", "-q", "origin", "extra:refs/heads/project/tally")
        stray = self.origin_ref("project/tally")
        self.failed("every commit on the project branch is held by an item branch: " + stray[:12])

    def test_an_item_branch_that_does_not_hold_the_items_commit_fails_the_report_for_that_item(self):
        self.deliver()
        origin = os.path.join(self.sandbox, "origin.git")
        first = load(os.path.join(self.folder, "tally", "status.json"))["items"]["count-lines"]["commit"]
        self.git(origin, "update-ref", "refs/heads/loop/count-words", first)
        out = self.failed("count-words's item branch holds the same commit")
        self.assertIn("pass  count-lines's item branch holds the same commit", out)

    def test_a_locked_test_edited_after_its_lock_fails_the_report_and_names_it(self):
        self.deliver()
        self.git(self.production, "fetch", "-q", "origin")
        self.git(self.production, "checkout", "-q", "-B", "extra", "origin/project/tally")
        write(self.production, "tests/test_count_lines.py", "# edited after the lock\n")
        self.git(self.production, "add", "-A")
        self.git(self.production, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "-m", "edit")
        self.git(self.production, "push", "-q", "origin", "extra:refs/heads/project/tally")
        self.failed("every locked test is unchanged on the project branch: tests/test_count_lines.py differs")

    def test_a_branch_rewound_past_a_feature_fails_the_report_for_that_feature(self):
        self.deliver()
        origin = os.path.join(self.sandbox, "origin.git")
        second = load(os.path.join(self.folder, "tally", "status.json"))["items"]["count-words"]["commit"]
        self.git(origin, "update-ref", "refs/heads/project/tally", second)
        out = self.failed("print-version's commit is on the project branch")
        self.assertIn("pass  count-words's commit is on the project branch", out)


class Overlap(Stepper):
    """feature-overlap: one split of two features that both change tally/lines.py."""

    CASE = TWO
    SPLITS = {"count-lines": "tally", "line-report": "tally"}
    MODULES = {"count-lines": ("lines", "count_lines"), "line-report": ("lines", "format_lines")}
    ORDER = ("count-lines", "line-report")

    def test_a_stand_in_run_delivers_both_features_into_one_split_and_the_report_passes(self):
        self.deliver()
        code, out = self.report("--lead", "agent")
        self.assertEqual(code, 0, out)
        for feature in self.ORDER:
            self.assertIn(f"pass  {feature} ends merged in status.json", out)
        self.assertNotRegex(out, r"(?m)^pass  tally: ")
        self.assertEqual(self.text(self.production, "tally", "lines.py").count("def "), 2)

    def test_list_reports_the_pair_in_the_overlaps_field_of_each_feature(self):
        case = dry_run.load_case(TWO)["overlap"]
        self.assertEqual(sorted(case["features"]), ["count-lines", "line-report"])
        items = {name: {"state": "running", "overlaps": [next(one for one in case["features"] if one != name)]}
                 for name in case["features"]}
        write(os.path.join(self.folder, "tally"), "status.json", json.dumps({"items": items}))
        code, out, err = run_script("loop_features.py", "list", "--json", "--repo", self.production,
                                    "--specs", self.specs, env=self.env)
        self.assertEqual(code, 0, out + err)
        rows = {row["feature"]: row for row in json.loads(out)}
        self.assertEqual(rows["count-lines"]["overlaps"], ["line-report"])
        self.assertEqual(rows["line-report"]["overlaps"], ["count-lines"])
        self.assertEqual({row["split"] for row in rows.values()}, {"tally"})

    def test_the_two_features_name_the_same_file_and_the_case_says_what_a_lead_should_do(self):
        case = dry_run.load_case(TWO)
        for name in self.ORDER:
            self.assertIn(case["overlap"]["files"][0], self.text(self.folder, "tally", name, "feature.md"))
        for expected in case["expect"]["lead_should"]:
            path, _, lines = expected["source"].partition(":")
            first, _, last = lines.partition("-")
            with open(os.path.join(os.path.dirname(SCRIPTS), path), encoding="utf-8") as handle:
                text = " ".join("".join(handle.readlines()[int(first) - 1:int(last)]).split())
            self.assertIn(expected["quote"], text)
        code, out = self.report("--lead", "agent")
        self.assertIn("NOTE  expected of the lead, checked in a live run only, not here: name every pair", out)
        self.assertIn("(skills/project-lead/SKILL.md:104-110)", out)

    def test_a_case_feature_no_split_holds_fails_the_report_and_names_it(self):
        shutil.rmtree(os.path.join(self.folder, "tally", "line-report"))
        out = self.failed("every feature the case expects is a folder of the project: no feature folder for "
                          "line-report in tally")
        self.assertNotIn("pass  line-report", out)


class Clean(Layout2):
    """clean removes the sandbox with the loop home it made, and nothing in the person's own loop home."""

    def make_work(self, home, name, origin):
        """Make a feature checkout under <home>/work/<project>/ cloned from an origin, as the step does."""
        folder = os.path.join(home, "work", TALLY, name)
        subprocess.run(["git", "clone", "-q", origin, folder], check=True, capture_output=True)
        return folder

    def test_clean_removes_the_work_checkouts_and_driver_files_of_the_sandbox_and_nothing_else(self):
        self.begin2(TALLY)
        origin = os.path.join(self.sandbox, "origin.git")
        mine = self.make_work(self.home, "count-lines", origin)
        elsewhere = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, elsewhere, True)
        subprocess.run(["git", "init", "-q", os.path.join(elsewhere, "other.git")], check=True, capture_output=True)
        theirs = self.make_work(self.person_home, "another-feature", os.path.join(elsewhere, "other.git"))
        key = loop_paths.run_key(self.resolved(), "tally")
        for name in (f"{key}.lock", f"{key}.state.json", f"{key}.stop"):
            write(os.path.join(self.home, "project-run"), name, "x")
        write(os.path.join(self.home, "project-run", f"{key}-sessions"), "session-1.out", "x")
        person_run = os.path.join(self.person_home, "project-run")
        for name in (f"{key}.lock", f"{key}.state.json", "unrelated.lock"):
            write(person_run, name, "theirs")
        sentinel = write(os.path.dirname(self.sandbox), "sentinel.txt", "keep")
        sentinel_work = write(os.path.join(self.person_home, "work", "other-project"), "keep.txt", "keep")
        mark_reported(self.person_home, self.sandbox)  # a run that never reported is kept
        code, out, err = run_script("dry_run.py", "clean", self.sandbox, env=self.person)
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(self.sandbox))
        self.assertFalse(os.path.exists(mine))
        self.assertFalse(os.path.exists(os.path.join(self.home, "project-run")))
        for kept in (theirs, sentinel, sentinel_work, os.path.join(person_run, "unrelated.lock"),
                     os.path.join(person_run, f"{key}.lock"), os.path.join(person_run, f"{key}.state.json")):
            self.assertTrue(os.path.exists(kept), kept)

    def test_clean_of_a_run_that_made_no_checkout_makes_no_work_folder_and_keeps_what_is_there(self):
        self.begin2(TALLY)
        sentinel = write(os.path.join(self.person_home, "work", "other-project"), "keep.txt", "keep")
        mark_reported(self.person_home, self.sandbox)  # a run that never reported is kept
        code, out, err = run_script("dry_run.py", "clean", self.sandbox, env=self.person)
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(os.path.join(self.person_home, "work", TALLY)))
        self.assertTrue(os.path.exists(sentinel))
        self.assertFalse(os.path.exists(self.sandbox))

    def test_the_projects_work_folder_goes_when_its_last_checkout_does_and_work_stays(self):
        self.begin2(TALLY)
        os.makedirs(os.path.join(self.person_home, "work"))  # a work folder an earlier run, or a person, made
        theirs = self.make_work(self.person_home, "count-lines", os.path.join(self.sandbox, "origin.git"))
        self.make_work(self.home, "count-lines", os.path.join(self.sandbox, "origin.git"))
        mark_reported(self.person_home, self.sandbox)  # a run that never reported is kept
        code, out, err = run_script("dry_run.py", "clean", self.sandbox, env=self.person)
        self.assertEqual(code, 0, out + err)
        self.assertFalse(os.path.exists(self.sandbox))  # with its own checkout
        self.assertTrue(os.path.isdir(theirs), "a checkout in the person's own loop home is not the sandbox's")
        self.assertTrue(os.path.isdir(os.path.join(self.person_home, "work")))


class Guarded(Stepper):
    """project-guarded: the three-feature split with `Guard scan: enforce` and one pack in its preflight."""

    CASE = GUARDED
    LINE = "{}'s guard scan ran at merge, in enforce mode, and refused nothing"

    def test_the_case_sets_enforce_and_the_pack_through_its_own_preflight(self):
        text = self.text(self.folder, "tally", "preflight.md")
        self.assertIn("- Guard scan: enforce\n", text)
        with open(project_guard.INDEX, encoding="utf-8") as handle:
            index = [pack["id"] for pack in json.load(handle)["packs"]]
        self.assertEqual(project_guard.read_packs(text), index)  # the pack the index ships, chosen on the Guardrails line
        self.assertIn(f"- Guardrails: none \u00b7 Packs: {index[0]}\n", text)
        self.assertEqual(dry_run.load_case(GUARDED)["guard_scan"], "enforce")
        self.assertNotIn("Guard scan", dry_run.SETTINGS)  # the shared preflight text is not where it is set

    def test_enforce_with_no_finding_merges_every_feature_and_the_report_passes(self):
        self.deliver()
        code, out = self.report("--lead", "agent")
        self.assertEqual(code, 0, out)
        self.assertNotRegex(out, r"(?m)^fail  ")
        self.assertNotIn("in report mode", out)
        for name in FEATURES:
            self.assertIn(f"pass  {self.LINE.format(name)}", out)
        record = load(os.path.join(self.folder, "tally", "status.json"))["items"]["count-lines"]["guard_scan"]
        self.assertEqual((record["mode"], record["outcome"], record["findings"]), ("enforce", "pass", []))

    def test_enforce_with_one_blocking_finding_does_not_merge_the_item_and_the_report_says_so(self):
        self.how = {"count-lines": "blocked"}
        for name in ("start", "tip"):
            self.assertEqual(self.step(name)[0], 0)
        self.step("run", "--feature", "count-lines")
        item = load(os.path.join(self.folder, "tally", "status.json"))["items"]["count-lines"]
        self.assertNotEqual(item["state"], "merged")
        self.assertIn("refuses the merge", item["reason"])
        self.assertEqual((item["guard_scan"]["mode"], item["guard_scan"]["outcome"]), ("enforce", "fail"))
        out = self.failed("count-lines ends merged in status.json")
        line = [one for one in out.splitlines() if one.startswith("fail  " + self.LINE.format("count-lines"))]
        self.assertEqual(len(line), 1, out)
        self.assertIn("refuses the merge", line[0])
        self.assertIn(".env", line[0])

    def test_the_guard_check_reads_the_mode_from_the_case(self):
        passing = {"mode": "enforce", "required": False, "outcome": "pass", "findings": [], "not_scanned": [],
                   "unscanned_blocks": True, "counts": {"error": 0, "warning": 0, "note": 0}, "packs": [],
                   "commits": 1, "plugin_version": "1", "index_sha256": "a" * 64, "data_sha256": "b" * 64,
                   "fixture_markers": []}

        def look(mode, record):
            """Return the (what, passed, detail) one guard check adds for a record."""
            added = []
            dry_run.guard_check(lambda what, ok, detail="": added.append((what, ok, detail)), "x",
                                {"guard_scan": record}, mode)
            return added[0]

        what, ok, _ = look("enforce", passing)
        self.assertEqual((what, ok), ("x's guard scan ran at merge, in enforce mode, and refused nothing", True))
        self.assertFalse(look("enforce", {**passing, "mode": "report"})[1])  # a report record is not enforce's
        self.assertFalse(look("enforce", {**passing, "outcome": "skipped"})[1])
        self.assertFalse(look("enforce", {})[1])
        blocked = {**passing, "outcome": "fail", "findings": [{"rule_id": "secrets/secret-file-name", "file": "t.py",
                                                              "line": 1, "message": "skip", "commit": None}]}
        what, ok, detail = look("enforce", blocked)
        self.assertFalse(ok)
        self.assertIn("refuses the merge", detail)
        for outcome in ("pass", "fail", "skipped"):  # report keeps its own wording and pass rule
            what, ok, _ = look("report", {**passing, "mode": "report", "outcome": outcome})
            self.assertEqual((what, ok), ("x's guard scan ran at merge, in report mode", True))
        self.assertFalse(look("report", passing)[1])  # an enforce record is not the report cases'
        self.assertFalse(look("report", {})[1])


class LeadDry(Layout2):
    """lead --dry prints the exact command and the caps and starts nothing."""

    def test_the_dry_print_shows_the_command_and_caps_and_starts_no_process_and_writes_no_record(self):
        self.begin2(TALLY, "--lead", "agent")
        with mock.patch.object(dry_run_agent, "subprocess") as process, mock.patch.dict(os.environ, self.env):
            popen = process.Popen
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = dry_run.main(["lead", self.sandbox, "--dry", "--usd", "25", "--hours", "2"])
        self.assertEqual(code, 0)
        popen.assert_not_called()
        text = out.getvalue()
        self.assertIn("nothing is started", text)
        self.assertIn("--max-budget-usd 25", text)
        self.assertIn("caps: budget 25.0 usd (--usd), time limit 2 hour(s) (--hours), permission mode auto", text)
        self.assertIn("/engineering-loop:project-lead", text)
        self.assertIn("start --split [split]", text)
        self.assertIn("run --feature for each feature", text)
        self.assertNotIn("run --item", text)
        self.assertFalse(os.path.exists(dry_run_agent.record_path(self.sandbox)))

    def test_the_dry_print_is_what_the_real_lead_session_is_started_with(self):
        self.begin2(TALLY, "--lead", "agent")
        paths = self.resolved()
        with mock.patch.dict(os.environ, self.env):
            argv, word, _ = dry_run_agent.lead_command(self.sandbox, paths, "auto", None, 25.0)
            with mock.patch.object(dry_run_agent, "subprocess") as process, mock.patch.object(
                    dry_run_agent.project_run, "join_job"), mock.patch.object(
                    dry_run_agent.project_run, "wait_leader"), mock.patch.object(
                    dry_run_agent.project_run, "end_group"):
                popen = process.Popen
                popen.return_value.returncode = 0
                dry_run_agent.run_lead(self.sandbox, paths, "auto", None, 1.0, 25.0)
        started = popen.call_args.args[0]
        self.assertEqual([part for part in started if "session-id" not in part and len(part) != 36],
                         [part for part in argv if "session-id" not in part and len(part) != 36])
        self.assertIn("--max-budget-usd", started)

    def test_a_driver_led_sandbox_is_refused_by_the_dry_print_as_by_the_real_lead(self):
        self.begin2(TALLY)
        code, out, err = run_script("dry_run.py", "lead", self.sandbox, "--dry", env=self.env)
        self.assertEqual(code, 2, out)
        self.assertIn("not an agent-led project dry run", err)

    def dry(self, *more):
        """Run `lead --dry` in this process; return (exit code, its output)."""
        out = io.StringIO()
        with mock.patch.object(dry_run_agent, "subprocess") as process, mock.patch.dict(os.environ, self.env):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = dry_run.main(["lead", self.sandbox, "--dry", *more])
        process.Popen.assert_not_called()
        return code, out.getvalue()

    def test_the_dry_print_shows_the_model_option_when_a_model_is_given(self):
        self.begin2(TALLY, "--lead", "agent")
        code, text = self.dry("--model", "model-placeholder-1")
        self.assertEqual(code, 0, text)
        self.assertIn("--model model-placeholder-1", text.splitlines()[1])
        self.assertIn("model: model-placeholder-1 (--model)", text)
        self.assertIn("models the plugin's agents declare", text)

    def test_no_model_is_set_when_none_is_given_and_no_name_is_a_default_in_the_code(self):
        self.begin2(TALLY, "--lead", "agent")
        code, text = self.dry()
        self.assertEqual(code, 0, text)
        self.assertNotIn("--model", text.splitlines()[1])
        self.assertIn("model: not set: the tool uses its own", text)
        for name in ("dry_run.py", "dry_run_agent.py"):
            with open(os.path.join(SCRIPTS, name), encoding="utf-8") as handle:
                self.assertNotRegex(handle.read().lower(), r"claude-[a-z]+-\d|\bmodel\w*\s*=\s*[\'\"][a-z]")

    def test_a_model_that_is_not_a_model_name_is_refused_and_nothing_is_started(self):
        self.begin2(TALLY, "--lead", "agent")
        for bad in ("--evil", "a b", "x;y", "m" * 70):
            code, text = self.dry(f"--model={bad}")
            self.assertEqual(code, 2, bad)
            self.assertIn("is not a model name", text)

    def test_a_custom_command_must_carry_the_model_and_then_gets_it_where_it_writes_it(self):
        self.begin2(TALLY, "--lead", "agent")
        code, text = self.dry("--model", "model-placeholder-1", "--agent-command", "agent __PROMPT__ __MODE__")
        self.assertEqual(code, 2, text)
        self.assertIn("needs __MODEL__", text)
        code, text = self.dry("--model", "model-placeholder-1", "--agent-command", "agent -m __MODEL__ __PROMPT__")
        self.assertEqual(code, 0, text)
        self.assertIn("-m model-placeholder-1", text)

    def test_the_real_lead_session_is_started_with_the_model_and_records_it(self):
        self.begin2(TALLY, "--lead", "agent")
        paths = self.resolved()
        with mock.patch.dict(os.environ, self.env), mock.patch.object(dry_run_agent, "subprocess") as process, \
                mock.patch.object(dry_run_agent.project_run, "join_job"), mock.patch.object(
                    dry_run_agent.project_run, "wait_leader"), mock.patch.object(dry_run_agent.project_run, "end_group"):
            process.Popen.return_value.returncode = 0
            dry_run_agent.run_lead(self.sandbox, paths, "auto", None, 1.0, 25.0, "model-placeholder-1")
        started = process.Popen.call_args.args[0]
        self.assertEqual(started[-2:], ["--model", "model-placeholder-1"])
        self.assertEqual(dry_run_agent.load_record(self.sandbox)["sessions"][0]["model"], "model-placeholder-1")
