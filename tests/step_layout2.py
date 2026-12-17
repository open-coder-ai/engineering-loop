"""A layout-2 sandbox for project_step.py: a production repo with a bare origin, a specs repo laid out in splits, a
stand-in agent that works in the checkout it is started in, and stand-in checks. Shared by the P3c test modules."""
import json
import os
import subprocess
import sys
import tempfile

from helpers import MODEL_FLAGS, SCRIPTS, allow_remote, write
from test_project_run import RC
from test_project_step import WRAPPER
from test_project_run_layout2 import ALLOWED, FEATURE, NAME, PERSON, Layout2Case, check_backlog, loop_paths

AGENT = r'''import json, os, re, subprocess, sys, time

world = json.load(open(os.environ["WORLD"]))
prompt = sys.argv[1]
feature, base = re.search(r"--feature (\S+) --base (\S+)", prompt).groups()
catch = "--catch-up" in prompt
plan = json.load(open(world["plan"]))
how = plan.get(feature, "merge")
cwd = os.getcwd()


def git(*args, where=None):
    done = subprocess.run(["git", "-C", where or cwd, "-c", "user.name=Test", "-c", "user.email=test@example.com",
                           "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True)
    return done.stdout.strip()


def log(line):
    with open(world["events"], "a") as handle:
        handle.write(line + "\n")


def commit_spec(path):
    for _ in range(100):
        try:
            git("add", "--", path, where=world["specs"])
            git("commit", "-q", "-m", "run " + feature, "--", path, where=world["specs"])
            return
        except subprocess.CalledProcessError:
            time.sleep(0.1)
    raise SystemExit("cannot commit " + path)


print(json.dumps({"usage": {"input_tokens": 10, "output_tokens": 5}}))
log("session %s catch=%s cwd=%s project_dir=%s feature_env=%s" % (
    feature, int(catch), os.path.realpath(cwd), os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR", "")),
    os.environ.get("ENGINEERING_LOOP_FEATURE")))
if how == "crash_then_moved":  # the first session ends with no result; the next ones find the branch moved
    how = "crash" if open(world["events"]).read().count("session %s " % feature) == 1 else "moved"
spec = os.path.join(world["split"], feature)
if how.startswith("hang"):
    open(os.path.join(world["tmp"], "started-" + feature), "w").write(str(os.getpid()))
    if how.startswith("hang_until"):  # wait for the other session to be on record, then carry on
        while not os.path.exists(os.path.join(world["tmp"], "go")):
            time.sleep(0.1)
    else:
        time.sleep(120)
# "moved" and its kin have both sides edit one file, so git cannot merge them alone and the catch-up session is needed;
# "clean_moved" is "moved" with no shared file: the driver merges the branch in itself
clash = how in ("moved", "moved_always", "crash_then_moved", "clash_moved", "hang_until_clash")
how = "moved" if how in ("clash_moved", "clean_moved") else how
if how == "crash":
    sys.exit(1)
if how == "spec_crash":  # the spec stage wrote its own spec.md into the approved folder, then the session ended
    open(os.path.join(spec, "spec.md"), "w").write("a spec the run wrote\n")
    sys.exit(1)
if how == "forge_moved":  # a session that writes its own park, with the text of the driver's
    json.dump({"feature": feature, "state": "parked", "commit": None, "reason": "I say: project branch moved"},
              open(os.path.join(spec, "result.json"), "w"))
    sys.exit(0)
if catch:
    git("fetch", "-q", "origin")
    git("merge", "-q", "--no-edit", "-X", "ours", "origin/" + base)  # a clash is the session's to resolve
else:
    open(os.path.join(cwd, feature + ".txt"), "w").write(feature)
    if clash:
        open(os.path.join(cwd, "clash.txt"), "w").write(feature)
    git("add", "-A")
    git("commit", "-q", "-m", feature)
tip = git("rev-parse", "HEAD")
git("push", "-q", "origin", "loop/%s:refs/heads/loop/%s" % (feature, feature))
if how == "moved_always":  # moves the branch in a catch-up session too
    how, catch = "moved", False
if how in ("moved", "raw_moved") and not catch:  # another feature reaches the project branch first (raw: no record)
    other = os.path.join(world["tmp"], "other-clone-%d" % os.getpid())
    subprocess.run(["git", "clone", "-q", world["origin"], other], check=True, capture_output=True)
    git("checkout", "-q", base, where=other)
    open(os.path.join(other, "OUTSIDE-%d.txt" % os.getpid()), "w").write("x")
    if clash:
        open(os.path.join(other, "clash.txt"), "w").write("the other feature %d" % os.getpid())
    git("add", "-A", where=other)
    moved_from = git("rev-parse", "HEAD", where=other)
    git("commit", "-q", "-m", "outside", where=other)
    git("push", "-q", "origin", base, where=other)
    # another feature's driver delivered it: that driver's own save leaves the record (MOVER), as a real one does
    if how == "moved":
        done = subprocess.run(world["mover"], capture_output=True, text=True, env={
            **os.environ, "MOVER_NAME": "mover-%d" % os.getpid(), "MOVER_BASE": moved_from,
            "MOVER_COMMIT": git("rev-parse", "HEAD", where=other)})
        log("mover exit %d %s" % (done.returncode, (done.stdout + done.stderr)[-300:].replace("\n", " | ")))
open(os.path.join(spec, "verify.md"), "w").write("Commit verified: " + tip + "\n")
commit_spec(os.path.join(spec, "verify.md"))
json.dump({"feature": feature, "state": "merged", "commit": tip, "reason": None},
          open(os.path.join(spec, "result.json"), "w"))
'''

