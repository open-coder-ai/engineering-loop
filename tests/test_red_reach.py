"""Tests for the quick path's red run: a change no test can reach needs none, and code never passes as one."""
import tempfile
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import quick_build  # noqa: E402

PLAN = """## Requirement coverage
| ID | Where | Tests |
| --- | --- | --- |
| R1 | x | unit: x |

## Tasks
### T01: x
- Requirements: R1
"""
NO_RED = ("Dockerfile", "docker/Dockerfile", "api.Dockerfile", ".gitignore", "web/.dockerignore", ".gitattributes",
          ".editorconfig", "LICENSE", ".github/workflows/ci.yml", ".github/workflows/release.yaml",
          ".github/dependabot.yml", ".github/CODEOWNERS", "README.md", "docs/guide.rst")
SMUGGLED = ("Dockerfile.py", "Dockerfile.sh", "Dockerfile/app.py", "app.py/Dockerfile.js", ".gitignore.py",
            "src/.github/workflows/build.yml", ".github/workflows/steps.py", ".github/workflows/lib/run.yml",
            ".github/actions/setup/index.js", ".github/workflows/../../app.py", "LICENSE.py", "CODEOWNERS.rb",
            "Dockerfile ", "Dockerfile\nx.py", "README.md.py", "CMakeLists.txt", "src/CMakeLists.txt", "Makefile",
            "setup.py", "pytest.ini", "config.yml", "package.json", "Jenkinsfile", "build.gradle", "x.dockerfile.go")


def found(*files):
    """Return the red findings for the files, with no red run recorded."""
    return quick_build.red_findings(tempfile.mkdtemp(), PLAN, list(files))


class Reach(unittest.TestCase):
    """The exact files that need no red run."""

    def test_a_change_with_no_code_needs_no_red_run(self):
        for name in NO_RED:
            with self.subTest(name):
                self.assertEqual(found(name), [])

    def test_no_code_file_passes_as_one_of_them(self):
        for name in SMUGGLED:
            with self.subTest(name):
                self.assertNotEqual(found(name), [])

    def test_code_beside_a_dockerfile_still_needs_a_red_run(self):
        self.assertIn("app.py", found("Dockerfile", ".gitignore", "app.py")[0])


if __name__ == "__main__":
    unittest.main()
