"""Tests for YAGNI SM2: task line counts and dependency manifests checked against the plan."""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, SYMLINKS, RepoCase, run_script, write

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
        started = time.monotonic()
        with self.assertRaises(check_dependencies.CannotCheck):
            check_dependencies.parse_dependencies("Cargo.toml", deep)
        self.assertLess(time.monotonic() - started, 5)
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

    def test_gradle_project_references_and_catalog_aliases_are_not_packages(self):
        import check_dependencies
        project_text = "dependencies {\n    api project(':z')\n}\n"
        notes = []
        self.assertEqual(check_dependencies.parse_dependencies("build.gradle", project_text, notes), set())
        self.assertEqual(notes, [])
        alias_text = "dependencies {\n    implementation libs.foo.bar\n}\n"
        self.assertEqual(check_dependencies.parse_dependencies("build.gradle", alias_text, notes), set())
        self.assertIn("version-catalog alias libs.foo.bar (the package is declared in libs.versions.toml)", notes)
        external = "dependencies {\n    implementation 'group:artifact:1.0'\n}\n"
        self.assertEqual(check_dependencies.parse_dependencies("build.gradle", external), {"group:artifact"})

    def test_a_gradle_catalog_alias_is_reported_and_does_not_fail(self):
        self.plan_for("build.gradle")
        write(self.repo, "build.gradle", "dependencies {\n    implementation libs.foo\n}\n")
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("not checked: version-catalog alias libs.foo (the package is declared in libs.versions.toml)", out)

    def test_manifests_in_test_paths_are_not_checked(self):
        self.plan_for("tests/fixtures/package.json")
        write(self.repo, "tests/fixtures/package.json", '{"dependencies": {"other-package": "1.0.0"}}\n')
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("UNDECLARED dependency", out)
        os.remove(os.path.join(self.repo, "tests", "fixtures", "package.json"))
        self.plan_for("tests/requirements.txt")
        write(self.repo, "tests/requirements.txt", "other-package==1.0\n")
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("UNDECLARED dependency", out)

    def test_python_package_names_are_compared_in_pep_503_normal_form_without_extras(self):
        write(self.repo, "requirements.txt", "Foo_Bar==1.0\nproj==1.0\n")
        self.base = self.commit("the Python packages already present")
        self.plan_for("requirements.txt")
        write(self.repo, "requirements.txt", "foo-bar[extra]==1.0\nproj[x]==1.0\n")
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        write(self.repo, "requirements.txt", "foo-bar[extra]==1.0\nproj[x]==1.0\nother-package==1.0\n")
        code, out, err = self.diff()
        self.assertEqual(code, 1, out + err)
        self.assertIn("UNDECLARED dependency in requirements.txt: other-package", out)

    def test_requirements_local_paths_editable_paths_and_includes_are_not_false_blocks(self):
        write(self.repo, "requirements.txt", "")
        self.base = self.commit("an empty requirements file")
        self.plan_for("requirements.txt")
        write(self.repo, "requirements.txt", "\ufeff.\n./pkg\n.[socks]\n-r other.txt\n-e .\n")
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        notes = [line for line in out.splitlines() if line.startswith("not checked:")]
        self.assertEqual(len(notes), 5, out)
        write(self.repo, "requirements.txt", "other-package==1.0\n")
        code, out, err = self.diff()
        self.assertEqual(code, 1, out + err)
        self.assertIn("UNDECLARED dependency in requirements.txt: other-package", out)

    def test_gemfile_parenthesized_dynamic_and_gemspec_forms_are_not_false_blocks(self):
        import check_dependencies
        notes = []
        text = 'gem("named-package", require: false)\ngem gem_name\ngemspec\n'
        self.assertEqual(check_dependencies.parse_dependencies("Gemfile", text, notes), {"named-package"})
        self.assertTrue(any("Gemfile gem line gem gem_name" in note for note in notes), notes)
        self.assertTrue(any("gemspec" in note for note in notes), notes)

    def test_gradle_group_name_scan_stays_linear_on_hostile_one_mb_lines(self):
        import check_dependencies
        shapes = (
            ("one long line", "implementation " + "group: 'x' " * 100000),
            ("many spaces", "implementation " + ("group" + " " * 40 + ": 'x' ") * 20000),
            ("nested quotes", "implementation " + ("group: 'x'" + "'\"" * 20 + " ") * 20000),
        )
        for name, line in shapes:
            with self.subTest(name=name):
                self.assertGreater(len(line), 1000000)
                started = time.monotonic()
                check_dependencies.gradle_package(line)
                self.assertLess(time.monotonic() - started, 1, name)

    def test_python_plan_name_checks_do_not_rescan_the_plan_for_every_package(self):
        import check_dependencies
        plan = "Use a package. " + "filler words " * 12000
        self.assertGreater(len(plan), 100000)
        started = time.monotonic()
        for number in range(2000):
            check_dependencies.python_plan_names(f"package-{number}", plan)
        self.assertLess(time.monotonic() - started, 2)

    def test_toml_without_tomllib_reports_not_checked_and_claims_no_package_set(self):
        import check_dependencies
        files = ["pyproject.toml", "Cargo.toml"]
        with mock.patch.object(check_dependencies, "tomllib", None), \
                mock.patch.object(check_dependencies, "bytes_at_revision", return_value=b""), \
                mock.patch.object(check_dependencies, "bytes_in_worktree", return_value=b"[project]\ndependencies=[]\n"):
            undeclared, cannot, checked, notes = check_dependencies.check_manifests(
                "repo", "base", None, files, "## Tasks\n", "T01")
        self.assertEqual((undeclared, cannot, checked), ([], [], []))
        self.assertIn("pyproject.toml: needs Python 3.11+ (no TOML parser here)", notes)
        self.assertIn("Cargo.toml: needs Python 3.11+ (no TOML parser here)", notes)

    def test_toml_without_tomllib_prints_not_checked_exits_zero_and_claims_no_set(self):
        import contextlib
        import io

        import check_dependencies
        import select_checks
        self.plan_for("pyproject.toml")
        write(self.repo, "pyproject.toml", '[project]\ndependencies = ["other-package"]\n')
        output = io.StringIO()
        argv = [
            "diff", "--base", self.base, "--repo", self.repo,
            "--plan", os.path.join(self.project, "001-export/plan.md"), "--task", "T01",
        ]
        with mock.patch.dict(os.environ, self.env), mock.patch.object(check_dependencies, "tomllib", None), \
                contextlib.redirect_stdout(output):
            code = select_checks.main(argv)
        out = output.getvalue()
        self.assertEqual(code, 0, out)
        self.assertIn("not checked: pyproject.toml: needs Python 3.11+ (no TOML parser here)", out)
        self.assertNotIn("dependency check: every added package is named", out)
        self.assertNotIn("CANNOT CHECK", out)

    def test_tomllib_reads_declaring_sections_or_marks_them_not_checked(self):
        import check_dependencies
        pyproject = """[build-system]
requires = ["build-requirement"]

[project]
dependencies = ["project-requirement"]

[project.optional-dependencies]
test = ["optional-requirement"]

[dependency-groups]
dev = ["group-requirement"]

[tool.poetry.dependencies]
python = "^3.9"
poetry-requirement = "^1"

[tool.poetry.dependencies.subtable-requirement]
version = "^1"

[tool.poetry.dev-dependencies]
legacy-dev-requirement = "^1"

[tool.poetry.group.test.dependencies]
poetry-group-requirement = "*"

[tool.uv]
dev-dependencies = ["uv-dev-requirement"]

[tool.pdm.dev-dependencies]
test = ["pdm-dev-requirement"]
"""
        self.assertEqual(
            check_dependencies.parse_dependencies("pyproject.toml", pyproject, []),
            {"build-requirement", "project-requirement", "optional-requirement", "group-requirement",
             "poetry-requirement", "subtable-requirement", "legacy-dev-requirement", "poetry-group-requirement",
             "uv-dev-requirement", "pdm-dev-requirement"})
        inline = '[tool.poetry]\ndependencies = { inline-requirement = "^1", python = "^3" }\n'
        self.assertEqual(check_dependencies.parse_dependencies("pyproject.toml", inline, []), {"inline-requirement"})
        cargo = """[dependencies]
renamed = { package = "real-crate", version = "1" }

[target.x86_64-unknown-linux-gnu]
dependencies = { target-crate = "1" }

[target.'cfg(windows)'.dependencies]
cfg-crate = "1"
"""
        self.assertEqual(
            check_dependencies.parse_dependencies("Cargo.toml", cargo, []),
            {"real-crate", "target-crate", "cfg-crate"})

    def test_package_json_reads_peer_optional_and_npm_alias_targets(self):
        import check_dependencies
        text = ('{"dependencies": {"alias": "npm:real-package@1", "plain": "1"},'
                '"peerDependencies": {"peer-package": "1"},'
                '"optionalDependencies": {"optional-package": "1"}}\n')
        self.assertEqual(
            check_dependencies.parse_dependencies("package.json", text),
            {"real-package", "plain", "peer-package", "optional-package"})
        scoped = '{"dependencies": {"alias": "npm:@scope/real-package@1"}}\n'
        self.assertEqual(check_dependencies.parse_dependencies("package.json", scoped), {"@scope/real-package"})

    def test_unparsed_manifests_and_lockfiles_are_not_silent(self):
        import check_dependencies
        files = [
            "build.gradle.kts", "package-lock.json", "yarn.lock", "poetry.lock", "Cargo.lock",
            "go.sum", "Gemfile.lock", "pnpm-lock.yaml", "uv.lock", "pdm.lock", "libs.versions.toml",
        ]
        undeclared, cannot, checked, notes = check_dependencies.check_manifests(
            "repo", "base", None, files, "## Tasks\n", "T01")
        self.assertEqual((undeclared, cannot, checked), ([], [], []))
        for path in files:
            with self.subTest(path=path):
                self.assertTrue(any(note.startswith(path + ": ") for note in notes), notes)

    def test_a_lockfile_only_change_reports_not_checked_and_exits_zero(self):
        self.plan_for("package-lock.json")
        write(self.repo, "package-lock.json", '{"packages": {"node_modules/other-package": {}}}\n')
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("not checked: package-lock.json:", out)
        self.assertNotIn("dependency check: every added package is named", out)

    def test_a_gradle_kotlin_dsl_change_reports_not_checked_and_exits_zero(self):
        self.plan_for("build.gradle.kts")
        write(self.repo, "build.gradle.kts", 'dependencies { implementation("group:artifact:1") }\n')
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertIn("not checked: build.gradle.kts:", out)
        self.assertNotIn("dependency check: every added package is named", out)

    def test_gemfile_gem_without_whitespace_is_read(self):
        import check_dependencies
        self.assertEqual(check_dependencies.parse_dependencies("Gemfile", "gem'named-package'\n"), {"named-package"})
        notes = []
        self.assertEqual(check_dependencies.parse_dependencies("Gemfile", "gem variable_name\n", notes), set())
        self.assertTrue(any("Gemfile gem line" in note for note in notes), notes)

    def test_go_replace_and_quoted_module_paths_are_not_silent(self):
        import check_dependencies
        notes = []
        text = 'module example.com/x\n\nrequire "quoted.example/module" v1.0.0\nreplace example.com/old => example.com/new v1.0.0\n'
        self.assertEqual(check_dependencies.parse_dependencies("go.mod", text, notes), set())
        self.assertTrue(any("go.mod: quoted module paths" in note for note in notes), notes)
        self.assertTrue(any("go.mod: replace directives" in note for note in notes), notes)

    def test_pom_property_coordinates_are_not_silent(self):
        import check_dependencies
        notes = []
        text = ("<project><dependencies><dependency><groupId>${group.prop}</groupId>"
                "<artifactId>artifact</artifactId></dependency></dependencies></project>\n")
        self.assertEqual(check_dependencies.parse_dependencies("pom.xml", text, notes), set())
        self.assertTrue(any("pom.xml: property dependency coordinate" in note for note in notes), notes)

    def test_valid_requirement_shapes_that_are_not_named_are_not_refused(self):
        self.plan_for("requirements.txt")
        write(self.repo, "requirements.txt", "")
        self.base = self.commit("an empty requirements file")
        lines = (
            "git+https://example.invalid/owner/repo.git\n"
            ".[test] --pre\n"
            "https://example.invalid/packages/other_package-1.0-py3-none-any.whl\n"
        )
        write(self.repo, "requirements.txt", lines)
        code, out, err = self.diff()
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("CANNOT CHECK", out)
        self.assertIn("not checked: requirements.txt: requirement line git+https://example.invalid/owner/repo.git", out)
        self.assertIn(
            "not checked: requirements.txt: requirement line "
            "https://example.invalid/packages/other_package-1.0-py3-none-any.whl", out)
        self.assertGreaterEqual(len([line for line in out.splitlines() if line.startswith("not checked:")]), 2, out)
        self.assertNotIn("dependency check: every added package is named", out)

    def test_bounded_name_checks_stay_linear_on_a_large_plan(self):
        import check_dependencies
        plan = "a" * 500000
        self.assertEqual(len(plan), 500000)
        started = time.monotonic()
        for number in range(5000):
            check_dependencies.bounded_name(plan, "a" * (1 + number % 20))
        self.assertLess(time.monotonic() - started, 2)

    def test_manifest_count_cap_marks_the_rest_without_failing(self):
        import check_dependencies
        files = [f"m{number:03}/package.json" for number in range(201)]
        with mock.patch.object(check_dependencies, "bytes_at_revision", return_value=None), \
                mock.patch.object(check_dependencies, "bytes_in_worktree", return_value=b'{"dependencies":{}}\n'):
            result = check_dependencies.check_manifests("repo", "base", None, files, "## Tasks\n", "T01")
        undeclared, cannot, checked, notes = result
        self.assertEqual((undeclared, cannot), ([], []))
        self.assertLessEqual(len(checked), 200)
        self.assertIn("limit", notes)

    def test_manifest_total_bytes_cap_marks_the_rest_without_failing(self):
        import check_dependencies
        files = [f"m{number}/package.json" for number in range(10)]
        payload = b'{"dependencies":{}}' + b" " * 950000
        with mock.patch.object(check_dependencies, "bytes_at_revision", return_value=None), \
                mock.patch.object(check_dependencies, "bytes_in_worktree", return_value=payload):
            result = check_dependencies.check_manifests("repo", "base", None, files, "## Tasks\n", "T01")
        undeclared, cannot, checked, notes = result
        self.assertEqual((undeclared, cannot), ([], []))
        self.assertLess(len(checked), len(files))
        self.assertIn("limit", notes)

    @SYMLINKS
    def test_a_symlinked_parent_directory_is_refused_in_worktree_mode(self):
        write(self.repo, "deps/package.json", "{}\n")
        self.base = self.commit("a real manifest directory")
        self.plan_for("deps/package.json")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write(folder.name, "package.json", '{"dependencies": {"outside-package": "1"}}\n')
        os.remove(os.path.join(self.repo, "deps", "package.json"))
        os.rmdir(os.path.join(self.repo, "deps"))
        os.symlink(folder.name, os.path.join(self.repo, "deps"), target_is_directory=True)
        code, out, err = self.diff()
        self.assertEqual(code, 2, out + err)
        self.assertIn("dependency check CANNOT CHECK deps/package.json:", out)
        self.assertIn("symlink", out)


if __name__ == "__main__":
    unittest.main()
