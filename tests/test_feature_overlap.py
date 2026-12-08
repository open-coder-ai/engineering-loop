"""Tests for feature_overlap.py: which running features change the same files, read from the branch diffs alone."""
import contextlib
import io
import json
import os
import random
import re
import shutil
import stat
import ssl
import subprocess
import sys
import threading
import tempfile
import time
import unicodedata
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from helpers import SCRIPTS, RepoCase, allow_remote, write

sys.path.insert(0, SCRIPTS)
import feature_overlap  # noqa: E402
import loop_paths  # noqa: E402
import project_guard  # noqa: E402
import project_verify  # noqa: E402

SHA = "a" * 64
TEST_HOME = {"ENGINEERING_LOOP_SPECS": ""}


HOSTILE_FORMS = {"ESC": "\x1b[2J", "BEL": "\x07", "NEL": "\x85", "CSI": "\x9b", "ZWSP": "\u200b", "RLO": "\u202e",
                 "LRI": "\u2066", "newline": "\nforged line: alpha and beta [s1] change the same files:"}


class ModuleShapeTest(unittest.TestCase):
    """feature_overlap.py runs every git question through loop_paths.run_in, never a raw process."""

    def test_the_module_has_no_subprocess_reference(self):
        """A grep of the module finds no subprocess import or call."""
        with open(os.path.join(SCRIPTS, "feature_overlap.py"), encoding="utf-8") as handle:
            self.assertNotIn("subprocess", handle.read())


class OverlapCase(RepoCase):
    """A production repo with an origin that holds loop/* branches, and a layout-2 project folder of splits."""

    def setUp(self):
        """Create the origin, push main, and an empty layout-2 project folder."""
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": home.name, **TEST_HOME})
        patch.start()
        self.addCleanup(patch.stop)
        bare = tempfile.TemporaryDirectory()
        self.addCleanup(bare.cleanup)
        self.origin = os.path.realpath(bare.name)
        self.git("init", "-q", "--bare", "-b", "main", repo=self.origin)
        allow_remote(self.origin)
        self.git("remote", "add", "origin", self.origin)
        self.git("push", "-q", "origin", "main")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = os.path.realpath(folder.name)
        write(self.folder, ".layout", "specs-layout: 2\n")
        self.paths = {"folder": self.folder, "layout": 2, "project": "demo"}

    def split(self, name, features=(), state="running", locked=(), shipped=False):
        """Write a split folder with a status.json listing `features` in `state` and a tests lock of `locked` paths."""
        folder = os.path.join(self.folder, name)
        write(folder, "split.md", "kind: project\n")
        status = {"items": {one: {"state": state} for one in features}}
        status.update({"shipped": {"at": "now"}} if shipped else {})
        write(folder, "status.json", json.dumps(status))
        if locked:
            write(folder, "tests-lock.json", json.dumps({"tasks": {"t": {"files": {one: SHA for one in locked}}},
                                                         "changes": []}))
        return folder

    def branch(self, feature, files, push=True, base="main"):
        """Create loop/feature from `base` with these files written (a name maps to its text), push it, go to main."""
        self.git("checkout", "-q", "-b", f"loop/{feature}", base)
        for name, text in files.items():
            write(self.repo, name, text)
        self.commit(f"work on {feature}")
        if push:
            self.git("push", "-q", "origin", f"loop/{feature}")
        self.git("checkout", "-q", "main")
        self.git("branch", "-q", "-D", f"loop/{feature}") if push else None

    def main(self, *args):
        """Run the module's command line in-process; return (exit code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(loop_paths, "locate", return_value=self.paths):
            code = feature_overlap.main(["--repo", self.repo, *args])
        return code, out.getvalue(), err.getvalue()


class BranchFilesTest(OverlapCase):
    """What a branch changed is read from its diff with the merge-base of the default branch."""

    def test_lists_only_what_the_branch_changed_since_the_merge_base(self):
        """A file main changed after the branch left is not the branch's change."""
        self.branch("alpha", {"src/a.py": "a\n", "README.md": "alpha\n"})
        write(self.repo, "later.txt", "main moved\n")
        self.commit("main moves on")
        self.git("push", "-q", "origin", "main")
        feature_overlap.fetch(self.repo)
        base = feature_overlap.default_base(self.repo)
        self.assertEqual(feature_overlap.branch_files(self.repo, base, "alpha"), {"src/a.py", "README.md"})

    def test_a_move_lists_both_ends(self):
        """A rename counts for the old and the new path, so a feature that edits the old one overlaps."""
        write(self.repo, "old.py", "x = 1\n" * 20)
        self.commit("add old")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "-b", "loop/mover", "main")
        self.git("mv", "old.py", "new.py")
        self.commit("move")
        self.git("push", "-q", "origin", "loop/mover")
        self.git("checkout", "-q", "main")
        feature_overlap.fetch(self.repo)
        files = feature_overlap.branch_files(self.repo, feature_overlap.default_base(self.repo), "mover")
        self.assertEqual(files, {"old.py", "new.py"})

    def test_a_feature_with_no_pushed_branch_is_none(self):
        """No branch yet is not an empty change set."""
        feature_overlap.fetch(self.repo)
        self.assertIsNone(feature_overlap.branch_files(self.repo, feature_overlap.default_base(self.repo), "ghost"))

    def test_default_base_without_origin_refs_is_unreadable(self):
        """A checkout with no origin default branch refuses; it never reports 'no overlap'."""
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        with self.assertRaises(feature_overlap.Unreadable):
            feature_overlap.default_base(self.repo)

    def test_fetch_failure_is_unreadable(self):
        """A remote that cannot be fetched stops the report."""
        self.git("remote", "set-url", "origin", os.path.join(self.origin, "gone"))
        with self.assertRaises(feature_overlap.Unreadable):
            feature_overlap.fetch(self.repo)


class NoProgramTest(OverlapCase):
    """Reading a branch diff never runs a program named in the repo's config or attributes."""

    def hostile(self):
        """Point diff.external, a textconv driver and a diff driver at a script that writes a marker; return it."""
        marker = os.path.join(self.repo, "..", "marker-" + os.path.basename(self.repo))
        marker = os.path.realpath(os.path.dirname(self.repo)) + os.sep + "marker-" + os.path.basename(self.repo)
        script = os.path.join(self.repo, ".git", "hook.py")
        with open(script, "w", encoding="utf-8") as handle:
            handle.write(f"#!{sys.executable}\nopen({marker!r}, 'a').write('ran')\n")
        os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR)
        self.git("config", "diff.external", script)
        self.git("config", "diff.evil.textconv", script)
        self.git("config", "diff.evil.command", script)
        write(self.repo, ".git/info/attributes", "*.py diff=evil\n")
        return marker

    def test_no_program_runs_reading_a_branch(self):
        """Marker test: the same repo config does run a program for a plain `git diff`, and not for branch_files."""
        self.branch("alpha", {"src/a.py": "a\n"})
        marker = self.hostile()
        feature_overlap.fetch(self.repo)
        base = feature_overlap.default_base(self.repo)
        self.assertEqual(feature_overlap.branch_files(self.repo, base, "alpha"), {"src/a.py"})
        self.assertFalse(os.path.exists(marker), "branch_files ran a program from the repo's config")
        self.git("diff", f"{base}...refs/remotes/origin/loop/alpha")
        self.assertTrue(os.path.exists(marker), "control: the hostile config must run for a plain git diff")
        os.remove(marker)
        feature_overlap.branch_files(self.repo, base, "alpha")
        self.assertFalse(os.path.exists(marker))


