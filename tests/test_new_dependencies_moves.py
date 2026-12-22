"""check_new_dependencies.py: a moved package is not new, and a manifest it cannot read is never "0 added"."""
import os
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, RepoCase, write

SCRIPT = os.path.join(SCRIPTS, "check_new_dependencies.py")
PYPROJECT = '[project]\nname = "x"\ndependencies = [{}]\n'
PACKAGE = '{{"{}": {{{}}}}}'


def pom(*artifacts):
    """Return a pom.xml with these artifacts."""
    entries = "".join(f"<dependency><groupId>org.example</groupId><artifactId>{name}</artifactId></dependency>"
                      for name in artifacts)
    return f"<project><dependencies>{entries}</dependencies></project>\n"


class Check(RepoCase):
    """The script over a base commit and the working tree."""

    def seed(self, files):
        """Commit the files as the base."""
        for path, text in files.items():
            write(self.repo, path, text)
        return self.commit("base")

    def run_check(self, base, plan="- Do: tidy the build files", forecast=""):
        """Run the check against the working tree; return (exit code, output)."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        holder = os.path.join(folder.name, "plan.md")
        with open(holder, "w", encoding="utf-8") as handle:
            handle.write(f"## Tasks\n### T01: x\n{plan}\n\n## Guardrail forecast\n{forecast}\n")
        done = subprocess.run([sys.executable, SCRIPT, holder, "--task", "T01", "--base", base, "--repo", self.repo],
                              capture_output=True, text=True, check=False)
        return done.returncode, done.stdout + done.stderr


class Moves(Check):
    """A package moved from one manifest to another in the same change is not new."""

    def test_requirements_to_pyproject(self):
        base = self.seed({"requirements.txt": "Requests_X==2.32.0\n"})
        os.remove(os.path.join(self.repo, "requirements.txt"))
        write(self.repo, "pyproject.toml", PYPROJECT.format('"requests-x>=2"'))
        code, out = self.run_check(base)
        self.assertEqual(code, 0, out)
        self.assertIn("moved", out)

    def test_from_one_requirements_file_that_stays_to_another(self):
        base = self.seed({"requirements.txt": "a\nrequests\n", "requirements-dev.txt": "b\n"})
        write(self.repo, "requirements.txt", "a\n")
        write(self.repo, "requirements-dev.txt", "b\nrequests\n")
        self.assertEqual(self.run_check(base)[0], 0)

    def test_between_package_json_files_of_a_workspace(self):
        base = self.seed({"package.json": PACKAGE.format("dependencies", '"left-pad": "1"'),
                          "web/package.json": "{}"})
        write(self.repo, "package.json", "{}")
        write(self.repo, "web/package.json", PACKAGE.format("devDependencies", '"left-pad": "1"'))
        code, out = self.run_check(base)
        self.assertEqual(code, 0, out)

    def test_still_refused(self):
        cases = {
            "another ecosystem": ({"requirements.txt": "requests\n"},
                                  {"requirements.txt": "", "package.json": PACKAGE.format("dependencies",
                                                                                          '"requests": "1"')}),
            "another source": ({"requirements.txt": "requests\n"},
                               {"requirements.txt": "",
                                "pyproject.toml": PYPROJECT.format('"requests @ https://evil.test/r.whl"')}),
            "a new one beside the moved one": ({"requirements.txt": "a\n"},
                                               {"requirements.txt": "", "pyproject.toml": PYPROJECT.format('"a", "b"')}),
            "copied, not moved, and another": ({"requirements.txt": "a\n"},
                                               {"pyproject.toml": PYPROJECT.format('"b"')}),
            "out of a constraints file": ({"constraints.txt": "a==1\n", "requirements.txt": ""},
                                          {"constraints.txt": "", "requirements.txt": "a\n"}),
            "out of npm overrides": ({"package.json": PACKAGE.format("overrides", '"a": "1"'), "w/package.json": "{}"},
                                     {"package.json": "{}",
                                      "w/package.json": PACKAGE.format("dependencies", '"a": "1"')}),
            "a renamed file gains one": ({"requirements.txt": "a\nb\nc\nd\n"},
                                         {"requirements.txt": None, "requirements-new.txt": "a\nb\nc\nd\nevil\n"}),
            "one file deleted, another added": ({"requirements.txt": "a\n"},
                                                {"requirements.txt": None, "requirements-new.txt": "evil\n"}),
        }
        for name, (before, after) in cases.items():
            with self.subTest(name=name):
                self.setUp()
                base = self.seed(before)
                for path, text in after.items():
                    if text is None:
                        os.remove(os.path.join(self.repo, path))
                    else:
                        write(self.repo, path, text)
                code, out = self.run_check(base)
                self.assertEqual(code, 1, out)
                self.assertIn("NOT NAMED", out)


class Unread(Check):
    """A manifest kind with no parser gives "cannot check", and the plan's own words are the way past."""

    KINDS = ("pom.xml", "build.gradle", "build.gradle.kts", "Gemfile", "setup.py", "Pipfile", "composer.json",
             "app/x.csproj", "environment.yml")

    def test_a_changed_or_new_one_cannot_be_checked(self):
        for path in self.KINDS:
            with self.subTest(path=path):
                self.setUp()
                base = self.seed({path: "old\n"})
                write(self.repo, path, "old\nadded\n")
                code, out = self.run_check(base)
                self.assertEqual(code, 2, out)
                self.assertIn("cannot check: name the packages in the plan", out)
                self.assertIn(f"`{path}` packages:", out)
                self.assertNotIn("pass", out)

    def test_an_untracked_new_one_cannot_be_checked(self):
        base = self.seed({"a.txt": "a\n"})
        write(self.repo, "pom.xml", pom("added"))
        self.assertEqual(self.run_check(base)[0], 2)

    def test_the_plan_states_the_packages_and_the_output_says_code_did_not_check(self):
        base = self.seed({"pom.xml": pom("old")})
        write(self.repo, "pom.xml", pom("old", "added"))
        for line in ("`pom.xml` packages: `org.example:added`", "`pom.xml` packages: none"):
            for where in ({"plan": f"- Do: build; {line}"}, {"forecast": f"- {line}"}):
                with self.subTest(line=line, where=list(where)):
                    code, out = self.run_check(base, **where)
                    self.assertEqual(code, 0, out)
                    self.assertIn("NOT CHECKED by code: pom.xml", out)
        for line in ("`pom.xml`", "pom.xml packages: none", "`other/pom.xml` packages: none",
                     "`pom.xml` packages: to be decided"):
            with self.subTest(line=line):
                self.assertEqual(self.run_check(base, plan=f"- Do: {line}")[0], 2)

    def test_a_lockfile_or_a_deleted_one_refuses_nothing(self):
        base = self.seed({"package-lock.json": "{}", "Gemfile.lock": "a\n", "pom.xml": pom("old")})
        write(self.repo, "package-lock.json", '{"a": 1}')
        write(self.repo, "Gemfile.lock", "b\n")
        os.remove(os.path.join(self.repo, "pom.xml"))
        code, out = self.run_check(base)
        self.assertEqual(code, 0, out)

    def test_an_unnamed_package_in_a_read_manifest_still_exits_1_beside_an_unread_one(self):
        base = self.seed({"pom.xml": pom("old"), "requirements.txt": ""})
        write(self.repo, "pom.xml", pom("old", "added"))
        write(self.repo, "requirements.txt", "evil\n")
        code, out = self.run_check(base)
        self.assertEqual(code, 1, out)
        self.assertIn("cannot check", out)


if __name__ == "__main__":
    unittest.main()
