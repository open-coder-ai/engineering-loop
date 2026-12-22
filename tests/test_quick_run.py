"""L5b: the quick path in a run: the record made at start, the three build checks, leaving the path, and one run end to
end on a fixture, without agents (their files are written by the test)."""
import os
import subprocess
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script, write
import test_quick_path as pieces
import test_quick_record as quick

sys.path.insert(0, SCRIPTS)
import person_step  # noqa: E402

KEY = "AKIA" + "IOSFODNN7" + "EXAMPLE"  # assembled here so no file of the repo holds a token shape
CODE = "src/export.py"
TEST = "tests/test_export.py"


class Run(quick.QuickCase):
    """A run that opted in, on the export fixture."""

    for _name in [name for name in dir(quick.QuickCase) if name.startswith("test_")]:  # not this class's tests
        locals()[_name] = None
    del _name

    def start(self):
        """Record that the run is on the quick path, as the quick skill's step 1 does."""
        os.makedirs(self.spec, exist_ok=True)  # reserving the feature makes the folder
        base = self.git("merge-base", "HEAD", "main")
        code, out = self.quick("start", self.spec, "--repo", self.repo, "--base", base)
        self.assertEqual(code, 0, out)

    def brief(self, red=True):
        """Start, then write, seal and approve a brief, with or without the recorded red run."""
        self.start()
        write(self.spec, "spec.md", quick.base.SPEC)
        write(self.spec, "plan.md", quick.BRIEF)
        self.record("001 brief")
        self.seal()
        code, out = self.approve(env=self.grant())
        self.assertEqual(code, 0, out)
        if red:
            self.red()

    def red(self):
        """Record the red run of the new test."""
        code, out, err = run_script("collect_run_summary.py", "record", self.spec, "red", "--task", "T01", "--test",
                                    f"{TEST}::test_export", "--output", "FAIL: test_export AssertionError")
        self.assertEqual(code, 0, out + err)

    def refused(self, says):
        """Assert the gate's commit check refuses and says this."""
        code, out = self.gate_commit()
        self.assertEqual(code, 1, out)
        self.assertIn(says, out)

    def no_quick_refusal(self):
        """Assert the gate's commit check holds nothing against the work tree."""
        code, out = self.gate_commit()
        self.assertNotIn("quick path", out)
        self.assertEqual(code, 0, out)

    def full_brief(self):
        """A full-path spec and plan: no quick record, no critic review."""
        write(self.spec, "spec.md", quick.base.SPEC)
        write(self.spec, "plan.md", quick.BRIEF)
        self.record("001 spec and plan")

    def lock(self):
        """Commit the test, and lock it as the build stage does; return (exit code, output)."""
        write(self.repo, TEST, "import unittest\n\nclass T(unittest.TestCase):\n    def test_export(self): pass\n")
        sha = self.commit("[001] T01 tests: export")
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--repo", self.repo, "--task", "T01",
                                    "--commit", sha, env=self.env)
        return code, out + err


class Start(Run):
    """The record made at start."""

    def test_the_gate_holds_a_started_run_before_any_brief_exists(self):
        self.start()
        write(self.repo, CODE, "def export(): return 1\n")
        self.refused("has not approved this brief")

    def test_deleting_the_critic_review_does_not_leave_the_path(self):
        self.brief()
        os.remove(os.path.join(self.spec, ".run", "critic-review.json"))
        write(self.repo, "src/other.py", "x = 1\n")
        self.git("add", "src/other.py")
        self.refused("does not declare it")

    def test_a_second_start_keeps_the_first_base(self):
        self.start()
        first = self.git("merge-base", "HEAD", "main")
        write(self.repo, "notes.txt", "a\n")
        self.commit("[001] notes")
        code, out = self.quick("start", self.spec, "--repo", self.repo, "--base", "HEAD")
        self.assertEqual(code, 0, out)
        self.assertIn(first[:12], out)