class CompareTest(unittest.TestCase):
    """compare() pairs features by common files and marks files another split's tests lock holds."""

    def test_pairs_and_locks(self):
        """Two features of different splits sharing two files, one in the other split's lock."""
        files = {"a": {"x.py", "y.py", "own.py"}, "b": {"x.py", "y.py"}, "c": {"z.py"}}
        splits = {"a": "one", "b": "two", "c": "two"}
        found = feature_overlap.compare(files, splits, {"one": {"own.py"}, "two": {"y.py"}})
        self.assertEqual(sorted(found), ["a", "b"])
        self.assertEqual(found["a"], [{"feature": "b", "split": "two", "same_split": False, "files": ["x.py", "y.py"],
                                       "locked": {"y.py": ["two"]}}])
        self.assertEqual(found["b"][0]["locked"], {})  # y.py is b's own split's lock, not another split's
        self.assertNotIn("c", found)

    def test_same_split(self):
        """Features of one split are reported as the same split."""
        found = feature_overlap.compare({"a": {"x"}, "b": {"x"}}, {"a": "s", "b": "s"}, {})
        self.assertTrue(found["a"][0]["same_split"])

    def test_summary_caps_files_and_names_locks(self):
        """The status line shows four files and a count, the split, and the lock."""
        one = {"feature": "b", "split": "two", "same_split": False, "files": [f"f{n}" for n in range(6)],
               "locked": {"f1": ["two"]}}
        self.assertEqual(feature_overlap.summary(one), "b [two]: `f0`, `f1`, `f2`, `f3` (+2 more); `f1` locked in two")


