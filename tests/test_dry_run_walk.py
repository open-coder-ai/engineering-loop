"""A dry run driven by hand, walked from the build commit to clean with no model: one sandbox started as a session
starts it, the person's loop home for that session's hooks and direct scripts, the sandbox's own for dry_run.py exec."""
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, bashed, mark_reported, run_script, write
from test_dry_run import PLAN, SPEC, TEST, VERIFY

sys.path.insert(0, SCRIPTS)
import onboard_doctor  # noqa: E402

# on Windows a bare "bash" reaches System32's WSL launcher before PATH is searched: name Git Bash by its path
AGENT_BASH = (onboard_doctor.git_bash() if os.name == "nt" else None) or "bash"

PY = "python3"
CODE = "TOP = 1\n"
CLEAN = "none: checked the diff against the plan\nfindings: 0 blocking, 0 non-blocking\n"


class Session(unittest.TestCase):
    """A hand-driven dry run: a sandbox started with the person's HOME in a temp folder, and the steps of its stages."""

    def setUp(self):
        root = os.path.realpath(self.enterContext(tempfile.TemporaryDirectory()))
        home, temp = os.path.join(root, "home"), os.path.join(root, "tmp")
        os.makedirs(home)
        os.makedirs(temp)
        self.env = {"HOME": home, "USERPROFILE": home, "TMPDIR": temp, "TMP": temp, "TEMP": temp,
                    "ENGINEERING_LOOP_HOME": "", "ENGINEERING_LOOP_SPECS": ""}
        self.root, self.person = root, os.path.join(home, ".engineering-loop")
        self.sandbox = os.path.join(root, "sandbox")
        code, out, err = run_script("dry_run.py", "start", "--dir", self.sandbox, "--case", "word-count",
                                    env=self.env)
        self.assertEqual(code, 0, out + err)
        self.production = os.path.join(self.sandbox, "production")
        self.specs = os.path.join(self.sandbox, "specs")
        self.failed = []

    # the three ways a step reaches the loop: the hook before a tool call, a script run directly, one run by exec

    def hook(self, tool, given):
        """Return the gate's reason for refusing a tool call of this session, "" when it says nothing."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": self.production, "tool_input": given}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, cwd=self.production,
                                    stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else ""

    def note(self, step, ok, said):
        """Keep a step that should have passed and did not."""
        if not ok:
            self.failed.append(f"{step}: {said.strip()[:600]}")

    def allowed(self, step, command):
        """Ask the hook about a command."""
        reason = self.hook("Bash", {"command": command})
        self.note(f"{step} [hook]", not reason, reason)

    def shell(self, step, command, cwd=None):
        """A Bash call: the hook, then the command itself."""
        self.allowed(step, command)
        done = subprocess.run([AGENT_BASH, "-c", command], cwd=cwd or self.production, capture_output=True, text=True,
                              check=False, env={**os.environ, **self.env})
        self.note(step, done.returncode == 0, done.stdout + done.stderr)
        return done.stdout

    def file(self, step, path, text):
        """A Write call: the hook, then the file."""
        reason = self.hook("Write", {"file_path": path, "content": text})
        self.note(f"{step} [hook]", not reason, reason)
        write(os.path.dirname(path), os.path.basename(path), text)

    def script(self, step, name, *words, through=True, cwd=None, env=None):
        """A plugin script as the session calls it: through dry_run.py exec, or directly; the hook sees the call."""
        head = ["dry_run.py", "exec", name] if through else [name]
        line = [PY, bashed(os.path.join(SCRIPTS, head[0])), *head[1:], *words]
        self.allowed(step, shlex.join(line))
        code, out, err = run_script(*head, *words, env={**self.env, **(env or {})}, cwd=cwd or self.production)
        self.note(step, code == 0, f"exit {code}: {out}{err}")
        return out

    def agent(self, step, spec, agent, stage, task=None, findings=None, head=None, work=None, reply=""):
        """An Agent call: the run-log hook before it and after it, as hooks/claude-hooks.json wires them."""
        words = [f"spec={spec}", f"stage={stage}", f"agent={agent}"] + [
            f"{key}={value}" for key, value in (("task", task), ("findings", findings), ("head", head)) if value]
        call = {"tool_name": "Agent", "cwd": self.production,
                "tool_input": {"prompt": "RUN-LOG: " + shlex.join(words), "model": "opus",
                               "subagent_type": f"engineering-loop:{agent}"}}
        for when, extra in (("pre", {}), ("post", {"tool_response": {"status": "completed", "content": reply}})):
            if when == "post" and work:
                work()
            code, out, err = run_script("run_log_hook.py", when, env=self.env, cwd=self.production,
                                        stdin=json.dumps({**call, **extra}))
            self.note(f"{step} [run-log {when}]", code == 0 and "not recorded" not in out, out + err)

    def git(self, repo, *args):
        """Return the output of git, run by the test itself (not a step of the session)."""
        return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout.strip()

    # the stages

    def build(self):
        """Reserve, spec and plan the feature, then the build stage's commits on the loop branch."""
        self.script("reserve split", "loop_features.py", "split", "add", "--name", "single", "--single")
        self.script("reserve feature", "loop_features.py", "add", "--name", "top-words", "--split", "single")
        folder = os.path.join(self.specs, "word-count", "single", "top-words")
        self.shell("feature branch", "git checkout -q -b loop/top-words")
        self.file("write spec.md", os.path.join(folder, "spec.md"), SPEC)
        self.file("write plan.md", os.path.join(folder, "plan.md"), PLAN + "- Test files: tests/test_top.py\n")
        self.file("write plan review", os.path.join(folder, ".run", "plan-review.json"),
                  json.dumps({"tasks": [{"id": "T01"}], "findings": [], "verdict": "ok"}))
        self.script("seal plan review", "check_coverage.py", folder, "--seal")
        self.file("write the test", os.path.join(self.production, "tests", "test_top.py"), TEST)
        self.file("write the code", os.path.join(self.production, "wordcount", "top.py"), CODE)
        self.shell("run the tests", f"{PY} -m unittest discover -s tests")
        self.shell("build commit", 'git add -A && git commit -q -s -m "feat: top words"')
        return folder

    def verify(self, folder):
        """The verify stage: prepare, stamp, the verifier's own calls, then the record sealed and checked."""
        out = self.script("prepare the checkout", "verify_checkout.py", "prepare")
        found = dict(line.split(": ", 1) for line in out.splitlines() if ": " in line)
        checkout, head = found.get("checkout", ""), found.get("commit", "")
        self.assertTrue(checkout, self.failed)  # every path below is in the checkout
        stamp = self.script("stamp", "verify_record.py", "stamp", folder).strip()
        handoff = os.path.join(folder, ".run", "handoff", "verify")
        at = shlex.quote(checkout)
        self.shell("verifier: make its folders", f"mkdir -p {shlex.quote(handoff)} {at}/build/scratch")
        self.shell("verifier: check the commit", f"cd {at} && git rev-parse HEAD")
        self.shell("verifier: run the tests",
                   f"cd {at} && env -u PYTHONPATH PYTHONDONTWRITEBYTECODE=1 {PY} -m unittest discover -s tests")
        self.shell("verifier: copy to scratch", f"cp -r {at}/tests {at}/wordcount {at}/build/scratch/")
        for name in ("tests/test_scratch.py", "wordcount/__init__.py", "wordcount/__main__.py"):
            self.file(f"verifier: scratch {name}", os.path.join(checkout, "build", "scratch", name), "X = 1\n")
        self.file("verifier: notes", os.path.join(handoff, "notes.md"), "notes\n")
        self.script("verifier: repo status", "loop_git.py", "status", checkout, through=False)
        item = {"ENGINEERING_LOOP_ALLOWED": json.dumps([f"{PY} -m unittest"])}  # what an item session's driver sets
        self.script("run_in_checkout.py, run directly", "run_in_checkout.py", checkout, PY, "-m", "unittest",
                    "discover", "-s", "tests", through=False, env=item)
        self.agent("verifier", folder, "verifier-agent", "verify", work=lambda: self.file(
            "write verify.md", os.path.join(folder, "verify.md"), VERIFY.replace("__STAMP__", stamp)))
        self.script("checkout status", "verify_checkout.py", "status", checkout)
        self.script("seal verify.md", "verify_record.py", "seal", folder)
        self.script("check verify.md", "verify_record.py", "check", folder)
        return checkout, head

    def evidence(self, folder, checkout, head):
        """The branch review record and the diff evidence."""
        branch = os.path.join(folder, ".run", "handoff", "branch")
        self.agent("branch reviewer", folder, "reviewer-agent", "build",
                   findings=os.path.join(branch, "findings-review.md"), head=head)
        reply = os.path.join(folder, ".run", "reply-findings-review.md")
        self.file("write the branch review reply", reply, CLEAN)
        self.script("save the branch review", "collect_run_summary.py", "save-findings", folder,
                    os.path.join(branch, "findings-review.md"), "--file", reply)
        self.agent("evidence lister", folder, "reviewer-agent", "verify")
        listing = os.path.join(folder, ".run", "reply-evidence.md")
        self.file("write the evidence reply", listing, "")
        self.script("save the diff evidence", "collect_run_summary.py", "save-evidence", folder, "--file", listing)
        self.script("clean the checkout", "verify_checkout.py", "clean", checkout)

    def close(self, folder, head):
        """The close security review, begun and returned through the run-log hook, and its reply saved."""
        findings = os.path.join(folder, ".run", "handoff", "close", "findings-close-security.md")
        self.agent("close reviewer", folder, "close-security-reviewer-agent", "ship", findings=findings, head=head, reply=CLEAN)
        reply = os.path.join(folder, ".run", "reply-findings-close-security.md")
        self.file("write the close reply", reply, CLEAN)
        self.script("save the close review", "collect_run_summary.py", "save-findings", folder, findings,
                    "--file", reply)

    def commit_specs(self, step, message):
        """Commit the specs repo, as each stage does."""
        specs, mine = shlex.quote(self.specs), "word-count/single/top-words"
        self.shell(step, f"git -C {specs} add -- {mine} && git -C {specs} commit -q -s -m {shlex.quote(message)} -- "
                   f"{mine}")

    def finish(self, folder):
        """The run summary, the kept log and the removal of .run/, then report and clean."""
        self.script("write run-summary.md", "collect_run_summary.py", "write", folder, "--ci-state", "not-run",
                    "--result", "dry run: stopped before the pull request")
        self.commit_specs("commit the summary", "word-count: summary")
        self.script("keep the run log", "keep_run_log.py", folder)
        self.commit_specs("commit the kept log", "word-count: kept log")
        self.script("remove .run", "keep_run_log.py", folder, "--remove-run")


