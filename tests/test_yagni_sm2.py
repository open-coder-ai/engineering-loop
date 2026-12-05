"""Tests for YAGNI SM2: task line counts and dependency manifests checked against the plan."""
import os
import sys
import tempfile
import time
import unittest

from helpers import SCRIPTS, RepoCase, run_script, write

sys.path.insert(0, SCRIPTS)


def task_row(text, task="T01"):
    """Return the cells of the task's row in run-summary.md."""
    line = next(line for line in text.splitlines() if line.startswith(f"| {task} |"))
    return [cell.strip() for cell in line.strip("|").split("|")]


class RunSummaryLineCounts(RepoCase):
    """collect_run_summary.py records lines added and removed by a task's commits."""

    def setUp(self):
        """Create a spec folder outside the production repo."""
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.spec_dir = os.path.join(folder.name, "001-export")
        write(self.spec_dir, "spec.md", "# Spec 001: Export\n")

    def record_task(self, commit):
        """Record the build agent and one task event, returning the task event's result."""
        for kind in ("start", "agent"):
            code, out, err = run_script(
                "collect_run_summary.py", "record", self.spec_dir, kind, "--stage", "build",
                "--agent", "implementer-agent", "--task", "T01",
            )
            self.assertEqual(code, 0, out + err)
        return run_script(
            "collect_run_summary.py", "record", self.spec_dir, "task", "--task", "T01", "--path", "small",
            "--declared", "2", "--actual", "2", "--commit", commit, "--repo", self.repo,
        )

    def summary(self):
        """Write and read run-summary.md."""
        code, out, err = run_script("collect_run_summary.py", "write", self.spec_dir)
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(self.spec_dir, "run-summary.md"), encoding="utf-8") as handle:
            return handle.read()

    def test_lines_added_and_removed_are_counted_separately_for_code_and_tests(self):
        write(self.repo, "src/old.py", "one\ntwo\n")
        write(self.repo, "tests/test_old.py", "old\n")
        self.commit("starting point")
        os.remove(os.path.join(self.repo, "src/old.py"))
        os.remove(os.path.join(self.repo, "tests/test_old.py"))
        write(self.repo, "src/new.py", "one\ntwo\nthree\n")
        write(self.repo, "tests/test_new.py", "one\ntwo\n")
        commit = self.commit("task work")

        code, out, err = self.record_task(commit)
        self.assertEqual(code, 0, out + err)
        text = self.summary()
        self.assertIn("Code lines added / removed", text)
        self.assertIn("Test lines added / removed", text)
        self.assertEqual(task_row(text)[1:], ["small", "2 / 2", "3 / 2", "2 / 1", "0", commit])

    def test_a_commit_that_cannot_be_diffed_is_unmeasured_not_zero(self):
        missing = "0" * 40
        code, out, err = self.record_task(missing)
        self.assertEqual(code, 0, out + err)
        row = task_row(self.summary())
        self.assertEqual((row[3], row[4]), ("unmeasured", "unmeasured"))