class ReportTest(OverlapCase):
    """compute, apply, update and the command over a real origin."""

    def two_splits(self):
        """Two splits with two running features each branch changing shared.py; a locked test in split two."""
        self.split("one", ["alpha"])
        self.split("two", ["beta", "gamma"], locked=["tests/test_shared.py"])
        self.branch("alpha", {"shared.py": "1\n", "tests/test_shared.py": "t\n"})
        self.branch("beta", {"shared.py": "2\n"})
        self.branch("gamma", {"only_gamma.py": "g\n"})

    def test_compute_reports_pairs_across_splits(self):
        """alpha and beta share shared.py; gamma has no overlap; the locked test is marked for alpha only."""
        self.two_splits()
        found = feature_overlap.compute(self.paths, self.repo)
        self.assertEqual(sorted(found), ["alpha", "beta", "gamma"])
        self.assertEqual([(one["feature"], one["files"]) for one in found["alpha"]], [("beta", ["shared.py"])])
        self.assertEqual(found["gamma"], [])
        self.branch("delta", {"tests/test_shared.py": "changed\n"})
        self.split("three", ["delta"])
        found = feature_overlap.compute(self.paths, self.repo)
        self.assertEqual(found["delta"][0]["feature"], "alpha")
        self.assertEqual(found["delta"][0]["locked"], {"tests/test_shared.py": ["two"]})

    def test_merged_dropped_and_shipped_are_not_running(self):
        """A merged feature and a shipped split's feature take no part."""
        self.split("one", ["alpha"])
        self.split("two", ["beta"], state="merged")
        self.split("three", ["gamma"], shipped=True)
        for name in ("alpha", "beta", "gamma"):
            self.branch(name, {"shared.py": name})
        found = feature_overlap.compute(self.paths, self.repo)
        self.assertEqual(found, {"alpha": []})

    def test_apply_writes_only_the_status_it_is_given(self):
        """apply sets overlaps on the entries of one status, clears a stale one, and says whether it changed."""
        self.two_splits()
        found = feature_overlap.compute(self.paths, self.repo)
        status = {"items": {"alpha": {"state": "running"}, "x": {"state": "running", "overlaps": ["old"]}}}
        self.assertTrue(feature_overlap.apply(status, found))
        self.assertEqual(status["items"]["alpha"]["overlaps"], ["beta [two]: `shared.py`"])
        self.assertEqual(status["items"]["x"]["overlaps"], ["old"])  # not covered by the report: untouched
        self.assertFalse(feature_overlap.apply(status, found))
        quiet = {"items": {"gamma": {"state": "running"}}}
        self.assertFalse(feature_overlap.apply(quiet, found))
        self.assertNotIn("overlaps", quiet["items"]["gamma"])  # no overlaps and no field: no noise
        gone = {"items": {"gamma": {"state": "running", "overlaps": ["stale"]}}}
        self.assertTrue(feature_overlap.apply(gone, found))
        self.assertEqual(gone["items"]["gamma"]["overlaps"], [])

    def test_update_covers_all_splits_and_fills_the_drivers_own(self):
        """The driver of split two reads every split's branches but fills only its own entries."""
        self.two_splits()
        ctx = {**self.paths, "production": self.repo, "split": "two"}
        status = {"items": {"beta": {"state": "running"}, "gamma": {"state": "running"}}}
        found = feature_overlap.update(ctx, status)
        self.assertEqual(sorted(found), ["beta", "gamma"])
        self.assertEqual(status["items"]["beta"]["overlaps"], ["alpha [one]: `shared.py`"])
        self.assertNotIn("overlaps", status["items"]["gamma"])

    def test_command_prints_the_report_and_json(self):
        """overlap prints each pair with every file, the lock mark, and exits 0; --feature narrows it."""
        self.two_splits()
        self.git("checkout", "-q", "-b", "loop/beta", "refs/remotes/origin/loop/beta")
        write(self.repo, "tests/test_shared.py", "beta\n")
        self.commit("beta touches the locked test")
        self.git("push", "-q", "origin", "loop/beta")
        self.git("checkout", "-q", "main")
        code, out, err = self.main()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("alpha and beta [two] change the same files (different splits", out)
        self.assertIn("  `tests/test_shared.py`  (locked in two)\n", out + "\n")
        self.assertIn("  `tests/test_shared.py`\n", out + "\n")
        self.assertNotIn("gamma and", out)
        code, out, _ = self.main("--feature", "beta", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(list(json.loads(out)), ["beta"])
        code, out, _ = self.main("--feature", "gamma")
        self.assertEqual((code, out.strip()), (0, "no two running features change the same files"))

    def test_command_refuses_when_it_cannot_read(self):
        """No origin default branch, an unknown feature, or a layout-1 folder is a refusal with exit 2."""
        self.two_splits()
        code, _, err = self.main("--feature", "ghost")
        self.assertEqual(code, 2)
        self.assertIn("not a running feature", err)
        self.git("update-ref", "-d", "refs/remotes/origin/main")
        code, _, err = self.main("--no-fetch")
        self.assertEqual(code, 2)
        self.assertIn("default branch", err)
        self.paths = {**self.paths, "layout": 1}
        self.assertEqual(self.main()[0], 2)

    def test_record_section_lists_overlaps_only_when_there_are_some(self):
        """The record section is absent with no overlaps, and escapes a pipe in a cell."""
        self.assertEqual(feature_overlap.record_lines({"items": {"a": {"overlaps": []}}}), [])
        lines = feature_overlap.record_lines({"items": {"a": {"overlaps": ["b [s]: x|y.py"]}}})
        self.assertEqual(lines[1], "## Overlaps")
        self.assertIn("| a | b [s]: x/y.py |", lines)
        escaped = feature_overlap.record_lines({"items": {"a": {"overlaps": ["b [s]: x\x1by.py"]}}})
        self.assertIn("| a | b [s]: x?y.py |", escaped)


class HardeningTest(OverlapCase):
    """Git in a work checkout does not run programs from repository config or hooks."""

    def program(self, name):
        """Write an executable marker program inside .git and return (marker, program)."""
        marker = os.path.join(self.repo, "marker-" + name.replace("/", "-"))
        script = os.path.join(self.repo, ".git", name)
        os.makedirs(os.path.dirname(script), exist_ok=True)
        with open(script, "w", encoding="utf-8") as handle:
            handle.write(f"#!{sys.executable}\nopen({marker!r}, 'a').write('ran')\n")
        os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR)
        return marker, script

    def test_fetch_runs_no_fsmonitor_or_reference_transaction_hook(self):
        """The review's high-severity markers: fsmonitor and reference-transaction stay silent in fetch."""
        self.branch("alpha", {"src/a.py": "a\n"})
        marker, script = self.program("hook-program.py")
        self.git("config", "core.fsmonitor", script)
        hook_marker, _hook_program = self.program("hooks/reference-transaction")
        feature_overlap.fetch(self.repo)
        self.assertFalse(os.path.exists(marker), "fetch ran core.fsmonitor")
        self.assertFalse(os.path.exists(hook_marker), "fetch ran reference-transaction")

    def test_checkout_hooks_and_include_config_run_no_program(self):
        """Checkout hooks and an include.path's fsmonitor are inert through the module's git."""
        self.git("checkout", "-q", "-b", "merge-source")
        write(self.repo, "merge.txt", "merged\n")
        self.commit("merge source")
        self.git("checkout", "-q", "main")
        marker, script = self.program("hook-program.py")
        checkout_marker, _ = self.program("hooks/post-checkout")
        merge_marker, _ = self.program("hooks/post-merge")
        included = os.path.join(self.repo, "included-config")
        with open(included, "w", encoding="utf-8") as handle:
            handle.write(f"[core]\n\tfsmonitor = {script}\n")
        self.git("config", "include.path", included)
        feature_overlap.git(self.repo, "checkout", "-q", "-b", "hook-check")
        feature_overlap.git(self.repo, "merge", "-q", "--no-edit", "merge-source")
        self.assertFalse(os.path.exists(marker))
        self.assertFalse(os.path.exists(checkout_marker))
        self.assertFalse(os.path.exists(merge_marker))

    def test_fixed_config_and_prompt_environment_are_passed(self):
        """Every module git call carries the fixed program-key config and non-interactive credential environment."""
        calls = []

        class Done:
            returncode, stdout = 0, ""

        def capture(argv, env=None, **options):
            calls.append((list(argv), dict(env or {})))
            return Done()

        with mock.patch.object(loop_paths, "RAW_RUN", side_effect=capture):
            feature_overlap.git(self.repo, "rev-parse", "HEAD")
        argv, env = [call for call in calls if "rev-parse" in call[0]][0]
        for key in ("credential.helper=", "core.askPass=", "remote.origin.uploadpack=",
                    "remote.origin.receivepack=", "core.sshCommand=", "core.fsmonitor=false", "core.pager=",
                    "fetch.recurseSubmodules=false", "submodule.recurse=false", "protocol.ext.allow=never",
                    "core.alternateRefsCommand="):
            self.assertIn(key, argv)
        self.assertEqual(env["GIT_CONFIG_NOSYSTEM"], "1")
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], os.devnull)
        self.assertEqual(env["GIT_ASKPASS"], "true")
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(env["GIT_NO_LAZY_FETCH"], "1")
        self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "")  # a read contacts no remote

    def https_401(self):
        """Start a localhost HTTPS server that answers 401; return (url, certificate authority file)."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        key, cert = os.path.join(folder.name, "key.pem"), os.path.join(folder.name, "cert.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key,
                        "-out", cert, "-subj", "/CN=localhost", "-days", "1"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="git"')
                self.end_headers()

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"https://localhost:{server.server_port}/repo.git", cert

    def assert_https_program_not_run(self, key, value):
        """A credential program in the checkout config is inert when the HTTPS remote challenges with 401."""
        url, cert = self.https_401()
        marker, script = self.program("https-program.py")
        self.git("config", key, value.format(script=script))
        self.git("config", "http.sslCAInfo", cert)
        self.git("remote", "set-url", "origin", url)
        with self.assertRaises(feature_overlap.Unreadable):
            feature_overlap.fetch(self.repo)
        self.assertFalse(os.path.exists(marker), f"fetch ran {key}")
        code, _, _ = self.main()
        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(marker), f"the CLI ran {key}")

    def test_fetch_runs_no_credential_helper_on_https_401(self):
        """credential.helper=!program cannot provide credentials during the module's fetch."""
        self.assert_https_program_not_run("credential.helper", "!{script}")

    def test_fetch_runs_no_core_askpass_on_https_401(self):
        """core.askPass cannot answer the HTTPS 401 prompt during the module's fetch."""
        self.assert_https_program_not_run("core.askPass", "{script}")

    def test_fetch_runs_no_uploadpack_or_receivepack_program(self):
        """remote.origin uploadpack/receivepack programs are inert when fetching an allowed local path."""
        upload_marker, upload = self.program("upload-pack.py")
        receive_marker, receive = self.program("receive-pack.py")
        self.git("config", "remote.origin.uploadpack", upload)
        self.git("config", "remote.origin.receivepack", receive)
        try:
            feature_overlap.fetch(self.repo)
        except feature_overlap.Unreadable:
            pass
        self.main()
        self.assertFalse(os.path.exists(upload_marker), "fetch ran remote.origin.uploadpack")
        self.assertFalse(os.path.exists(receive_marker), "fetch ran remote.origin.receivepack")

    def test_option_shaped_origin_url_is_refused_without_running_uploadpack(self):
        """A remote.origin.url beginning with '-' is named in the refusal and never reaches fetch as an option."""
        marker = os.path.join(self.repo, "optrel")
        evil = "--upload-pack=sh -c 'echo hit >> optrel' #"
        self.git("config", "remote.origin.url", evil)
        self.git("config", "remote.origin.pushurl", self.origin)
        with self.assertRaises(feature_overlap.Unreadable) as raised:
            feature_overlap.fetch(self.repo)
        self.assertFalse(os.path.exists(marker), "fetch ran the option-shaped upload-pack")
        self.assertIn("starts with '-'", str(raised.exception))
        self.assertIn(evil, str(raised.exception))
        code, _, err = self.main()
        self.assertEqual(code, 2)
        self.assertIn("starts with '-'", err)
        self.assertFalse(os.path.exists(marker), "the CLI ran the option-shaped upload-pack")

    def test_fetch_does_not_recurse_into_submodules(self):
        """A submodule's upload-pack program is inert when the superproject checkout enables recursive fetch."""
        source = tempfile.TemporaryDirectory()
        self.addCleanup(source.cleanup)
        subsource = os.path.realpath(source.name)
        self.git("init", "-q", "-b", "main", repo=subsource)
        write(subsource, "sub.txt", "sub\n")
        self.git("add", "sub.txt", repo=subsource)
        self.git("commit", "-q", "-m", "submodule content", repo=subsource)
        bare = tempfile.TemporaryDirectory()
        self.addCleanup(bare.cleanup)
        suborigin = os.path.realpath(bare.name)
        self.git("init", "-q", "--bare", "-b", "main", repo=suborigin)
        self.git("push", "-q", suborigin, "main", repo=subsource)
        allow_remote(suborigin)
        self.git("-c", "protocol.file.allow=always", "submodule", "add", suborigin, "sub")
        self.commit("add a submodule")
        self.git("push", "-q", "origin", "main")
        marker, script = self.program("submodule-upload-pack.py")
        self.git("config", "remote.origin.uploadpack", script, repo=os.path.join(self.repo, "sub"))
        self.git("config", "fetch.recurseSubmodules", "true")
        problem = None
        try:
            feature_overlap.fetch(self.repo)
        except feature_overlap.Unreadable as error:
            problem = error
        self.assertFalse(os.path.exists(marker), "fetch recursed into the submodule upload-pack")
        self.assertIsNone(problem)
        code, _, _ = self.main()
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(marker), "the CLI recursed into the submodule upload-pack")

    def test_ssh_pager_alias_and_include_config_run_no_program(self):
        """Program-shaped settings do not run through fetch or branch_files."""
        self.branch("alpha", {"src/a.py": "a\n"})
        marker, script = self.program("program.py")
        self.git("config", "core.sshCommand", script)
        self.git("config", "core.pager", script)
        self.git("config", "alias.diff", f"!{script}")
        self.git("config", "alias.fetch", f"!{script}")
        self.git("remote", "set-url", "origin", "ssh://git@localhost/repo")
        with self.assertRaises(feature_overlap.Unreadable):
            feature_overlap.fetch(self.repo)
        self.assertFalse(os.path.exists(marker), "fetch ran sshCommand or an alias")
        self.git("remote", "set-url", "origin", self.origin)
        feature_overlap.fetch(self.repo)
        feature_overlap.branch_files(self.repo, feature_overlap.default_base(self.repo), "alpha")
        self.assertFalse(os.path.exists(marker), "branch_files ran pager or an alias")


