"""Tests for check_tool_configs.py: a lint, formatter or type-checker config changed without a plan task declaring it."""
import json
import os

from helpers import SCRIPTS, RepoCase, run_script, write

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
        self.assertIn("tool configs T01: ok", out)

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
        write(self.repo, "package.json", PACKAGE.replace('"test": "t"', '"test": "u"'))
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

    def test_the_number_of_files_read_has_a_cap_and_past_it_the_rest_is_reported_not_checked(self):
        for number in range(205):
            write(self.repo, f"cfg/{number}/.flake8", "[flake8]\n")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("cannot check more than 200 listed config files", out)

    def test_the_data_file_is_json_and_every_name_is_lower_case(self):
        with open(os.path.join(SCRIPTS, "tool_configs.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual([name for name in data["names"] if name != name.lower()], [])
        self.assertEqual(sorted(data["sections"]), sorted(name.lower() for name in data["sections"]))
