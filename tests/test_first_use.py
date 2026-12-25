"""The test command of each kind of project, found in its own files for a first task with no setup."""
import json
import sys
import tempfile
import unittest

from helpers import SCRIPTS, write

sys.path.insert(0, SCRIPTS)
import onboard_short  # noqa: E402

PY = onboard_short.python_word()


def lay(root, files):
    """Write a fixture's files into a folder."""
    for name, text in files.items():
        write(root, name, text)


class Detect(unittest.TestCase):
    """The test command of each kind of project, from its own files."""

    CASES = {
        "plain unittest": ({"tests/test_a.py": ""}, [f"{PY} -m unittest discover -s tests"]),
        "unittest at the root": ({"test_a.py": ""}, [f"{PY} -m unittest discover"]),
        "pytest": ({"tests/test_a.py": "", "pyproject.toml": "[tool.pytest.ini_options]\n"}, [f"{PY} -m pytest"]),
        "conftest": ({"tests/test_a.py": "", "conftest.py": ""}, [f"{PY} -m pytest"]),
        "npm": ({"package.json": json.dumps({"scripts": {"test": "jest"}})}, ["npm test"]),
        "pnpm": ({"package.json": json.dumps({"scripts": {"test": "jest"}}), "pnpm-lock.yaml": ""}, ["pnpm test"]),
        "yarn": ({"package.json": json.dumps({"scripts": {"test": "jest"}}), "yarn.lock": ""}, ["yarn test"]),
        "placeholder": ({"package.json": json.dumps({"scripts": {"test": "echo \"Error: no test specified\""}})}, []),
        "go": ({"go.mod": "module p\n"}, ["go test ./..."]),
        "cargo": ({"Cargo.toml": ""}, ["cargo test"]),
        "rspec": ({"spec/spec_helper.rb": "", "Gemfile": ""}, ["bundle exec rspec"]),
        "rails": ({"test/test_helper.rb": "", "bin/rails": "", "Rakefile": "", "Gemfile": ""}, ["bin/rails test"]),
        "rake": ({"Rakefile": "Rake::TestTask.new\n"}, ["rake test"]),
        "rake, no tests": ({"Rakefile": "task :clean\n"}, []),
        "phpunit": ({"phpunit.xml.dist": ""}, ["vendor/bin/phpunit"]),
        "artisan": ({"phpunit.xml": "", "artisan": ""}, ["php artisan test"]),
        "dotnet": ({"app.sln": ""}, ["dotnet test"]),
        "dotnet project": ({"app.csproj": ""}, ["dotnet test"]),
        "maven": ({"pom.xml": ""}, ["mvn test"]),
        "maven wrapper": ({"pom.xml": "", "mvnw": ""}, ["./mvnw test"]),
        "gradle": ({"build.gradle": ""}, ["gradle test"]),
        "gradle wrapper": ({"build.gradle.kts": "", "gradlew": ""}, ["./gradlew test"]),
        "make": ({"Makefile": "test:\n\ttrue\n"}, ["make test"]),
        "just": ({"justfile": "test:\n    true\n"}, ["just test"]),
        "tox": ({"tox.ini": "[tox]\n"}, ["tox"]),
        "nox": ({"noxfile.py": ""}, ["nox"]),
        "two": ({"Makefile": "test:\n\ttrue\n", "go.mod": "module p\n"}, ["make test", "go test ./..."]),
        "none": ({"a.txt": ""}, []),
    }

    def test_each_kind_of_project_gets_its_command(self):
        for name, (files, want) in self.CASES.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as root:
                lay(root, files)
                self.assertEqual([one["command"] for one in onboard_short.candidates(root)], want)


if __name__ == "__main__":
    unittest.main()