class SafetyShapeTest(OverlapCase):
    """Unsafe file names, option-shaped refs, bad status shapes, cut-offs and lock problems are reported safely."""

    def test_file_names_are_escaped_capped_and_inline_code(self):
        """Control and format characters become ?, long names cap, and report structure cannot come from a name."""
        self.assertEqual(feature_overlap.safe_name("a\nb.py"), "`a?b.py`")
        self.assertEqual(feature_overlap.safe_name("a\u202eb.py"), "`a?b.py`")
        self.assertEqual(feature_overlap.safe_name("a\x1bb.py"), "`a?b.py`")
        self.assertEqual(feature_overlap.safe_name("<!-- x"), "`<!-- x`")
        self.assertEqual(feature_overlap.safe_name("Guard scan: x"), "`Guard scan: x`")
        long = feature_overlap.safe_name("x" * 250)
        self.assertIn("...", long)
        self.assertLessEqual(len(long.strip("`")), 200)

    def test_overlap_output_and_status_use_safe_file_names(self):
        """A newline and U+202E in a shared file name never reach the report, status field or JSON."""
        evil = "evil\n\u202e.py"
        self.split("one", ["alpha"])
        self.split("two", ["beta"])
        self.branch("alpha", {evil: "a\n"})
        self.branch("beta", {evil: "b\n"})
        found = feature_overlap.compute(self.paths, self.repo)
        status = {"items": {"alpha": {"state": "running"}}}
        feature_overlap.apply(status, found)
        written = status["items"]["alpha"]["overlaps"][0]
        self.assertIn("`evil??.py`", written)
        self.assertNotIn(evil, written)
        code, out, _ = self.main("--json")
        self.assertEqual(code, 0)
        self.assertIn("`evil??.py`", out)
        self.assertNotIn(evil, out)

    def test_option_shaped_base_is_refused_without_writing_output_file(self):
        """--base '--output=path' is a ref error and never reaches diff as an output option."""
        self.split("one", ["alpha"])
        self.branch("alpha", {"x.py": "x\n"})
        target = os.path.join(self.repo, "attacker-output")
        code, _, err = self.main("--base=--output=" + target)
        self.assertEqual(code, 2)
        self.assertIn("starts with '-'", err)
        self.assertFalse(os.path.exists(target))

    def test_timeout_is_unreadable_not_a_traceback(self):
        """A git timeout becomes the module's controlled unreadable result."""
        def timed_out(*args, **kwargs):
            raise subprocess.TimeoutExpired(["git"], 1)
        with mock.patch.object(loop_paths, "RAW_RUN", side_effect=timed_out):
            with self.assertRaisesRegex(feature_overlap.Unreadable, "timed out"):
                feature_overlap.default_base(self.repo)

    def test_non_dict_status_items_are_unreadable_not_a_traceback(self):
        """A status.json whose items is not an object is reported as unreadable."""
        folder = self.split("one", ["alpha"])
        write(folder, "status.json", json.dumps({"items": [1]}))
        with self.assertRaisesRegex(feature_overlap.Unreadable, "unreadable"):
            feature_overlap.compute(self.paths, self.repo)

    def test_file_cap_marks_the_result_partial(self):
        """More files than the cap are cut off, reported partial, and never reported as no overlap."""
        files = {f"f{n}.py": "x\n" for n in range(5)}
        self.split("one", ["alpha"])
        self.branch("alpha", files)
        with mock.patch.object(feature_overlap, "MAX_FILES", 3):
            found = feature_overlap.compute(self.paths, self.repo)
        self.assertIn(feature_overlap.PARTIAL_KEY, found)
        self.assertIn("cut off at 3 files", found[feature_overlap.PARTIAL_KEY][0])
        self.assertIn("partial", "\n".join(feature_overlap.report_lines(found)))
        self.assertNotEqual(feature_overlap.report_lines(found), ["no two running features change the same files"])

    def test_unreadable_lock_is_in_the_result(self):
        """A malformed tests-lock.json is reported with its split rather than silently ignored."""
        folder = self.split("one", ["alpha"])
        write(folder, "tests-lock.json", "not json\n")
        self.branch("alpha", {"x.py": "x\n"})
        found = feature_overlap.compute(self.paths, self.repo)
        self.assertEqual(found[feature_overlap.LOCKS_KEY], ["lock file unreadable: one"])
        self.assertIn("lock file unreadable: one", "\n".join(feature_overlap.report_lines(found)))

    def test_partial_result_keeps_earlier_overlaps_and_says_cut_off(self):
        """A cut-off report never erases the earlier overlap field; it appends an explicit cut-off note."""
        status = {"items": {"alpha": {"state": "running", "overlaps": ["earlier"]}}}
        found = {"alpha": [], feature_overlap.PARTIAL_KEY: ["alpha: cut off"]}
        self.assertTrue(feature_overlap.apply(status, found))
        self.assertEqual(status["items"]["alpha"]["overlaps"],
                         ["earlier", "cut off: the overlap check is partial; earlier overlaps kept"])

    def test_u2028_and_u2029_are_escaped_and_do_not_split_record_lines(self):
        """Unicode line separators become ?, so splitlines cannot manufacture a Guard scan or HTML line."""
        self.assertEqual(feature_overlap.safe_name("x\u2028Guard scan: y"), "`x?Guard scan: y`")
        self.assertEqual(feature_overlap.safe_name("x\u2029<!-- y"), "`x?<!-- y`")
        overlap = "b [s]: " + feature_overlap.safe_name("x\u2028Guard scan: y<!-- z")
        lines = feature_overlap.record_lines({"items": {"a": {"overlaps": [overlap]}}})
        self.assertNotIn("Guard scan: y", "\n".join(lines).splitlines()[1:])
        self.assertTrue(any("x?Guard scan: y<!-- z" in line for line in lines))
        self.assertEqual(project_verify.hidden_text.hiding("\n".join(lines)), [])
        html_overlap = "b [s]: " + feature_overlap.safe_name("x\u2029<!-- y")
        html_lines = feature_overlap.record_lines({"items": {"a": {"overlaps": [html_overlap]}}})
        self.assertEqual(project_guard.record_problems("\n".join(html_lines), {"items": {}}), [])

    def test_deeply_nested_status_is_cannot_read_not_recursionerror(self):
        """A recursively nested status.json is reported through the normal cannot-read path."""
        folder = self.split("one", ["alpha"])
        depth = 10000
        nested = '{"x": ' * depth + "0" + "}" * depth
        write(folder, "status.json", '{"items": {"alpha": {"state": "running", "nested": ' + nested + "}}}")
        with self.assertRaisesRegex(loop_paths.NotSet, "cannot read"):
            feature_overlap.compute(self.paths, self.repo)

    def test_lock_path_directory_is_cannot_report_not_systemexit(self):
        """A tests-lock.json directory becomes the CLI's controlled cannot-report failure."""
        folder = self.split("one", ["alpha"])
        os.mkdir(os.path.join(folder, "tests-lock.json"))
        code, _, err = self.main()
        self.assertEqual(code, 2)
        self.assertIn("cannot report:", err)
        self.assertIn("cannot read lock file of one", err)

    def test_update_mutates_but_does_not_write_status_json(self):
        """The module has no status.json write to make atomic: update only mutates the caller's dict."""
        self.split("one", ["alpha"])
        self.branch("alpha", {"x.py": "x\n"})
        folder = os.path.join(self.folder, "one")
        path = os.path.join(folder, "status.json")
        before = open(path, encoding="utf-8").read()
        ctx = {**self.paths, "production": self.repo, "split": "one"}
        feature_overlap.update(ctx, {"items": {"alpha": {"state": "running"}}})
        self.assertEqual(open(path, encoding="utf-8").read(), before)