class DependencyManifests(RepoCase):
    """select_checks.py diff refuses an added package its task and approach do not name."""

    def setUp(self):
        """Put the plan outside the production repo and isolate the loop configuration."""
        super().setUp()
        write(self.repo, "package.json", "{}\n")
        self.base = self.commit("an empty dependency manifest")
        self.specs, self.project = self.specs_repo()
        self.env = {"ENGINEERING_LOOP_SPECS": "", "ENGINEERING_LOOP_HOME": os.path.join(self.specs, ".none")}

    def plan_for(self, path, package=None):
        """Write a plan whose approach names package only when one is given."""
        mention = f"Use `{package}` for the export work." if package else "Use no new dependency."
        text = f"""# Plan 001: Export

## Approach
### 2.1 Dependency choice
{mention}

## Tasks
### T01: dependency
- Requirements: R1 · Approach sections: [2.1] · After: none
- Do: add the dependency the approach names
- Done when: tests pass
- Test files: none · Interfaces: none
- Sizing: files [1: {path}] · module [.] · public interface [no] · data or migration [no] · config or CI [no] → [small]
- Risk: normal · Checks: dependencies
"""
        return write(self.project, "001-export/plan.md", text)

    def diff(self):
        """Run the diff check against the working tree."""
        return run_script(
            "select_checks.py", "diff", "--base", self.base, "--repo", self.repo,
            "--plan", os.path.join(self.project, "001-export/plan.md"), "--task", "T01", env=self.env,
        )

    def test_an_added_package_the_plan_does_not_name_is_refused(self):
        self.plan_for("package.json", "named-package")
        write(self.repo, "package.json", '{"dependencies": {"other-package": "1.0.0"}}\n')
        code, out, err = self.diff()
        self.assertEqual(code, 1, out + err)
        self.assertIn("UNDECLARED dependency in package.json: other-package is not named in the plan for T01", out)

    def test_an_added_package_the_approach_names_passes(self):
        self.plan_for("package.json", "named-package")
        write(self.repo, "package.json", '{"dependencies": {"named-package": "1.0.0"}}\n')
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("dependency check: every added package is named in T01", out)

    def test_a_manifest_with_no_added_package_passes(self):
        self.plan_for("package.json", "named-package")
        write(self.repo, "package.json", '{"scripts": {"test": "true"}}\n')
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("dependency check: every added package is named in T01", out)

    def test_a_removed_package_passes_even_when_the_plan_does_not_name_it(self):
        write(self.repo, "package.json", '{"dependencies": {"old-package": "1.0.0"}}\n')
        self.base = self.commit("a package already present")
        self.plan_for("package.json")
        write(self.repo, "package.json", "{}\n")
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("dependency check: every added package is named in T01", out)

    def test_a_manifest_that_cannot_be_parsed_is_refused_as_cannot_check(self):
        self.plan_for("package.json", "named-package")
        write(self.repo, "package.json", '{"dependencies": \n')
        code, out, err = self.diff()
        self.assertEqual(code, 2, out + err)
        self.assertIn("dependency check CANNOT CHECK package.json:", out)
        self.assertNotIn("Traceback", out + err)

    def test_a_hostile_manifest_neither_crashes_nor_hangs_the_check(self):
        huge = "{" + " " * 1000001 + "}"
        deep = '{"dependencies": ' + '{"x": ' * 100 + "0" + "}" * 100 + "}\n"
        invalid_utf8 = b'{"dependencies": {"named-package": "\xff"}}\n'
        for name, content in (("huge", huge), ("deeply nested", deep), ("invalid UTF-8", invalid_utf8)):
            with self.subTest(name=name):
                self.plan_for("package.json", "named-package")
                path = os.path.join(self.repo, "package.json")
                if isinstance(content, bytes):
                    with open(path, "wb") as handle:
                        handle.write(content)
                else:
                    write(self.repo, "package.json", content)
                started = time.monotonic()
                code, out, err = self.diff()
                elapsed = time.monotonic() - started
                self.assertLess(elapsed, 5, name)
                self.assertEqual(code, 2, out + err)
                self.assertIn("dependency check CANNOT CHECK package.json:", out)
                self.assertNotIn("Traceback", out + err)
                os.remove(path)
                self.git("restore", "--source=HEAD", "--", "package.json")

    def test_each_manifest_format_is_parsed_in_its_own_format(self):
        cases = (
            ("requirements.txt", "named-package", "named-package[extra]>=1.0  # comment\n"),
            ("requirements-prod.txt", "named-package", "named-package==1.0\n"),
            ("pyproject.toml", "named-package", '[project]\ndependencies = ["named-package>=1.0"]\n'),
            ("go.mod", "named-package", "module example.com/x\n\nrequire named-package v1.0.0\n"),
            ("Cargo.toml", "named-package", '[dependencies]\nnamed-package = "1"\n'),
            ("Gemfile", "named-package", "gem 'named-package', '~> 1.0'\n"),
            (
                "pom.xml",
                "named-group:named-package",
                ("<project><dependencies><dependency><groupId>named-group</groupId>"
                 "<artifactId>named-package</artifactId><version>1</version></dependency></dependencies></project>\n"),
            ),
            (
                "build.gradle", "named-group:named-package",
                "dependencies {\n    implementation 'named-group:named-package:1.0'\n}\n",
            ),
        )
        import check_dependencies
        for path, package, text in cases:
            with self.subTest(path=path):
                self.assertEqual(check_dependencies.parse_dependencies(path, text), {package})
        deep = "[" + ".".join(["a"] * 1500) + ".dependencies]\nnamed-package = \"1\"\n"
        self.assertEqual(check_dependencies.parse_dependencies("Cargo.toml", deep), {"named-package"})
        self.assertEqual(
            check_dependencies.parse_dependencies("Gemfile", "gemspec\ngem 'named-package'\n"), {"named-package"})

    def test_a_plan_may_name_the_version_but_a_longer_package_name_does_not_count(self):
        import check_dependencies
        self.assertTrue(check_dependencies.plan_names("package.json", "named-package", "Use named-package@1.0."))
        self.assertTrue(check_dependencies.plan_names("build.gradle", "group:artifact", "Use group:artifact:1.0."))
        self.assertFalse(check_dependencies.plan_names("package.json", "scope/pkg", "Use @scope/pkg."))
        self.assertFalse(check_dependencies.plan_names("package.json", "named-package", "Use named-package-evil."))
        self.assertTrue(check_dependencies.plan_names("requirements", "named-package", "Use named_package."))
        self.assertFalse(check_dependencies.plan_names("requirements", "named-package", "Use named-package.evil."))

    def test_package_json_reads_dependencies_and_dev_dependencies(self):
        import check_dependencies
        text = '{"dependencies": {"one": "1"}, "devDependencies": {"two": "2"}}\n'
        self.assertEqual(check_dependencies.parse_dependencies("package.json", text), {"one", "two"})


if __name__ == "__main__":
    unittest.main()
