"""verify_checkout.py: the verifier runs in a fresh checkout of the stamped commit, and nothing else leaks in."""
import contextlib
import io
import json
import os
import stat
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, SYMLINKS, run_script, write

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import verify_checkout  # noqa: E402

HEAD = "import unittest\n\nimport {}\n\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.assert"
FAILING = HEAD.format("mod") + "Equal(mod.value(), 2)\n"
PASSING = FAILING.replace("2)", "1)")
PATTERN = r"^engineering-loop-verify-[a-z0-9_]{8}$"
HELPER_TEST = HEAD.format("helper") + "True(helper.OK)\n"


def snapshot(repo):
    """Return every file outside .git with its bytes, plus what git says is staged and changed."""
    files = {}
    for folder, names, found in os.walk(repo):
        names[:] = [name for name in names if name != ".git"]
        for name in found:
            path = os.path.join(folder, name)
            with open(path, "rb") as handle:
                files[os.path.relpath(path, repo)] = handle.read()
    git = [subprocess.run(["git", "-C", repo, *args], capture_output=True, check=True).stdout
           for args in (("status", "--porcelain=v2", "--untracked-files=all"), ("diff", "--cached"), ("diff",))]
    return files, git


class Prepared(RepoCase):
    """A repository with a failing test, a loop home of its own, and prepare."""

    def setUp(self):
        """A repository whose test fails at its commit."""
        super().setUp()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = os.path.realpath(home.name)
        patch = mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home})
        patch.start()
        self.addCleanup(patch.stop)
        write(self.repo, "mod.py", "def value():\n    return 1\n")
        write(self.repo, "test_mod.py", FAILING)
        self.head = self.commit("failing")

    def prepare(self, *args, env=None):
        """Run prepare on the repository; return (code, checkout folder or None, stdout, stderr)."""
        code, out, err = run_script("verify_checkout.py", "prepare", "--repo", self.repo, *args, env=env)
        folder = next((line[len("checkout: "):] for line in out.splitlines() if line.startswith("checkout: ")), None)
        if folder:
            self.addCleanup(shutil.rmtree, folder, True)
        return code, folder, out, err

    def unittest_in(self, folder):
        """Run python -m unittest in a folder and return the exit code."""
        return subprocess.run([sys.executable, "-m", "unittest", "-q"], cwd=folder, capture_output=True).returncode