class RedRun(Run):
    """Code is not committed before a red run is recorded."""

    def test_code_with_no_red_run_is_refused_and_with_one_is_not(self):
        self.brief(red=False)
        write(self.repo, CODE, "def export(): return 1\n")
        self.refused("no red test run is recorded")
        self.red()
        self.no_quick_refusal()

    def test_the_tests_commit_alone_needs_none(self):
        self.brief(red=False)
        write(self.repo, TEST, "def test_export(): pass\n")
        self.assertNotIn("red test run", self.gate_commit()[1])

    def test_a_lock_with_no_run_log_is_refused_on_the_quick_path(self):
        self.brief(red=False)
        code, out = self.lock()
        self.assertEqual(code, 1, out)
        self.assertIn("no red record", out)

    def test_a_lock_with_no_run_log_is_not_judged_on_the_full_path(self):
        self.full_brief()
        code, out = self.lock()
        self.assertEqual(code, 0, out)


class Scope(Run):
    """Only the files the plan declares change."""

    def test_an_undeclared_file_is_refused_at_commit_and_at_the_pull_request(self):
        self.brief()
        write(self.repo, "src/billing.py", "def charge(a): return a\n")
        self.git("add", "src/billing.py")
        self.refused("src/billing.py is changed but the plan does not declare it")
        self.commit("[001] T01: billing")
        self.assertIn("src/billing.py", " ".join(self.pr()))

    def test_declared_files_are_not_refused(self):
        self.brief()
        write(self.repo, CODE, "def export(): return 1\n")
        write(self.repo, TEST, "def test_export(): pass\n")
        self.no_quick_refusal()

    def test_the_full_path_is_not_judged(self):
        self.full_brief()
        write(self.repo, "src/billing.py", f'KEY = "{KEY}"\n')
        self.assertNotIn("quick path", self.gate_commit()[1])


class Secret(Run):
    """A secret in an ordinary source file is refused, whatever the preflight's scan mode says."""

    def test_a_secret_shaped_value_is_refused_at_commit_and_at_the_pull_request(self):
        self.brief()
        write(self.repo, CODE, f'KEY = "{KEY}"\n')
        code, out = self.gate_commit()
        self.assertEqual(code, 1, out)
        self.assertIn("a secret-shaped value is added", out)
        self.assertNotIn(KEY, out)  # the refusal names the place, never the value
        self.commit("[001] T01: key")
        said = " ".join(self.pr())
        self.assertIn("secret-shaped", said)
        self.assertNotIn(KEY, said)

    def test_the_build_check_says_the_same_on_the_command_line(self):
        self.brief()
        write(self.repo, CODE, f'KEY = "{KEY}"\n')
        base = self.git("merge-base", "HEAD", "main")
        code, out, err = run_script("quick_build.py", "check", self.spec, "--repo", self.repo, "--base", base,
                                    env=self.env)
        self.assertEqual(code, 1, out + err)
        self.assertIn("secret-shaped", out)
        self.assertNotIn(KEY, out + err)


class Leave(Run):
    """Leaving the quick path is the person's step."""

    def full(self, env):
        code, out, err = run_script("quick_record.py", "full", self.spec, "--by", "Pat", cwd=self.spec,
                                    env={**self.env, **env})
        return code, out + err

    def test_an_agent_cannot_leave_it(self):
        self.brief()
        code, out = self.full(quick.AGENT)
        self.assertEqual(code, 1, out)
        self.assertIn("permission prompt", out)
        write(self.repo, "src/billing.py", "x = 1\n")
        self.git("add", "src/billing.py")
        self.refused("does not declare it")

    def test_with_the_prompts_grant_the_run_is_judged_as_a_full_one(self):
        self.brief()
        words = ["full", self.spec, "--by", "Pat"]
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home}):
            person_step.write_grant("quick_record.py", words, self.spec, "x", "toolu_2", quick.SESSION)
        code, out = self.full({**quick.AGENT, person_step.SESSION_ENV: quick.SESSION})
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(os.path.join(self.spec, ".run", "critic-review.json")))
        write(self.repo, "src/billing.py", "x = 1\n")
        self.assertNotIn("quick path", self.gate_commit()[1])