class OracleCase(OverlapCase):
    """A random history built from known own commits, so the right answer is known without asking git."""

    def runTest(self):
        """Unused: the case is driven by run_trial."""

    def line_edit(self, name, line, text):
        """Replace one line of a 40-line file."""
        path = os.path.join(self.repo, name)
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines(True)
        lines[line] = text + "\n"
        write(self.repo, name, "".join(lines))

    def run_trial(self, rnd, trial):
        """Build one random history of three features; return how many pairs the report got wrong."""
        names = [f"f{n}.txt" for n in range(6)]
        for name in names:
            write(self.repo, name, "".join(f"line {n}\n" for n in range(40)))
        self.commit("files")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "-b", "project/s1", "main")
        for name in rnd.sample(names, 3):
            self.line_edit(name, 5, "delivered")
        self.commit("deliver")
        self.git("push", "-q", "origin", "project/s1")
        self.git("checkout", "-q", "main")
        features = [f"feat{trial}-{k}" for k in range(3)]
        own = {}
        for k, feature in enumerate(features):
            self.git("checkout", "-q", "-B", f"loop/{feature}", rnd.choice(["origin/project/s1", "main"]))
            own[feature] = set(rnd.sample(names, rnd.randint(1, 3)))
            for name in own[feature]:
                self.line_edit(name, 10 + 3 * k, feature)
            self.commit(feature)
            self.git("push", "-q", "origin", f"loop/{feature}")
        self.git("checkout", "-q", "main")
        moved = rnd.sample(names, 3)
        for name in moved:
            self.line_edit(name, 0, "main moves")
        self.commit("main moves")
        self.git("push", "-q", "origin", "main")
        for feature in features:
            if rnd.random() < 0.7:
                self.git("checkout", "-q", "-B", f"loop/{feature}", f"origin/loop/{feature}")
                self.git("merge", "-q", "--no-edit", "origin/main")
                if rnd.random() < 0.4:
                    self.git("checkout", "origin/project/s1", "--", moved[0])
                    self.git("commit", "-q", "-m", "restore", "--allow-empty")
                    own[feature].add(moved[0])
                self.git("push", "-q", "origin", f"loop/{feature}")
        self.git("checkout", "-q", "main")
        self.split("s1", features)
        found = feature_overlap.compute(self.paths, self.repo)
        wrong = 0
        for one in features:
            for other in features:
                if one == other:
                    continue
                got = sorted(path for row in found.get(one, []) if row["feature"] == other for path in row["files"])
                if got != sorted(own[one] & own[other]):
                    wrong += 1
        return wrong


class ForkPointTest(OverlapCase):
    """A feature's changes are measured from its own fork point, with the branch it was cut from, on fresh refs."""

    def project_branch(self, split, files):
        """Push project/<split> from main holding one delivered commit that wrote these files."""
        self.git("checkout", "-q", "-b", f"project/{split}", "main")
        for name, text in files.items():
            write(self.repo, name, text)
        self.commit("deliver an earlier feature")
        self.git("push", "-q", "origin", f"project/{split}")
        self.git("checkout", "-q", "main")

    def test_features_cut_from_a_project_branch_after_a_delivery_do_not_overlap_on_the_delivered_files(self):
        """Two features cut from project/s1 that touch disjoint files share nothing: the delivery is not theirs."""
        self.project_branch("s1", {"core/delivered.py": "d\n", "README.md": "delivered\n"})
        self.split("s1", ["alpha", "beta"])
        self.branch("alpha", {"a/only_a.py": "a\n"}, base="project/s1")
        self.branch("beta", {"b/only_b.py": "b\n"}, base="project/s1")
        found = feature_overlap.compute(self.paths, self.repo)
        self.assertEqual(found, {"alpha": [], "beta": []})
        self.assertEqual(self.main()[1].strip(), "no two running features change the same files")

    def test_features_from_a_project_branch_still_overlap_on_a_file_both_changed(self):
        """Control: the same layout reports a file both features changed, and only that file."""
        self.project_branch("s1", {"core/delivered.py": "d\n"})
        self.split("s1", ["alpha", "beta"])
        self.branch("alpha", {"shared.py": "1\n", "a.py": "a\n"}, base="project/s1")
        self.branch("beta", {"shared.py": "2\n", "b.py": "b\n"}, base="project/s1")
        found = feature_overlap.compute(self.paths, self.repo)
        self.assertEqual([(one["feature"], one["files"]) for one in found["alpha"]], [("beta", ["shared.py"])])

    def test_a_stale_local_default_branch_does_not_make_caught_up_features_overlap(self):
        """Both features merged a newer main while the local origin/main is stale: the files main changed are not theirs."""
        self.split("one", ["alpha"])
        self.split("two", ["beta"])
        self.branch("alpha", {"a/only_a.py": "a\n"})
        self.branch("beta", {"b/only_b.py": "b\n"})
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        clone = os.path.join(os.path.realpath(other.name), "c")
        self.git("clone", "-q", self.origin, clone, repo=other.name)
        write(clone, "core/shared.py", "main moved\n")
        write(clone, "core/new_on_main.py", "n\n")
        self.git("add", "-A", repo=clone)
        self.git("commit", "-q", "-m", "main moves", repo=clone)
        self.git("push", "-q", "origin", "main", repo=clone)
        for name in ("alpha", "beta"):
            self.git("checkout", "-q", "-b", f"loop/{name}", f"origin/loop/{name}", repo=clone)
            self.git("merge", "-q", "--no-edit", "origin/main", repo=clone)
            self.git("push", "-q", "origin", f"loop/{name}", repo=clone)
        before = self.git("rev-parse", "refs/remotes/origin/main")
        found = feature_overlap.compute(self.paths, self.repo)
        self.assertEqual(found, {"alpha": [], "beta": []})
        self.assertNotEqual(self.git("rev-parse", "refs/remotes/origin/main"), before, "the default branch is fetched")

    def test_a_feature_cut_from_main_is_measured_from_main_when_a_project_branch_exists(self):
        """With a project branch present, a feature cut from main is still read from its own fork point."""
        self.project_branch("s1", {"core/delivered.py": "d\n"})
        self.split("s1", ["alpha", "beta"])
        self.branch("alpha", {"x.py": "a\n"})
        self.branch("beta", {"x.py": "b\n"})
        found = feature_overlap.compute(self.paths, self.repo)
        self.assertEqual([(one["feature"], one["files"]) for one in found["alpha"]], [("beta", ["x.py"])])

    def test_features_cut_from_a_project_branch_that_then_caught_up_with_main_show_neither_side(self):
        """D (delivered on project/s1) and M (main moved) are in neither feature's diff, though both merged main."""
        self.project_branch("s1", {"core/delivered.py": "d\n"})
        self.split("s1", ["alpha", "beta"])
        self.branch("alpha", {"a/only_a.py": "a\n"}, base="project/s1")
        self.branch("beta", {"b/only_b.py": "b\n"}, base="project/s1")
        write(self.repo, "core/new_on_main.py", "m\n")
        self.commit("main moves")
        self.git("push", "-q", "origin", "main")
        for name in ("alpha", "beta"):
            self.git("checkout", "-q", "-B", f"loop/{name}", f"origin/loop/{name}")
            self.git("merge", "-q", "--no-edit", "main")
            self.git("push", "-q", "origin", f"loop/{name}")
        self.git("checkout", "-q", "main")
        self.assertEqual(feature_overlap.compute(self.paths, self.repo), {"alpha": [], "beta": []})
        self.assertEqual(feature_overlap.branch_files(self.repo, feature_overlap.fork_bases(
            self.repo, "alpha", "s1", "refs/remotes/origin/main"), "alpha"), {"a/only_a.py"})

    def edit(self, name, line, text):
        """Replace one line of a work-tree file (a 30-line file), so edits on other lines merge cleanly."""
        path = os.path.join(self.repo, name)
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines(True)
        lines[line] = text + "\n"
        write(self.repo, name, "".join(lines))

    def long_file(self, *names):
        """Commit 30-line files with these names to main and push."""
        for name in names:
            write(self.repo, name, "".join(f"line {n}\n" for n in range(30)))
        self.commit("add files")
        self.git("push", "-q", "origin", "main")

    def test_a_file_both_main_and_the_project_branch_changed_is_in_neither_feature(self):
        """P and main both edit CHANGELOG.md: features cut from P that merged main do not overlap on it."""
        self.long_file("CHANGELOG.md", "a/a.py", "b/b.py")
        self.git("checkout", "-q", "-b", "project/s1", "main")
        self.edit("CHANGELOG.md", 1, "delivered")
        self.commit("deliver")
        self.git("push", "-q", "origin", "project/s1")
        for name, path in (("alpha", "a/a.py"), ("beta", "b/b.py")):
            self.git("checkout", "-q", "-B", f"loop/{name}", "origin/project/s1")
            self.edit(path, 2, name)
            self.commit(name)
            self.git("push", "-q", "origin", f"loop/{name}")
        self.git("checkout", "-q", "main")
        self.edit("CHANGELOG.md", 10, "main moves")
        self.commit("main moves")
        self.git("push", "-q", "origin", "main")
        for name in ("alpha", "beta"):
            self.git("checkout", "-q", "-B", f"loop/{name}", f"origin/loop/{name}")
            self.git("merge", "-q", "--no-edit", "origin/main")
            self.git("push", "-q", "origin", f"loop/{name}")
        self.git("checkout", "-q", "main")
        self.split("s1", ["alpha", "beta"])
        self.assertEqual(feature_overlap.compute(self.paths, self.repo), {"alpha": [], "beta": []})

    def test_a_feature_that_reverts_mains_change_still_overlaps_a_feature_editing_that_file(self):
        """A feature that merged main and then restored x to the project's version changed x, so it overlaps."""
        self.long_file("d/x.py", "d/y.py")
        self.git("checkout", "-q", "-b", "project/s1", "main")
        self.git("push", "-q", "origin", "project/s1")
        self.git("checkout", "-q", "main")
        for name, change in (("alpha", ("d/y.py", 2)), ("beta", None)):
            self.git("checkout", "-q", "-B", f"loop/{name}", "origin/project/s1")
            if change:
                self.edit(change[0], change[1], name)
            else:
                write(self.repo, "beta-note.txt", "b\n")
            self.commit(name)
            self.git("push", "-q", "origin", f"loop/{name}")
        self.git("checkout", "-q", "main")
        self.edit("d/x.py", 0, "main change")
        self.commit("main moves x")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "-B", "loop/beta", "origin/loop/beta")
        self.git("merge", "-q", "--no-edit", "origin/main")
        self.git("checkout", "origin/project/s1", "--", "d/x.py")
        self.git("commit", "-q", "-m", "revert main's x")
        self.git("push", "-q", "origin", "loop/beta")
        self.git("checkout", "-q", "-B", "loop/alpha", "origin/loop/alpha")
        self.edit("d/x.py", 2, "alpha")
        self.commit("alpha edits x")
        self.git("push", "-q", "origin", "loop/alpha")
        self.git("checkout", "-q", "main")
        self.split("s1", ["alpha", "beta"])
        found = feature_overlap.compute(self.paths, self.repo)
        self.assertEqual([(one["feature"], one["files"]) for one in found["alpha"]], [("beta", ["d/x.py"])])

    def test_random_histories_agree_with_each_features_own_commits(self):
        """Over random histories (main, a project branch, features that catch up or revert) the result is exact."""
        rnd = random.Random(20261208)
        wrong = 0
        for trial in range(5):
            case = OracleCase()
            case.setUp()
            try:
                wrong += case.run_trial(rnd, trial)
            finally:
                case.doCleanups()
        self.assertEqual(wrong, 0)


