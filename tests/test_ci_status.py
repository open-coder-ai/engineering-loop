"""Tests for verify_record.py ci-status: commit statuses posted from the specs repo, against a stand-in GitHub."""
import http.server
import json
import os
import subprocess
import tempfile
import threading

from helpers import RepoCase, run_script, write
from test_verify_record import R1, R2, SPEC, TABLE

TOKEN = "ghp_SECRET0123456789tokenvalue"
KEY = "github.com/acme/app"
CONTEXTS = ["engineering-loop/verified", "engineering-loop/all-pass"]
ZEROS = "0" * 40


class FakeGitHub(http.server.BaseHTTPRequestHandler):
    """Record every request and answer as the test says: 201, or an error that echoes the Authorization header."""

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
        self.server.seen.append({"path": self.path, "auth": auth, "body": json.loads(body)})
        if self.server.fail:
            reply = json.dumps({"message": "bad", "echo": self.headers.get("Authorization")}).encode()
            self.send_response(422)
        else:
            reply = b"{}"
            self.send_response(201)
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    def log_message(self, *args):
        """Keep the test output quiet."""


class CiStatus(RepoCase):
    """A production repo with a bare remote, a specs repo, and a local server standing in for api.github.com."""

    def setUp(self):
        """Create both repos, the bare remote at acme/app and the server."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        write(self.project, ".production-key", KEY + "\n")
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        self.commit("tests")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.remotes = os.path.realpath(folder.name)
        self.bare = os.path.join(self.remotes, "acme", "app")
        os.makedirs(self.bare)
        self.git("init", "-q", "--bare", self.bare, repo=self.remotes)
        self.git("config", "uploadpack.allowAnySHA1InWant", "true", repo=self.bare)
        self.publish()
        self.work = os.path.join(self.remotes, "work")
        self.server = http.server.HTTPServer(("127.0.0.1", 0), FakeGitHub)
        self.server.seen, self.server.fail = [], False
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.before = self.git("rev-parse", "HEAD", repo=self.specs)

    def publish(self):
        """Push the production repo's branch to the bare remote."""
        self.git("push", "-q", self.bare, "HEAD:refs/heads/main")

    def spec(self, number="001", slug="export"):
        """Write a spec folder in the project and return its path."""
        path = os.path.join(self.project, f"{number}-{slug}")
        write(path, "spec.md", SPEC)
        return path

    def record(self, folder, rows=(R1, R2), commit=None):
        """Write verify.md for a spec folder, naming the commit (default: the production repo's head)."""
        code, out, err = run_script("verify_record.py", "stamp", folder, "--repo", self.repo)
        self.assertEqual(code, 0, err)
        if commit:
            out = out.replace(self.git("rev-parse", "HEAD"), commit)
        write(folder, "verify.md", "# Verify\n\n" + out.strip() + "\n" + TABLE + "\n".join(rows) + "\n")

    def finish(self, *folders, **options):
        """Record and commit the given spec folders in the specs repo."""
        for folder in folders:
            self.record(folder, **options)
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "verified", repo=self.specs)

    def run_status(self, *extra, token=TOKEN, since=None):
        """Run ci-status against the stand-in server and the local bare remote; return (code, stdout, stderr)."""
        env = {"GITHUB_API_URL": f"http://127.0.0.1:{self.server.server_port}",
               "ENGINEERING_LOOP_GIT_BASE": f"file://{self.remotes}", "ENGINEERING_LOOP_STATUS_TOKEN": token,
               "GITHUB_SERVER_URL": "https://github.example", "GITHUB_REPOSITORY": "acme/specs",
               "GITHUB_RUN_ID": "77", "HOME": self.remotes}
        args = ["--specs", self.specs, "--work", self.work, *(extra or ("--changed-since", since or self.before))]
        return run_script("verify_record.py", "ci-status", *args, env=env)

    def posts(self):
        """Return [(path, context, state)] of every request the server saw."""
        return [(item["path"], item["body"]["context"], item["body"]["state"]) for item in self.server.seen]

    def assertClean(self, out, err):
        """Assert the token is nowhere in the output, and every line starts with the fixed prefix."""
        self.assertNotIn(TOKEN, out + err)
        self.assertNotIn("x-access-token", out + err)
        for line in out.splitlines():
            self.assertTrue(line.startswith(("engineering-loop: ", "{")), line)

    def test_a_verified_record_posts_two_successes_on_the_commit_it_names_and_nowhere_else(self):
        named = self.git("rev-parse", "HEAD")
        self.finish(self.spec())
        write(self.repo, "src/later.py", "x = 1\n")
        newer = self.commit("pushed after verification")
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

    def test_a_locked_test_is_judged_from_the_one_fetched_commit_and_a_later_change_to_it_does_not_matter(self):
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
        elsewhere.seen, elsewhere.fail = [], False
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
        self.assertEqual([state for _, _, state in self.posts()], ["success", "failure"])
        self.assertTrue(self.server.seen[1]["body"]["description"].startswith("engineering-loop: not verified:"))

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

    def test_two_changed_spec_folders_are_both_handled_and_an_unchanged_one_is_not(self):
        quiet = self.spec("001", "old")
        self.finish(quiet)
        self.before = self.git("rev-parse", "HEAD", repo=self.specs)
        self.finish(self.spec("002", "second"), self.spec("003", "third"))
        code, out, err = self.run_status()
        self.assertEqual((code, len(self.server.seen)), (0, 4), out + err)
        self.assertEqual(out.count("posted"), 4)

    def test_an_unknown_or_all_zero_revision_judges_every_record_and_one_folder_can_be_named(self):
        self.finish(self.spec("001", "a"), self.spec("002", "b"))
        for since in (ZEROS, "f" * 40, "not a revision"):
            self.server.seen.clear()
            self.assertEqual(self.run_status(since=since)[0], 0, since)
            self.assertEqual(len(self.server.seen), 4, since)
        self.server.seen.clear()
        name = f"{os.path.basename(self.project)}/002-b"
        self.assertEqual(self.run_status("--spec-folder", name)[0], 0)
        self.assertEqual(len(self.server.seen), 2)

    def test_print_posts_nothing_and_so_does_a_missing_token(self):
        self.finish(self.spec())
        for extra, token in ((("--print",), TOKEN), ((), "")):
            code, out, err = self.run_status(*extra, "--changed-since", self.before, token=token)
            self.assertEqual((code, err, self.server.seen), (0, "", []), out)
            lines = [json.loads(line) for line in out.splitlines()]
            self.assertEqual([line["context"] for line in lines], CONTEXTS)
            self.assertEqual({line["repo"] for line in lines}, {"acme/app"})
            self.assertEqual(self.run_status("--post", "--changed-since", self.before, token="")[0], 1)
        self.assertEqual(self.server.seen, [])

    def test_a_bad_production_key_or_commit_posts_nothing_and_fails_the_run(self):
        folder = self.spec()
        self.finish(folder)
        keys = ["github.com/acme/app/../../evil", "github.com/../app", "github.com/acme/app\nevil/other",
                "github.com/acme/${{ secrets.X }}", "github.com/acme/`id`", "github.com/acme/app;id", "acme/app", "",
                "github.com/acme"]
        for key in keys:
            write(self.project, ".production-key", key + "\n")
            code, out, err = self.run_status()
            self.assertEqual(code, 1, key)
            self.assertClean(out, err)
        write(self.project, ".production-key", KEY + "\n")
        for commit in ("HEAD", "z" * 40, "abc123", ZEROS[:39] + "`", "../" + "a" * 37):
            line = f"- Commit verified: {commit} · Spec: sha256 {'a' * 64} · Tests lock: sha256 none"
            write(folder, "verify.md", f"# Verify\n{line}\n")
            self.git("commit", "-qam", "bad commit", repo=self.specs)
            code, out, err = self.run_status()
            self.assertEqual(code, 1, commit)
            self.assertClean(out, err)
        self.assertEqual(self.server.seen, [])

    def test_a_key_that_is_not_a_github_repository_is_skipped_without_failing(self):
        self.finish(self.spec())
        for key in ("/srv/work/app", "gitlab.com/acme/app"):
            write(self.project, ".production-key", key + "\n")
            code, out, err = self.run_status()
            self.assertEqual(code, 0, key + out + err)
            self.assertIn("skipped", out)
        self.assertEqual(self.server.seen, [])

    def test_a_commit_the_remote_does_not_have_could_not_be_judged_and_the_others_are_still_posted(self):
        good, bad = self.spec("001", "good"), self.spec("002", "bad")
        self.finish(good)
        self.record(bad, commit="e" * 40)
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "bad", repo=self.specs)
        code, out, err = self.run_status()
        self.assertEqual(code, 1, out + err)
        self.assertEqual(len(self.server.seen), 2)
        self.assertIn("could not judge", out)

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

    def test_hostile_text_in_folder_name_and_record_never_reaches_a_shell_or_the_url(self):
        folder = self.spec("003", "x;touch pwned;`id`$(id)${{ x }}")
        self.finish(folder, rows=(R1.replace("| pass | |", "| `id` ; $(id) ${{ x }} |"), R2))
        code, out, err = self.run_status()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(self.server.seen), 2)
        self.assertFalse(os.path.exists("pwned") or os.path.exists(os.path.join(self.work, "pwned")))
        self.assertTrue(all(path.startswith("/repos/acme/app/statuses/") and len(path.rsplit("/", 1)[1]) == 40
                            for path, _, _ in self.posts()))
        self.assertClean(out, err)
        self.assertFalse(any(char in out for char in "`\x1b"))

    def test_a_record_that_names_no_spec_folder_in_the_changed_list_is_not_judged(self):
        write(self.project, "notes/verify.md", "x\n")
        write(self.project, "001-a/deep/verify.md", "x\n")
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "stray files", repo=self.specs)
        code, out, _ = self.run_status()
        self.assertEqual((code, self.server.seen), (0, []))
        self.assertIn("nothing to judge", out)

    def test_the_arguments_are_checked(self):
        code, _, _ = run_script("verify_record.py", "ci-status", "--specs", self.specs, "--work", self.work)
        self.assertEqual(code, 2)
        code, _, _ = run_script("verify_record.py", "ci-status", "--specs", self.specs, "--work", self.work,
                                "--print", "--post", "--changed-since", ZEROS)
        self.assertEqual(code, 2)


if __name__ == "__main__":
    import unittest

    unittest.main()