class Extract(Run):
    """The task extract accepts the approved quick brief in place of a plan review."""

    def test_it_is_written_for_an_approved_brief_and_refused_after_an_edit(self):
        self.brief()
        code, out, err = run_script("render_task_extract.py", self.spec, "--task", "T01", env=self.env)
        self.assertEqual(code, 0, out + err)
        write(self.spec, "plan.md", quick.BRIEF + "\nan edit\n")
        code, out, err = run_script("render_task_extract.py", self.spec, "--task", "T01", env=self.env)
        self.assertEqual(code, 1, out + err)
        self.assertIn("changed after the person approved", out)


class EndToEnd(Run):
    """One quick run on a slug fixture, in the order the quick skill gives, with real red and green test runs."""

    def run_fixture_tests(self):
        """Run the fixture's tests; return the exit code and the output."""
        done = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-t", "."],
                              cwd=self.repo, capture_output=True, text=True, check=False, timeout=60)
        return done.returncode, done.stdout + done.stderr

    def passes(self, script, *args):
        """Run a plugin script and assert exit 0."""
        code, out, err = run_script(script, *args, env=self.env)
        self.assertEqual(code, 0, f"{script} {' '.join(args)}: {out}{err}")

    def test_a_quick_run_goes_from_start_to_a_passing_pull_request_check(self):
        self.git("checkout", "-q", "main")
        write(self.repo, "slug.py", "def slugify(text):\n    return text\n")
        write(self.repo, "tests/__init__.py", "")
        base = self.commit("slug as it is")
        self.git("checkout", "-q", "loop/001-export")
        self.git("merge", "-q", "--ff-only", "main")
        self.start()
        pieces.folder_with(self.spec)
        self.passes("check_size.py", self.spec, "--stage", "plan", "--quick")
        self.assertEqual(pieces.critic(self.spec), 0)
        self.passes("check_coverage.py", self.spec, "--quick")
        self.record("001 brief")
        code, out = self.approve(env=self.grant())
        self.assertEqual(code, 0, out)
        write(self.repo, "tests/test_slug.py", "import unittest\nfrom slug import slugify\n\n\nclass T(unittest."
              "TestCase):\n    def test_words(self):\n        self.assertEqual(slugify('A b'), 'a-b')\n")
        code, out = self.run_fixture_tests()
        self.assertEqual(code, 1, out)
        self.passes("collect_run_summary.py", "record", self.spec, "red", "--task", "T01", "--test",
                    "tests/test_slug.py::test_words", "--output", "FAIL: test_words AssertionError")
        self.passes("loop_gate.py", "check", "commit", "--repo", self.repo)
        tests = self.commit("[001] T01 tests: slug")
        self.passes("check_tests_locked.py", "lock", self.spec, "--repo", self.repo, "--task", "T01", "--commit", tests)
        self.record("001 lock")
        self.passes("render_task_extract.py", self.spec, "--task", "T01")
        write(self.repo, "slug.py", "def slugify(text):\n    return '-'.join(text.lower().split())\n")
        code, out = self.run_fixture_tests()
        self.assertEqual(code, 0, out)
        plan = os.path.join(self.spec, "plan.md")
        self.passes("quick_build.py", "check", self.spec, "--repo", self.repo, "--base", base)
        self.passes("check_sizing.py", plan, "T01", "--base", base, "--repo", self.repo)
        self.passes("check_new_dependencies.py", plan, "--task", "T01", "--base", base, "--repo", self.repo)
        self.passes("select_checks.py", "diff", "--base", base, "--repo", self.repo, "--plan", plan, "--task", "T01")
        self.passes("loop_gate.py", "check", "commit", "--repo", self.repo)
        self.commit("[001] T01: slug")
        self.passes("quick_record.py", "trigger", self.spec, "--repo", self.repo, "--base", base)
        self.passes("quick_record.py", "check-pr", self.spec, "--head", "HEAD", "--repo", self.repo)
        self.assertEqual([line for line in self.pr() if "quick path" in line], [], self.pr())


if __name__ == "__main__":
    unittest.main()
