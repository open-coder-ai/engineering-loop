"""A dependency a diff adds must be named in the plan (check_new_dependencies.py)."""
import json
import unittest

from helpers import RepoCase, run_script, write

PLAN = """# Plan 001: Slug

## Tasks
### T01: slugify
- Do: change slugify
- Test files: [tests/test_slug.py] · Interfaces: none
- Type: feat
"""


def doing(words):
    """Return the plan with the task's Do line replaced."""
    return PLAN.replace("- Do: change slugify", f"- Do: {words}")


class NewDependencies(RepoCase):
    """What the plan names passes; what it does not name is refused by name."""

    def setUp(self):
        super().setUp()
        self.folder = self.specs_repo()[1]

    def run_check(self, plan_text, files):
        """Commit the files over the base, run the check against the plan text; return (exit code, output)."""
        plan = write(self.folder, "plan.md", plan_text)
        for name, text in files.items():
            write(self.repo, name, text)
        head = self.commit("change")
        code, out, err = run_script("check_new_dependencies.py", plan, "--task", "T01", "--base", self.base,
                                    "--head", head, "--repo", self.repo)
        return code, out + err

    def test_a_new_dependency_the_plan_names_passes(self):
        plan = doing("change slugify and add `requests` to requirements.txt")
        code, out = self.run_check(plan, {"requirements.txt": "requests==2.32.0\n"})
        self.assertEqual(code, 0, out)
        self.assertIn("all named in the plan", out)

    def test_a_new_dependency_the_plan_does_not_name_is_refused(self):
        code, out = self.run_check(PLAN, {"requirements.txt": "requests==2.32.0\n"})
        self.assertEqual(code, 1)
        self.assertIn("NEW DEPENDENCY NOT NAMED IN THE PLAN: requests (added in requirements.txt)", out)

    def test_a_name_in_prose_without_backticks_does_not_count(self):
        plan = doing("change slugify; the requests library is added")
        self.assertEqual(self.run_check(plan, {"requirements.txt": "requests==2.32.0\n"})[0], 1)

    def test_one_named_and_one_not_is_refused_naming_the_one(self):
        plan = doing("change slugify, adding `Flask_Login`")
        code, out = self.run_check(plan, {"requirements.txt": "flask-login\nrequests\n"})
        self.assertEqual(code, 1)
        self.assertIn("requests", out)
        self.assertNotIn("flask-login (added", out)

    def test_a_package_json_dependency_is_checked_and_a_scoped_name_matches(self):
        manifest = json.dumps({"name": "x", "dependencies": {"@scope/pkg": "^1.0.0", "left-pad": "1.3.0"}})
        code, out = self.run_check(doing("change slugify; `npm install left-pad`"), {"package.json": manifest})
        self.assertEqual(code, 1)
        self.assertIn("@scope/pkg", out)

    def test_a_scoped_name_with_a_version_in_the_plan_matches(self):
        manifest = json.dumps({"name": "x", "dependencies": {"@scope/pkg": "^1.0.0"}})
        plan = doing("change slugify; add `@scope/pkg@1.0.0`")
        self.assertEqual(self.run_check(plan, {"package.json": manifest})[0], 0)

    def test_a_diff_with_no_new_dependency_passes_and_a_removed_one_is_not_new(self):
        write(self.repo, "requirements.txt", "requests\n")
        self.base = self.commit("had it")
        self.assertEqual(self.run_check(PLAN, {"slug.py": "x = 1\n"})[0], 0)
        self.assertEqual(self.run_check(PLAN, {"requirements.txt": ""})[0], 0)


if __name__ == "__main__":
    unittest.main()