class VerifyCheckout(Prepared):
    """Real temporary repositories, real clones."""

    def test_clean_commit_prepares_runs_stays_unchanged_and_is_removed(self):
        write(self.repo, "test_mod.py", PASSING)
        head = self.commit("passing")
        code, folder, out, _ = self.prepare()
        self.assertEqual(code, 0)
        self.assertIn(f"commit: {head}", out)
        self.assertEqual(len(head), 40)
        self.assertFalse(folder.startswith(self.repo))
        self.assertEqual(self.git("rev-parse", "HEAD", repo=folder), head)
        with open(os.path.join(folder, ".git", "engineering-loop-verify-checkout"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().split()[0], head)
        self.assertEqual(self.unittest_in(folder), 0)
        self.assertEqual(run_script("verify_checkout.py", "status", folder)[0], 0)
        self.assertEqual(run_script("verify_checkout.py", "clean", folder)[0], 0)
        self.assertFalse(os.path.exists(folder))

    def test_the_default_checkout_is_inside_the_folder_an_item_session_may_use(self):
        specs = tempfile.TemporaryDirectory()
        self.addCleanup(specs.cleanup)
        root = os.path.realpath(specs.name)
        code, folder, _, err = self.prepare(env={"ENGINEERING_LOOP_SPECS": root})
        self.assertEqual(code, 0, err)
        argv = project_run.session_argv("claude", "p", ["git status"], add_dir=root)
        allowed = argv[argv.index("--add-dir") + 1]
        self.assertEqual(os.path.commonpath([os.path.realpath(folder), allowed]), allowed)
        self.assertEqual(run_script("verify_checkout.py", "status", folder)[0], 0)
        self.assertEqual(run_script("verify_checkout.py", "clean", folder)[0], 0)

    def test_the_checkout_in_the_specs_repo_can_never_be_staged_even_without_a_gitignore(self):
        specs = tempfile.TemporaryDirectory()
        self.addCleanup(specs.cleanup)
        root = os.path.realpath(specs.name)
        self.git("init", "-q", repo=root)
        code, folder, _, err = self.prepare(env={"ENGINEERING_LOOP_SPECS": root})
        self.assertEqual(code, 0, err)
        self.assertTrue(folder.startswith(root))
        for args in (("add", "-A"), ("add", ".")):
            self.git(*args, repo=root)
        self.assertEqual(self.git("status", "--porcelain", repo=root), "")

    def test_a_fix_that_exists_only_in_the_original_checkout_is_absent_from_the_prepared_one(self):
        for name in ("unstaged", "staged"):
            with self.subTest(name):
                self.assertEqual(self.unittest_in(self.repo), 1)
                write(self.repo, "mod.py", "def value():\n    return 2  # fixed\n")
                if name == "staged":
                    self.git("add", "mod.py")
                self.assertEqual(self.unittest_in(self.repo), 0, "the fix makes the original checkout pass")
                code, folder, _, _ = self.prepare()
                self.assertEqual(code, 0)
                self.assertEqual(self.unittest_in(folder), 1)
                self.git("checkout", "-q", "HEAD", "--", "mod.py")

    def test_an_untracked_helper_present_only_in_the_original_checkout_is_absent(self):
        write(self.repo, "test_mod.py", HELPER_TEST)
        self.commit("needs a helper")
        write(self.repo, "helper.py", "OK = True\n")
        self.assertEqual(self.unittest_in(self.repo), 0)
        code, folder, _, _ = self.prepare()
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(os.path.join(folder, "helper.py")))
        self.assertEqual(self.unittest_in(folder), 1)

    def test_status_names_a_changed_tracked_file_and_an_unexpected_untracked_file(self):
        _, folder, _, _ = self.prepare()
        write(folder, "mod.py", "def value():\n    return 2\n")
        code, out, _ = run_script("verify_checkout.py", "status", folder)
        self.assertEqual((code, "mod.py" in out), (1, True))
        self.git("checkout", "-q", "--", "mod.py", repo=folder)
        self.assertEqual(run_script("verify_checkout.py", "status", folder)[0], 0)
        write(folder, "helper.py", "OK = True\n")
        code, out, _ = run_script("verify_checkout.py", "status", folder)
        self.assertEqual((code, "helper.py" in out), (1, True))

    def test_status_names_a_staged_change_and_a_moved_head(self):
        _, folder, _, _ = self.prepare()
        write(folder, "mod.py", "def value():\n    return 2\n")
        self.git("add", "mod.py", repo=folder)
        code, out, _ = run_script("verify_checkout.py", "status", folder)
        self.assertEqual((code, "mod.py" in out), (1, True))
        self.git("commit", "-q", "-m", "moved", repo=folder)
        code, out, _ = run_script("verify_checkout.py", "status", folder)
        self.assertEqual((code, "HEAD moved" in out), (1, True))

    def test_build_output_is_accepted(self):
        write(self.repo, "pkg/x.py", "x = 1\n")
        self.commit("a module")
        _, folder, _, _ = self.prepare()
        self.unittest_in(folder)
        write(folder, "pkg/__pycache__/x.cpython-313.pyc", "x")
        write(folder, ".pytest_cache/v/cache/lastfailed", "{}")
        self.assertEqual(run_script("verify_checkout.py", "status", folder)[0], 0)

    def test_the_original_checkout_is_byte_identical_after_prepare_a_failing_run_and_clean(self):
        write(self.repo, "mod.py", "def value():\n    return 2\n")
        self.git("add", "mod.py")
        write(self.repo, "staged_then_edited.py", "a = 1\n")
        self.git("add", "staged_then_edited.py")
        write(self.repo, "staged_then_edited.py", "a = 2\n")
        write(self.repo, "untracked.py", "u = 1\n")
        before = snapshot(self.repo)
        code, folder, _, _ = self.prepare()
        self.assertEqual(code, 0)
        self.assertEqual(self.unittest_in(folder), 1)
        self.assertEqual(run_script("verify_checkout.py", "clean", folder)[0], 0)
        self.assertEqual(snapshot(self.repo), before)

    def record(self):
        """Return the checkouts the record names, as {real path: entry}."""
        with open(os.path.join(self.home, "verify-checkouts.json"), encoding="utf-8") as handle:
            return json.load(handle)["checkouts"]

    def test_prepare_records_the_checkout_with_a_token_the_marker_carries_and_clean_drops_it(self):
        _, folder, _, _ = self.prepare()
        entry = self.record()[os.path.realpath(folder)]
        self.assertEqual(entry["repo"], self.repo)
        with open(os.path.join(folder, ".git", "engineering-loop-verify-checkout"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().split()[1], entry["token"])
        self.assertEqual(run_script("verify_checkout.py", "clean", folder)[0], 0)
        self.assertEqual(self.record(), {})

    def test_status_reads_the_checkout_whatever_git_dir_and_work_tree_the_environment_names(self):
        _, folder, _, _ = self.prepare()
        write(self.repo, "dirty.py", "x = 1\n")
        hostile = {"GIT_DIR": os.path.join(self.repo, ".git"), "GIT_WORK_TREE": self.repo,
                   "GIT_INDEX_FILE": os.path.join(self.repo, ".git", "index")}
        self.assertEqual(run_script("verify_checkout.py", "status", folder, env=hostile)[0], 0)
        write(folder, "helper.py", "OK = True\n")
        code, out, _ = run_script("verify_checkout.py", "status", folder, env=hostile)
        self.assertEqual((code, "helper.py" in out, "dirty.py" in out), (1, True, False))

    def forge(self, folder, token="forged"):
        """Put a marker in a folder's .git as a forger would."""
        write(folder, ".git/engineering-loop-verify-checkout", f"{self.head}\n{token}\n")

    def test_clean_refuses_a_forged_marker_in_the_original_repo_and_in_a_bystander_folder(self):
        by = tempfile.TemporaryDirectory()
        self.addCleanup(by.cleanup)
        write(by.name, "precious.txt", "keep\n")
        for folder in (self.repo, by.name):
            self.forge(folder)
            code, out, err = run_script("verify_checkout.py", "clean", folder)
            self.assertEqual((code, out, len(err.strip().splitlines())), (2, "", 1), folder)
            self.assertNotIn("Traceback", err)
        self.assertTrue(os.path.exists(os.path.join(self.repo, "mod.py")))
        self.assertTrue(os.path.exists(os.path.join(by.name, "precious.txt")))

    def test_clean_refuses_a_recorded_folder_whose_token_differs_or_that_holds_or_is_the_repo(self):
        _, folder, _, _ = self.prepare()
        self.forge(folder, "other")
        code, _, err = run_script("verify_checkout.py", "clean", folder)
        self.assertEqual((code, os.path.exists(folder)), (2, True))
        outer = tempfile.TemporaryDirectory()
        self.addCleanup(outer.cleanup)
        inner = os.path.join(os.path.realpath(outer.name), "repo")
        shutil.copytree(self.repo, inner)
        for held, repo in ((self.repo, self.repo), (os.path.dirname(inner), inner)):
            self.forge(held)
            with open(os.path.join(self.home, "verify-checkouts.json"), "w", encoding="utf-8") as handle:
                json.dump({"checkouts": {held: {"token": "forged", "repo": repo}}}, handle)
            code, _, err = run_script("verify_checkout.py", "clean", held)
            self.assertEqual((code, len(err.strip().splitlines())), (2, 1), held)
            self.assertTrue(os.path.exists(os.path.join(repo, "mod.py")))

    @SYMLINKS
    def test_clean_refuses_a_symbolic_link_to_a_real_checkout_without_a_traceback(self):
        _, folder, _, _ = self.prepare()
        link = os.path.join(self.home, "link")
        os.symlink(folder, link)
        for argument in (link, link + os.sep):
            code, _, err = run_script("verify_checkout.py", "clean", argument)
            self.assertEqual((code, len(err.strip().splitlines())), (2, 1))
            self.assertNotIn("Traceback", err)
        self.assertTrue(os.path.isdir(folder))

    @SYMLINKS
    def test_a_commit_with_a_symbolic_link_that_leaves_the_checkout_or_a_submodule_is_refused(self):
        outside = os.path.join(os.path.dirname(self.repo), "outside.txt")
        self.git("config", "core.symlinks", "true")  # git for Windows would store a link as a plain file
        os.symlink(".", os.path.join(self.repo, "dot"))
        cases = {"up": "../outside.txt", "absolute": outside, "deep": "a/../../x", "chain": "dot/.."}
        for name, target in cases.items():
            link = os.path.join(self.repo, name)
            os.symlink(target, link)
            self.commit(name)
            code, folder, _, err = self.prepare()
            if os.name == "nt":  # git writes a link as a plain file there: it points nowhere (test_verify_checkout_windows)
                self.assertEqual((code, os.path.islink(os.path.join(folder, name))), (0, False), name)
            else:
                self.assertEqual((code, folder, len(err.strip().splitlines())), (2, None, 1), name)
                self.assertIn(f"{name} is", err)
            os.remove(link)
        os.remove(os.path.join(self.repo, "dot"))
        self.commit("links gone")
        self.git("update-index", "--add", "--cacheinfo", f"160000,{self.head},sub")
        self.git("commit", "-q", "-m", "a submodule")
        code, _, _, err = self.prepare()
        self.assertEqual(code, 2)
        self.assertIn("submodules are not supported in a fresh checkout", err)
        self.assertIn("cannot tell: sub", err)

    @SYMLINKS
    def test_a_symbolic_link_that_stays_inside_the_checkout_is_prepared(self):
        os.symlink("mod.py", os.path.join(self.repo, "alias.py"))
        self.commit("an inner link")
        self.assertEqual(self.prepare()[0], 0)

    def test_a_pyc_is_accepted_only_in_pycache_beside_a_tracked_source_and_other_build_output_is_listed(self):
        write(self.repo, "pkg/x.py", "x = 1\n")
        self.commit("a module")
        _, folder, _, _ = self.prepare()
        write(folder, "pkg/__pycache__/x.cpython-313.pyc", "x")
        write(folder, "build/out.bin", "b")
        write(folder, "node_modules/m/index.js", "m")
        code, out, _ = run_script("verify_checkout.py", "status", folder)
        self.assertEqual(code, 0)
        for listed in ("build output: build", "build output: node_modules", "build output: pkg/__pycache__"):
            self.assertIn(listed, out.splitlines())
        for path in ("pkg/__pycache__/gone.cpython-313.pyc", "pkg/x.cpython-313.pyc", "stray.pyc",
                     "pkg/__pycache__/x.py", "pkg/__pycache__/notes.txt"):
            write(folder, path, "x")
            code, out, _ = run_script("verify_checkout.py", "status", folder)
            self.assertEqual((code, path in out), (1, True), path)
            os.remove(os.path.join(folder, path))
        self.assertEqual(run_script("verify_checkout.py", "status", folder)[0], 0)

    def test_clean_refuses_a_folder_without_the_marker(self):
        code, _, err = run_script("verify_checkout.py", "clean", self.repo)
        self.assertEqual(code, 2)
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertTrue(os.path.exists(os.path.join(self.repo, "mod.py")))

    def test_errors_exit_2_with_one_line(self):
        code, _, _, err = self.prepare("--commit", "0" * 40)
        self.assertEqual((code, len(err.strip().splitlines())), (2, 1))
        missing = os.path.join(os.path.dirname(self.repo), "no-such-parent")
        code, folder, _, err = self.prepare("--into", missing)
        self.assertEqual((code, folder, len(err.strip().splitlines()), os.path.exists(missing)), (2, None, 1, False))
        for into in (self.repo, os.path.join(self.repo, ".git")):
            before = sorted(os.listdir(into))
            code, _, _, err = self.prepare("--into", into)
            self.assertEqual((code, len(err.strip().splitlines()), sorted(os.listdir(into))), (2, 1, before))
        missing = os.path.join(os.path.dirname(self.repo), "no-such-repo")
        code, _, err = run_script("verify_checkout.py", "prepare", "--repo", missing)
        self.assertEqual(code, 2)

    def test_into_names_the_parent_and_the_checkout_is_a_new_random_folder_in_it_and_an_older_commit(self):
        old = self.head
        write(self.repo, "test_mod.py", PASSING)
        self.commit("passing")
        parent = tempfile.TemporaryDirectory()
        self.addCleanup(parent.cleanup)
        write(parent.name, "keep.txt", "k")
        code, folder, _, _ = self.prepare("--commit", old, "--into", parent.name)
        self.assertEqual(code, 0)
        self.assertEqual(os.path.dirname(os.path.realpath(folder)), os.path.realpath(parent.name))
        self.assertRegex(os.path.basename(folder), PATTERN)
        self.assertEqual(self.unittest_in(folder), 1)
        self.assertEqual(run_script("verify_checkout.py", "clean", folder)[0], 0)
        self.assertEqual(os.listdir(parent.name), ["keep.txt"])

    def test_the_default_checkout_is_a_random_folder_in_the_system_temp_dir(self):
        _, folder, _, _ = self.prepare()
        self.assertRegex(os.path.basename(folder), PATTERN)
        self.assertEqual(os.path.dirname(os.path.realpath(folder)), os.path.realpath(tempfile.gettempdir()))

    def test_into_the_loop_home_or_a_stand_in_home_only_adds_a_new_folder_and_clean_removes_only_it(self):
        fake = tempfile.TemporaryDirectory()
        self.addCleanup(fake.cleanup)
        write(self.home, "settings.md", "s")
        write(fake.name, "doc.txt", "d")
        for parent, kept in ((self.home, "settings.md"), (fake.name, "doc.txt")):
            code, folder, _, _ = self.prepare("--into", parent)
            self.assertEqual(code, 0)
            self.assertEqual(run_script("verify_checkout.py", "clean", folder, env={"HOME": fake.name})[0], 0)
            self.assertFalse(os.path.exists(folder))
            self.assertTrue(os.path.isfile(os.path.join(parent, kept)))
            self.assertTrue(os.path.isdir(parent))

    def crafted(self, folder, loop_home=None, cwd=None, **env):
        """Record a folder as a checkout with a matching marker, as a forger would, and run clean on it."""
        home = loop_home or self.home
        os.makedirs(home, exist_ok=True)
        self.forge(folder)
        with open(os.path.join(home, "verify-checkouts.json"), "w", encoding="utf-8") as handle:
            json.dump({"checkouts": {os.path.realpath(folder): {"token": "forged", "repo": self.repo}}}, handle)
        return run_script("verify_checkout.py", "clean", folder, env={"ENGINEERING_LOOP_HOME": home, **env},
                          cwd=cwd)

    def test_clean_refuses_a_crafted_record_for_a_folder_whose_name_is_not_a_prepared_one(self):
        by = tempfile.TemporaryDirectory()
        self.addCleanup(by.cleanup)
        victim = os.path.join(by.name, "precious")
        write(victim, "keep.txt", "k")
        other = os.path.join(by.name, "other-home")
        names = ("precious", "engineering-loop-verify-", "engineering-loop-verify-ABCDEFGH",
                 "x-engineering-loop-verify-abcdefgh")
        for name in names:
            folder = os.path.join(by.name, name)
            os.makedirs(folder, exist_ok=True)
            code, out, err = self.crafted(folder, loop_home=other)
            self.assertEqual((code, out, len(err.strip().splitlines())), (2, "", 1), name)
            self.assertTrue(os.path.isdir(folder), name)
        self.assertTrue(os.path.exists(os.path.join(victim, "keep.txt")))

    def test_clean_refuses_a_folder_that_is_or_holds_slash_the_home_the_loop_home_or_the_cwd(self):
        by = tempfile.TemporaryDirectory()
        self.addCleanup(by.cleanup)
        folder = os.path.join(by.name, "engineering-loop-verify-abcd1234")
        for held, env in (("home", "HOME"), ("loop", "ENGINEERING_LOOP_HOME"), ("cwd", None)):
            inner = os.path.join(folder, held)
            write(inner, "keep.txt", "k")
            kwargs = {"HOME": inner} if env == "HOME" else {"cwd": inner} if env is None else {}
            home = inner if env == "ENGINEERING_LOOP_HOME" else None
            code, out, err = self.crafted(folder, loop_home=home, **kwargs)
            self.assertEqual((code, out, len(err.strip().splitlines())), (2, "", 1), held)
            self.assertTrue(os.path.exists(os.path.join(inner, "keep.txt")), held)
        code, _, err = run_script("verify_checkout.py", "clean", os.sep)
        self.assertEqual((code, len(err.strip().splitlines())), (2, 1))
        self.assertTrue(os.path.isdir(self.repo))

    def test_status_lists_a_pyo_like_a_pyc_and_an_untracked_native_module_outside_build_folders_fails(self):
        write(self.repo, "pkg/x.py", "x = 1\n")
        self.commit("a module")
        _, folder, _, _ = self.prepare()
        for path in ("pkg/__pycache__/gone.cpython-313.pyo", "pkg/__pycache__/gone.pyo", "pkg/ext.so", "pkg/ext.pyd",
                     "ext.dylib", "addon.node"):
            write(folder, path, "x")
            code, out, _ = run_script("verify_checkout.py", "status", folder)
            self.assertEqual((code, path in out), (1, True), path)
            os.remove(os.path.join(folder, path))
        for path in ("build/ext.so", "dist/a.pyd", "target/debug/a.dylib", "node_modules/m/a.node",
                     "pkg/__pycache__/x.cpython-313.pyo"):
            write(folder, path, "x")
        self.assertEqual(run_script("verify_checkout.py", "status", folder)[0], 0)

    def windows_unlink(self):
        """Patch os.unlink to refuse a read-only file as Windows does, which root on Linux would not."""
        real = os.unlink

        def unlink(path, *args, **kwargs):
            """Raise PermissionError for a file without the owner write bit, else unlink it."""
            if not os.stat(path, dir_fd=kwargs.get("dir_fd"), follow_symlinks=False).st_mode & stat.S_IWUSR:
                raise PermissionError(13, "Access is denied", str(path))
            real(path, *args, **kwargs)

        patch = mock.patch("os.unlink", unlink)
        patch.start()
        self.addCleanup(patch.stop)

    def read_only(self, folder):
        """Clear the write bit of every file under folder, as git does for its object files."""
        for here, _, names in os.walk(folder):
            for name in names:
                os.chmod(os.path.join(here, name), stat.S_IRUSR)

    def test_clean_removes_a_checkout_holding_read_only_files(self):
        _, folder, _, _ = self.prepare()
        self.read_only(folder)
        self.windows_unlink()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = verify_checkout.main(["clean", folder])
        self.assertEqual((code, os.path.exists(folder)), (0, False), out.getvalue())

    def test_a_prepare_that_fails_leaves_no_checkout_behind_even_with_read_only_files(self):
        parent = tempfile.TemporaryDirectory()
        self.addCleanup(parent.cleanup)
        real = verify_checkout.run_git

        def run_git(repo, *args):
            """Run git, then make the clone read-only once the checkout has started."""
            result = real(repo, *args)
            if "checkout" in args:
                self.read_only(os.path.join(parent.name, os.listdir(parent.name)[0]))
            return result

        self.windows_unlink()
        with mock.patch.object(verify_checkout, "run_git", run_git), mock.patch.object(
                verify_checkout, "refuse_escaping_links", side_effect=SystemExit(2)), self.assertRaises(SystemExit):
            verify_checkout.main(["prepare", "--repo", self.repo, "--into", parent.name])
        self.assertEqual(os.listdir(parent.name), [])


if __name__ == "__main__":
    unittest.main()
