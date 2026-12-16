"""Tests that the GitHub templates and repo config exist, parse, and hold no private data."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import helpers  # noqa: F401  (sets the suite's own HOME and git config)
from helpers import BASH

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ISSUE_FORMS = ("bug-report.yml", "i-ran-the-loop.yml")
FILES = (".github/CODEOWNERS", ".github/pull_request_template.md", ".github/dependabot.yml",
         ".github/ISSUE_TEMPLATE/bug-report.yml", ".github/ISSUE_TEMPLATE/feature_request.md",
         ".github/ISSUE_TEMPLATE/i-ran-the-loop.yml", ".github/ISSUE_TEMPLATE/config.yml",
         ".gitattributes", ".pre-commit-config.yaml", ".pre-commit-hooks/dco-signoff.sh")
ADVISORY = "https://github.com/open-coder-ai/engineering-loop/security/advisories/new"
PRIVATE = (r"/home/", r"/tmp/", r"/Users/", r"claude\.ai/code", r"session_[0-9A-Za-z]{8,}", r"org-plan",
           r"chock-catalog", r"HANDOFF", r"[\w.+-]+@(?!users\.noreply\.github\.com)[\w-]+\.[a-z]{2,}")


def read(path):
    """Return the text of a repo file."""
    with open(os.path.join(ROOT, path), encoding="utf-8", newline="") as handle:
        return handle.read()


class RepoConfig(unittest.TestCase):
    """Each template and config file is present, well formed and public-safe."""

    def test_every_file_exists_and_is_not_empty(self):
        for path in FILES:
            self.assertTrue(read(path).strip(), path)

    def test_codeowners_names_the_owner_for_everything_hooks_and_github(self):
        text = read(".github/CODEOWNERS")
        owner = "@jothimani-rajendran"
        for pattern in (r"\*", r"/plugins/engineering-loop/hooks/", r"/\.github/"):
            self.assertRegex(text, rf"(?m)^{pattern} {owner}$")
        for line in text.splitlines():
            self.assertTrue(not line.strip() or line.startswith("#") or line.endswith(owner), line)

    def test_issue_forms_have_the_required_top_level_keys_and_a_body(self):
        for name in ISSUE_FORMS:
            text = read(".github/ISSUE_TEMPLATE/" + name)
            for key in ("name", "description", "body"):
                self.assertRegex(text, rf"(?m)^{key}:", name)
            self.assertRegex(text, r"(?m)^  - type: (input|textarea|dropdown)$", name)
            ids = re.findall(r"(?m)^    id: (\S+)$", text)
            self.assertEqual(len(ids), len(set(ids)), name)
            self.assertNotIn("\t", text, name)
            elements = re.split(r"(?m)^  - type: ", text.split("\nbody:\n", 1)[1])[1:]
            self.assertTrue(elements, name)
            for element in elements:
                kind = element.split("\n", 1)[0]
                self.assertIn(kind, ("markdown", "input", "textarea", "dropdown", "checkboxes"), name)
                if kind != "markdown":
                    self.assertRegex(element, r"(?m)^      label: \S", f"{name}: {kind} needs a label")

    def test_run_form_asks_for_the_versions_os_table_and_numbers(self):
        text = read(".github/ISSUE_TEMPLATE/i-ran-the-loop.yml")
        for needle in ("Plugin version", "Claude Code version", "OS", "stage table", "Run summary numbers",
                       "secrets", "private file paths"):
            self.assertIn(needle, text)

    def test_feature_request_has_front_matter(self):
        text = read(".github/ISSUE_TEMPLATE/feature_request.md")
        self.assertRegex(text, r"\A---\nname: .+\nabout: .+\n(?:.*\n)*?---\n")

    def test_issue_chooser_points_security_to_the_advisory_form(self):
        text = read(".github/ISSUE_TEMPLATE/config.yml")
        self.assertRegex(text, r"(?m)^blank_issues_enabled: (true|false)$")
        self.assertRegex(text, r"(?m)^contact_links:$")
        self.assertIn(f"url: {ADVISORY}", text)

    def test_dependabot_covers_the_one_npm_folder_and_github_actions(self):
        text = read(".github/dependabot.yml")
        self.assertRegex(text, r"(?m)^version: 2$")
        self.assertRegex(text, r"(?m)^updates:$")
        self.assertRegex(text, r'(?m)^  - package-ecosystem: npm\n    directory: "/\.github/ci"$')
        self.assertRegex(text, r'(?m)^  - package-ecosystem: github-actions\n    directory: "/"$')
        self.assertEqual(len(re.findall(r"(?m)^  - package-ecosystem:", text)), 2)
        self.assertTrue(os.path.isfile(os.path.join(ROOT, ".github", "ci", "package.json")))

    def test_pull_request_template_names_the_requirements(self):
        text = read(".github/pull_request_template.md")
        for needle in ("fails before", "build_packaging.py --check", "version", "signed off", "unittest discover"):
            self.assertIn(needle, text)

    def test_gitattributes_keeps_lf_for_scripts_docs_json_and_hooks(self):
        text = read(".gitattributes")
        for rule in ("*.py", "*.sh", "*.md", "*.json", "plugins/engineering-loop/hooks/**"):
            self.assertRegex(text, rf"(?m)^{re.escape(rule)} text eol=lf$")

    def test_pre_commit_config_wires_the_dco_hook_without_a_network_repo(self):
        text = read(".pre-commit-config.yaml")
        self.assertRegex(text, r"(?m)^  - repo: local$")
        self.assertNotRegex(text, r"(?m)^\s*- repo: (https?:|git@)")
        self.assertIn("entry: .pre-commit-hooks/dco-signoff.sh", text)
        self.assertIn("stages: [commit-msg]", text)

    def run_dco_hook(self, message):
        """Run the DCO hook twice on a message file and return its final text."""
        if not shutil.which("bash") or not shutil.which("git"):
            self.skipTest("bash and git are needed")
        script = os.path.join(ROOT, ".pre-commit-hooks", "dco-signoff.sh")
        with tempfile.TemporaryDirectory() as folder:
            msg = os.path.join(folder, "MSG")
            with open(msg, "w", encoding="utf-8") as handle:
                handle.write(message)
            env = {**os.environ, "GIT_CONFIG_GLOBAL": os.path.join(folder, "gitconfig"), "GIT_CONFIG_SYSTEM": os.devnull,
                   "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "user.name", "GIT_CONFIG_VALUE_0": "A B",
                   "GIT_CONFIG_KEY_1": "user.email", "GIT_CONFIG_VALUE_1": "a@users.noreply.github.com"}
            for _ in range(2):
                subprocess.run([BASH, script, msg], check=True, env=env, cwd=folder)
            with open(msg, encoding="utf-8") as handle:
                return handle.read()

    def test_dco_hook_keeps_a_trailer_whatever_the_identity_source(self):
        """A message that already signs off passes with the identity in the environment only (Carbon 15)."""
        if not shutil.which("bash") or not shutil.which("git"):
            self.skipTest("bash and git are needed")
        script = os.path.join(ROOT, ".pre-commit-hooks", "dco-signoff.sh")
        with tempfile.TemporaryDirectory() as folder:
            msg = os.path.join(folder, "MSG")
            with open(msg, "w", encoding="utf-8") as handle:
                handle.write("subject\n\nSigned-off-by: C D <c@users.noreply.github.com>\n")
            env = {**os.environ, "GIT_CONFIG_GLOBAL": os.path.join(folder, "gitconfig"), "GIT_CONFIG_SYSTEM": os.devnull,
                   "GIT_COMMITTER_NAME": "C D", "GIT_COMMITTER_EMAIL": "c@users.noreply.github.com",
                   "GIT_CEILING_DIRECTORIES": os.path.dirname(folder)}
            done = subprocess.run([BASH, script, msg], env=env, cwd=folder, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            with open(msg, encoding="utf-8") as handle:
                self.assertEqual(handle.read().count("Signed-off-by:"), 1)

    def test_dco_hook_is_executable_and_appends_one_trailer(self):
        script = os.path.join(ROOT, ".pre-commit-hooks", "dco-signoff.sh")
        self.assertTrue(os.access(script, os.X_OK))
        self.assertTrue(read(".pre-commit-hooks/dco-signoff.sh").startswith("#!/usr/bin/env bash\n"))
        text = self.run_dco_hook("subject\n")
        self.assertEqual(text.count("Signed-off-by: A B <a@users.noreply.github.com>"), 1)

    def test_dco_hook_puts_the_trailer_above_the_scissors_line_of_commit_v(self):
        scissors = "# ------------------------ >8 ------------------------"
        text = self.run_dco_hook(f"subject\n\nbody\n\n# Please enter a message\n{scissors}\ndiff --git a/x b/x\n")
        trailer = "Signed-off-by: A B <a@users.noreply.github.com>"
        self.assertEqual(text.count(trailer), 1)
        self.assertLess(text.index(trailer), text.index(scissors))

    def test_pre_commit_installs_the_commit_msg_hook_type(self):
        self.assertRegex(read(".pre-commit-config.yaml"), r"(?m)^default_install_hook_types: \[pre-commit, commit-msg\]$")

    def test_no_file_holds_a_private_path_link_session_or_personal_email(self):
        for path in FILES:
            text = read(path)
            for pattern in PRIVATE:
                self.assertIsNone(re.search(pattern, text), f"{path}: {pattern}")


if __name__ == "__main__":
    unittest.main()
