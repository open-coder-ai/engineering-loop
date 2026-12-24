"""Tests for check_tool_configs.py: a lint, formatter or type-checker config changed without a plan task declaring it."""
import json
import os
import stat
import subprocess
import sys
import time
from unittest import mock

from helpers import SCRIPTS, RepoCase, run_script, write

sys.path.insert(0, SCRIPTS)
import check_tool_configs

PLAN = """# Plan 001: Export

## Tasks
### T01: export
- Sizing: files [{count}: {files}] · module [src] · public interface [no] · data or migration [no] · config or CI [no] → [small]
"""
PYPROJECT = '[project]\nname = "x"\n\n[tool.ruff]\nline-length = 100\n\n[tool.mypy]\nstrict = true\n'
PACKAGE = '{"name": "x", "scripts": {"test": "t"}, "eslintConfig": {"rules": {"no-undef": "error"}}}\n'
SETUP_CFG = "[metadata]\nname = x\n\n[flake8]\nmax-line-length = 100\n# a comment\n\n[mypy-foo.*]\nignore_errors = False\n"


class ToolConfigs(RepoCase):
    """check_tool_configs.py over a repo with config files and a plan beside it."""

    def setUp(self):
        """Commit one of each shared file so a change has a prior version."""
        super().setUp()
        write(self.repo, "pyproject.toml", PYPROJECT)
        write(self.repo, "package.json", PACKAGE)
        write(self.repo, "setup.cfg", SETUP_CFG)
        write(self.repo, ".eslintrc.json", '{"rules": {}}\n')
        write(self.repo, "src/app.py", "x = 1\n")
        self.base = self.commit("configs")
        self.plan = os.path.join(self.repo, "..", "plan-" + os.path.basename(self.repo) + ".md")
        self.addCleanup(lambda: os.path.exists(self.plan) and os.remove(self.plan))

    def check(self, declared=("src/app.py",), *extra, head=False):
        """Write the plan declaring these files and run the check; return (code, output)."""
        with open(self.plan, "w", encoding="utf-8") as handle:
            handle.write(PLAN.format(count=len(declared), files=", ".join(declared)))
        arguments = [self.plan, "T01", "--base", self.base, "--repo", self.repo, *extra]
        if head:
            arguments += ["--head", self.commit("task")]
        code, out, err = run_script("check_tool_configs.py", *arguments)
        return code, out + err

    def assert_refused(self, declared, path, head=False):
        """The check refuses, names the file and says how to fix it."""
        code, out = self.check(declared, head=head)
        self.assertEqual(code, 1, out)
        self.assertIn("REFUSED", out)
        self.assertIn(f"- {path}:", out)
        self.assertIn("add it to a plan task, or leave it", out)

    def test_a_new_mark_that_hides_source_is_a_finding_even_when_declared(self):
        for text in ("src/** -diff\n", "*.py binary\n", "[attr]quiet -diff\nsrc/*.py quiet\n", "*.go -diff\n"):
            for head in (False, True):
                with self.subTest(text=text, head=head):
                    write(self.repo, ".gitattributes", text)
                    code, out = self.check((".gitattributes",), head=head)
                    self.assertEqual(code, 1, out)
                    self.assertIn("has git show source as binary", out)
                    if head:
                        self.git("reset", "-q", "--hard", self.base)

    def test_a_mark_on_images_lock_and_generated_files_and_an_old_mark_pass(self):
        write(self.repo, ".gitattributes", "src/** -diff\n")
        self.base = self.commit("marked long ago")
        write(self.repo, ".gitattributes", "src/** -diff\n*.png binary\n*-lock.json -diff\npnpm-lock.yaml -diff\n"
              "*.min.js -diff\n*.doc diff=doc\n* text=auto\n")
        for head in (False, True):
            code, out = self.check((".gitattributes",), head=head)
            self.assertEqual(code, 0, out)

    def test_an_undeclared_edit_of_a_listed_file_is_refused(self):
        write(self.repo, ".eslintrc.json", '{"rules": {"no-undef": "off"}}\n')
        self.assert_refused(("src/app.py",), ".eslintrc.json")

    def test_the_same_edit_is_refused_between_two_commits(self):
        write(self.repo, ".eslintrc.json", '{"rules": {"no-undef": "off"}}\n')
        self.assert_refused(("src/app.py",), ".eslintrc.json", head=True)

    def test_a_declared_edit_of_a_listed_file_passes(self):
        write(self.repo, ".eslintrc.json", '{"rules": {"no-undef": "off"}}\n')
        code, out = self.check(("src/app.py", ".eslintrc.json"))
        self.assertEqual(code, 0, out)
        self.assertIn("tool configs T01: pass", out)

    def test_a_new_listed_file_is_refused_unless_declared(self):
        write(self.repo, "ruff.toml", "line-length = 100\n")
        self.assert_refused(("src/app.py",), "ruff.toml")
        code, out = self.check(("src/app.py", "ruff.toml"))
        self.assertEqual(code, 0, out)

    def test_deleting_a_listed_file_is_refused_unless_declared(self):
        os.remove(os.path.join(self.repo, ".eslintrc.json"))
        self.assert_refused(("src/app.py",), ".eslintrc.json")
        code, out = self.check(("src/app.py", ".eslintrc.json"))
        self.assertEqual(code, 0, out)

    def test_a_pyproject_edit_outside_the_listed_tables_passes(self):
        write(self.repo, "pyproject.toml", PYPROJECT.replace('name = "x"', 'name = "x"\nversion = "2"'))
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_a_pyproject_edit_inside_a_listed_table_is_refused_and_names_it(self):
        write(self.repo, "pyproject.toml", PYPROJECT.replace("strict = true", "strict = false"))
        self.assert_refused(("src/app.py",), "pyproject.toml")
        self.assertIn("tool.mypy", self.check(("src/app.py",))[1])
        code, out = self.check(("src/app.py", "pyproject.toml"))
        self.assertEqual(code, 0, out)

    def test_a_new_pyproject_with_no_listed_table_passes_and_with_one_is_refused(self):
        os.remove(os.path.join(self.repo, "pyproject.toml"))
        self.commit("no pyproject")
        self.base = self.git("rev-parse", "HEAD")
        write(self.repo, "pyproject.toml", '[project]\nname = "y"\n')
        self.assertEqual(self.check()[0], 0)
        write(self.repo, "pyproject.toml", '[project]\nname = "y"\n[tool.ruff]\nline-length = 9\n')
        self.assert_refused(("src/app.py",), "pyproject.toml")

    def test_package_json_counts_only_its_config_keys(self):
        write(self.repo, "package.json", PACKAGE.replace('"test": "t"', '"test": "t", "build": "b"'))
        self.assertEqual(self.check()[0], 0)
        write(self.repo, "package.json", PACKAGE.replace('"error"', '"off"'))
        self.assert_refused(("src/app.py",), "package.json")

    def test_setup_cfg_counts_only_its_tool_sections_and_ignores_comments(self):
        write(self.repo, "setup.cfg", SETUP_CFG.replace("name = x", "name = z").replace("# a comment", "# other"))
        self.assertEqual(self.check()[0], 0)
        write(self.repo, "setup.cfg", SETUP_CFG.replace("= 100", "= 300"))
        self.assert_refused(("src/app.py",), "setup.cfg")
        write(self.repo, "setup.cfg", SETUP_CFG.replace("ignore_errors = False", "ignore_errors = True"))
        self.assert_refused(("src/app.py",), "setup.cfg")

    def test_a_look_alike_name_and_an_ordinary_file_pass(self):
        for name in ("tsconfig.txt", "eslintrc.md", "src/ruff_helper.py", "docs/mypy.ini.md"):
            write(self.repo, name, "changed\n")
        self.assertEqual(self.check()[0], 0)

    def test_a_listed_file_in_a_subfolder_counts_by_its_name(self):
        write(self.repo, "web/tsconfig.build.json", "{}\n")
        self.assert_refused(("src/app.py",), "web/tsconfig.build.json")

    def test_a_listed_file_whose_bytes_did_not_change_passes(self):
        write(self.repo, ".eslintrc.json", '{"rules": {}}\n')
        write(self.repo, "src/app.py", "x = 2\n")
        self.assertEqual(self.check()[0], 0)

    def test_a_changed_listed_pyproject_that_does_not_parse_is_exit_2_never_a_pass(self):
        write(self.repo, "pyproject.toml", "[tool.ruff\nbroken")
        code, out = self.check()
        self.assertEqual(code, 2, out)
        self.assertIn("cannot check pyproject.toml", out)

    def test_a_task_that_is_not_in_the_plan_is_exit_2(self):
        with open(self.plan, "w", encoding="utf-8") as handle:
            handle.write(PLAN.format(count=1, files="src/app.py"))
        code, _, _ = run_script("check_tool_configs.py", self.plan, "T09", "--base", self.base, "--repo", self.repo)
        self.assertEqual(code, 2)

    def test_a_monorepo_dependency_bump_in_201_pyprojects_is_not_a_cannot_check(self):
        for number in range(201):
            write(self.repo, f"pkg{number}/pyproject.toml", '[project]\nname = "p"\n')
        self.base = self.commit("packages")
        for number in range(201):
            write(self.repo, f"pkg{number}/pyproject.toml", '[project]\nname = "p"\ndependencies = ["a"]\n')
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_refusals_are_all_counted_and_only_twenty_are_shown(self):
        for number in range(205):
            write(self.repo, f"cfg{number}/.flake8", "[flake8]\n")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("185 more files not shown (205 in all)", out)
        self.assertNotIn("cannot check more than", out)

    def test_past_the_read_cap_the_rest_is_reported_not_checked_never_read(self):
        for number in range(8):
            write(self.repo, f"cfg{number}/pyproject.toml", '[project]\nname = "p"\n')
        self.base = self.commit("packages")
        for number in range(8):
            write(self.repo, f"cfg{number}/pyproject.toml", '[project]\nname = "q"\n')
        with open(self.plan, "w", encoding="utf-8") as handle:
            handle.write(PLAN.format(count=1, files="src/app.py"))
        names, sections, skip = check_tool_configs.load_configs(check_tool_configs.CONFIGS_FILE)
        files = check_tool_configs.changes(self.repo, self.base, None)
        with mock.patch.object(check_tool_configs, "MAX_LISTED_FILES", 3):
            refused, cannot, read = check_tool_configs.check(self.repo, self.base, None, files, set(), names, sections,
                                                             skip)
        self.assertEqual((refused, read), ([], 3))
        self.assertIn("more than 3 listed config files", cannot[0])

    def test_a_listed_file_in_a_blobless_clone_never_runs_the_repos_fetch_command(self):
        origin = os.path.join(os.path.dirname(self.repo), "origin-" + os.path.basename(self.repo))
        marker = os.path.join(os.path.dirname(self.repo), "marker-" + os.path.basename(self.repo))
        self.addCleanup(lambda: os.path.exists(marker) and os.remove(marker))
        subprocess.run(["git", "clone", "-q", "--bare", self.repo, origin], check=True)
        self.addCleanup(lambda: subprocess.run(["rm", "-r", origin], check=False))
        self.git("config", "uploadpack.allowFilter", "true", repo=origin)
        self.git("config", "uploadpack.allowAnySHA1InWant", "true", repo=origin)
        write(self.repo, "ruff.toml", "line-length = 100\n")
        old = self.commit("ruff")
        write(self.repo, "ruff.toml", "line-length = 300\n")
        self.commit("weaker")
        self.git("push", "-q", origin, "HEAD:refs/heads/main")
        clone = os.path.join(os.path.dirname(self.repo), "clone-" + os.path.basename(self.repo))
        self.addCleanup(lambda: subprocess.run(["rm", "-r", clone], check=False))
        subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--no-local", "file://" + origin, clone], check=True)
        script = os.path.join(os.path.dirname(self.repo), "uploadpack-" + os.path.basename(self.repo))
        write(os.path.dirname(script), os.path.basename(script), f'#!/bin/sh\ntouch "{marker}"\nexec git upload-pack "$@"\n')
        os.chmod(script, os.stat(script).st_mode | stat.S_IXUSR)
        self.addCleanup(lambda: os.remove(script))
        self.git("config", "remote.origin.uploadpack", script, repo=clone)
        with open(self.plan, "w", encoding="utf-8") as handle:
            handle.write(PLAN.format(count=1, files="src/app.py"))
        code, out, err = run_script("check_tool_configs.py", self.plan, "T01", "--base", old, "--head", "HEAD",
                                    "--repo", clone, env={"GIT_ALLOW_PROTOCOL": "file"})
        self.assertFalse(os.path.exists(marker), "the repo's uploadpack command ran during a read")
        self.assertEqual(code, 2, out + err)

    def test_the_data_file_is_json_and_every_name_is_lower_case(self):
        with open(os.path.join(SCRIPTS, "tool_configs.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual([name for name in data["names"] if name != name.lower()], [])
        self.assertEqual(sorted(data["sections"]), sorted(name.lower() for name in data["sections"]))

    def test_the_common_weakenings_the_first_list_missed_are_refused(self):
        write(self.repo, "pyproject.toml", PYPROJECT + '\n[tool.pytest.ini_options]\naddopts = "-q"\nmarkers = ["a"]\n'
              '\n[tool.coverage.report]\nfail_under = 90\n\n[tool.bandit]\nskips = []\n')
        write(self.repo, "package.json", PACKAGE[:-2] + ', "jest": {"coverageThreshold": {"global": 80}, "bail": 0}}\n')
        write(self.repo, "pytest.ini", "[pytest]\naddopts = -q\nmarkers = a\n")
        write(self.repo, ".coveragerc", "[report]\nfail_under = 90\n")
        write(self.repo, ".pre-commit-config.yaml", "repos:\n  - repo: x\n    rev: v1\n    hooks:\n      - id: ruff\n"
              "      - id: black\n")
        write(self.repo, "tox.ini", "[tox]\nenvlist = a\n\n[testenv]\ncommands =\n    pytest\n    ruff check\n")
        write(self.repo, "setup.cfg", SETUP_CFG + "\n[tool:pytest]\naddopts = -q\n\n[coverage:report]\nfail_under = 90\n")
        self.base = self.commit("with the extra configs")
        for name, old, new in (
                ("pyproject.toml", "-q", ""), ("pyproject.toml", "90", "10"), ("pyproject.toml", "skips = []", 'skips = ["B101"]'),
                ("package.json", "80", "0"), ("package.json", '"test": "t"', '"test": "t", "lint": "true"'),
                ("pytest.ini", "-q", "-p no:cacheprovider"), (".coveragerc", "90", "10"),
                (".pre-commit-config.yaml", "      - id: black\n", ""),
                ("tox.ini", "    ruff check\n", ""), ("setup.cfg", "addopts = -q", "addopts = "),
                ("setup.cfg", "fail_under = 90", "fail_under = 1")):
            with self.subTest(name=name, new=new):
                path = os.path.join(self.repo, name)
                with open(path, encoding="utf-8") as handle:
                    text = handle.read()
                self.assertIn(old, text, name)
                write(self.repo, name, text.replace(old, new, 1))
                code, out = self.check()
                self.assertEqual(code, 1, name + " " + out)
                self.assertIn(f"- {name}:", out)
                write(self.repo, name, text)

    def test_the_ordinary_changes_to_those_same_files_pass(self):
        write(self.repo, "pyproject.toml", PYPROJECT + '\n[tool.pytest.ini_options]\nmarkers = ["a"]\n')
        write(self.repo, ".pre-commit-config.yaml", "repos:\n  - repo: x\n    rev: v1\n    hooks:\n      - id: ruff\n")
        write(self.repo, "tox.ini", "[tox]\nenvlist = a\n\n[testenv]\ncommands = pytest\n")
        write(self.repo, "package.json", PACKAGE)
        self.base = self.commit("more configs")
        write(self.repo, "pyproject.toml", PYPROJECT + '\n[tool.pytest.ini_options]\nmarkers = ["a", "b"]\n')
        write(self.repo, ".pre-commit-config.yaml", "repos:\n  - repo: x\n    rev: v2\n    hooks:\n      - id: ruff\n"
              "      - id: black\n")
        write(self.repo, "tox.ini", "[tox]\nenvlist = a, b\n\n[testenv]\ncommands = pytest\n")
        write(self.repo, "package.json", PACKAGE.replace('"test": "t"', '"test": "t", "build": "b"'))
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_node_modules_is_skipped_and_every_other_folder_counts(self):
        write(self.repo, "node_modules/x/.flake8", "[flake8]\n")
        self.assertEqual(self.check()[0], 0)
        for name, text in (("docs/ruff.toml", 'ignore = ["ALL"]\n'), ("src/docs/ruff.toml", 'ignore = ["ALL"]\n'),
                           ("examples/app/ruff.toml", "line-length = 1\n"), ("tests/fixtures/ruff.toml", "x = 1\n"),
                           ("examples/app/pyproject.toml", PYPROJECT), ("vendor/lib/tsconfig.json", "{}\n"),
                           ("docs/pyproject.toml", PYPROJECT)):
            with self.subTest(name=name):
                write(self.repo, name, text)
                self.assert_refused(("src/app.py",), name)
                os.remove(os.path.join(self.repo, name))

    def test_a_weakened_nested_pyproject_in_docs_is_refused(self):
        write(self.repo, "docs/pyproject.toml", PYPROJECT)
        self.base = self.commit("docs project")
        write(self.repo, "docs/pyproject.toml", PYPROJECT.replace("100", "9999"))
        self.assert_refused(("src/app.py",), "docs/pyproject.toml")

    def test_formatting_and_comment_only_edits_of_listed_files_pass(self):
        write(self.repo, "ruff.toml", "line-length = 100\n[lint]\nselect = ['E']\n")
        write(self.repo, ".flake8", "[flake8]\nmax-line-length = 100\nignore = E1\n")
        write(self.repo, "tsconfig.json", '{\n  "compilerOptions": {"strict": true}\n}\n')
        write(self.repo, ".eslintrc.yaml", "rules:\n  no-undef: error\n")
        write(self.repo, ".eslintignore", "dist\n")
        self.base = self.commit("configs")
        write(self.repo, "ruff.toml", "# why\nline-length   =   100\n\n[lint]\nselect = [ 'E' ]  # comment\n")
        write(self.repo, ".flake8", "# top\n[flake8]\nmax-line-length=100\n\nignore =   E1\n")
        write(self.repo, "tsconfig.json", '// c\n{"compilerOptions": {"strict": true /* x */}}')
        write(self.repo, ".eslintrc.yaml", "# n\nrules:\n  no-undef: error   \n\n")
        with open(os.path.join(self.repo, ".eslintignore"), "w", encoding="utf-8", newline="") as handle:
            handle.write("dist\r\n")
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.check(head=True)[0], 0)

    def test_a_real_value_change_in_the_same_files_is_still_refused(self):
        write(self.repo, "tsconfig.json", '{"compilerOptions": {"strict": true}}\n')
        write(self.repo, ".flake8", "[flake8]\nmax-line-length = 100\n")
        self.base = self.commit("configs")
        write(self.repo, "tsconfig.json", '{"compilerOptions": {"strict": false}}\n')
        self.assert_refused(("src/app.py",), "tsconfig.json")
        write(self.repo, "tsconfig.json", '{"compilerOptions": {"strict": true}}\n')
        write(self.repo, ".flake8", "[flake8]\nmax-line-length = 300\n")
        self.assert_refused(("src/app.py",), ".flake8")

    def test_a_declared_file_may_be_written_the_way_a_person_writes_it(self):
        write(self.repo, "ruff.toml", "line-length = 100\n")
        write(self.repo, "sub/ruff.toml", "line-length = 100\n")
        for spelling in ("Ruff.toml", "*.toml", "./ruff.toml", "/ruff.toml", "`ruff.toml`", "r*.toml"):
            with self.subTest(spelling=spelling):
                os.remove(os.path.join(self.repo, "sub/ruff.toml"))
                self.assertEqual(self.check(("src/app.py", spelling))[0], 0, spelling)
                write(self.repo, "sub/ruff.toml", "line-length = 100\n")
        self.assertEqual(self.check(("src/app.py", "ruff.toml"))[0], 0)  # a bare name names it in any folder
        write(self.repo, "sub/ruff.toml", "line-length = 1\n")
        self.assertEqual(self.check(("src/app.py", "sub\\ruff.toml", "ruff.toml"))[0], 0)

    def test_a_declaration_of_another_file_or_another_folder_does_not_declare_it(self):
        write(self.repo, "ruff.toml", "line-length = 100\n")
        self.assert_refused(("src/app.py", "other.toml"), "ruff.toml")
        self.assert_refused(("src/app.py", "sub/ruff.toml"), "ruff.toml")
        self.assertNotIn("no declared file", self.check(("src/app.py", "other.toml"))[1])

    def test_a_rename_is_one_change_and_either_path_declares_it(self):
        write(self.repo, "tsconfig.json", "{}\n")
        self.base = self.commit("tsconfig")
        os.rename(os.path.join(self.repo, "tsconfig.json"), os.path.join(self.repo, "tsconfig.base.json"))
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertEqual(out.count("\n- "), 1, out)
        self.assertIn("tsconfig.base.json", out)
        self.assertEqual(self.check(("src/app.py", "tsconfig.base.json"))[0], 0)
        self.assertEqual(self.check(("src/app.py", "tsconfig.json"))[0], 0)

    def test_a_committed_rename_is_one_change_too(self):
        write(self.repo, "tsconfig.json", "{}\n")
        self.base = self.commit("tsconfig")
        os.rename(os.path.join(self.repo, "tsconfig.json"), os.path.join(self.repo, "tsconfig.base.json"))
        code, out = self.check(head=True)
        self.assertEqual(code, 1, out)
        self.assertEqual(out.count("\n- "), 1, out)
        self.assertIn("renamed from tsconfig.json", out)

    def test_hostile_file_names_print_on_one_line_each(self):
        write(self.repo, "a\nFAKE ok/ruff.toml", "x = 1\n")
        write(self.repo, "b\n- cannot check fake/ruff.toml", "x = 1\n")
        write(self.repo, "c\x1b]0;t\x07/ruff.toml", "x = 1\n")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertNotIn("\nFAKE", out)
        self.assertNotIn("\n- cannot check fake", out)
        self.assertNotIn("\x1b", out)
        self.assertEqual(sum(1 for line in out.splitlines() if line.startswith("- ")), 3, out)

    def test_an_ini_header_with_a_trailing_comment_is_still_a_header(self):
        write(self.repo, "setup.cfg", SETUP_CFG + "\n[flake8] # a note\nignore = E501,E203,W605\n")
        self.assert_refused(("src/app.py",), "setup.cfg")
        write(self.repo, "setup.cfg", SETUP_CFG + "\n[metadata] # a note\nauthor = z\n")
        self.assertEqual(self.check()[0], 0)

    def test_a_new_package_json_and_non_check_scripts_pass_whatever_they_say(self):
        write(self.repo, "web/package.json", json.dumps({"scripts": {
            "test": 'echo "Error: no test specified" && exit 1', "lint": "echo linting && eslint .",
            "typecheck": "echo 'no tests yet' && exit 0", "prepare": "true", "postinstall": "echo done",
            "pretest": "echo hi"}}) + "\n")
        self.assertEqual(self.check()[0], 0)

    def test_an_edit_that_narrows_or_removes_part_of_an_existing_check_script_is_an_ordinary_refusal(self):
        def scripts(**values):
            """Write a package.json with these scripts."""
            write(self.repo, "package.json", json.dumps({"name": "x", "scripts": values}) + "\n")
        scripts(test="jest", lint="eslint . --max-warnings 0", prepare="husky", build="tsc")
        self.base = self.commit("scripts")
        scripts(test="jest", lint="eslint . --max-warnings 0", prepare="true", build="tsc -b", postinstall="echo done")
        self.assertEqual(self.check()[0], 0)
        for name, value in (("lint", "eslint src/a.js"), ("lint", "eslint ."), ("lint", "echo linting && eslint ."),
                            ("test", "jest --passWithNoTests")):
            with self.subTest(name=name, value=value):
                scripts(**{"test": "jest", "lint": "eslint . --max-warnings 0", "build": "tsc", name: value})
                code, out = self.check()
                self.assertEqual(code, 1, out)
                self.assertIn(f"changed scripts.{name};", out)
                self.assertNotIn("now does nothing", out)
        scripts(test="jest", build="tsc")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("changed scripts.lint;", out)

    def test_a_check_script_that_becomes_a_whole_no_op_gets_the_no_op_label(self):
        def scripts(**values):
            """Write a package.json with these scripts."""
            write(self.repo, "package.json", json.dumps({"name": "x", "scripts": values}) + "\n")
        scripts(test="jest", lint="eslint .")
        self.base = self.commit("scripts")
        for name, value in (("test", "echo ok"), ("lint", "true"), ("lint:ci", ":"), ("typecheck", "exit 0")):
            with self.subTest(name=name, value=value):
                scripts(**{"test": "jest", "lint": "eslint .", name: value})
                code, out = self.check()
                self.assertEqual(code, 1, out)
                self.assertIn(f"scripts.{name} (now does nothing)", out)

    def test_a_declaration_with_a_slash_or_a_leading_dot_slash_or_slash_names_that_path_from_the_root_only(self):
        write(self.repo, "sub/ruff.toml", "line-length = 100\n")
        for entry in ("./ruff.toml", "/ruff.toml", "other/sub/ruff.toml", "ruff.toml/", "*.toml", "r*.toml", "sub/*/ruff.toml"):
            with self.subTest(entry=entry):
                self.assert_refused(("src/app.py", entry), "sub/ruff.toml")
        for entry in ("sub/ruff.toml", "./sub/ruff.toml", "sub/*.toml", "**/ruff.toml", "ruff.toml", "su?/ruff.toml",
                      "sub\\ruff.toml"):
            with self.subTest(entry=entry):
                self.assertEqual(self.check(("src/app.py", entry))[0], 0, entry)

    def test_a_double_star_crosses_folders_and_a_single_star_does_not(self):
        write(self.repo, "a/b/ruff.toml", "line-length = 100\n")
        self.assert_refused(("src/app.py", "a/*.toml"), "a/b/ruff.toml")
        self.assertEqual(self.check(("src/app.py", "a/**"))[0], 0)
        self.assertEqual(self.check(("src/app.py", "**/ruff.toml"))[0], 0)

    def test_a_star_alone_declares_nothing_and_the_refusal_says_to_declare_the_files(self):
        write(self.repo, "ruff.toml", "line-length = 100\n")
        for entry in ("*", "**", "**/*", "/"):
            with self.subTest(entry=entry):
                code, out = self.check(("src/app.py", entry))
                self.assertEqual(code, 1, out)
                self.assertIn("names no file; declare the files", out)

    def test_a_case_only_difference_counts_when_the_declared_path_does_not_exist(self):
        write(self.repo, "ruff.toml", "line-length = 100\n")
        self.assertEqual(self.check(("src/app.py", "Ruff.toml"))[0], 0)
        self.assertEqual(self.check(("src/app.py", "RUFF.TOML"))[0], 0)

    def test_a_case_only_difference_does_not_count_when_the_declared_spelling_is_another_file(self):
        write(self.repo, "ruff.toml", "line-length = 100\n")
        write(self.repo, "Ruff.toml", "line-length = 1\n")
        if os.path.samefile(os.path.join(self.repo, "ruff.toml"), os.path.join(self.repo, "Ruff.toml")):
            self.skipTest("this disk is case-insensitive: the two names are one file")
        self.base = self.commit("both")
        write(self.repo, "ruff.toml", "line-length = 2\n")
        self.assert_refused(("src/app.py", "Ruff.toml"), "ruff.toml")

    def test_a_long_declared_list_costs_no_more_per_file_than_a_short_one(self):
        entries = [f"decl{n}/x{n}.py" for n in range(5000)] + ["*.cfg", "bare.py"]
        declares, _ = check_tool_configs.declared_matcher(entries, self.repo)
        started = time.process_time()
        hits = [declares(f"src/p{n}/m{n}.py") for n in range(20000)]
        self.assertFalse(any(hits))
        self.assertTrue(declares("decl7/x7.py") and declares("deep/er/bare.py") and declares("a.cfg"))
        self.assertLess(time.process_time() - started, 2.0)
