"""F-EL-ONBOARD-EASY: first-run setup works out the commands itself, defaults the rest, and asks only what is left."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import helpers
from helpers import SCRIPTS, run_script

import sys
sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import onboard_short
import onboard_detect

MODELS = ["--model-explore", "small-x", "--model-write", "mid-y", "--model-review", "big-z", "--model-lead", "big-w"]
FIXTURES = {
    "python": ({"pyproject.toml": "[project]\nname = \"p\"\n[tool.pytest.ini_options]\n[tool.ruff]\n"},
               {"install": "python -m pip install -e .", "unit": f"{onboard_short.python_word()} -m pytest", "lint": "ruff check ."}),
    "python-unittest": ({"pyproject.toml": "[project]\nname = \"p\"\n"},
                        {"install": "python -m pip install -e .", "unit": "python -m unittest discover"}),
    "node": ({"package.json": json.dumps({"scripts": {"test": "jest", "lint": "eslint ."}}), "package-lock.json": "{}"},
             {"install": "npm ci", "unit": "npm test", "lint": "npm run lint"}),
    "node-placeholder": ({"package.json": json.dumps({"scripts": {"test": "echo \"Error: no test specified\" && exit 1"}})},
                         {"install": "npm install"}),
    "go": ({"go.mod": "module p\n"}, {"install": "go mod download", "unit": "go test ./...", "lint": "go vet ./..."}),
    "rust": ({"Cargo.toml": "[package]\nname = \"p\"\n"},
             {"install": "cargo fetch", "unit": "cargo test", "lint": "cargo clippy -- -D warnings"}),
    "make": ({"Makefile": "test:\n\ttrue\nlint:\n\ttrue\n"}, {"unit": "make test", "lint": "make lint"}),
}


def write(root, files):
    """Write a fixture's files into a folder."""
    for name, text in files.items():
        with open(os.path.join(root, name), "w", encoding="utf-8") as handle:
            handle.write(text)


