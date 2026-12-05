"""Tests for feature_overlap.py: which running features change the same files, read from the branch diffs alone."""
import contextlib
import io
import json
import os
import stat
import ssl
import subprocess
import sys
import threading
import tempfile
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

    def branch(self, feature, files, push=True):
        """Create loop/feature from main with these files written (a name maps to its text), push it, return to main."""
        self.git("checkout", "-q", "-b", f"loop/{feature}", "main")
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
        """A merged feature, a shipped split's feature and a feature without a branch take no part."""
        self.split("one", ["alpha"])
        self.split("two", ["beta"], state="merged")
        self.split("three", ["gamma"], shipped=True)
        self.split("four", ["delta"])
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

        def capture(repo, args, *, flags=(), env=None, extra=None, **options):
            calls.append((list(flags), dict(env or {}), dict(extra or {})))
            return Done()

        with mock.patch.object(loop_paths, "run_in", side_effect=capture):
            feature_overlap.git(self.repo, "rev-parse", "HEAD")
        flags, env, extra = calls[0]
        for key in ("credential.helper=", "core.askPass=", "remote.origin.uploadpack=",
                    "remote.origin.receivepack=", "core.sshCommand=", "core.fsmonitor=", "core.pager=",
                    "fetch.recurseSubmodules=false", "submodule.recurse=false", "protocol.ext.allow=never"):
            self.assertIn(key, flags)
        self.assertEqual(env["GIT_CONFIG_NOSYSTEM"], "1")
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], os.devnull)
        self.assertEqual(extra["GIT_ASKPASS"], "true")
        self.assertEqual(extra["GIT_TERMINAL_PROMPT"], "0")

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
        with mock.patch.object(loop_paths, "run_in", side_effect=timed_out):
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


if __name__ == "__main__":
    unittest.main()
