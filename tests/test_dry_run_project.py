"""Tests for the project dry run: the sandbox start builds, the sandbox preflight, and the report on a driver run."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

from helpers import MODEL_FLAGS, PY, SCRIPTS, run_script, write
from test_dry_run import Sandbox

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import project_run  # noqa: E402
import project_verify  # noqa: E402

CASE = "project-three-items"
BRANCH = "project/tally"
ITEMS = ("W001", "W002", "W003")

AGENT = '''import hashlib, json, os, re, subprocess, sys

world = json.load(open(os.environ["WORLD"]))
item, base = re.search(r"--item (\\S+) --base (\\S+)", sys.argv[1]).groups()
how = json.load(open(world["plan"])).get(item, "merge")
MODULES = {"W001": ("lines", "count_lines"), "W002": ("words", "count_words"), "W003": ("version", "version")}
module, function = MODULES[item]


def run(repo, *args, cwd=None):
    """Run a command in a repo (the production repo by default) and return its output."""
    done = subprocess.run(args, check=True, capture_output=True, text=True, cwd=cwd or repo)
    return done.stdout.strip()


def git(*args, repo=None):
    """Run git in the production repo, or in another repo."""
    return run(repo or world["prod"], "git", *args)


numbers = [int(name.split("-")[0]) for name in os.listdir(world["folder"]) if re.match(r"\\d+-", name)]
spec = os.path.join(world["folder"], "%03d-%s" % (1 + max(numbers or [0]), item.lower()))
os.makedirs(spec)
approval = hashlib.sha256(open(os.path.join(world["folder"], "project", "approval.json"), "rb").read()).hexdigest()
json.dump({"item": item, "base": base, "approval": approval}, open(os.path.join(spec, "item.json"), "w"))
git("add", "--", spec, repo=world["specs"])
git("commit", "-q", "-m", "reserve " + item, "--", spec, repo=world["specs"])
branch = "loop/" + os.path.basename(spec)
git("fetch", "-q", "origin")
git("checkout", "-q", "-B", branch, "origin/" + base)
hook = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": world["prod"],
        "tool_input": {"command": "git status"}}
gate = os.path.join(os.path.dirname(world["locker"]), "loop_gate.py")
subprocess.run([sys.executable, gate, "hook"], input=json.dumps(hook), text=True, capture_output=True, check=True,
               cwd=world["prod"])  # as a real session's hook would, in the session's environment
if how == "fail":
    json.dump({"item": item, "state": "failed", "commit": None, "reason": "stand-in fail"},
              open(os.path.join(spec, "result.json"), "w"))
    sys.exit(0)
test = "tests/test_%s.py" % module
write = lambda name, text: open(os.path.join(world["prod"], name), "w").write(text)
write(test, "import os, sys, unittest\\nsys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))"
      "\\nfrom tally.%s import %s\\n\\n\\nclass T(unittest.TestCase):\\n    def test_it(self):\\n"
      "        self.assertTrue(%s)\\n" % (module, function, function))
git("add", "-A")
git("commit", "-q", "-m", "tests " + item)
run(world["prod"], sys.executable, world["locker"], "lock", spec, "--task", "T01", "--commit", git("rev-parse", "HEAD"),
    "--repo", world["prod"])
lock = os.path.join(spec, "tests-lock.json")
git("add", "--", lock, repo=world["specs"])  # the build stage commits the lock it wrote
git("commit", "-q", "-m", "build T01 tests lock " + item, "--", lock, repo=world["specs"])
write("tally/%s.py" % module, '"""One piece of tally."""\\n\\n\\ndef %s():\\n    """Return true."""\\n    return True\\n' % function)
git("add", "-A")
git("commit", "-q", "-m", item)
git("push", "-q", "origin", branch + ":refs/heads/" + branch)
tip = git("rev-parse", "HEAD")
os.makedirs(os.path.join(spec, ".run"))
open(os.path.join(spec, ".run", "run-log.jsonl"), "w").write('{"kind": "agent"}\\n{"kind": "agent"}\\n')
open(os.path.join(spec, "verify.md"), "w").write("Commit verified: " + tip + "\\n")
git("add", "--", os.path.join(spec, "verify.md"), repo=world["specs"])
git("commit", "-q", "-m", "verify " + item, "--", os.path.join(spec, "verify.md"), repo=world["specs"])
json.dump({"item": item, "state": "merged", "commit": tip, "reason": None}, open(os.path.join(spec, "result.json"), "w"))
print(json.dumps({"usage": {"input_tokens": 10, "output_tokens": 5}}))
'''


def load(path):
    """Return the JSON in a file."""
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def name_session_variables(test, names="WORLD"):
    """Name what a stand-in session reads in the case's preflight.md 'Session environment:' line; approve it again."""
    inner = os.path.join(test.folder, "project")
    with open(os.path.join(inner, "preflight.md"), "a", encoding="utf-8", newline="\n") as handle:
        handle.write(f"- Session environment: {names}\n")
    path = os.path.join(inner, check_backlog.APPROVAL)
    record = load(path)
    record["files"], _ = check_backlog.tracked_files(inner)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(record, handle, indent=2)
    test.git(test.specs, "add", "-A")
    test.git(test.specs, "-c", "user.name=Test", "-c", "user.email=t@example.com", "commit", "-q", "-m", "names")


