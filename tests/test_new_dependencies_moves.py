"""check_new_dependencies.py: a moved package is not new, and a manifest it cannot read is said to be unchecked."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, write

sys.path.insert(0, SCRIPTS)
import quick_check  # noqa: E402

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

    def run_check(self, base, plan="- Do: tidy the build files"):
        """Run the check against the working tree; return (exit code, output)."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        holder = os.path.join(folder.name, "plan.md")
        with open(holder, "w", encoding="utf-8") as handle:
            handle.write(f"## Tasks\n### T01: x\n{plan}\n")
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
    """A manifest kind with no parser stops nothing, and is never passed off as read."""

    KINDS = ("pom.xml", "build.gradle", "build.gradle.kts", "Gemfile", "setup.py", "Pipfile", "composer.json",
             "app/x.csproj", "environment.yml", "tox.ini")

    def test_a_changed_or_new_one_passes_and_says_it_was_not_checked(self):
        for path in self.KINDS:
            with self.subTest(path=path):
                self.setUp()
                base = self.seed({path: "old\n"})
                write(self.repo, path, "old\nadded\n")
                code, out = self.run_check(base)
                self.assertEqual(code, 0, out)
                self.assertIn(f"NOT CHECKED by code: {path}; the reviewer reads its added lines for new packages", out)
                self.assertIn("1 manifest not read", out)

    def test_an_untracked_new_one_is_said_too(self):
        base = self.seed({"a.txt": "a\n"})
        write(self.repo, "pom.xml", pom("added"))
        self.assertIn("NOT CHECKED by code: pom.xml", self.run_check(base)[1])

    def test_a_lockfile_or_a_deleted_one_says_nothing(self):
        base = self.seed({"package-lock.json": "{}", "Gemfile.lock": "a\n", "pom.xml": pom("old")})
        write(self.repo, "package-lock.json", '{"a": 1}')
        write(self.repo, "Gemfile.lock", "b\n")
        os.remove(os.path.join(self.repo, "pom.xml"))
        code, out = self.run_check(base)
        self.assertEqual(code, 0, out)
        self.assertNotIn("NOT CHECKED by code", out)

    def test_an_unnamed_package_in_a_read_manifest_still_exits_1_beside_an_unread_one(self):
        base = self.seed({"pom.xml": pom("old"), "requirements.txt": ""})
        write(self.repo, "pom.xml", pom("old", "added"))
        write(self.repo, "requirements.txt", "evil\n")
        code, out = self.run_check(base)
        self.assertEqual(code, 1, out)
        self.assertIn("NOT CHECKED by code: pom.xml", out)


class ReviewerIsTold(unittest.TestCase):
    """The quick run puts the unchecked manifests into the reviewer's prompt."""

    def test_the_sentence_reaches_the_review_prompt(self):
        said = "quick_build check: pass\nnew dependencies: NOT CHECKED by code: pom.xml; the reviewer reads it"
        with tempfile.TemporaryDirectory() as spec, \
                mock.patch.object(quick_check.context, "load") as load, \
                mock.patch.object(quick_check, "checks", return_value=(False, said)), \
                mock.patch.object(quick_check.quick_prompt, "agent", return_value=("prompt", [])) as agent, \
                mock.patch.object(quick_check.agent_seal_review.agent_seal, "ask"), \
                mock.patch.object(quick_check.agent_seal_review.context, "head", return_value="0" * 40), \
                mock.patch.object(quick_check, "take_snapshot"), mock.patch("sys.stdout"):
            load.return_value.spec = spec
            os.makedirs(os.path.join(spec, ".run", "prompts"))
            quick_check.check(mock.Mock(repo=".", tests="3 passed"))
        self.assertEqual(agent.call_args_list[0].args[1:],
                         ("review", "3 passed\nnew dependencies: NOT CHECKED by code: pom.xml; the reviewer reads it"))

if __name__ == "__main__":
    unittest.main()