class PlantedProgramTest(OverlapCase):
    """Config that makes git run a program during a fetch or a diff stays silent (alternate refs, a promisor remote)."""

    def program(self, name):
        """Write an executable marker program inside .git and return (marker, program)."""
        marker = os.path.join(self.repo, "marker-" + name.replace("/", "-"))
        script = os.path.join(self.repo, ".git", name)
        os.makedirs(os.path.dirname(script), exist_ok=True)
        with open(script, "w", encoding="utf-8") as handle:
            handle.write(f"#!{sys.executable}\nopen({marker!r}, 'a').write('ran')\nraise SystemExit(1)\n")
        os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR)
        return marker, script

    def test_alternate_refs_command_is_not_run_by_fetch(self):
        """core.alternateRefsCommand with an alternates file runs under a plain fetch and never under the module's."""
        self.branch("alpha", {"src/a.py": "a\n"})
        marker, script = self.program("alternate-refs.py")
        self.git("config", "core.alternateRefsCommand", script)
        write(self.repo, ".git/objects/info/alternates", os.path.join(self.origin, "objects") + "\n")
        self.git("fetch", "-q", "origin", "+refs/heads/loop/*:refs/remotes/origin/control/*")
        self.assertTrue(os.path.exists(marker), "control: the planted command must run for a plain fetch")
        os.remove(marker)
        feature_overlap.fetch(self.repo)
        self.assertFalse(os.path.exists(marker), "fetch ran core.alternateRefsCommand")
        self.split("one", ["alpha"])
        feature_overlap.compute(self.paths, self.repo)
        self.main()
        self.assertFalse(os.path.exists(marker), "the report ran core.alternateRefsCommand")

    def promisor(self, url):
        """Make origin's loop/alpha tree missing locally and name a promisor remote whose uploadpack is the marker."""
        feature_overlap.fetch(self.repo)
        marker, script = self.program("promisor-upload-pack.py")
        self.git("config", "core.repositoryformatversion", "1")
        self.git("config", "remote.evil.url", url)
        self.git("config", "remote.evil.promisor", "true")
        self.git("config", "remote.evil.uploadpack", script)
        self.git("config", "extensions.partialClone", "evil")
        tree = self.git("rev-parse", "refs/remotes/origin/loop/alpha^{tree}")
        os.remove(os.path.join(self.repo, ".git", "objects", tree[:2], tree[2:]))
        return marker

    def test_a_promisor_remote_uploadpack_is_not_run_by_the_diff(self):
        """A promisor remote at the trusted origin runs its uploadpack under a plain diff, never under the module."""
        self.branch("alpha", {"src/a.py": "a\n"})
        marker = self.promisor(self.origin)
        subprocess.run(["git", "-C", self.repo, "diff", "--name-only",
                        "refs/remotes/origin/main...refs/remotes/origin/loop/alpha"], capture_output=True, check=False)
        self.assertTrue(os.path.exists(marker), "control: the promisor program must run for a plain diff")
        os.remove(marker)
        base = feature_overlap.default_base(self.repo)
        try:
            feature_overlap.branch_files(self.repo, base, "alpha")
        except feature_overlap.Unreadable:
            pass
        self.assertFalse(os.path.exists(marker), "branch_files ran the promisor remote's uploadpack")
        self.split("one", ["alpha"])
        self.main("--no-fetch")
        self.assertFalse(os.path.exists(marker), "the report ran the promisor remote's uploadpack")