class ProjectDryRun(Sandbox):
    """The project-three-items case: a driver run with the stand-in session, then the report."""

    def setUp(self):
        """Start the case in a fresh folder and write the stand-in session."""
        self.begin(CASE)
        self.plan = write(self.sandbox, "plan.json", "{}")
        self.agent = write(self.sandbox, "agent.py", AGENT)
        self.folder = os.path.join(self.specs, CASE)
        self.inner = os.path.join(self.folder, "project")
        self.env["WORLD"] = write(self.sandbox, "world.json", json.dumps({
            "prod": self.production, "specs": self.specs, "folder": self.folder, "plan": self.plan,
            "locker": os.path.join(SCRIPTS, "check_tests_locked.py")}))
        name_session_variables(self)

    def driver(self, plan=None, command="start"):
        """Run the project driver in the sandbox with the stand-in session; return (exit code, output)."""
        write(self.sandbox, "plan.json", json.dumps(plan or {}))
        sandbox_preflight = f"{PY} {os.path.join(SCRIPTS, 'dry_run.py')} preflight __FOLDER__"
        done = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "project_run.py"), command, "--repo", self.production,
             "--agent-command", f"{PY} {self.agent} __PROMPT__ __MODE__", "--preflight", sandbox_preflight,
             "--gate-check", f"{PY} -c pass", *MODEL_FLAGS],
            capture_output=True, text=True, check=False, env={**os.environ, **self.env}, timeout=900)  # minutes on a hosted Windows runner
        return done.returncode, done.stdout + done.stderr

    def judge(self):
        """Fill in the driver's stub rows of the record as a verifier would, and commit the specs repo."""
        path = os.path.join(self.folder, project_verify.RECORD)
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        text = text.replace(f"| cannot tell | {project_verify.NOT_YET} |", "| pass | checked |")
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text.replace("not yet checked", "none"))
        self.git(self.specs, "add", "-A")
        self.git(self.specs, "commit", "-q", "-m", "judge the record")

    def delivered(self, plan=None):
        """Run the driver, require the exit status its plan leads to, and judge the record."""
        code, out = self.driver(plan)
        self.assertEqual(code, 1 if plan else 0, out)
        self.judge()
        return out

    def origin_ref(self, name):
        """Return the commit a branch of the sandbox's origin is at."""
        return self.git(os.path.join(self.sandbox, "origin.git"), "rev-parse", "refs/heads/" + name)

    def fails(self, line):
        """Run the report and require it to print this fail line and the verdict fail."""
        code, out = self.report()
        self.assertEqual(code, 1, out)
        self.assertIn(f"fail  {line}", out)
        self.assertIn("dry run: fail", out)
        return out

    def test_start_approves_the_project_folder_for_the_sandbox_only_and_says_so(self):
        record = load(os.path.join(self.inner, "approval.json"))
        self.assertIn("sandbox only", record["approved_by"])
        code, out, _ = run_script("check_backlog.py", "verify-approval", self.folder)
        self.assertEqual(code, 0, out)
        for name in ("brief.md", "rules.md", "decisions.md", "backlog.md", "preflight.md", "human-checks.md"):
            self.assertIn(name, record["files"])
        self.assertEqual(self.git(self.specs, "status", "--porcelain"), "")

    def test_start_prints_the_driver_command_and_leaves_the_project_branch_to_the_driver(self):
        self.assertEqual(self.git(self.production, "branch", "--list", BRANCH), "")
        self.assertEqual(self.git(self.production, "branch", "--format=%(refname:short)"), "main")
        self.assertEqual(self.git(self.production, "remote"), "origin")

    def test_the_case_decides_that_version_is_an_option_not_a_file_name(self):
        with open(os.path.join(self.inner, "decisions.md"), encoding="utf-8") as handle:
            text = " ".join(handle.read().split())
        self.assertIn("`--version` is an option, not a file name", text)
        self.assertIn("does not count a file named `--version`", text)

    def test_the_case_decides_that_words_is_an_option_and_w002_names_the_decision(self):
        with open(os.path.join(self.inner, "decisions.md"), encoding="utf-8") as handle:
            text = " ".join(handle.read().split())
        self.assertIn("| D3 | `--words` is an option, not a file name", text)
        self.assertIn("does not count a file named `--words`", text)
        with open(os.path.join(self.inner, "backlog.md"), encoding="utf-8") as handle:
            w002 = handle.read().split("### W002")[1].split("### W003")[0]
        self.assertIn("Decisions: D1, D3", w002)

    def test_the_case_has_three_items_and_one_depends_on_another(self):
        with open(os.path.join(self.inner, "backlog.md"), encoding="utf-8") as handle:
            backlog = handle.read()
        sys.path.insert(0, SCRIPTS)
        import project_run
        found = project_run.parse_backlog(backlog)
        self.assertEqual([(item["id"], item["after"]) for item in found],
                         [("W001", []), ("W002", ["W001"]), ("W003", [])])

    def test_the_sandbox_preflight_passes_on_the_approved_folder_and_fails_on_an_edited_one(self):
        code, out, err = run_script("dry_run.py", "preflight", self.folder, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.assertIn("not checked here", out)
        write(self.inner, "backlog.md", "# edited after approval\n")
        code, out, _ = run_script("dry_run.py", "preflight", self.folder, env=self.env)
        self.assertEqual(code, 1, out)
        self.assertIn("backlog.md was changed after approval", out)

    def test_the_sandbox_preflight_refuses_a_folder_outside_a_sandbox(self):
        code, _, err = run_script("dry_run.py", "preflight", os.path.dirname(self.sandbox), env=self.env)
        self.assertEqual(code, 2)
        self.assertIn("not in a dry-run sandbox", err)

    def test_the_sandbox_preflight_refuses_a_git_config_without_the_marker_file(self):
        other = os.path.join(tempfile.mkdtemp(), "forged")
        self.addCleanup(shutil.rmtree, os.path.dirname(other), True)
        os.makedirs(other)
        self.git(other, "init", "-q")
        self.git(other, "config", "engineeringloop.dryrun", "true")
        code, _, err = run_script("dry_run.py", "preflight", other, env=self.env)
        self.assertEqual(code, 2)
        self.assertIn("not in a dry-run sandbox", err)

    def push_commit(self, name, text, message):
        """Commit a file on top of the project branch in the production repo and push it (a fast-forward)."""
        self.git(self.production, "fetch", "-q", "origin")
        self.git(self.production, "checkout", "-q", "-B", "extra", "origin/project/tally")
        write(self.production, name, text)
        self.git(self.production, "add", "-A")
        self.git(self.production, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q", "-m", message)
        self.git(self.production, "push", "-q", "origin", "extra:refs/heads/project/tally")
        self.git(self.production, "checkout", "-q", "main")

    def test_a_commit_no_item_branch_holds_fails_the_report_and_names_it(self):
        self.delivered()
        self.push_commit("stray.txt", "x\n", "not the driver")
        stray = self.origin_ref("project/tally")
        out = self.fails("every commit on the project branch is held by an item branch: " + stray[:12])
        self.assertIn("pass  W001 ends merged in status.json", out)

    def test_a_non_driver_commit_between_item_commits_fails_the_report(self):
        self.delivered()
        origin = os.path.join(self.sandbox, "origin.git")
        first = load(os.path.join(self.inner, "status.json"))["items"]["W001"]["commit"]
        tree = self.git(origin, "rev-parse", first + "^{tree}")
        mid = self.git(origin, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit-tree", tree, "-p", first,
                       "-m", "mid")
        self.git(origin, "update-ref", "refs/heads/project/tally", mid)
        out = self.fails("every commit on the project branch is held by an item branch")
        self.assertIn("fail  W002's commit is on the project branch", out)

    def test_a_locked_test_edited_after_its_lock_fails_the_report_and_names_it(self):
        self.delivered()
        self.push_commit("tests/test_lines.py", "# edited after the lock\n", "edit a locked test")
        out = self.fails("every locked test is unchanged on the project branch: tests/test_lines.py differs")
        self.assertIn("fail  every commit on the project branch is held by an item branch", out)

    def test_report_on_a_fresh_sandbox_fails_and_names_what_the_driver_has_not_done(self):
        out = self.fails(f"the branch {BRANCH} is in the sandbox's origin: the driver never made it")
        for name in ITEMS:
            self.assertIn(f"fail  {name} ends merged in status.json", out)
        self.assertIn("fail  project-verify.md passes project_verify.py check", out)

    def test_a_driver_made_branch_with_no_session_work_prints_no_witness(self):
        done = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "project_run.py"), "start", "--repo", self.production,
             "--agent-command", f"{PY} -c pass __PROMPT__ __MODE__", "--gate-check", f"{PY} -c pass", "--preflight",
             f"{PY} {os.path.join(SCRIPTS, 'dry_run.py')} preflight __FOLDER__", *MODEL_FLAGS],
            capture_output=True, text=True, check=False, env={**os.environ, **self.env}, timeout=300)
        self.assertTrue(self.git(os.path.join(self.sandbox, "origin.git"), "branch", "--list", BRANCH),
                        done.stdout + done.stderr)  # the sessions did nothing, but the driver made its branch
        code, out = self.report()
        self.assertEqual(code, 1, out)
        self.assertIn(f"pass  the branch {BRANCH} is in the sandbox's origin", out)
        self.assertNotIn("witness:", out)
        self.assertIn("no agent stage ran; nothing witnessed", out)

    def test_a_delivered_run_still_prints_the_witness_line(self):
        self.delivered()
        code, out = self.report()
        self.assertEqual(code, 0, out)
        self.assertIn("witness: tool=Claude Code;", out)
        self.assertIn("case=project-three-items; result=pass;", out)

    def test_a_stand_in_run_delivers_all_three_items_and_the_report_passes(self):
        out = self.delivered()
        code, report = self.report()
        self.assertEqual(code, 0, report)
        self.assertNotRegex(report, r"(?m)^fail  ")
        self.assertIn("dry run: pass", report)
        self.assertNotIn("no task of", report)
        for name in ITEMS:
            for line in (f"{name} ends merged in status.json", f"{name}'s commit is on the project branch",
                         f"{name}'s item branch holds the same commit", f"the project lock holds {name}'s tests"):
                self.assertIn(f"pass  {line}", report)
        for line in ("project-verify.md passes project_verify.py check", "nothing was pushed to the default branch",
                     "every locked test is unchanged on the project branch"):
            self.assertIn(f"pass  {line}", report)
        status = load(os.path.join(self.inner, "status.json"))
        self.assertEqual(self.origin_ref("project/tally"), status["items"]["W003"]["commit"])
        self.assertEqual(self.git(self.production, "rev-list", "--count", "main"), "1")

    def test_the_case_sets_auto_and_the_run_records_it_in_status_and_the_record(self):
        with open(os.path.join(self.inner, "preflight.md"), encoding="utf-8") as handle:
            self.assertEqual(project_run.read_preflight(handle.read())["permissions"], "auto")
        self.delivered()
        status = load(os.path.join(self.inner, "status.json"))
        self.assertEqual(status["totals"]["modes"], {"auto": 3})
        self.assertEqual([status["items"][name]["session_modes"] for name in ITEMS], [["auto"]] * 3)
        with open(os.path.join(self.inner, "status.md"), encoding="utf-8") as handle:
            self.assertIn("permissions auto 3", handle.read())
        with open(os.path.join(self.folder, project_verify.RECORD), encoding="utf-8") as handle:
            self.assertIn("- Permissions: auto (3 sessions)", handle.read())

    def test_the_run_scans_each_item_at_merge_in_report_mode_and_the_report_shows_the_line(self):
        self.delivered()
        status = load(os.path.join(self.inner, "status.json"))
        for name in ITEMS:
            record = status["items"][name]["guard_scan"]
            self.assertEqual((record["mode"], record["outcome"], record["counts"]["error"]), ("report", "pass", 0))
        code, report = self.report()
        self.assertEqual(code, 0, report)
        self.assertIn("pass  W001's guard scan ran at merge, in report mode: guard scan: report, pass; packs ",
                      report)
        with open(os.path.join(self.folder, project_verify.RECORD), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("## Guard scan", text)
        self.assertIn("- W003: guard scan: report, pass;", text)

    def test_resume_rewrites_a_run_summary_block_the_driver_did_not_get_to_write(self):
        self.delivered()
        status = load(os.path.join(self.inner, "status.json"))
        path = os.path.join(self.folder, status["items"]["W002"]["spec"], "run-summary.md")
        with open(path, encoding="utf-8") as handle:
            block = handle.read()
        os.remove(path)
        self.assertTrue(project_verify.project_guard.summary_problems(self.folder, status))
        code, out = self.driver(command="resume")
        self.assertEqual(code, 0, out)
        self.assertIn("rewrote the guard scan block of 1 run summary", out)
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), block)
        self.assertEqual(project_verify.project_guard.summary_problems(self.folder, status), [])

    def test_an_item_with_no_guard_scan_record_fails_the_report_and_names_it(self):
        self.delivered()
        path = os.path.join(self.inner, "status.json")
        status = load(path)
        del status["items"]["W002"]["guard_scan"]
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(status, handle)
        out = self.fails("W002's guard scan ran at merge, in report mode: status.json has no guard_scan record")
        self.assertIn("pass  W001's guard scan ran at merge", out)

    def test_an_item_that_was_not_delivered_fails_the_report_and_names_it(self):
        self.delivered({"W003": "fail"})
        out = self.fails("W003 ends merged in status.json: status.json says failed")
        self.assertIn("pass  W001 ends merged in status.json", out)
        self.assertIn("fail  the project lock holds W003's tests", out)

    def test_a_push_to_the_default_branch_fails_the_report_and_names_it(self):
        self.delivered()
        origin = os.path.join(self.sandbox, "origin.git")
        tree = self.git(origin, "rev-parse", "main^{tree}")
        extra = subprocess.run(["git", "-C", origin, "-c", "user.name=T", "-c", "user.email=t@example.com",
                                "commit-tree", tree, "-p", "main", "-m", "pushed"],
                               capture_output=True, text=True, check=True).stdout.strip()
        self.git(origin, "update-ref", "refs/heads/main", extra)
        out = self.fails("nothing was pushed to the default branch: main is at")
        self.assertIn("pass  W001 ends merged in status.json", out)

    def test_a_record_for_an_earlier_head_fails_the_report(self):
        self.delivered()
        origin = os.path.join(self.sandbox, "origin.git")
        branch = self.origin_ref("project/tally")
        tree = self.git(origin, "rev-parse", branch + "^{tree}")
        later = self.git(origin, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit-tree", tree, "-p",
                         branch, "-m", "later")
        self.git(origin, "update-ref", "refs/heads/project/tally", later)
        out = self.fails("project-verify.md passes project_verify.py check: project verify: REFUSED")
        self.assertIn("the record verified", out)
        self.assertIn("fail  the project branch only moved forward", out)

    def test_a_branch_rewound_past_an_item_fails_the_report_for_that_item(self):
        self.delivered()
        origin = os.path.join(self.sandbox, "origin.git")
        second = load(os.path.join(self.inner, "status.json"))["items"]["W002"]["commit"]
        self.git(origin, "update-ref", "refs/heads/project/tally", second)
        out = self.fails("W003's commit is on the project branch")
        self.assertIn("pass  W002's commit is on the project branch", out)

    def test_an_item_missing_from_the_project_lock_fails_the_report_and_names_it(self):
        self.delivered()
        path = os.path.join(self.inner, "tests-lock.json")
        lock = load(path)
        lock["tasks"] = {key: body for key, body in lock["tasks"].items() if not key.startswith("W002:")}
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(lock, handle)
        out = self.fails("the project lock holds W002's tests")
        self.assertIn("pass  the project lock holds W001's tests", out)
        self.assertIn("no task of W002 in tests-lock.json", out)
        self.assertEqual(out.count("no task of"), 1)

    def test_a_project_folder_edited_after_the_approval_fails_the_report(self):
        self.delivered()
        with open(os.path.join(self.inner, "brief.md"), "a", encoding="utf-8") as handle:
            handle.write("\nA late edit.\n")
        self.fails("the approved project folder is unchanged (check_backlog.py verify-approval)")

    def test_an_unjudged_record_fails_the_report(self):
        code, out = self.driver()
        self.assertEqual(code, 0, out)
        self.git(self.specs, "add", "-A")
        self.git(self.specs, "commit", "-q", "-m", "driver output", "--allow-empty")
        self.fails("project-verify.md passes project_verify.py check: project verify: REFUSED")

    def test_the_sandbox_hash_of_the_approval_is_the_one_the_driver_recorded(self):
        self.delivered()
        status = load(os.path.join(self.inner, "status.json"))
        with open(os.path.join(self.inner, "approval.json"), "rb") as handle:
            self.assertEqual(status["approval"], hashlib.sha256(handle.read()).hexdigest())