class Detect(unittest.TestCase):
    """The detection itself, with a runner that passes, so no toolchain is needed."""

    def test_each_ecosystem_fixture_gets_its_own_commands(self):
        for name, (files, want) in FIXTURES.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as root:
                write(root, files)
                found = onboard_detect.commands(root, lambda command, folder, seconds: (True, "passed"))
                self.assertEqual({key: one["command"] for key, one in found.items()}, want)
                self.assertEqual(found.get("install", {}).get("state", "unrun"), "unrun")  # install is never run

    def test_detect_and_the_short_setup_find_the_same_test_command(self):
        for name, files in {"tests only": {"tests/test_a.py": ""}, "a file at the top": {"test_a.py": ""},
                            "a conftest": {"conftest.py": ""}, "tox": {"tox.ini": "[tox]\n"},
                            "beside a pyproject": {"pyproject.toml": "[project]\n", "tests/test_a.py": ""}}.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as root:
                os.makedirs(os.path.join(root, "tests"))
                write(root, files)
                short = onboard_short.candidates(root)[0]["command"]
                self.assertEqual(onboard_detect.commands(root)["unit"]["command"], short)

    def test_ci_is_read_from_the_repos_own_files(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(onboard_detect.ci_names(root), [])
            os.makedirs(os.path.join(root, ".github", "workflows"))
            write(root, {".github/workflows/a.yml": "name: Build and test\non: push\n", ".gitlab-ci.yml": ""})
            self.assertEqual(onboard_detect.ci_names(root), ["Build and test"])

    def test_a_failing_command_is_said_and_asked_not_hidden(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, {"Makefile": "test:\n\tfalse\n"})
            found = onboard_detect.detect(root, "main", try_commands=True)
            self.assertEqual(found["commands"]["unit"]["state"], "failed")
            self.assertIn("failed (exit", "\n".join(onboard_detect.report(found)))
            asked = onboard_detect.question(found, models_given=True)
            self.assertIn("Unit tests", asked)
            self.assertIn("Lint / format / type check", asked)  # nothing found for lint: also asked

    def test_nothing_is_asked_when_everything_works_and_the_models_are_given(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, FIXTURES["make"][0])
            found = onboard_detect.detect(root, "main", try_commands=True)
            self.assertEqual(onboard_detect.question(found, models_given=True), "")
            self.assertIn("model", onboard_detect.question(found, models_given=False))


class FirstRun(unittest.TestCase):
    """onboard.py run --first-run on a repo with a Makefile, as an open-source developer's first start meets it."""

    def setUp(self):
        """Make a parent folder, a loop home and a git config naming a person; the project is a repo with a Makefile."""
        self.top = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.top, True)
        os.mkdir(os.path.join(self.top, "home"))
        config = os.path.join(self.top, "home", ".gitconfig")
        with open(config, "w", encoding="utf-8") as handle:
            handle.write("[user]\n\tname = Test Person\n\temail = person@example.com\n")
        self.env = {"ENGINEERING_LOOP_HOME": os.path.join(self.top, "loop-home"), "GIT_CONFIG_GLOBAL": config,
                    "HOME": os.path.join(self.top, "home"), "USERPROFILE": os.path.join(self.top, "home"),
                    "ENGINEERING_LOOP_MARKETPLACE_URL": helpers.file_url(
                        os.path.join(SCRIPTS, "..", ".claude-plugin", "plugin.json"))}
        helpers.fake_gh(self, self.env)  # a gh with nobody signed in, never this machine's
        self.project = os.path.join(self.top, "proj")
        os.mkdir(self.project)
        subprocess.run(["git", "-C", self.project, "init", "-q"], check=True, env={**os.environ, **self.env})
        self.settings = os.path.join(self.top, "proj-specs", "proj", "engineering-loop.md")

    def first_run(self, makefile, *more):
        """Write the Makefile and run first-run setup (the commands tried: the person said yes) with only the four
        models; return (code, out, err)."""
        write(self.project, {"Makefile": makefile})
        return run_script("onboard.py", "run", "--first-run", "--try-commands", *more, *MODELS, cwd=self.project,
                          env=self.env)

    def text(self):
        """Return the written settings file."""
        with open(self.settings, encoding="utf-8") as handle:
            return handle.read()

    def test_with_working_commands_only_the_models_are_asked_and_the_file_passes_the_check(self):
        code, out, err = self.first_run("test:\n\ttrue\nlint:\n\ttrue\n")
        self.assertEqual(code, 0, out + err)
        self.assertIn("Unit tests: `make test` (from Makefile): passed", out)
        code, out, err = run_script("check_settings.py", "check", "--file", self.settings, env=self.env)
        self.assertEqual(code, 0, out + err)
        text = self.text()
        self.assertIn("- Unit tests: `make test`", text)
        self.assertIn("- Lint / format / type check: `make lint`", text)
        self.assertIn("- Merge policy: pr-only", text)
        self.assertIn("- Commit subjects: conventional", text)
        self.assertEqual(text.count(onboard_detect.MARK_DEFAULT), 8)  # three fixed, the budget, four "none"
        self.assertNotIn("[to detect]", text)
        code, out, _ = run_script("onboard.py", "detect", "--models-given", "--try-commands", cwd=self.project, env=self.env)
        self.assertEqual(code, 0)
        self.assertIn("hook that reads each shell command", out)
        self.assertIn("Setup needs nothing more from you.", out)

    def test_a_test_command_that_fails_is_said_plainly_and_not_recorded_as_working(self):
        code, out, err = self.first_run("test:\n\tfalse\nlint:\n\ttrue\n")
        self.assertEqual(code, 0, out + err)
        self.assertIn("Unit tests: `make test` (from Makefile): failed (exit", out)
        text = self.text()
        self.assertIn("- Unit tests: [to detect]", text)
        self.assertIn("not recorded as working", text)
        self.assertNotIn("- Unit tests: `make test`", text)
        code, out, _ = run_script("onboard.py", "detect", "--models-given", "--try-commands", cwd=self.project, env=self.env)
        self.assertIn("Setup needs only: a working command for Unit tests", out)
        code, out, err = run_script("check_settings.py", "check", "--file", self.settings, env=self.env)
        self.assertEqual(code, 0, out + err)

    def test_an_existing_settings_file_is_never_overwritten(self):
        self.assertEqual(self.first_run("test:\n\ttrue\n")[0], 0)
        with open(self.settings, "a", encoding="utf-8") as handle:
            handle.write("\n- My own line: kept\n")
        before = self.text()
        code, _, err = self.first_run("test:\n\ttrue\n")
        self.assertEqual(code, 1)
        self.assertIn("already exists", err)
        self.assertEqual(self.text(), before)

    def test_detect_alone_starts_no_process_and_asks_for_the_yes(self):
        write(self.project, {"Makefile": "test:\n\ttrue\nlint:\n\ttrue\n"})
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("a process was started")), \
                mock.patch.object(onboard_detect.loop_paths, "git", return_value=""):
            found = onboard_detect.detect(self.project, "main")
        self.assertEqual({one["state"] for key, one in found["commands"].items() if key != "install"}, {"unrun"})
        self.assertIn("your yes to run `make test` and `make lint` once", onboard_detect.question(found, True))
        code, out, _ = run_script("onboard.py", "detect", "--models-given", cwd=self.project, env=self.env)
        self.assertIn("not run yet", out)
        self.assertNotIn(": passed", out)

    def test_a_first_run_without_the_yes_writes_the_commands_unrun_and_runs_nothing(self):
        write(self.project, {"Makefile": "test:\n\tfalse\nlint:\n\ttrue\n"})
        code, out, err = run_script("onboard.py", "run", "--first-run", *MODELS, cwd=self.project, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.assertIn("- Unit tests: `make test`   <!-- detected from Makefile; not run yet", self.text())

    def test_the_default_budget_is_a_cap_that_the_check_accepts_and_a_stated_none_is_kept(self):
        self.assertEqual(self.first_run("test:\n\ttrue\n")[0], 0)
        cap = onboard_detect.table()["first_run_tokens"]
        self.assertIn(f"- Budget per run: 80 agent runs · {cap} tokens   <!-- {onboard_detect.MARK_DEFAULT}", self.text())
        self.assertNotIn("none tokens", self.text())
        self.assertEqual(run_script("check_settings.py", "check", "--file", self.settings, env=self.env)[0], 0)
        loop_paths.rmtree(os.path.join(self.top, "proj-specs"))  # git's objects are read-only on Windows
        loop_paths.rmtree(os.path.join(self.top, "loop-home"))
        self.assertEqual(self.first_run("test:\n\ttrue\n", "--tokens", "none")[0], 0)
        self.assertIn("80 agent runs · none tokens", self.text())

    def test_without_the_flag_nothing_is_detected_or_marked(self):
        write(self.project, {"Makefile": "test:\n\ttrue\n"})
        code, out, err = run_script("onboard.py", "run", "--remote", "local", *MODELS, cwd=self.project, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.assertNotIn(onboard_detect.MARK_DEFAULT, self.text())
        self.assertIn("- Unit tests: [to detect]", self.text())


if __name__ == "__main__":
    unittest.main()