class UnreadableFeatureTest(OverlapCase):
    """A running feature the report cannot read is named as unreadable, never dropped."""

    def test_a_feature_without_a_pushed_branch_is_reported_unreadable(self):
        """No loop/<feature> on origin: named in the result, the report text, the status field and the record."""
        self.split("one", ["alpha", "delta"])
        self.branch("alpha", {"x.py": "x\n"})
        found = feature_overlap.compute(self.paths, self.repo)
        self.assertEqual(found[feature_overlap.UNREADABLE_KEY]["delta"]["split"], "one")
        text = "\n".join(feature_overlap.report_lines(found))
        self.assertIn("delta [one]: unreadable: no pushed branch loop/delta on origin", text)
        self.assertNotEqual(feature_overlap.report_lines(found), ["no two running features change the same files"])
        status = {"items": {"alpha": {"state": "running"}, "delta": {"state": "running"}}}
        self.assertTrue(feature_overlap.apply(status, found))
        self.assertEqual(status["items"]["delta"]["overlaps"], ["unreadable: no pushed branch loop/delta on origin"])
        self.assertFalse(feature_overlap.apply(status, found))
        self.assertIn("unreadable: no pushed branch", "\n".join(feature_overlap.record_lines(status)))
        code, out, _ = self.main()
        self.assertEqual(code, 0)
        self.assertIn("delta [one]: unreadable", out)

    def test_a_name_outside_the_feature_name_rule_is_reported_unreadable(self):
        """A legacy two-letter name is not read and not dropped."""
        self.split("one", ["alpha", "ab"])
        self.branch("alpha", {"x.py": "x\n"})
        found = feature_overlap.compute(self.paths, self.repo)
        self.assertIn("not a feature name", found[feature_overlap.UNREADABLE_KEY]["ab"]["reason"])
        self.assertIn("ab [one]: unreadable", "\n".join(feature_overlap.report_lines(found)))

    def test_names_with_control_characters_cannot_forge_report_lines(self):
        """A status.json key with ESC, BEL and a newline is escaped in the text report and the record."""
        evil = "evil\x1b[2J\x07\nalpha and beta [s1] change the same files:\n  `forged`"
        folder = self.split("s1", ["alpha"])
        write(folder, "status.json", json.dumps({"items": {"alpha": {"state": "running"}, evil: {"state": "running"}}}))
        self.branch("alpha", {"x.py": "x\n"})
        found = feature_overlap.compute(self.paths, self.repo)
        text = "\n".join(feature_overlap.report_lines(found))
        self.assertNotIn("\x1b", text)
        self.assertNotIn("\x07", text)
        self.assertFalse([line for line in text.splitlines() if line.startswith("alpha and beta")])
        record = "\n".join(feature_overlap.record_lines({"items": {evil: {"overlaps": ["unreadable: x"]}}}))
        self.assertNotIn("\x1b", record)
        self.assertEqual(len(record.splitlines()), 8)
        code, out, _ = self.main()
        self.assertNotIn("\x1b", out)
    def test_a_hostile_split_name_is_escaped_in_the_status_line_and_the_report(self):
        """A split folder named with ESC, BEL, RLO, NEL and a newline never reaches status.json or the report raw."""
        bad = "s\x1b[2J\x07‮evil⁦​\x85\x9b"
        forged = "t\nforged line: alpha and beta [s1] change the same files:"
        self.branch("alpha", {"x.py": "a\n"})
        self.branch("beta", {"x.py": "b\n"})
        self.split(bad, ["alpha"], locked=["x.py"])
        self.split(forged, ["beta"])
        found = feature_overlap.compute(self.paths, self.repo)
        status = {"items": {"alpha": {"state": "running"}, "beta": {"state": "running"}}}
        feature_overlap.apply(status, found)
        text = "\n".join(feature_overlap.report_lines(found)) + "\n".join(
            ", ".join(item["overlaps"]) for item in status["items"].values())
        for char in ("\x1b", "\x07", "‮", "⁦", "​", "\x85", "\x9b"):
            self.assertNotIn(char, text)
        self.assertEqual([line for line in text.splitlines() if line.startswith("forged line")], [])
        self.assertEqual(len([line for line in text.splitlines() if line.startswith("alpha and beta")]), 1)
        self.assertNotIn("\n", status["items"]["alpha"]["overlaps"][0])
        self.assertNotIn("\n", status["items"]["beta"]["overlaps"][0])

    def assert_plain(self, text, form):
        """The text holds no control or format character of the form and no line the split name forged."""
        for char in [one for one in HOSTILE_FORMS[form] if unicodedata.category(one) in ("Cc", "Cf")]:
            self.assertNotIn(char, text.replace("\n", ""))
        self.assertEqual([line for line in text.splitlines() if line.startswith("forged line")], [])

    def test_a_hostile_split_name_is_escaped_in_the_lock_file_unreadable_line(self):
        """A split whose tests-lock.json is unreadable is named in the result and the report with its name escaped."""
        self.branch("alpha", {"x.py": "x\n"})
        for form, hostile in HOSTILE_FORMS.items():
            with self.subTest(form=form):
                folder = self.split("s" + hostile + "x", ["alpha"])
                write(folder, "tests-lock.json", "not json\n")
                found = feature_overlap.compute(self.paths, self.repo)
                lines = found[feature_overlap.LOCKS_KEY]
                self.assertEqual(len(lines), 1)
                self.assertTrue(lines[0].startswith("lock file unreadable: s?"), lines[0])
                self.assert_plain("\n".join(lines) + "\n" + "\n".join(feature_overlap.report_lines(found)), form)
                shutil.rmtree(folder)

    def test_a_hostile_split_name_is_escaped_in_the_status_items_refusal(self):
        """A split whose status.json items is not an object is refused with its name escaped, on every command."""
        for form, hostile in HOSTILE_FORMS.items():
            with self.subTest(form=form):
                folder = self.split("s" + hostile + "x", ["alpha"])
                write(folder, "status.json", json.dumps({"items": [1]}))
                with self.assertRaises(feature_overlap.Unreadable) as raised:
                    feature_overlap.compute(self.paths, self.repo)
                self.assertTrue(str(raised.exception).startswith("status items of s?"), str(raised.exception))
                self.assert_plain(str(raised.exception), form)
                code, out, err = self.main()
                self.assertNotEqual(code, 0)
                self.assert_plain(out + err, form)
                shutil.rmtree(folder)

    def test_a_cut_pairing_is_not_reported_as_no_overlap(self):
        """After a partial note the report never ends by saying no two features overlap."""
        found = {"alpha": [], feature_overlap.PARTIAL_KEY: ["overlap check cut off at the report time"]}
        lines = feature_overlap.report_lines(found)
        self.assertNotIn("no two readable running features change the same files", lines)
        self.assertIn("the pairing was cut, so other overlaps may exist", lines)


class SshOriginTest(OverlapCase):
    """An ssh origin is fetched with the person's own ssh, never a program from the repo's config."""

    def test_fetch_reaches_ssh_and_not_the_repos_ssh_command(self):
        """A fake ssh on PATH is run by the module's fetch; core.sshCommand in the repo config is not."""
        bin_dir = tempfile.TemporaryDirectory()
        self.addCleanup(bin_dir.cleanup)
        log = os.path.join(bin_dir.name, "ssh.log")
        fake = os.path.join(bin_dir.name, "ssh")
        with open(fake, "w", encoding="utf-8") as handle:
            handle.write(f"#!/bin/sh\necho \"$@\" >> '{log}'\nexit 255\n")
        os.chmod(fake, 0o755)
        marker = os.path.join(self.repo, "ssh-command-marker")
        planted = os.path.join(bin_dir.name, "planted")
        with open(planted, "w", encoding="utf-8") as handle:
            handle.write(f"#!/bin/sh\necho ran >> '{marker}'\nexit 255\n")
        os.chmod(planted, 0o755)
        self.git("config", "core.sshCommand", planted)
        self.git("remote", "set-url", "origin", "ssh://git@example.invalid/x.git")
        with mock.patch.dict(os.environ, {"PATH": bin_dir.name + os.pathsep + os.environ["PATH"]}):
            with self.assertRaises(feature_overlap.Unreadable):
                feature_overlap.fetch(self.repo)
        self.assertTrue(os.path.exists(log), "the fetch never reached ssh")
        self.assertFalse(os.path.exists(marker), "the fetch ran core.sshCommand")


class ScaleTest(unittest.TestCase):
    """compare() grows with the paths and the pairs it reports, and the whole report has a deadline."""

    def test_a_hundred_features_sharing_two_thousand_files_compare_fast(self):
        """100 features x 2,000 shared files (88 s before) finish within 10 s with every pair reported."""
        shared = {f"core/f{n}.py" for n in range(2000)}
        files = {f"feat-{n:03d}": shared | {f"own/{n}.py"} for n in range(100)}
        splits = {name: "one" for name in files}
        started = time.monotonic()
        found = feature_overlap.compare(files, splits, {"two": {"core/f1.py"}})
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(len(found), 100)
        self.assertEqual(len(found["feat-000"]), 99)
        self.assertEqual(len(found["feat-000"][0]["files"]), 2000)
        self.assertEqual(found["feat-000"][0]["locked"], {"core/f1.py": ["two"]})

    def test_compare_past_its_deadline_says_partial(self):
        """A compare told its time is over returns what it has with the partial note, never a clean result."""
        found = feature_overlap.compare({"a": {"x"}, "b": {"x"}}, {"a": "s", "b": "s"}, {}, over=lambda: True)
        self.assertIn(feature_overlap.PARTIAL_KEY, found)
        self.assertNotIn("a", found)

    def test_the_whole_report_has_a_deadline(self):
        """A report whose time is up cannot start; one that runs out while reading features reports partial."""
        base = OverlapCase("setUp")
        base.setUp()
        self.addCleanup(base.doCleanups)
        base.split("one", ["alpha", "beta"])
        base.branch("alpha", {"x.py": "a\n"})
        base.branch("beta", {"x.py": "b\n"})
        with self.assertRaises(feature_overlap.Unreadable):
            feature_overlap.compute(base.paths, base.repo, seconds=0)
        real = feature_overlap.branch_files
        calls = []

        def run_out(repo, base_ref, name):
            calls.append(name)
            if len(calls) > 1:
                raise feature_overlap.Expired("out of time")
            return real(repo, base_ref, name)

        with mock.patch.object(feature_overlap, "branch_files", run_out):
            found = feature_overlap.compute(base.paths, base.repo)
        self.assertIn("partial", " ".join(found[feature_overlap.PARTIAL_KEY]))
        self.assertIn("partial", "\n".join(feature_overlap.report_lines(found)))


