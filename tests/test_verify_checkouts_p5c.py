"""P5c: the driver's verify checkouts get the config allow-list and the hooks anchor before any git runs in them.

A checkout the loop made (`verify_checkout.py prepare`, `suite_clone.checkout`) is a repository on purpose, so the
driver's git runs in it. A session that swaps it for a copy with a clean filter in its config, or registers a planted
repository in `verify-checkouts.json`, must not make that git run a program. Every test plants a program that writes
$MARKER and asserts the marker is absent, through the real entry points (`verify_checkout.py status/prepare`,
`suite_clone`, `project_verify.is_committed`, `loop_paths.run_in`). Each fails on the P5b merge (789972a).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, run_script, write

sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import suite_clone  # noqa: E402
import verify_checkout  # noqa: E402

PROGRAM = "#!/bin/sh\necho ran > \"$MARKER\"\ncat\n"
FILTER = "\n[filter \"x\"]\n\tclean = {program}\n\trequired = false\n"
SHOW = ("import os, sys; sys.path.insert(0, os.environ['SCRIPTS']); import project_verify; "
        "print(project_verify.is_committed(sys.argv[1], 'status.json'))")


@unittest.skipIf(os.name == "nt", "the planted programs are shell scripts")
class Base(RepoCase):
    """A production repo, a specs repo, a loop home and a program that records that it ran."""

    def setUp(self):
        """Name the specs repo and the loop home in the environment; make the program."""
        super().setUp()
        write(self.repo, "README.md", "start\n")
        self.specs, self.project = self.specs_repo()
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.scratch = os.path.realpath(holder.name)
        self.home = os.path.join(self.scratch, "home")
        os.makedirs(self.home)
        self.marker = os.path.join(self.scratch, "marker")
        self.program = os.path.join(self.scratch, "runs.sh")
        write(self.scratch, "runs.sh", PROGRAM)
        os.chmod(self.program, 0o755)
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home, "MARKER": self.marker,
                    "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@e.x", "GIT_COMMITTER_NAME": "T",
                    "GIT_COMMITTER_EMAIL": "t@e.x", "SCRIPTS": SCRIPTS}
        patch = mock.patch.dict(os.environ, self.env)
        patch.start()
        self.addCleanup(patch.stop)
        loop_paths.ANCHORS.clear()
        self.addCleanup(loop_paths.ANCHORS.clear)

    def script(self, *args, env=None, cwd=None):
        """Run a script of the loop as a fresh process; return (exit code, stdout, stderr)."""
        return run_script(*args, env={**self.env, **(env or {})}, cwd=cwd)

    def prepare(self, *extra, env=None):
        """Run `verify_checkout.py prepare` for the production repo; return the checkout it printed."""
        code, out, err = self.script("verify_checkout.py", "prepare", "--repo", self.repo, *extra, env=env)
        self.assertEqual(code, 0, out + err)
        return next(line[len("checkout: "):] for line in out.splitlines() if line.startswith("checkout: "))

    def swap(self, checkout):
        """Replace a checkout by a copy whose config runs the program as a clean filter for every file (the proved
        steps: cp -a, edit outside, touch a file, rm -rf, mv back)."""
        outside = os.path.join(self.scratch, "e")
        subprocess.run(["cp", "-a", checkout, outside], check=True)
        with open(os.path.join(outside, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write(FILTER.format(program=self.program))
        write(outside, ".gitattributes", "* filter=x\n")
        os.utime(os.path.join(outside, "README.md"))
        write(outside, "README.md", "start\n")
        shutil.rmtree(checkout)
        os.rename(outside, checkout)

    def assertNothingRan(self, what):
        """Assert that the planted program did not run."""
        self.assertFalse(os.path.exists(self.marker), f"{what} ran the planted program")


class SwappedCheckout(Base):
    """Hole 1: a recorded checkout swapped for a copy carrying a filter, then `verify_checkout.py status`."""

    def test_status_of_a_swapped_checkout_under_the_specs_repo_runs_nothing(self):
        checkout = self.prepare()
        self.assertIn(os.path.join(self.specs, ".run", "verify"), checkout)
        self.swap(checkout)
        code, out, err = self.script("verify_checkout.py", "status", checkout)
        self.assertNothingRan("status")
        self.assertEqual(code, 2, out + err)
        self.assertIn("To restore", err)

    def test_status_of_a_swapped_checkout_made_with_into_runs_nothing(self):
        parent = os.path.join(self.scratch, "into")
        os.makedirs(parent)
        checkout = self.prepare("--into", parent)
        self.swap(checkout)
        code, out, err = self.script("verify_checkout.py", "status", checkout)
        self.assertNothingRan("status")
        self.assertEqual(code, 2, out + err)

    def test_status_of_a_swapped_checkout_made_in_the_temp_dir_runs_nothing(self):
        parent = os.path.join(self.scratch, "tmp")
        os.makedirs(parent)
        env = {"ENGINEERING_LOOP_SPECS": "", "TMPDIR": parent}
        checkout = self.prepare(env=env)
        self.assertEqual(os.path.dirname(checkout), parent)
        self.swap(checkout)
        code, out, err = self.script("verify_checkout.py", "status", checkout, env=env)
        self.assertNothingRan("status")
        self.assertEqual(code, 2, out + err)

    def test_an_untouched_checkout_still_reads_clean_in_a_later_process_wherever_it_was_made(self):
        parent = os.path.join(self.scratch, "into")
        os.makedirs(parent)
        for extra in ((), ("--into", parent)):
            checkout = self.prepare(*extra)
            code, out, err = self.script("verify_checkout.py", "status", checkout)
            self.assertEqual((code, out), (0, ""), err)

    def test_a_gitattributes_written_in_a_checkout_is_harmless_and_the_status_still_runs(self):
        checkout = self.prepare()
        write(checkout, ".gitattributes", "* filter=x\n")
        code, out, err = self.script("verify_checkout.py", "status", checkout)
        self.assertNothingRan("status")
        self.assertEqual(code, 1, out + err)  # a file the commit does not hold: reported, not run
        self.assertIn(".gitattributes", out)

    def test_status_of_a_folder_prepare_did_not_record_runs_no_git(self):
        checkout = self.prepare()
        os.remove(os.path.join(self.home, "verify-checkouts.json"))
        self.swap(checkout)
        code, out, err = self.script("verify_checkout.py", "status", checkout)
        self.assertNothingRan("status")
        self.assertEqual(code, 2, out + err)

    def test_the_checkouts_own_git_has_no_hook_and_a_cleaned_environment_wherever_it_was_made(self):
        parent = os.path.join(self.scratch, "into")
        os.makedirs(parent)
        for extra in ((), ("--into", parent)):
            with self.subTest(extra=extra):
                checkout = self.prepare(*extra)
                hook = os.path.join(checkout, ".git", "hooks", "post-checkout")
                write(os.path.dirname(hook), "post-checkout", PROGRAM)
                os.chmod(hook, 0o755)
                loop_paths.ANCHORS.clear()
                loop_paths.TRUSTED_CHECKOUTS.add(os.path.realpath(checkout))
                loop_paths.run_in(checkout, ["checkout", "--quiet", "--detach", "HEAD"], capture_output=True,
                                  check=False)
                self.assertNothingRan("post-checkout")
                argv, env = loop_paths.harden(["git", "-C", checkout, "status"])
                self.assertIn("core.fsmonitor=false", argv)
                self.assertTrue(any(word.startswith("core.hooksPath=") for word in argv), argv)
                self.assertEqual(env["GIT_CONFIG_GLOBAL"], os.devnull)
                self.assertEqual(env["GIT_CONFIG_NOSYSTEM"], "1")


class PlantedRecord(Base):
    """Hole 2: `verify-checkouts.json` in the loop home lists a planted repository."""

    def nested(self, parent):
        """Make a repository in a folder of the specs repo (or under .run/verify) whose config runs the program as a
        clean filter for status.json; return it."""
        place = os.path.join(parent, "nested")
        os.makedirs(place)
        subprocess.run(["git", "init", "-q", place], check=True)
        write(place, ".gitattributes", "status.json filter=x\n")
        write(place, "status.json", "{}\n")
        subprocess.run(["git", "-C", place, "add", "-A"], check=True)
        subprocess.run(["git", "-C", place, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "n"], check=True)
        with open(os.path.join(place, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write(FILTER.format(program=self.program))
        os.utime(os.path.join(place, "status.json"))
        return place

    def register(self, *places):
        """Write the record as a session could, listing places."""
        record = {os.path.realpath(place): {"token": "t", "repo": self.repo} for place in places}
        write(self.home, "verify-checkouts.json", json.dumps({"checkouts": record}))

    def test_is_committed_in_a_fresh_process_runs_nothing_for_a_registered_planted_repo(self):
        for parent in (os.path.join(self.project, "release-1"), os.path.join(self.specs, ".run", "verify")):
            with self.subTest(parent=parent):
                place = self.nested(parent)
                self.register(place)
                done = subprocess.run([sys.executable, "-c", SHOW, place], env={**os.environ}, capture_output=True,
                                      text=True, check=False)
                self.assertNothingRan("project_verify.is_committed")
                self.assertIn("False", done.stdout + done.stderr)
                shutil.rmtree(place)

    def test_status_of_a_registered_planted_repo_with_a_forged_marker_runs_nothing(self):
        place = self.nested(os.path.join(self.specs, ".run", "verify"))
        write(place, ".git/engineering-loop-verify-checkout",
              subprocess.run(["git", "-C", place, "rev-parse", "HEAD"], capture_output=True, text=True,
                             check=True).stdout.strip() + "\nt\n")
        self.register(place)
        code, out, err = self.script("verify_checkout.py", "status", place)
        self.assertNothingRan("status")
        self.assertEqual(code, 2, out + err)

    def test_a_registered_planted_repo_is_a_nested_repo_for_the_specs_repo_not_an_exempt_one(self):
        place = self.nested(os.path.join(self.project, "release-1"))
        self.register(place)
        with self.assertRaises(loop_paths.NotSet) as caught:
            loop_paths.run_in(self.specs, ["status", "--short"], capture_output=True, check=False)
        self.assertIn("To restore", str(caught.exception))
        self.assertNothingRan("git in the specs repo")

    def test_a_recorded_checkout_the_driver_made_is_still_exempt_from_the_nested_repo_refusal(self):
        self.prepare()
        done = loop_paths.run_in(self.specs, ["status", "--short"], capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)


class SuiteClone(Base):
    """The clones the suite and the verifier run in (suite_clone.checkout, in the temp dir) are driver checkouts too."""

    def test_a_clone_a_test_run_changed_makes_the_next_git_refuse_and_runs_nothing(self):
        write(self.repo, "a.txt", "a\n")
        commit = self.commit("a")
        folder = os.path.join(self.scratch, "suite")
        os.makedirs(folder)
        tree = suite_clone.checkout(self.repo, folder, commit)
        with open(os.path.join(tree, ".git", "config"), "a", encoding="utf-8") as handle:  # what the tests' code does
            handle.write(FILTER.format(program=self.program))
        write(tree, ".gitattributes", "* filter=x\n")
        os.utime(os.path.join(tree, "a.txt"))
        code, output = suite_clone.git(tree, "status", "--porcelain")
        self.assertNothingRan("suite_clone.git")
        self.assertNotEqual(code, 0, output)
        self.assertIn("restore", output)

    def test_a_clone_swapped_between_two_processes_of_the_driver_is_refused_before_its_first_git(self):
        write(self.repo, "a.txt", "a\n")
        commit = self.commit("a")
        folder = os.path.join(self.scratch, "suite")
        os.makedirs(folder)
        tree = suite_clone.checkout(self.repo, folder, commit)
        with open(os.path.join(tree, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write(FILTER.format(program=self.program))
        write(tree, ".gitattributes", "* filter=x\n")
        os.utime(os.path.join(tree, "a.txt"))
        loop_paths.ANCHORS.clear()  # the next process has no anchor: the config check itself must refuse
        code, output = suite_clone.git(tree, "status", "--porcelain")
        self.assertNothingRan("suite_clone.git in a new process")
        self.assertNotEqual(code, 0, output)

    def test_the_loops_own_cut_of_origin_is_not_taken_for_a_change(self):
        write(self.repo, "a.txt", "a\n")
        commit = self.commit("a")
        folder = os.path.join(self.scratch, "suite")
        os.makedirs(folder)
        tree = suite_clone.checkout(self.repo, folder, commit)
        suite_clone.cut(tree)
        self.assertEqual(suite_clone.git(tree, "status", "--porcelain")[0], 0)
        self.assertEqual(suite_clone.git(tree, "rev-parse", "HEAD")[1], commit)

    def test_prepare_in_the_same_process_then_a_planted_filter_then_status_runs_nothing(self):
        parent = os.path.join(self.scratch, "into")
        os.makedirs(parent)
        with mock.patch.object(sys, "stdout", new=mock.Mock()):
            verify_checkout.prepare(self.repo, "HEAD", parent)
        checkout = os.path.join(parent, os.listdir(parent)[0])
        with open(os.path.join(checkout, ".git", "config"), "a", encoding="utf-8") as handle:
            handle.write(FILTER.format(program=self.program))
        write(checkout, ".gitattributes", "* filter=x\n")
        os.utime(os.path.join(checkout, "README.md"))
        with self.assertRaises(SystemExit):
            verify_checkout.status(checkout)
        self.assertNothingRan("verify_checkout.status")


if __name__ == "__main__":
    unittest.main()