class Walk(Session):
    """Every correct step of the run passes."""

    def test_every_correct_step_passes(self):
        folder = self.build()
        self.commit_specs("commit spec and plan", "word-count: spec and plan")
        checkout, head = self.verify(folder)
        self.evidence(folder, checkout, head)
        self.commit_specs("commit verify.md", "word-count: verify")
        self.shell("push", "git push -q -u origin loop/top-words")
        self.script("check pr before the close review", "loop_gate.py", "check", "pr", through=False)
        self.close(folder, head)
        self.script("check pr, directly", "loop_gate.py", "check", "pr", through=False)
        self.script("check pr, through exec", "loop_gate.py", "check", "pr")
        self.finish(folder)
        code, out, err = run_script("dry_run.py", "report", env=self.env, cwd=self.production)
        self.note("report", code == 0, "\n".join(line for line in (out + err).splitlines()
                                                 if not line.startswith("pass")))
        code, out, err = run_script("dry_run.py", "clean", env=self.env, cwd=self.root)
        self.note("clean", code == 0 and not os.path.exists(self.sandbox), out + err)
        self.assertEqual(self.failed, [], "\n\n" + "\n\n".join(self.failed))


class Refused(Session):
    """What the walk's steps let through only for the real thing."""

    def direct(self, name, *words):
        """Run a script as the session does, with no exec; return (exit code, what it said)."""
        code, out, err = run_script(name, *words, env=self.env, cwd=self.production)
        return code, out + err

    def by_exec(self, name, *words):
        """The same through dry_run.py exec."""
        return self.direct("dry_run.py", "exec", "--dir", self.sandbox, name, *words)

    def forge(self, checkout):
        """Make a repository that looks like a checkout, and list it in the sandbox's own record as prepare would."""
        shutil.copytree(self.production, checkout)
        head = self.git(checkout, "rev-parse", "HEAD")
        write(os.path.join(checkout, ".git"), "engineering-loop-verify-checkout", f"{head}\nforged\n")
        write(os.path.join(self.sandbox, "loop-home"), "verify-checkouts.json", json.dumps(
            {"checkouts": {checkout: {"token": "forged", "repo": self.production, "commit": head}}}))

    def note_in(self, folder):
        """A Write call into a spec folder."""
        return {"file_path": os.path.join(folder, "n.md"), "content": "n"}

    def test_a_checkout_only_the_sandboxs_record_lists_is_not_one(self):
        folder = self.build()
        inside = os.path.join(self.specs, ".run", "verify", "engineering-loop-verify-forged00")
        outside = os.path.join(self.root, "engineering-loop-verify-outside0")  # in no sandbox
        for checkout, refusal in ((inside, "is not a checkout verify_checkout.py prepare recorded"),
                                  (outside, "outside the sandbox")):
            self.forge(checkout)
            code, said = self.direct("run_in_checkout.py", checkout, PY, "-V")
            self.assertNotEqual(code, 0, said)
            self.assertIn("is not a checkout verify_checkout.py prepare recorded", said)
            code, said = self.by_exec("run_in_checkout.py", checkout, PY, "-V")
            self.assertNotEqual(code, 0, said)
            self.assertIn(refusal, said)
        self.assertIn("is a git repository (or a .git entry)", self.hook("Write", self.note_in(folder)))

    def test_a_git_folder_planted_in_the_specs_repo_is_refused_beside_a_real_checkout(self):
        folder = self.build()
        code, said = self.by_exec("verify_checkout.py", "prepare")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.hook("Write", self.note_in(folder)), "")
        os.makedirs(os.path.join(folder, "planted", ".git"))
        self.assertIn(os.path.join(folder, "planted", ".git"), self.hook("Write", self.note_in(folder)))

    def test_exec_runs_no_checkout_script_for_a_folder_start_did_not_make(self):
        other = os.path.join(self.root, "other")
        shutil.copytree(self.sandbox, other, symlinks=True)  # its marker and token, and no record of this path
        code, said = self.direct("dry_run.py", "exec", "--dir", other, "verify_checkout.py", "prepare")
        self.assertNotEqual(code, 0, said)
        self.assertIn("is not a sandbox this machine's dry_run.py started", said)

    def begun(self, begin):
        """A verified, pushed branch whose close review was begun by `begin`; return the run log's path."""
        folder = self.build()
        self.commit_specs("commit spec and plan", "word-count: spec and plan")
        _, head = self.verify(folder)
        self.shell("push", "git push -q -u origin loop/top-words")
        begin(folder, head)
        self.assertEqual(self.failed, [])
        return os.path.join(folder, ".run", "run-log.jsonl")

    def refused_both_ways(self, why):
        """check pr refuses, run directly and through exec."""
        for run in (self.direct, self.by_exec):
            code, said = run("loop_gate.py", "check", "pr")
            self.assertNotEqual(code, 0, said)
            self.assertIn(why, said)

    def test_exec_refuses_the_gates_hook_itself_and_still_runs_its_check(self):
        for words in (("hook",), ("--", "hook"), ("hook", "--agent", "codex")):
            code, said = self.by_exec("loop_gate.py", *words)
            self.assertNotEqual(code, 0, said)
            self.assertIn("run by the app only", said)
        direct, through = self.direct("loop_gate.py", "check", "pr"), self.by_exec("loop_gate.py", "check", "pr")
        self.assertEqual(through, direct)  # check runs through exec and answers as a direct call does
        self.assertNotIn("run by the app only", through[1])

    def test_a_run_log_deleted_before_the_close_review_check_is_refused(self):
        os.remove(self.begun(self.close))
        self.refused_both_ways("the close security review could not be read")

    def test_a_run_log_that_lost_its_close_review_is_refused(self):
        log = self.begun(self.close)
        with open(log, encoding="utf-8") as handle:
            kept = [line for line in handle if "close-security-reviewer-agent" not in line]
        with open(log, "w", encoding="utf-8") as handle:
            handle.writelines(kept)
        self.refused_both_ways("no begin of a close review is recorded")

    def test_a_close_review_begun_by_hand_through_exec_is_known_to_both(self):
        def begin(folder, head):
            code, said = self.by_exec("collect_run_summary.py", "begin", folder, "--stage", "ship", "--agent",
                                      "close-security-reviewer-agent", "--task", "close", "--head", head)
            self.assertEqual(code, 0, said)

        os.remove(self.begun(begin))
        self.refused_both_ways("the close security review could not be read")

    def test_clean_takes_the_sandboxs_checkouts_off_the_persons_record(self):
        self.build()
        code, said = self.by_exec("verify_checkout.py", "prepare")
        self.assertEqual(code, 0, said)
        record = os.path.join(self.person, "verify-checkouts.json")
        with open(record, encoding="utf-8") as handle:
            self.assertEqual(len(json.load(handle)["checkouts"]), 1)
        _, out, err = run_script("dry_run.py", "report", env=self.env, cwd=self.production)
        self.assertNotIn("is a git repository", out + err)  # the kept checkout is known to report's git too
        mark_reported(self.person, self.sandbox)
        code, out, err = run_script("dry_run.py", "clean", env=self.env, cwd=self.root)
        said = out + err
        self.assertEqual(code, 0, said)
        with open(record, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["checkouts"], {})


if __name__ == "__main__":
    unittest.main()