class NamesTest(OverlapCase):
    """Odd file names never raise, and a name that only starts like another is another."""

    def test_a_non_utf8_file_name_does_not_raise_when_the_record_is_encoded(self):
        """A latin-1 name shared by two features reaches the status line, the record and the JSON as text."""
        name = "d/caf\udce9.py"
        try:
            write(self.repo, "probe-" + name.split("/")[1], "x\n")
        except (UnicodeEncodeError, OSError):
            self.skipTest("this file system takes no non-UTF-8 names")
        os.remove(os.path.join(self.repo, "probe-" + name.split("/")[1]))
        self.split("one", ["alpha"])
        self.split("two", ["beta"])
        self.branch("alpha", {name: "a\n"})
        self.branch("beta", {name: "b\n"})
        found = feature_overlap.compute(self.paths, self.repo)
        status = {"items": {"alpha": {"state": "running"}}}
        feature_overlap.apply(status, found)
        "\n".join(feature_overlap.record_lines(status)).encode("utf-8")
        json.dumps(feature_overlap.display_found(found), ensure_ascii=False).encode("utf-8")
        json.dumps(status, ensure_ascii=False).encode("utf-8")
        code, out, _ = self.main("--json")
        self.assertEqual(code, 0)
        out.encode("utf-8")

    def test_a_name_that_only_starts_like_another_is_not_an_overlap(self):
        """a/x and a/xy, a and ab, src/a.py and src/a.pyc share no path and so no overlap."""
        found = feature_overlap.compare({"a": {"d/x", "src/a.py", "a"}, "ab": {"d/xy", "src/a.pyc", "ab"},
                                         "abc": {"d/x/inner.py", "a/b"}}, {"a": "s", "ab": "s", "abc": "s"}, {})
        self.assertEqual(found, {})

    def test_two_branches_with_prefix_named_files_do_not_overlap(self):
        """Through real branches: README.md vs README.md.bak and a file vs a longer one with its name as prefix."""
        self.split("one", ["alpha", "beta"])
        self.branch("alpha", {"lib/util.py": "a\n", "docs/a": "a\n"})
        self.branch("beta", {"lib/util.pyc": "b\n", "docs/ab": "b\n"})
        self.assertEqual(feature_overlap.compute(self.paths, self.repo), {"alpha": [], "beta": []})


class SignalTest(OverlapCase):
    """A terminated report removes the private git folders it made (a SIGKILL cannot, and may leave some)."""

    def test_sigterm_leaves_no_private_git_folder(self):
        """The command killed with SIGTERM in the middle of a fetch leaves nothing behind in its temp folder."""
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        slow = os.path.join(scratch.name, "ssh")
        started = os.path.join(scratch.name, "started")
        with open(slow, "w", encoding="utf-8") as handle:
            handle.write(f"#!/bin/sh\ntouch '{started}'\nsleep 60\n")
        os.chmod(slow, 0o755)
        self.git("remote", "set-url", "origin", "ssh://git@example.invalid/x.git")
        temp = os.path.join(scratch.name, "tmp")
        os.mkdir(temp)
        code = ("import sys, json; sys.path.insert(0, %r); import feature_overlap, loop_paths; "
                "loop_paths.locate = lambda *a, **k: json.loads(%r); "
                "sys.exit(feature_overlap.main(['--repo', %r]))") % (SCRIPTS, json.dumps(self.paths), self.repo)
        env = {**os.environ, "PATH": scratch.name + os.pathsep + os.environ["PATH"], "TMPDIR": temp,
               "ENGINEERING_LOOP_HOME": os.environ["ENGINEERING_LOOP_HOME"]}
        child = subprocess.Popen([sys.executable, "-c", code], env=env, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
        for _ in range(200):
            if os.path.exists(started):
                break
            time.sleep(0.1)
        self.assertTrue(os.path.exists(started), "the fetch never started")
        child.terminate()
        child.wait(timeout=30)
        self.assertEqual(os.listdir(temp), [])


class HostileNameTest(OverlapCase):
    """A hostile feature name is escaped at every site that prints it; --json stays raw."""

    def forms(self):
        """Yield (label, name) for each hostile form embedded in a feature-looking name."""
        for label, form in HOSTILE_FORMS.items():
            yield label, f"x{form}y"

    def assertClean(self, text, label, name):
        """Fail when the printed text carries the hostile form raw, or lacks the escaped name."""
        form = HOSTILE_FORMS[label]
        self.assertNotIn(form, text, label)
        for char in form:
            if char != "\n" and unicodedata.category(char) in ("Cc", "Cf"):
                self.assertNotIn(char, text, label)
        self.assertIn(self.escaped(name), text, label)
        self.assertNotIn("\nforged line", text, label)

    @staticmethod
    def escaped(name):
        """Return the name as it must print: each control, format or line-break character a question mark."""
        return "".join("?" if unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp") else char for char in name)

    def loose(self, pushed):
        """Let a hostile name past the feature-name check, and make every loop/* branch read as `pushed` or not."""
        real = feature_overlap.git

        def git(repo, *args, **kwargs):
            """Answer the rev-parse of a loop/* branch; run everything else."""
            if "--verify" in args and "/loop/" in args[-1]:
                return (0 if pushed else 1, "")
            return real(repo, *args, **kwargs)

        for patch in (mock.patch.object(loop_paths, "FEATURE_NAME", re.compile(r".*", re.S)),
                      mock.patch.object(feature_overlap, "git", git)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_summary_escapes_the_overlapping_feature_name(self):
        """summary() prints the other feature's name escaped."""
        for label, name in self.forms():
            one = {"feature": name, "split": "s", "same_split": False, "files": ["f"], "locked": {}}
            self.assertClean(feature_overlap.summary(one), label, name)

    def test_the_no_branch_reason_escapes_the_name(self):
        """The loop/{name} reason, in the report lines and in the status line, is escaped."""
        self.loose(pushed=False)
        for label, name in self.forms():
            self.split("s", [name])
            found = feature_overlap.report(self.paths, self.repo, None, None, False)
            self.assertClean("\n".join(feature_overlap.report_lines(found)), label, name)
            status = {"items": {name: {"state": "running"}}}
            feature_overlap.apply(status, found)
            self.assertClean("\n".join(status["items"][name]["overlaps"]), label, name)

    def test_the_partial_note_escapes_the_name(self):
        """A branch read cut short names its feature escaped in the partial note."""
        self.loose(pushed=True)
        for label, name in self.forms():
            self.split("s", [name])
            cut = feature_overlap.BranchRead({"f"}, partial="cut short")
            with mock.patch.object(feature_overlap, "branch_files", return_value=cut):
                found = feature_overlap.report(self.paths, self.repo, None, None, False)
            self.assertClean("\n".join(feature_overlap.report_lines(found)), label, name)

    def test_cannot_report_escapes_the_feature_argument(self):
        """--feature with a hostile name is refused with the name escaped in both places it appears."""
        self.split("s", ["alpha"])
        self.branch("alpha", {"a.py": "1\n"})
        for label, name in self.forms():
            code, out, err = self.main("--feature", name)
            self.assertEqual((code, out), (2, ""))
            self.assertClean(err, label, name)
            self.assertEqual(err.count(self.escaped(name)), 2, label)

    def test_cannot_report_escapes_any_error_text(self):
        """A hostile --base reaches the refusal through the Unreadable text and is escaped there."""
        self.split("s", ["alpha"])
        self.branch("alpha", {"a.py": "1\n"})
        for label, name in self.forms():
            code, _, err = self.main("--base", name)
            self.assertEqual(code, 2)
            self.assertClean(err, label, name)

    def test_json_keeps_the_name_raw(self):
        """--json prints the name as it is, for a program to read."""
        self.split("s", ["alpha"])
        self.branch("alpha", {"a.py": "1\n"})
        code, out, _ = self.main("--json")
        self.assertEqual(code, 0)
        self.assertEqual(list(json.loads(out)), ["alpha"])


if __name__ == "__main__":
    unittest.main()