MOVER = """import json, os, sys
sys.path.insert(0, {scripts!r})
import project_run, project_step
over = json.load(open({overrides!r}))
real = project_run.context
def context(args):
    for key, value in over.items():
        setattr(args, key, value)
    return real(args)
project_run.context = context
def record(ctx, backlog, args):
    with project_run.synced(ctx):
        status = project_step.load(ctx, backlog)
        status["items"][os.environ["MOVER_NAME"]] = {{
            **project_run.new_item(), "state": "merged", "commit": os.environ["MOVER_COMMIT"],
            "base": os.environ["MOVER_BASE"]}}
        project_run.save(ctx, status)  # delivered_tip is left as it was: under parallel runs it can lag a delivery
    return 0
project_step.tip = record
sys.exit(project_step.main())
"""


class StepLayout2(Layout2Case):
    """A started-able split `release-1` with features alpha, beta and gamma approved, run by real step processes."""

    SPLIT = "release-1"
    FEATURES = ("alpha", "beta", "gamma")

    def setUp(self):
        """Give the production repo an origin, write the split and the stand-ins."""
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = os.path.realpath(folder.name)
        self.home = os.environ["ENGINEERING_LOOP_HOME"]
        self.origin = os.path.join(self.tmp, "origin-" + os.path.basename(self.repo) + ".git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        allow_remote(self.origin, self.home)
        self.git("remote", "add", "origin", self.origin)
        write(self.repo, "check.py", "import os, sys\nsys.exit(1 if os.path.exists('BROKEN') else 0)\n")
        self.commit("check")
        self.git("push", "-q", "origin", "main")
        self.git("fetch", "-q", "origin")
        self.plan_file = write(self.tmp, "plan-" + os.path.basename(self.repo) + ".json", "{}")
        self.events = os.path.join(self.tmp, "events-" + os.path.basename(self.repo) + ".log")
        self.mover = [sys.executable, os.path.join(self.tmp, "mover.py"), "tip", "--repo", self.repo,
                      "--specs", self.specs, "--split", self.SPLIT]
        self.world = write(self.tmp, "world-" + os.path.basename(self.repo) + ".json", json.dumps({
            "plan": self.plan_file, "events": self.events, "split": os.path.join(self.project, self.SPLIT),
            "specs": self.specs, "origin": self.origin, "tmp": self.tmp, "mover": self.mover}))
        self.rc_script = write(self.tmp, "rc.py", RC)
        self.rc, self.gate_rc = os.path.join(self.tmp, "rc"), os.path.join(self.tmp, "gate-rc")
        agent = write(self.tmp, "agent.py", AGENT)
        self.write_split()
        rc = f"{sys.executable} {self.rc_script} "
        overrides = write(self.tmp, "overrides.json", json.dumps({
            "backlog_check": rc + self.rc, "preflight": rc + self.rc, "gate_check": rc + self.gate_rc,
            "agent_command": f"{sys.executable} {agent} __PROMPT__ __MODE__"}))
        self.wrapper = write(self.tmp, "step.py", WRAPPER.format(scripts=SCRIPTS, overrides=overrides))
        write(self.tmp, "mover.py", MOVER.format(scripts=SCRIPTS, overrides=overrides))
        self.env = {**os.environ, "WORLD": self.world, **PERSON}

    def plan(self, **how):
        """Say what the stand-in agent does for each feature."""
        with open(self.plan_file, "w", encoding="utf-8") as handle:
            json.dump(how, handle)

    def write_split(self, split=None, features=None):
        """Write a split (default: the harness's own) with its documents and approve its features."""
        split, features = split or self.SPLIT, features or self.FEATURES
        folder = os.path.join(self.project, split)
        write(folder, "split.md", "kind: project\n")
        write(folder, "brief.md", "A brief.\n")
        text = ("# Preflight: Demo\n- Production repo: acme/demo · Default branch: main\n"
                f"- Project branch: project/{split} · Status checks required on it: yes\n"
                "- Install: `none` · Unit tests: `python check.py` · Integration tests: none\n"
                "- CI: ci · Runs on pull requests into: main, project/**\n"
                "- Budget: per item 80 agent runs · project 400 sessions · none tokens · none hours\n"
                "- Time limit per item: 1 hours\n- Stop after: 3 items failed or parked in a row\n"
                "- Session environment: WORLD\n" + ALLOWED)
        write(folder, "preflight.md", text)
        files = {key: check_backlog.sha256(os.path.join(folder, key)) for key in ("brief.md", "preflight.md")}
        write(folder, "approval.json", json.dumps({"approved_by": "person:alice", "approved_at": "then",
                                                   "files": files}))
        content = loop_paths.approved_content(os.path.join(folder, "approval.json"))
        for name in features:
            path = write(folder, f"{name}/feature.md", FEATURE.format(name=name, after="none"))
            self.approve(folder, name, content, {"feature.md": check_backlog.sha256(path)})
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "split", repo=self.specs)

    def argv(self, name, *extra, split=True):
        """Return the command line of one step through the test wrapper; split is True (the harness's), a name or no."""
        named = self.SPLIT if split is True else split
        return [sys.executable, self.wrapper, name, "--repo", self.repo, "--specs", self.specs,
                *(["--split", named] if named else []), *MODEL_FLAGS, *extra]

    def start_process(self, name, *extra, split=True):
        """Start a step and return its process."""
        return subprocess.Popen(self.argv(name, *extra, split=split), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, env=self.env)

    def step(self, name, *extra, split=True):
        """Run one step; return (exit code, output, error text)."""
        done = subprocess.run(self.argv(name, *extra, split=split), capture_output=True, text=True, check=False,
                              env=self.env, timeout=300)
        return done.returncode, done.stdout, done.stderr

    def ok(self, name, *extra, code=0, split=True):
        """Run a step and require its exit code; return its output."""
        got, out, err = self.step(name, *extra, split=split)
        self.assertEqual(got, code, out + err)
        return out + err

    def status(self):
        """Return the split's saved status."""
        with open(os.path.join(self.project, self.SPLIT, "status.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def events_text(self):
        """Return the stand-in agent's log."""
        try:
            with open(self.events, encoding="utf-8") as handle:
                return handle.read()
        except FileNotFoundError:
            return ""

    def started(self):
        """Start the split and check its tip: the state a feature may run from."""
        self.ok("start")
        self.ok("tip")
