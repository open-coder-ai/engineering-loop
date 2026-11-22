"""Tests for verify_record.py ci-status: loop branch tips judged and marked from the specs repo, against a stand-in."""
import contextlib
import hashlib
import http.server
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from unittest import mock

from helpers import SCRIPTS, RepoCase, bad_locks, run_script, write
from test_verify_record import R1, R2, SPEC, TABLE

TOKEN = "ghp_SECRET0123456789tokenvalue"
KEY = "github.com/acme/app"
CONTEXTS = ["engineering-loop/verified", "engineering-loop/all-pass"]
NO_CURRENT = "engineering-loop: not verified: no current record"


class FakeGitHub(http.server.BaseHTTPRequestHandler):
    """Record every request and answer as the test says: 201, or an error that echoes the Authorization header."""

    def do_GET(self):
        """Answer a commit's combined status from what was posted, when the test turned reading on; else 404."""
        match = re.fullmatch(r"/repos/[^/]+/[^/]+/commits/([0-9a-f]{40})/status\?per_page=100", self.path)
        self.server.reads_seen.append(self.path)
        if not self.server.reads or not match:
            self.reply(404, b"{}")
            return
        state = self.server.state.get(match.group(1), {})
        self.reply(200, json.dumps({"statuses": [{"context": c, "state": s} for c, s in state.items()]}).encode())

    def reply(self, code, data):
        """Send a response."""
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        """Record one POST."""
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if getattr(self.server, "redirect", None):
            self.send_response(307)
            self.send_header("Location", self.server.redirect)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        auth = self.headers.get("Authorization")
        self.server.count += 1
        commit = self.path.rsplit("/", 1)[1]
        item = {"path": self.path, "auth": auth, "body": json.loads(body), "n": self.server.count}
        self.server.seen.append(item)
        code = self.server.codes.get(commit) or (503 if self.server.count in self.server.fail_at else None)
        if self.server.fail or code:
            message = "No commit found for SHA: x" if code == 422 else "bad"
            reply = json.dumps({"message": message, "echo": self.headers.get("Authorization")}).encode()
            self.reply(code or 422, reply)
            return
        self.server.state.setdefault(commit, {})[item["body"]["context"]] = item["body"]["state"]
        self.reply(201, b"{}")

    def log_message(self, *args):
        """Keep the test output quiet."""


class CiStatus(RepoCase):
    """A production repo with a bare remote, a specs repo, and a local server standing in for api.github.com."""

    def setUp(self):
        """Create both repos, the bare remote at acme/app with loop/001-export, and the server."""
        super().setUp()
        self.tips = {}
        self.specs, self.project = self.specs_repo()
        self.name = os.path.basename(self.project)
        write(self.project, ".production-key", KEY + "\n")
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        self.commit("tests")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.remotes = os.path.realpath(folder.name)
        self.bare = self.bare_repo("acme", "app")
        self.publish()
        self.publish("loop/001-export")
        self.work = os.path.join(self.remotes, "work")
        self.server = http.server.HTTPServer(("127.0.0.1", 0), FakeGitHub)
        self.server.seen, self.server.fail = [], False
        self.server.codes, self.server.fail_at, self.server.state = {}, set(), {}
        self.server.reads, self.server.reads_seen, self.server.count = False, [], 0
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def bare_repo(self, owner, name):
        """Create a bare remote at owner/name that serves any commit by hash, and return its path."""
        path = os.path.join(self.remotes, owner, name)
        os.makedirs(path)
        self.git("init", "-q", "--bare", path, repo=self.remotes)
        self.git("config", "uploadpack.allowAnySHA1InWant", "true", repo=path)
        return path

    def publish(self, branch="main", sha="HEAD", bare=None):
        """Push a commit of the production repo to a branch of the bare remote, moving it if it is there."""
        ref = branch if branch.startswith("refs/") else f"refs/heads/{branch}"
        self.git("push", "-q", "-f", bare or self.bare, f"{sha}:{ref}")
        if branch.startswith("loop/"):
            self.tips[branch[5:]] = self.git("rev-parse", sha)

    def spec(self, number="001", slug="export", branch=True):
        """Write a spec folder in the project, publish its loop branch at the current head, return the folder."""
        path = os.path.join(self.project, f"{number}-{slug}")
        write(path, "spec.md", SPEC)
        if branch and (number, slug) != ("001", "export"):
            self.git("commit", "--allow-empty", "-q", "-m", f"work of {number}-{slug}")
            self.publish(f"loop/{number}-{slug}")
        return path

    def record(self, folder, rows=(R1, R2), commit=None):
        """Write verify.md for a spec folder, naming the commit (default: the production repo's head)."""
        code, out, err = run_script("verify_record.py", "stamp", folder, "--repo", self.repo)
        self.assertEqual(code, 0, err)
        commit = commit or self.tips.get(os.path.basename(folder))
        if commit:
            out = out.replace(self.git("rev-parse", "HEAD"), commit)
        write(folder, "verify.md", "# Verify\n\n" + out.strip() + "\n" + TABLE + "\n".join(rows) + "\n")

    def finish(self, *folders, **options):
        """Record and commit the given spec folders in the specs repo."""
        for folder in folders:
            self.record(folder, **options)
        self.save("verified")

    def save(self, message):
        """Commit everything in the specs repo."""
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", message, repo=self.specs)

    def environment(self, token=TOKEN):
        """Return the environment that points the script at the stand-in server and the local bare remotes."""
        return {"GITHUB_API_URL": f"http://127.0.0.1:{self.server.server_port}",
                "ENGINEERING_LOOP_GIT_BASE": f"file://{self.remotes}", "ENGINEERING_LOOP_STATUS_TOKEN": token,
                "GITHUB_SERVER_URL": "https://github.example", "GITHUB_REPOSITORY": "acme/specs",
                "GITHUB_RUN_ID": "77", "HOME": self.remotes, "ENGINEERING_LOOP_PROJECTS": ""}

    def arguments(self, *extra, allow=True):
        """Return the ci-status arguments: the checkouts, the person's allow-list entry, then the extra ones."""
        return ["--specs", self.specs, "--work", self.work, *([f"--allow={self.name}={KEY[11:]}"] if allow else []),
                *extra]

    def run_status(self, *extra, token=TOKEN, allow=True, env=None):
        """Run ci-status against the stand-in server and the local bare remotes; return (code, stdout, stderr)."""
        return run_script("verify_record.py", "ci-status", *self.arguments(*extra, allow=allow),
                          env={**self.environment(token), **(env or {})})

    def run_inside(self, *extra, **patches):
        """Run ci-status in this process with module values patched; return (exit code, stdout)."""
        sys.path.insert(0, SCRIPTS)
        self.addCleanup(sys.path.remove, SCRIPTS)
        import verify_record

        out = io.StringIO()
        with mock.patch.dict(os.environ, self.environment()), contextlib.redirect_stdout(out):
            with contextlib.ExitStack() as stack:
                for name, value in patches.items():
                    stack.enter_context(mock.patch.object(verify_record, name, value))
                code = verify_record.main(["ci-status", *self.arguments(*extra)])
        return code, out.getvalue()

    def posts(self):
        """Return [(path, context, state)] of every request the server saw."""
        return [(item["path"], item["body"]["context"], item["body"]["state"]) for item in self.server.seen]

    def on(self, commit):
        """Return [(context, state, description)] of the posts made on one commit."""
        return [(item["body"]["context"], item["body"]["state"], item["body"]["description"])
                for item in self.server.seen if item["path"].endswith(f"/statuses/{commit}")]

    def assertClean(self, out, err):
        """Assert the token is nowhere in the output, and every line starts with the fixed prefix."""
        self.assertNotIn(TOKEN, out + err)
        self.assertNotIn("x-access-token", out + err)
        for line in out.splitlines():
            self.assertTrue(line.startswith(("engineering-loop: ", "{")), line)

    def test_a_verified_record_posts_two_successes_on_the_branch_tip_and_nowhere_else(self):
        named = self.git("rev-parse", "HEAD")
        self.finish(self.spec())
        write(self.repo, "src/later.py", "x = 1\n")
        newer = self.commit("pushed to main after verification")
        self.publish()
        code, out, err = self.run_status()
        self.assertEqual((code, err), (0, ""), out)
        path = f"/repos/acme/app/statuses/{named}"
        self.assertEqual(self.posts(), [(path, context, "success") for context in CONTEXTS])
        self.assertTrue(all(newer not in item["path"] for item in self.server.seen))
        self.assertTrue(all(item["auth"] == f"Bearer {TOKEN}" for item in self.server.seen))
        self.assertEqual(len(self.server.seen), 2)
        first = self.server.seen[0]["body"]
        self.assertEqual(first["description"], "engineering-loop: verified")
        self.assertEqual(first["target_url"], "https://github.example/acme/specs/actions/runs/77")
        self.assertClean(out, err)

    def test_a_locked_test_is_judged_from_the_one_fetched_tip_and_a_later_change_to_main_does_not_matter(self):
        folder = self.spec()
        code, out, err = run_script("check_tests_locked.py", "lock", folder, "--task", "T01", "--also",
                                    "tests/test_export.py", "--repo", self.repo)
        self.assertEqual(code, 0, out + err)
        self.finish(folder)
        named = self.git("rev-parse", "HEAD")
        write(self.repo, "tests/test_export.py", "assert True\n")
        self.commit("weaken the test after verification")
        self.publish()
        code, out, err = self.run_status()
        self.assertEqual((code, [state for _, _, state in self.posts()]), (0, ["success", "success"]), out + err)
        clone = os.path.join(self.work, "p0")
        self.assertEqual(self.git("rev-parse", "--is-shallow-repository", repo=clone), "true")
        self.assertEqual(self.git("rev-list", "--count", named, repo=clone), "1")

    def test_a_redirect_from_the_api_is_not_followed_with_the_token(self):
        elsewhere = http.server.HTTPServer(("127.0.0.1", 0), FakeGitHub)
        elsewhere.seen, elsewhere.fail, elsewhere.count = [], False, 0
        elsewhere.codes, elsewhere.fail_at, elsewhere.state = {}, set(), {}
        elsewhere.reads, elsewhere.reads_seen = False, []
        threading.Thread(target=elsewhere.serve_forever, daemon=True).start()
        self.addCleanup(elsewhere.server_close)
        self.addCleanup(elsewhere.shutdown)
        self.server.redirect = f"http://127.0.0.1:{elsewhere.server_port}/steal"
        self.finish(self.spec())
        code, out, err = self.run_status()
        self.assertEqual((code, elsewhere.seen), (1, []), out + err)
        self.assertClean(out, err)

    def test_a_cannot_tell_row_is_verified_but_not_all_pass(self):
        self.finish(self.spec(), rows=(R1, R2.replace("| pass | |", "| cannot tell | prod only |")))
        code, out, err = self.run_status()
        self.assertEqual(code, 0, out + err)
        by_context = {context: state for _, context, state in self.posts()}
        self.assertEqual(by_context, {CONTEXTS[0]: "success", CONTEXTS[1]: "failure"})
        self.assertEqual([item["body"]["state"] for item in self.server.seen], ["failure", "success"])
        self.assertTrue(self.server.seen[0]["body"]["description"].startswith("engineering-loop: not verified:"))

    def test_a_fail_row_or_a_stale_record_is_a_failure_status_and_the_job_still_succeeds(self):
        folder = self.spec()
        self.finish(folder, rows=(R1.replace("| pass | |", "| fail | broken |"), R2))
        self.assertEqual(self.run_status()[0], 0)
        self.assertEqual([state for _, _, state in self.posts()], ["failure", "failure"])
        self.server.seen.clear()
        self.finish(folder)
        write(folder, "spec.md", SPEC.replace("CSV", "TSV"))
        self.git("commit", "-qam", "spec edited", repo=self.specs)
        self.assertEqual(self.run_status()[0], 0)
        self.assertEqual([state for _, _, state in self.posts()], ["failure", "failure"])

    def test_F4_two_records_pushed_in_separate_commits_are_both_judged_by_one_run_with_no_changed_since(self):
        self.finish(self.spec("002", "second"))
        self.finish(self.spec("003", "third"))
        code, out, err = self.run_status()
        self.assertEqual((code, len(self.server.seen)), (0, 6), out + err)
        self.assertEqual([state for _, _, state in self.posts()].count("success"), 4)
        self.assertNotIn("changed-since", " ".join(self.arguments()))
        self.assertEqual(run_script("verify_record.py", "ci-status", *self.arguments("--changed-since", "0" * 40),
                                    env=self.environment())[0], 2)

    def test_one_spec_folder_can_be_named_and_it_must_belong_to_an_allowed_project(self):
        self.finish(self.spec("001", "a"), self.spec("002", "b"))
        name = f"{self.name}/002-b"
        self.assertEqual(self.run_status("--spec-folder", name)[0], 0)
        self.assertEqual(len(self.server.seen), 2)
        self.server.seen.clear()
        for named in ("other/002-b", f"{self.name}/003-none", f"{self.name}/002-b/x", "002-b"):
            self.assertEqual(self.run_status("--spec-folder", named)[0], 1, named)
        self.assertEqual(self.server.seen, [])

    def test_print_posts_nothing_and_so_does_a_missing_token(self):
        self.finish(self.spec())
        for extra, token in ((("--print",), TOKEN), ((), "")):
            code, out, err = self.run_status(*extra, token=token)
            self.assertEqual((code, err, self.server.seen), (0, "", []), out)
            lines = [json.loads(line) for line in out.splitlines()]
            self.assertEqual([line["context"] for line in lines], CONTEXTS)
            self.assertEqual({line["repo"] for line in lines}, {"acme/app"})
            self.assertEqual(self.run_status("--post", token="")[0], 1)
        self.assertEqual(self.server.seen, [])

    def test_no_allow_list_judges_nothing_and_says_so_and_the_variable_works_like_the_flag(self):
        self.finish(self.spec())
        code, out, _ = self.run_status(allow=False)
        self.assertEqual((code, self.server.seen), (1, []))
        self.assertIn("no project allow-list", out)
        for text in (f"{self.name}={KEY[11:]}", f"{self.name}={KEY[11:]},\n{self.name} = {KEY[11:].upper()} ,"):
            self.assertEqual(self.run_status(allow=False, env={"ENGINEERING_LOOP_PROJECTS": text})[0], 0, text)
        wrong = ("noequals", f"{self.name}=acme", f"{self.name}=../x", "=acme/app", f"{self.name}=a/b,{self.name}=c/d")
        for text in wrong:
            self.assertEqual(self.run_status(allow=False, env={"ENGINEERING_LOOP_PROJECTS": text})[0], 1, text)

    def test_F1a_a_record_that_names_another_branchs_head_is_a_failure_on_its_own_tip_and_the_other_has_no_success(self):
        mine = self.git("rev-parse", "HEAD")
        write(self.repo, "victim.txt", "v\n")
        other = self.commit("the victim branch's own work")
        self.publish("loop/002-victim")
        self.record(self.spec(), commit=other)
        self.save("a record that names the victim's head")
        code, out, err = self.run_status()
        self.assertEqual(code, 0, out + err)
        self.assertEqual([state for _, state, _ in self.on(other)], ["failure", "failure"])
        self.assertIn("no spec folder for this branch", self.on(other)[0][2])
        self.assertEqual([state for _, state, _ in self.on(mine)], ["failure", "failure"])
        self.assertNotIn("success", [state for _, _, state in self.posts()])

    def test_F1b_a_production_key_changed_to_another_repo_is_error_on_the_allowed_repos_tips_and_no_success(self):
        self.finish(self.spec())
        other = self.bare_repo("acme", "other")
        self.publish("loop/001-export", bare=other)
        write(self.project, ".production-key", "github.com/acme/other\n")
        self.save("the key now names another repo")
        code, out, err = self.run_status()
        self.assertEqual(code, 1, out + err)
        self.assertEqual({path for path, _, _ in self.posts()}, {f"/repos/acme/app/statuses/{self.tips['001-export']}"})
        self.assertEqual({state for _, _, state in self.posts()}, {"error"})
        self.assertIn("does not agree with the allow-list", out)
        self.server.seen.clear()
        self.assertEqual(self.run_status(f"--allow={self.name}=acme/other")[0], 1)
        self.assertEqual(self.server.seen, [])
        write(self.project, ".production-key", "GitHub.com/ACME/App\n")
        self.save("same repo, other case")
        self.assertEqual(self.run_status()[0], 0)

    def test_a_bad_production_key_posts_only_error_on_the_tips_and_fails_the_run(self):
        self.finish(self.spec())
        keys = ["github.com/acme/app/../../evil", "github.com/../app", "github.com/acme/app\nevil/other",
                "github.com/acme/${{ secrets.X }}", "github.com/acme/`id`", "github.com/acme/app;id", "acme/app", "",
                "github.com/acme", "/srv/work/app", "gitlab.com/acme/app"]
        for key in keys:
            write(self.project, ".production-key", key + "\n")
            code, out, err = self.run_status()
            self.assertEqual(code, 1, key)
            self.assertClean(out, err)
        self.assertEqual({state for _, _, state in self.posts()}, {"error"})

    def test_a_record_that_names_no_valid_commit_is_a_failure_on_the_tip_and_nothing_goes_to_what_it_names(self):
        folder = self.spec()
        tip = self.git("rev-parse", "HEAD")
        for commit in ("HEAD", "z" * 40, "abc123", "0" * 39 + "`", "../" + "a" * 37):
            line = f"- Commit verified: {commit} · Spec: sha256 {'a' * 64} · Tests lock: sha256 none"
            write(folder, "verify.md", f"# Verify\n{line}\n")
            self.save("bad commit")
            code, out, err = self.run_status()
            self.assertEqual(code, 0, commit)
            self.assertClean(out, err)
        self.assertEqual({path for path, _, _ in self.posts()}, {f"/repos/acme/app/statuses/{tip}"})
        self.assertEqual({state for _, _, state in self.posts()}, {"failure"})

    def test_a_commit_the_remote_does_not_have_is_a_failure_on_the_tip_and_the_others_are_still_posted(self):
        good, bad = self.spec("001", "export"), self.spec("002", "bad")
        self.finish(good)
        self.record(bad, commit="e" * 40)
        self.save("bad")
        code, out, err = self.run_status()
        self.assertEqual(code, 0, out + err)
        self.assertEqual([state for _, state, _ in self.on(self.tips["001-export"])], ["success", "success"])
        self.assertEqual([state for _, state, _ in self.on(self.tips["002-bad"])], ["failure", "failure"])
        self.assertEqual(self.on("e" * 40), [(c, "failure", NO_CURRENT) for c in CONTEXTS])

    def test_F3_a_commit_an_earlier_record_named_gets_failure_no_current_record_and_the_tip_is_judged(self):
        folder = self.spec()
        self.finish(folder)
        old = self.git("rev-parse", "HEAD")
        write(self.repo, "src/more.py", "y = 2\n")
        new = self.commit("more work")
        self.publish("loop/001-export")
        self.publish()
        self.finish(folder)
        code, out, err = self.run_status()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.on(new), [(c, "success", "engineering-loop: verified") for c in CONTEXTS])
        self.assertEqual(self.on(old), [(c, "failure", NO_CURRENT) for c in CONTEXTS])
        self.server.seen.clear()
        self.publish("loop/001-export", sha=old)
        self.assertEqual(self.run_status()[0], 0)
        self.assertEqual([state for _, state, _ in self.on(old)], ["failure", "failure"])
        self.assertNotIn("success", [state for _, _, state in self.posts()])

    def test_R2_every_commit_an_old_record_named_that_is_not_a_valid_tip_gets_failure_even_a_branch_or_pull_head(self):
        folder = self.spec()
        write(self.repo, "a.txt", "a\n")
        branch_head = self.commit("another branch's head")
        self.publish("feature/x", sha=branch_head)
        write(self.repo, "b.txt", "b\n")
        pull_head = self.commit("a pull request's head")
        self.publish("refs/pull/7/head", sha=pull_head)
        write(self.repo, "c.txt", "c\n")
        orphan = self.commit("a commit no ref has")
        write(self.repo, "d.txt", "d\n")
        self.commit("the loop tip")
        self.publish("loop/001-export")
        for old in (branch_head, pull_head, orphan):
            self.record(folder, commit=old)
            self.save("an old record")
        self.finish(folder)
        code, out, err = self.run_status()
        self.assertEqual(code, 0, out + err)
        for old in (branch_head, pull_head, orphan):
            self.assertEqual(self.on(old), [(c, "failure", NO_CURRENT) for c in CONTEXTS], old)
        self.assertEqual([state for _, state, _ in self.on(self.tips["001-export"])], ["success", "success"])

    def test_R2_the_oldest_of_more_than_twenty_record_versions_and_a_deleted_or_renamed_folders_commits_are_revoked(self):
        folder = self.spec()
        named = []
        for number in range(24):
            write(self.repo, f"v{number}.txt", "v\n")
            named.append(self.commit(f"version {number}"))
            self.record(folder, commit=named[-1])
            self.save(f"record {number}")
        gone = self.spec("002", "gone")
        self.record(gone, commit=self.tips["002-gone"])
        moved = self.spec("003", "moved", branch=False)
        write(self.repo, "m.txt", "m\n")
        moved_commit = self.commit("work of a folder that is renamed later")
        self.record(moved, commit=moved_commit)
        self.save("records in folders that go away")
        self.git("rm", "-rq", gone, repo=self.specs)
        self.git("mv", moved, os.path.join(self.project, "003-renamed"), repo=self.specs)
        self.save("a folder deleted, a folder renamed")
        write(self.repo, "tip.txt", "t\n")
        self.commit("the loop tip")
        self.publish("loop/001-export")
        self.finish(folder)
        code, out, err = self.run_status()
        self.assertEqual(code, 0, out + err)
        for old in (named[0], named[1], moved_commit):
            self.assertEqual(self.on(old), [(c, "failure", NO_CURRENT) for c in CONTEXTS], old)
        self.assertEqual([state for _, state, _ in self.on(self.tips["002-gone"])], ["failure", "failure"])
        self.assertEqual([state for _, state, _ in self.on(self.tips["001-export"])], ["success", "success"])

    def test_R1_a_loop_branch_always_gets_a_status_failure_for_a_deleted_record_or_a_renamed_folder(self):
        folder = self.spec()
        self.finish(folder)
        tip = self.tips["001-export"]
        self.assertEqual(self.run_status()[0], 0)
        self.assertEqual([state for _, state, _ in self.on(tip)], ["success", "success"])
        self.server.seen.clear()
        os.remove(os.path.join(folder, "verify.md"))
        self.save("the record is deleted")
        self.assertEqual(self.run_status()[0], 0)
        self.assertEqual(self.on(tip), [(c, "failure", "engineering-loop: not verified: no verification record")
                                        for c in CONTEXTS])
        self.server.seen.clear()
        self.record(folder)
        self.git("mv", folder, os.path.join(self.project, "001-renamed"), repo=self.specs)
        self.save("the folder is renamed")
        self.assertEqual(self.run_status()[0], 0)
        self.assertEqual(self.on(tip), [(c, "failure", "engineering-loop: not verified: no spec folder for this branch")
                                        for c in CONTEXTS])

    def test_R3_history_rewritten_posts_error_on_every_loop_tip_judges_nothing_and_fails_the_run(self):
        self.finish(self.spec("001", "export"), self.spec("002", "next"))
        code, out, err = self.run_status("--history-rewritten")
        self.assertEqual(code, 1, out + err)
        self.assertEqual(sorted(path.rsplit("/", 1)[1] for path, _, _ in self.posts()),
                         sorted([self.tips["001-export"]] * 2 + [self.tips["002-next"]] * 2))
        self.assertEqual({(state, text) for item in self.server.seen for state, text in
                          [(item["body"]["state"], item["body"]["description"])]},
                         {("error", "engineering-loop: the specs repo's history was rewritten")})
        self.assertClean(out, err)

    def test_R6_an_oversize_old_lock_is_an_error_on_every_tip_and_every_git_call_has_a_timeout(self):
        folder = self.spec()
        code, out, err = run_script("check_tests_locked.py", "lock", folder, "--task", "T01", "--also",
                                    "tests/test_export.py", "--repo", self.repo)
        self.assertEqual(code, 0, out + err)
        path = os.path.join(folder, "tests-lock.json")
        with open(path, encoding="utf-8") as handle:
            lock = handle.read()
        write(folder, "tests-lock.json", lock + " " * (2 * 1024 * 1024 + 1))
        self.save("a huge version of the lock")
        write(folder, "tests-lock.json", lock)
        self.finish(folder)
        code, out, err = self.run_status()
        self.assertEqual(code, 1, out + err)
        self.assertEqual([state for _, state, _ in self.on(self.tips["001-export"])], ["error", "error"])
        for name in ("verify_record.py", "check_tests_locked.py", "loop_gate.py", "loop_paths.py"):
            with open(os.path.join(SCRIPTS, name), encoding="utf-8") as handle:
                source = handle.read()
            for found in re.finditer(r"subprocess\.(?:run|Popen)\(", source):
                depth, end = 1, found.end()
                while depth:
                    depth += {"(": 1, ")": -1}.get(source[end], 0)
                    end += 1
                call = source[found.start():end]
                if '"git"' in call:
                    self.assertIn("timeout=", call, f"{name}: {call[:70]}")

    def test_R6_a_git_call_that_times_out_is_an_error_status_on_the_tip_not_a_hung_run(self):
        self.finish(self.spec())

        def slow(*args, **kwargs):
            """Stand in for a git listing that never answers."""
            raise subprocess.TimeoutExpired("git", 1)

        code, out = self.run_inside(tracked=slow)
        self.assertEqual(code, 0, out)
        self.assertEqual([(state, text) for _, state, text in self.on(self.tips["001-export"])],
                         [("error", "engineering-loop: could not judge: git timed out")] * 2)

    def test_F3_a_tip_that_was_looked_at_but_cannot_be_judged_gets_an_error_not_a_standing_success(self):
        folder = self.spec()
        self.finish(folder)
        tip = self.git("rev-parse", "HEAD")
        self.assertEqual(self.run_status()[0], 0)
        self.server.seen.clear()
        write(folder, "tests-lock.json", "{")
        self.save("a lock that is not json")
        code, out, err = self.run_status()
        self.assertEqual(code, 0, out + err)
        self.assertEqual([(c, state) for c, state, _ in self.on(tip)], [(c, "error") for c in CONTEXTS])
        self.assertTrue(all(text.startswith("engineering-loop: could not judge:") for _, _, text in self.on(tip)))

    def test_a_branch_with_no_folder_or_no_record_is_a_failure_and_a_name_that_is_not_loop_nnn_slug_is_ignored(self):
        self.spec("002", "later")
        self.git("commit", "--allow-empty", "-q", "-m", "the odd branches' commit")
        odd = ("loop/003-Upper", "loop/04-short", "loop/005-", "loop/006-x;id", "loop/007-$(id)", "loop/008-a/b")
        for branch in odd:
            self.publish(branch)
            write(self.project, f"{branch[5:].replace('/', '-')}/verify.md", "x\n")
        self.save("records for odd branches")
        code, out, err = self.run_status()
        self.assertEqual(code, 0, out + err)
        self.assertEqual({path.rsplit("/", 1)[1] for path, _, _ in self.posts()},
                         {self.tips["001-export"], self.tips["002-later"]})
        self.assertEqual({state for _, _, state in self.posts()}, {"failure"})

    def test_F5_a_symlinked_spec_md_or_lock_or_key_or_an_oversize_file_is_refused_and_the_run_ends_in_time(self):
        folder = self.spec()
        tip = self.git("rev-parse", "HEAD")
        self.finish(folder)
        for name in ("spec.md", "tests-lock.json"):
            path = os.path.join(folder, name)
            saved = os.path.exists(path) and os.path.realpath(path)
            if os.path.exists(path):
                os.remove(path)
            os.symlink("/dev/zero", path)
            self.save(f"{name} is a symlink")
            code, out, err = self.run_status()
            self.assertEqual(code, 0, out + err)
            self.assertEqual([state for _, state, _ in self.on(tip)][-2:], ["error", "error"], name)
            self.assertIn("is a symbolic link", self.on(tip)[-1][2])
            os.remove(path)
            if saved:
                write(folder, name, SPEC)
            self.server.seen.clear()
        write(folder, "spec.md", "x" * (2 * 1024 * 1024 + 1))
        self.save("oversize")
        self.assertEqual(self.run_status()[0], 0)
        self.assertIn("is over 2 MB", self.on(tip)[-1][2])
        write(folder, "spec.md", SPEC)
        os.remove(os.path.join(self.project, ".production-key"))
        os.symlink(os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "README.md")),
                   os.path.join(self.project, ".production-key"))
        self.save("the key is a symlink")
        self.server.seen.clear()
        code, out, err = self.run_status()
        self.assertEqual(code, 1, out + err)
        self.assertEqual({state for _, _, state in self.posts()}, {"error"})
        self.assertIn("is a symbolic link", out)

    def test_F5_a_run_out_of_time_marks_the_tip_error_posts_no_success_and_still_revokes(self):
        folder = self.spec()
        self.finish(folder)
        old = self.tips["001-export"]
        write(self.repo, "src/more.py", "y = 2\n")
        tip = self.commit("more work")
        self.publish("loop/001-export")
        code, out = self.run_inside(RUN_SECONDS=-1)
        self.assertEqual(code, 1, out)
        self.assertEqual(self.on(tip), [(c, "error", "engineering-loop: ran out of time") for c in CONTEXTS])
        self.assertEqual(self.on(old), [(c, "failure", NO_CURRENT) for c in CONTEXTS])
        self.assertNotIn("success", [state for _, _, state in self.posts()])

    def test_the_call_cap_withholds_successes_never_a_failure_or_a_revocation_and_fails_the_run(self):
        self.finish(self.spec("002", "b"), self.spec("003", "c"))
        bad = self.spec("004", "d")
        self.record(bad, commit="e" * 40)
        self.save("a bad record")
        code, out = self.run_inside(MAX_CALLS=2)
        self.assertEqual(code, 1, out)
        self.assertIn("cap of 2 calls", out)
        self.assertEqual([state for _, state, _ in self.on(self.tips["004-d"])], ["failure", "failure"])
        self.assertEqual([state for _, state, _ in self.on("e" * 40)], ["failure", "failure"])
        self.assertNotIn("success", [state for _, _, state in self.posts()])

    def test_F6_a_file_name_that_is_not_utf8_does_not_end_the_run(self):
        folder = self.spec()
        with open(os.path.join(os.fsencode(self.repo), b"src\xff\xfe.py"), "w", encoding="utf-8") as handle:
            handle.write("x = 1\n")
        self.commit("a name that is not utf-8")
        self.publish("loop/001-export")
        self.finish(folder)
        self.finish(self.spec("002", "after"))
        code, out, err = self.run_status()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual([state for _, _, state in self.posts()], ["success"] * 4)
        self.assertClean(out, err)

    def test_F6_an_unexpected_error_in_one_target_is_an_error_status_one_plain_line_and_the_run_goes_on(self):
        self.finish(self.spec("001", "export"), self.spec("002", "next"))
        sys.path.insert(0, SCRIPTS)
        self.addCleanup(sys.path.remove, SCRIPTS)
        import verify_record

        real, calls = verify_record.judge, []

        def judge(specs, production, rel, commit, merge, *more):
            """Fail the first target with a message that holds the token, judge the rest."""
            calls.append(rel)
            if rel.endswith("001-export"):
                raise RuntimeError(f"boom {TOKEN}")
            return real(specs, production, rel, commit, merge, *more)

        code, out = self.run_inside(judge=judge)
        self.assertNotIn(TOKEN, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("unexpected RuntimeError", out)
        self.assertEqual([state for _, state, _ in self.on(self.tips["001-export"])], ["error", "error"])
        self.assertEqual([state for _, state, _ in self.on(self.tips["002-next"])], ["success", "success"])
        self.assertEqual(code, 0)

    def test_the_token_is_never_printed_even_when_the_server_echoes_it_and_never_left_in_a_file(self):
        self.finish(self.spec())
        self.server.fail = True
        code, out, err = self.run_status()
        self.assertEqual((code, len(self.server.seen)), (1, 2))
        self.assertIn("422", out)
        self.assertClean(out, err)
        for root, _, files in os.walk(self.work):
            for name in files:
                with open(os.path.join(root, name), "rb") as handle:
                    self.assertNotIn(TOKEN.encode(), handle.read(), name)

    def test_a_token_with_whitespace_is_refused_before_anything_is_sent(self):
        self.finish(self.spec())
        code, out, err = self.run_status(token="abc\nX-Evil: 1")
        self.assertEqual((code, self.server.seen), (1, []))
        self.assertNotIn("X-Evil", out + err)

    def test_hostile_text_in_the_record_never_reaches_a_shell_or_the_url(self):
        folder = self.spec("003", "x")
        self.finish(folder, rows=(R1.replace("| pass | |", "| `id` ; $(id) ${{ x }} |"), R2))
        code, out, err = self.run_status()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(self.server.seen), 4)
        self.assertFalse(os.path.exists("pwned") or os.path.exists(os.path.join(self.work, "pwned")))
        self.assertTrue(all(path.startswith("/repos/acme/app/statuses/") and len(path.rsplit("/", 1)[1]) == 40
                            for path, _, _ in self.posts()))
        self.assertClean(out, err)
        self.assertFalse(any(char in out for char in "`\x1b"))

    def test_the_arguments_are_checked(self):
        code, _, _ = run_script("verify_record.py", "ci-status", "--specs", self.specs)
        self.assertEqual(code, 2)
        code, _, _ = run_script("verify_record.py", "ci-status", *self.arguments("--print", "--post"))
        self.assertEqual(code, 2)

    def many_branches(self, count):
        """Publish count more loop branches, each at its own commit, to the bare remote in one push."""
        refs = []
        for number in range(count):
            commit = self.git("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", f"branch {number}")
            refs.append(f"{commit}:refs/heads/loop/{100 + number}-extra")
        self.git("push", "-q", "-f", self.bare, *refs)

    def bulk(self, count):
        """Add count trivial commits under the project on the specs repo's main branch, with git fast-import."""
        stream = []
        for number in range(count):
            data = f"note {number}\n"
            stream += [f"commit refs/heads/main", "committer T <t@example.com> 0 +0000", "data 4", "bulk"]
            if number == 0:
                stream.append("from refs/heads/main^0")
            stream += [f"M 100644 inline {self.name}/notes.txt", f"data {len(data)}", data.rstrip("\n"), ""]
        subprocess.run(["git", "-C", self.specs, "fast-import", "--quiet"], input="\n".join(stream) + "\n",
                       text=True, check=True)
        self.git("reset", "-q", "--hard", repo=self.specs)

    def lock(self, folder):
        """Lock the production test file in a spec folder with the real script."""
        code, out, err = run_script("check_tests_locked.py", "lock", folder, "--task", "T01", "--also",
                                    "tests/test_export.py", "--repo", self.repo)
        self.assertEqual(code, 0, out + err)

    def edit_lock(self, folder, **changes):
        """Edit the lock's hash of the test file by hand to the production file's current content, plus extra keys."""
        path = os.path.join(folder, "tests-lock.json")
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        with open(os.path.join(self.repo, "tests/test_export.py"), "rb") as handle:
            data["tasks"]["T01"]["files"]["tests/test_export.py"] = hashlib.sha256(handle.read()).hexdigest()
        data.update(changes)
        write(folder, "tests-lock.json", json.dumps(data, indent=2, sort_keys=True) + "\n")

    def weaken(self, branch="loop/001-export"):
        """Change the locked test in the production repo and publish the loop branch at that commit."""
        write(self.repo, "tests/test_export.py", "assert True\n")
        self.commit("weaken the test")
        self.publish(branch)

    def mixed(self):
        """Set up a valid tip, a failing tip and a revocation; return (valid tip, failing tip, revoked commit)."""
        good, bad = self.spec("001", "export"), self.spec("002", "bad")
        self.finish(good)
        self.record(bad, commit="e" * 40)
        self.save("bad")
        return self.tips["001-export"], self.tips["002-bad"], "e" * 40

    def test_T1_205_loop_branches_cannot_cut_the_revocation_of_a_stale_success_and_nothing_stale_stands(self):
        folder = self.spec()
        self.finish(folder)
        old = self.tips["001-export"]
        self.assertEqual(self.run_status()[0], 0)
        write(self.repo, "src/more.py", "y = 2\n")
        new = self.commit("more work after the record")
        self.publish("loop/001-export")
        self.many_branches(205)
        self.server.seen.clear()
        code, out, err = self.run_status()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.on(old), [(c, "failure", NO_CURRENT) for c in CONTEXTS])
        self.assertEqual([state for _, state, _ in self.on(new)], ["failure", "failure"])
        self.assertNotIn("success", [state for _, _, state in self.posts()])
        self.assertEqual(len(self.server.seen), 2 * 205 + 4)

    def test_T2_a_record_version_hidden_by_a_merge_that_took_the_other_side_is_still_read(self):
        folder = self.spec()
        self.finish(folder)
        self.git("checkout", "-q", "-b", "side", repo=self.specs)
        write(self.repo, "x.txt", "x\n")
        hidden = self.commit("a commit only the side branch's record names")
        self.record(folder, commit=hidden)
        self.save("a record on a side branch")
        self.git("checkout", "-q", "main", repo=self.specs)
        write(self.specs, "notes.txt", "main moves on\n")
        self.save("main moves on")
        self.git("merge", "-q", "-s", "ours", "--no-edit", "side", repo=self.specs)
        self.git("checkout", "-q", "-b", "later", repo=self.specs)
        only = self.spec("003", "sideonly", branch=False)
        write(self.repo, "y.txt", "y\n")
        side_only = self.commit("a commit a folder that only a side branch ever held names")
        self.record(only, commit=side_only)
        self.save("a folder on a side branch")
        self.git("checkout", "-q", "main", repo=self.specs)
        write(self.specs, "notes2.txt", "main moves on again\n")
        self.save("main again")
        self.git("merge", "-q", "--no-ff", "--no-edit", "later", repo=self.specs)
        self.git("rm", "-rq", only, repo=self.specs)
        self.save("the side-only folder is removed")
        code, out, err = self.run_status()
        self.assertEqual(code, 0, out + err)
        for commit in (hidden, side_only):
            self.assertEqual(self.on(commit), [(c, "failure", NO_CURRENT) for c in CONTEXTS], commit)
        self.assertEqual([state for _, state, _ in self.on(self.tips["001-export"])], ["success", "success"])

    def test_T3_an_edited_lock_hash_is_seen_though_more_than_fifty_commits_changed_the_lock_since(self):
        folder = self.spec()
        self.lock(folder)
        self.save("lock")
        self.weaken()
        for number in range(52):
            self.edit_lock(folder, changes=[{"task": "T01", "file": "x", "from": "0" * 64, "to": "0" * 64,
                                             "reason": str(number), "approved_by": "bob"}])
            self.save(f"lock edit {number}")
        self.finish(folder)
        code, out, err = self.run_status()
        self.assertEqual(code, 0, out + err)
        self.assertEqual([state for _, state, _ in self.on(self.tips["001-export"])], ["failure", "failure"])
        self.assertIn("another hash", self.on(self.tips["001-export"])[0][2])

    def test_T3_more_than_2100_trivial_commits_do_not_push_an_old_record_out_of_view(self):
        folder = self.spec()
        write(self.repo, "old.txt", "o\n")
        old = self.commit("an early commit")
        self.record(folder, commit=old)
        self.save("an early record")
        self.bulk(2100)
        write(self.repo, "tip.txt", "t\n")
        self.commit("the tip")
        self.publish("loop/001-export")
        self.finish(folder)
        code, out, err = self.run_status()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.on(old), [(c, "failure", NO_CURRENT) for c in CONTEXTS])
        self.assertNotIn("reading the newest", out)

    def test_T3_a_spec_folder_renamed_with_git_mv_while_its_lock_hash_is_edited_is_seen(self):
        folder = self.spec()
        self.lock(folder)
        self.save("lock")
        self.weaken("loop/001-renamed")
        moved = os.path.join(self.project, "001-renamed")
        self.git("mv", folder, moved, repo=self.specs)
        self.edit_lock(moved)
        self.finish(moved)
        code, out, err = self.run_status()
        self.assertEqual(code, 0, out + err)
        tip = self.tips["001-renamed"]
        self.assertEqual([state for _, state, _ in self.on(tip)], ["failure", "failure"])
        self.assertIn("another hash", self.on(tip)[0][2])

    def test_T4_a_hand_written_change_entry_gives_verified_but_never_all_pass(self):
        folder = self.spec()
        self.lock(folder)
        self.save("lock")
        self.weaken()
        change = {"task": "T01", "file": "tests/test_export.py", "reason": "x", "approved_by": "alice"}
        self.edit_lock(folder)
        path = os.path.join(folder, "tests-lock.json")
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        change["from"], change["to"] = "0" * 64, data["tasks"]["T01"]["files"]["tests/test_export.py"]
        data["changes"].append(change)
        write(folder, "tests-lock.json", json.dumps(data, indent=2, sort_keys=True) + "\n")
        self.finish(folder)
        code, out, err = self.run_status()
        self.assertEqual(code, 0, out + err)
        verified, all_pass = sorted(self.on(self.tips["001-export"]))[::-1]
        self.assertEqual(verified[:2], ("engineering-loop/verified", "success"))
        self.assertIn("locked test changed, see record", verified[2])
        self.assertEqual(all_pass[:2], ("engineering-loop/all-pass", "failure"))
        self.assertIn("a locked test changed after it was locked; a person must look", all_pass[2])

    def test_T5_a_refused_project_gets_error_on_its_tips_and_failure_on_every_commit_its_history_named(self):
        folder = self.spec()
        self.finish(folder)
        old = self.tips["001-export"]
        self.assertEqual(self.run_status()[0], 0)
        write(self.repo, "src/more.py", "y = 2\n")
        new = self.commit("more work")
        self.publish("loop/001-export")
        other = self.bare_repo("acme", "other")
        self.publish("loop/001-export", bare=other)
        for how in ("key", "renamed", "symlink"):
            self.server.seen.clear()
            if how == "key":
                write(self.project, ".production-key", "github.com/acme/other\n")
            elif how == "symlink":
                write(self.project, ".production-key", KEY + "\n")
                os.remove(os.path.join(self.project, ".production-key"))
                os.symlink(os.path.join(self.specs, "README.md"), os.path.join(self.project, ".production-key"))
            else:
                os.remove(os.path.join(self.project, ".production-key"))
                write(self.project, ".production-key", KEY + "\n")
                self.git("add", "-A", repo=self.specs)
                self.git("commit", "-q", "-m", "key restored", repo=self.specs)
                self.git("mv", self.project, self.project + "-away", repo=self.specs)
            self.save(how)
            code, out, err = self.run_status()
            self.assertEqual(code, 1, (how, out, err))
            self.assertEqual([state for _, state, _ in self.on(new)], ["error", "error"], how)
            self.assertEqual(self.on(old), [(c, "failure", NO_CURRENT) for c in CONTEXTS], how)
            self.assertNotIn("success", [state for _, _, state in self.posts()])
            self.assertClean(out, err)

    def test_T6_a_failed_post_at_any_position_never_lets_a_success_go_out_after_it_and_fails_the_run(self):
        good, bad, revoked = self.mixed()
        self.assertEqual(self.run_status()[0], 0)
        total = len(self.server.seen)
        self.assertEqual(total, 6)
        self.assertEqual([state for _, _, state in self.posts()],
                         ["failure"] * 4 + ["success"] * 2)
        for position in range(1, total + 1):
            self.server.seen.clear()
            self.server.count, self.server.fail_at = 0, {position}
            code, out, err = self.run_status()
            self.assertEqual(code, 1, (position, out))
            states = [state for _, _, state in self.posts()]
            if position <= 4:
                self.assertNotIn("success", states, position)
            self.assertTrue(all(good in path for path, _, state in self.posts() if state == "success"))
            self.assertClean(out, err)

    def test_T6_a_403_429_or_5xx_on_a_revocation_fails_the_run_and_no_success_is_posted(self):
        good, bad, revoked = self.mixed()
        for code in (401, 403, 404, 429, 500, 502):
            self.server.seen.clear()
            self.server.codes = {revoked: code}
            result, out, err = self.run_status()
            self.assertEqual(result, 1, (code, out))
            self.assertNotIn("success", [state for _, _, state in self.posts()], code)
        self.server.seen.clear()
        self.server.codes = {revoked: 422}
        result, out, err = self.run_status()
        self.assertEqual(result, 0, out)
        self.assertEqual([state for _, _, state in self.posts()].count("success"), 2)

    def test_T7_a_status_that_already_has_the_same_state_is_not_posted_again_and_a_failed_read_posts(self):
        self.server.reads = True
        self.finish(self.spec())
        self.assertEqual(self.run_status()[0], 0)
        self.assertEqual(len(self.server.seen), 2)
        self.assertTrue(self.server.reads_seen)
        self.assertEqual(self.run_status()[0], 0)
        self.assertEqual(len(self.server.seen), 2)
        self.server.reads = False
        self.assertEqual(self.run_status()[0], 0)
        self.assertEqual(len(self.server.seen), 4)
        self.server.reads = True
        self.record(os.path.join(self.project, "001-export"), rows=(R1.replace("| pass | |", "| fail | x |"), R2))
        self.save("now failing")
        self.assertEqual(self.run_status()[0], 0)
        self.assertEqual([state for _, _, state in self.posts()][4:], ["failure", "failure"])

    def test_T8_history_that_cannot_be_read_in_full_is_an_error_on_every_tip_and_no_success_and_exit_1(self):
        self.finish(self.spec())
        code, out = self.run_inside(HISTORY_SECONDS=-1)
        self.assertEqual(code, 1, out)
        self.assertEqual(self.on(self.tips["001-export"]),
                         [(c, "error", "engineering-loop: could not judge: the specs history could not be read in full")
                          for c in CONTEXTS])
        self.assertNotIn("success", [state for _, _, state in self.posts()])
        self.server.seen.clear()
        folder = os.path.join(self.project, "001-export")
        with open(os.path.join(folder, "verify.md"), encoding="utf-8") as handle:
            text = handle.read()
        write(folder, "verify.md", text + "x" * (2 * 1024 * 1024 + 1))
        self.save("a huge version of the record")
        write(folder, "verify.md", text)
        self.save("restored")
        code, out, err = self.run_status()
        self.assertEqual(code, 1, out)
        self.assertEqual([state for _, state, _ in self.on(self.tips["001-export"])], ["error", "error"])


    def lock_text(self, folder):
        """Return the text of a spec folder's tests lock."""
        with open(os.path.join(folder, "tests-lock.json"), encoding="utf-8") as handle:
            return handle.read()

    def states(self, commit):
        """Return {context: (state, description)} of the posts made on one commit."""
        return {context: (state, text) for context, state, text in self.on(commit)}

    def test_D1_a_current_lock_outside_the_strict_schema_is_error_on_both_statuses_never_success(self):
        folder = self.spec()
        self.lock(folder)
        sha = hashlib.sha256(b"assert export() == 1\n").hexdigest()
        for name in ("tasks as pairs", "duplicate file", "number hash", "path inner parent", "unknown top-level key"):
            self.server.seen.clear()
            write(folder, "tests-lock.json", bad_locks("tests/test_export.py", sha)[name])
            self.finish(folder)
            code, out, err = self.run_status()
            self.assertEqual(code, 0, (name, out, err))
            self.assertEqual([(c, state) for c, state, _ in self.on(self.tips["001-export"])],
                             [(c, "error") for c in CONTEXTS], name)
            self.assertIn("tests-lock.json is not a valid tests lock", self.on(self.tips["001-export"])[0][2])
            self.assertClean(out, err)

    def test_D1_a_historical_pair_form_lock_hid_a_weakened_test_now_all_pass_fails_and_verified_says_so(self):
        folder = self.spec()
        self.lock(folder)
        valid = self.lock_text(folder)
        sha = hashlib.sha256(b"assert export() == 1\n").hexdigest()
        write(folder, "tests-lock.json", bad_locks("tests/test_export.py", sha)["tasks as pairs"])
        self.save("lock as pairs")
        self.weaken()
        write(folder, "tests-lock.json", valid)
        self.edit_lock(folder)
        self.finish(folder)
        code, out, err = self.run_status()
        self.assertEqual(code, 0, out + err)
        note = "this spec's lock history holds a version that cannot be read"
        found = self.states(self.tips["001-export"])
        self.assertEqual(found["engineering-loop/verified"], ("success", f"engineering-loop: verified ({note})"))
        self.assertEqual(found["engineering-loop/all-pass"][0], "failure")
        self.assertIn(note, found["engineering-loop/all-pass"][1])
        self.assertClean(out, err)

    def test_D2_a_locked_test_replaced_by_a_symlink_with_the_same_text_is_failure_on_both_statuses(self):
        folder = self.spec()
        self.lock(folder)
        self.save("lock")
        os.remove(os.path.join(self.repo, "tests/test_export.py"))
        os.symlink("assert export() == 1\n", os.path.join(self.repo, "tests/test_export.py"))
        self.commit("symlink")
        self.publish("loop/001-export")
        self.finish(folder)
        code, out, err = self.run_status()
        self.assertEqual(code, 0, out + err)
        found = self.states(self.tips["001-export"])
        self.assertEqual({state for state, _ in found.values()}, {"failure"})
        self.assertIn("tests/test_export.py is no longer a regular file", found[CONTEXTS[0]][1])

    def test_D3_a_lock_blob_nested_a_hundred_thousand_deep_is_an_unreadable_version_not_a_crash(self):
        folder = self.spec()
        self.lock(folder)
        valid = self.lock_text(folder)
        write(folder, "tests-lock.json", "[" * 100000)
        self.save("a deep lock")
        write(folder, "tests-lock.json", valid)
        self.finish(folder)
        code, out, err = self.run_status()
        self.assertNotIn("Traceback", out + err)
        self.assertEqual(code, 0, out + err)
        found = self.states(self.tips["001-export"])
        self.assertEqual(found["engineering-loop/all-pass"][0], "failure")
        self.assertIn("cannot be read", found["engineering-loop/verified"][1])
        self.assertClean(out, err)

    def test_D3_any_exception_while_planning_a_project_is_error_on_every_tip_exit_1_and_no_traceback(self):
        folder = self.spec()
        self.lock(folder)
        self.finish(folder)
        sys.path.insert(0, SCRIPTS)
        self.addCleanup(sys.path.remove, SCRIPTS)
        import check_tests_locked

        for error in (RecursionError, ValueError, KeyError):
            self.server.seen.clear()
            with mock.patch.object(check_tests_locked.History, "take", side_effect=error):
                code, out = self.run_inside()
            self.assertEqual(code, 1, (error, out))
            self.assertEqual([(c, state) for c, state, _ in self.on(self.tips["001-export"])],
                             [(c, "error") for c in CONTEXTS], error)
            self.assertNotIn("success", [state for _, _, state in self.posts()])
            self.assertNotIn("Traceback", out)
            self.assertNotIn(TOKEN, out)
            self.assertEqual(len([line for line in out.splitlines() if "unexpected" in line]), 1, out)


if __name__ == "__main__":
    import unittest

    unittest.main()
